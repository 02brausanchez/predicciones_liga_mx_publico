from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.security import verify_master_password, verify_pin
from app.core.database import Base
from app.models import Negocio, UsuarioPersonal
from app.seed import seed


def test_seed_creates_two_businesses_and_three_accounts_create_only(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'seed.db'}")
    monkeypatch.setenv("JWT_SECRET_KEY", "a" * 40)
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "AdminLigaMX2027!")
    monkeypatch.setenv("INITIAL_PIN_LOS_PEQUES", "1234")
    monkeypatch.setenv("INITIAL_PIN_NUEVO_MILENIO", "5678")
    get_settings.cache_clear()

    engine = create_engine(f"sqlite:///{tmp_path / 'seed.db'}")
    Base.metadata.create_all(
        engine,
        tables=[Negocio.__table__, UsuarioPersonal.__table__],
    )
    monkeypatch.setattr("app.seed.SessionLocal", sessionmaker(bind=engine))
    try:
        seed()
        seed()

        with sessionmaker(bind=engine)() as session:
            assert session.scalar(select(func.count()).select_from(Negocio)) == 2
            assert session.scalar(select(func.count()).select_from(UsuarioPersonal)) == 3
            businesses = {
                business.slug: business
                for business in session.scalars(select(Negocio))
            }
            assert set(businesses) == {"los-peques", "el-nuevo-milenio"}
            assert businesses["los-peques"].compra_minima == 50
            assert businesses["los-peques"].descripcion_premio == "2 paletas"
            assert businesses["el-nuevo-milenio"].compra_minima == 60
            assert "tacos" in businesses["el-nuevo-milenio"].descripcion_premio
            accounts = session.scalars(select(UsuarioPersonal)).all()
            initial_hashes = {
                (account.rol, account.negocio_id): account.credencial_hash
                for account in accounts
            }

        seed()
        with sessionmaker(bind=engine)() as session:
            unchanged_hashes = {
                (account.rol, account.negocio_id): account.credencial_hash
                for account in session.scalars(select(UsuarioPersonal))
            }
        assert unchanged_hashes == initial_hashes

        # Create-only: changing the bootstrap values in .env must not touch
        # accounts that already exist (credentials are managed via RF-19).
        monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "ChangedAdmin2028!")
        monkeypatch.setenv("INITIAL_PIN_LOS_PEQUES", "2468")
        monkeypatch.setenv("INITIAL_PIN_NUEVO_MILENIO", "1357")
        get_settings.cache_clear()
        seed()
        with sessionmaker(bind=engine)() as session:
            businesses = {
                business.slug: business.id
                for business in session.scalars(select(Negocio))
            }
            accounts = {
                (account.rol, account.negocio_id): account
                for account in session.scalars(select(UsuarioPersonal))
            }
            assert len(accounts) == 3
            admin = accounts[("ADMINISTRADOR", None)]
            peques = accounts[("ENCARGADO", businesses["los-peques"])]
            milenio = accounts[("ENCARGADO", businesses["el-nuevo-milenio"])]
            assert verify_master_password("AdminLigaMX2027!", admin.credencial_hash)
            assert verify_pin("1234", peques.credencial_hash)
            assert verify_pin("5678", milenio.credencial_hash)
            assert not verify_master_password(
                "ChangedAdmin2028!", admin.credencial_hash
            )
            assert {
                key: account.credencial_hash for key, account in accounts.items()
            } == initial_hashes
    finally:
        get_settings.cache_clear()
        engine.dispose()
