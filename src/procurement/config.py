from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parents[2]
FOCUS_COUNTRIES = ("Ethiopia", "Kenya", "Rwanda", "Tanzania", "Uganda")
FOCUS_CODES = ("ET", "KE", "RW", "TZ", "UG")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    postgres_password: str
    postgres_user: str = "procurement"
    postgres_db: str = "procurement"
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5433
    prediction_url: str = "http://127.0.0.1:8001"
    data_dir: Path = ROOT / "data"

    def database_url(self, database: str | None = None) -> URL:
        return URL.create(
            "postgresql+psycopg",
            self.postgres_user,
            self.postgres_password,
            self.postgres_host,
            self.postgres_port,
            database or self.postgres_db,
        )
