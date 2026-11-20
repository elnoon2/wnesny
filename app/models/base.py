from datetime import datetime, timezone


def utcnow() -> datetime:
    """Default for timestamp columns: timezone-aware UTC now."""
    return datetime.now(timezone.utc)
