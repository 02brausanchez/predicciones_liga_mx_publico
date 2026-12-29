from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


LOCAL_DOMAINS = frozenset({"localhost", "127.0.0.1"})
# Valores publicados en .env.example: nunca deben llegar a producción.
EXAMPLE_SECRET_MARKERS = (
    "replace_with",
    "cambiar_en_produccion",
    "AdminLigaMX2027!",
)


class Settings(BaseSettings):
    # Sin contraseña embebida: el valor real llega siempre desde DATABASE_URL (.env).
    database_url: str = "postgresql+psycopg://predicciones_user@db:5432/predicciones_ligamx"
    postgres_password: str | None = None
    jwt_secret_key: str | None = Field(default=None, min_length=32)
    jwt_access_token_expire_minutes: int = Field(default=60, gt=0)

    initial_admin_password: str | None = None
    initial_pin_los_peques: str | None = None
    initial_pin_nuevo_milenio: str | None = None

    sports_api_base_url: str | None = None
    sports_api_url: str | None = None
    sports_api_key: str | None = None
    api_football_key: str | None = None
    sports_api_league_id: int | None = None
    sports_api_season: int | None = None
    sports_sync_interval_minutes: int = Field(default=5, gt=0)
    vapid_public_key: str | None = None
    vapid_private_key: str | None = None
    vapid_claim_email: str | None = None
    app_domain: str = "localhost"

    @model_validator(mode="after")
    def reject_example_secrets_outside_localhost(self) -> "Settings":
        """SEC-01: fuera de localhost el backend no arranca con valores de ejemplo."""
        if self.app_domain.strip().lower() in LOCAL_DOMAINS:
            return self
        insecure = [
            name
            for name, value in (
                ("JWT_SECRET_KEY", self.jwt_secret_key),
                ("DATABASE_URL", self.database_url),
                ("POSTGRES_PASSWORD", self.postgres_password),
                ("INITIAL_ADMIN_PASSWORD", self.initial_admin_password),
            )
            if value and any(marker in value for marker in EXAMPLE_SECRET_MARKERS)
        ]
        if insecure:
            raise ValueError(
                "Valores de ejemplo detectados con APP_DOMAIN="
                f"{self.app_domain!r}: {', '.join(insecure)}. "
                "Genera secretos propios en .env antes de desplegar."
            )
        return self

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        # Un error de configuración al arrancar nunca debe volcar secretos al log.
        hide_input_in_errors=True,
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
