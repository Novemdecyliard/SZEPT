"""Bezpieczne uruchamianie migracji: kopia zapasowa bazy, potem upgrade.

Użycie (z katalogu głównego projektu):
    python backend/scripts/migrate.py            # alembic upgrade head
    python backend/scripts/migrate.py <revision> # upgrade do rewizji

Dla SQLite kopia trafia do katalogu backups/ (ignorowanego przez git)
i jest wykonywana przez sqlite3 backup API, więc jest spójna.
"""
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

from app.core.config import BASE_DIR, settings  # noqa: E402


def backup_sqlite() -> Path | None:
    prefix = "sqlite:///"

    if not settings.database_url.startswith(prefix):
        print("Baza inna niż SQLite — wykonaj kopię zapasową samodzielnie.")
        return None

    db_path = Path(settings.database_url[len(prefix):])

    if not db_path.exists():
        print("Baza jeszcze nie istnieje — kopia niepotrzebna.")
        return None

    backups = BASE_DIR / "backups"
    backups.mkdir(exist_ok=True)
    target = backups / f"{db_path.stem}-{datetime.now():%Y%m%d-%H%M%S}.db"

    source = sqlite3.connect(db_path)
    destination = sqlite3.connect(target)

    with destination:
        source.backup(destination)

    source.close()
    destination.close()
    print(f"Kopia zapasowa: {target}")
    return target


def main() -> None:
    revision = sys.argv[1] if len(sys.argv) > 1 else "head"
    backup_sqlite()

    config = Config(str(BASE_DIR / "alembic.ini"))
    command.upgrade(config, revision)
    print("Migracje zakończone.")


if __name__ == "__main__":
    main()
