from datetime import timedelta

import pytest

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_master_password,
    hash_pin,
    validate_master_password,
    validate_pin,
    verify_master_password,
    verify_pin,
)


def test_pin_requires_exactly_four_ascii_digits() -> None:
    assert validate_pin("0123") == "0123"
    for invalid_pin in ("123", "12345", "12a4"):
        with pytest.raises(ValueError):
            validate_pin(invalid_pin)


def test_master_password_matches_business_rule() -> None:
    assert validate_master_password("AdminLigaMX2027!") == "AdminLigaMX2027!"
    for invalid_password in ("short1A", "onlyletters", "12345678", "NoSymbols1_"):
        with pytest.raises(ValueError):
            validate_master_password(invalid_password)


def test_bcrypt_hashes_verify_only_valid_credentials() -> None:
    pin_hash = hash_pin("1234")
    password_hash = hash_master_password("AdminLigaMX2027!")

    assert pin_hash != "1234"
    assert verify_pin("1234", pin_hash)
    assert not verify_pin("12345", pin_hash)
    assert password_hash != "AdminLigaMX2027!"
    assert verify_master_password("AdminLigaMX2027!", password_hash)
    assert not verify_master_password("wrongpass1", password_hash)


def test_jwt_token_uses_configured_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET_KEY", "a" * 40)
    get_settings.cache_clear()
    try:
        token = create_access_token({"sub": "manager"}, timedelta(minutes=5))
        assert decode_access_token(token)["sub"] == "manager"
    finally:
        get_settings.cache_clear()


def test_timezone_uses_mexico_city() -> None:
    from app.core.timezone import MEXICO_CITY, now_mexico_city

    assert MEXICO_CITY.key == "America/Mexico_City"
    assert now_mexico_city().tzinfo == MEXICO_CITY
