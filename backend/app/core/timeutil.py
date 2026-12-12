from datetime import datetime, timezone


def as_utc(value: datetime | None) -> datetime | None:
    """Zwraca datę ze strefą UTC.

    SQLite zwraca daty bez informacji o strefie (zapisujemy je w UTC),
    co przy serializacji do JSON jest niejednoznaczne dla klientów.
    """
    if value is None:
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def utc_iso(value: datetime | None) -> str | None:
    converted = as_utc(value)
    return converted.isoformat() if converted else None
