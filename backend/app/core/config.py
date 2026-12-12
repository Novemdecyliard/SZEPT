from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Katalog główny projektu (…/Szept). Dzięki temu ścieżki nie zależą od
# katalogu, z którego uruchomiono serwer lub Alembic.
BASE_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    app_name: str = "Szept"
    app_env: str = "development"

    database_url: str = "sqlite:///./szept.db"

    # Zarezerwowane (np. na przyszłe podpisywanie tokenów). Obecnie sesje
    # używają losowych tokenów, więc ta wartość nie jest wykorzystywana.
    secret_key: str = "CHANGE_THIS_SECRET_KEY"
    session_expire_hours: int = 168

    # Dodatkowe dozwolone źródła (Origin) dla żądań zmieniających dane
    # i połączeń WebSocket, oddzielone przecinkami, np.
    # "https://szept.example.com". Źródło zgodne z nagłówkiem Host jest
    # zawsze dozwolone.
    allowed_origins: str = ""

    # Ograniczanie prób logowania/rejestracji (w pamięci procesu).
    rate_limit_enabled: bool = True

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / "backend" / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("database_url")
    @classmethod
    def anchor_sqlite_path(cls, value: str) -> str:
        """Względną ścieżkę SQLite liczymy od katalogu głównego projektu."""
        prefix = "sqlite:///"

        if value.startswith(prefix) and not value.startswith("sqlite:////"):
            path = value[len(prefix):]

            if path and path != ":memory:" and not path.startswith("file:"):
                absolute = (BASE_DIR / path).resolve()
                return f"{prefix}/{absolute}"

        return value

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def extra_origins(self) -> set[str]:
        return {
            origin.strip().rstrip("/").lower()
            for origin in self.allowed_origins.split(",")
            if origin.strip()
        }


settings = Settings()
