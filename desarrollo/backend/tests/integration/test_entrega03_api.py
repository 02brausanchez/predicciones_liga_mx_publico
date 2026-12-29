from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.core.timezone import MEXICO_CITY
from app.models import (
    CodigoRecompensa,
    Negocio,
    Partido,
)


def _login(context, slug: str) -> str:
    response = context["client"].post(
        "/api/v1/personal/login",
        json={
            "rol": "ENCARGADO",
            "negocio_slug": slug,
            "pin": "1234" if slug == "los-peques" else "5678",
        },
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def _create_reward(context, slug: str, code: str, *, expires_in: timedelta) -> UUID:
    token = str(uuid4())
    accepted = context["client"].post(
        f"/api/v1/publico/{slug}/aceptar-reglas",
        headers={"X-Browser-Token": token},
    )
    assert accepted.status_code == 201
    participant_id = UUID(accepted.json()["participante_id"])
    with context["sessions"].begin() as session:
        business = session.scalar(select(Negocio).where(Negocio.slug == slug))
        session.add(
            CodigoRecompensa(
                negocio_id=business.id,
                fase_id=context["phase_id"],
                participante_id=participant_id,
                codigo=code,
                estado="VALIDO",
                fecha_envio=context["now"],
                fecha_vencimiento=context["now"] + expires_in,
            )
        )
    return participant_id


def test_pi05_staff_code_queries_and_validation_are_business_scoped(
    api_context,
) -> None:
    context = api_context
    peques_participant = _create_reward(
        context, "los-peques", "6TQJY", expires_in=timedelta(days=7)
    )
    _create_reward(
        context, "el-nuevo-milenio", "ABC23", expires_in=timedelta(days=7)
    )
    token = _login(context, "los-peques")
    headers = {"Authorization": f"Bearer {token}"}
    with context["sessions"].begin() as session:
        reward = session.scalar(
            select(CodigoRecompensa).where(
                CodigoRecompensa.participante_id == peques_participant
            )
        )
        match = Partido(
            fase_id=context["phase_id"],
            equipo_local_slug="cd-guadalajara",
            equipo_visitante_slug="pachuca",
            fecha_hora_inicio=context["now"] + timedelta(days=1),
        )
        session.add(match)
        session.flush()
        reward.partido_id = match.id

    codes = context["client"].get("/api/v1/personal/codigos", headers=headers)
    assert codes.status_code == 200
    assert len(codes.json()) == 1
    assert codes.json()[0]["participante_id"] == str(peques_participant)
    listed_code = codes.json()[0]["codigos"][0]
    assert listed_code["codigo"] == "*****"
    assert listed_code["partido"] == "Chivas Guadalajara vs Pachuca"
    assert listed_code["partido_id"]
    assert listed_code["equipo_local_slug"] == "cd-guadalajara"
    assert listed_code["equipo_visitante_slug"] == "pachuca"
    assert "6TQJY" not in codes.text

    validated = context["client"].post(
        "/api/v1/personal/codigos/validar",
        headers=headers,
        json={"codigo": " 6tqjy "},
    )
    assert validated.json()["estado"] == "VALIDO"
    assert validated.json()["codigo"] == "6TQJY"
    assert validated.json()["partido"] == "Chivas Guadalajara vs Pachuca"

    offline_codes = context["client"].get(
        "/api/v1/personal/codigos/offline", headers=headers
    )
    assert offline_codes.status_code == 200
    assert [item["codigo"] for item in offline_codes.json()[0]["codigos"]] == [
        "6TQJY"
    ]

    foreign_code = context["client"].post(
        "/api/v1/personal/codigos/validar",
        headers=headers,
        json={"codigo": " abc23 "},
    )
    assert foreign_code.status_code == 200
    assert foreign_code.json()["estado"] == "NO_VALIDO"
    assert foreign_code.json()["codigo"] == "ABC23"
    assert foreign_code.json()["descripcion_premio"] == "2 paletas"
    assert foreign_code.json()["compra_minima"] == "50.00"

    with context["sessions"]() as session:
        other_business = session.scalar(
            select(Negocio).where(Negocio.slug == "el-nuevo-milenio")
        )
        assert session.scalar(
            select(func.count()).select_from(CodigoRecompensa).where(
                CodigoRecompensa.negocio_id == other_business.id,
                CodigoRecompensa.codigo == "ABC23",
            )
        ) == 1


def test_pi06_online_redemption_is_atomic_and_rejects_reuse(api_context) -> None:
    context = api_context
    participant_id = _create_reward(
        context, "los-peques", "6TQJY", expires_in=timedelta(days=7)
    )
    headers = {"Authorization": f"Bearer {_login(context, 'los-peques')}"}
    validation = context["client"].post(
        "/api/v1/personal/codigos/validar",
        headers=headers,
        json={"codigo": " 6tqjy "},
    )
    assert validation.status_code == 200
    assert validation.json()["estado"] == "VALIDO"
    assert validation.json()["fecha_vencimiento"] is not None

    path = "/api/v1/personal/codigos/6tqjy/canjear"
    redeemed = context["client"].post(path, headers=headers)
    assert redeemed.status_code == 200
    assert redeemed.json()["estado"] == "RECLAMADO"
    assert redeemed.json()["fecha_reclamo"] is not None
    duplicate = context["client"].post(path, headers=headers)
    assert duplicate.status_code == 409

    with context["sessions"]() as session:
        reward = session.scalar(
            select(CodigoRecompensa).where(
                CodigoRecompensa.participante_id == participant_id
            )
        )
        assert reward.estado == "RECLAMADO"
        assert reward.origen_canje == "ONLINE"
        assert reward.fecha_reclamo is not None


def test_pi07_offline_reconciliation_is_idempotent_and_reports_conflicts(
    api_context,
) -> None:
    context = api_context
    claimed_participant = _create_reward(
        context, "los-peques", "ABC23", expires_in=timedelta(days=7)
    )
    valid_participant = _create_reward(
        context, "los-peques", "DEF45", expires_in=timedelta(days=7)
    )
    expired_participant = _create_reward(
        context, "los-peques", "GHJ67", expires_in=timedelta(days=-1)
    )
    headers = {"Authorization": f"Bearer {_login(context, 'los-peques')}"}
    assert context["client"].post(
        "/api/v1/personal/codigos/ABC23/canjear", headers=headers
    ).status_code == 200

    event_time = datetime(2026, 11, 29, 17, 15, tzinfo=MEXICO_CITY)
    conflict_event = {
        "evento_canje_id": str(uuid4()),
        "codigo": "abc23",
        "fecha_local": event_time.isoformat(),
        "negocio_slug": "los-peques",
    }
    valid_event_id = uuid4()
    valid_event = {
        "evento_canje_id": str(valid_event_id),
        "codigo": " def45 ",
        "fecha_local": event_time.isoformat(),
        "negocio_slug": "los-peques",
    }
    expired_event = {
        "evento_canje_id": str(uuid4()),
        "codigo": "GHJ67",
        "fecha_local": event_time.isoformat(),
        "negocio_slug": "los-peques",
    }
    path = "/api/v1/personal/codigos/sincronizar-offline"
    first = context["client"].post(
        path,
        headers=headers,
        json={"eventos": [conflict_event, valid_event, expired_event]},
    )
    assert first.status_code == 200
    results = {item["codigo"]: item for item in first.json()["resultados"]}
    assert results["ABC23"]["resultado"] == "CONFLICTO"
    assert results["ABC23"]["estado_codigo"] == "RECLAMADO"
    assert results["DEF45"]["resultado"] == "CONFIRMADO"
    assert results["DEF45"]["idempotente"] is False
    assert results["GHJ67"]["estado_codigo"] == "VENCIDO"

    retry = context["client"].post(
        path,
        headers=headers,
        json={"eventos": [conflict_event, valid_event]},
    )
    assert retry.status_code == 200
    retry_results = {
        item["codigo"]: item for item in retry.json()["resultados"]
    }
    assert retry_results["ABC23"]["resultado"] == "CONFLICTO"
    assert retry_results["DEF45"]["resultado"] == "CONFIRMADO"
    assert retry_results["DEF45"]["idempotente"] is True

    cross_business = context["client"].post(
        path,
        headers=headers,
        json={
            "eventos": [
                {
                    **valid_event,
                    "evento_canje_id": str(uuid4()),
                    "negocio_slug": "el-nuevo-milenio",
                }
            ]
        },
    )
    assert cross_business.status_code == 403

    with context["sessions"]() as session:
        claimed = session.scalar(
            select(CodigoRecompensa).where(
                CodigoRecompensa.participante_id == valid_participant
            )
        )
        assert claimed.estado == "RECLAMADO"
        assert claimed.evento_canje_id == valid_event_id
        assert claimed.origen_canje == "OFFLINE"
        assert claimed.fecha_local is not None
        assert claimed.fecha_reclamo is not None
        assert session.scalar(
            select(func.count()).select_from(CodigoRecompensa).where(
                CodigoRecompensa.participante_id == valid_participant,
                CodigoRecompensa.estado == "RECLAMADO",
            )
        ) == 1
        assert session.scalar(
            select(CodigoRecompensa.estado).where(
                CodigoRecompensa.participante_id == expired_participant
            )
        ) == "VENCIDO"
