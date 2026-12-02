"""Predefined interests."""

from collections.abc import Iterable

from sqlalchemy import select

from app.extensions import db
from app.models import Interest

DEFAULT_INTERESTS = (
    "Reading",
    "Football",
    "Technology",
    "Programming",
    "Music",
    "Travel",
    "Cooking",
    "Movies",
    "TV series",
    "Gaming",
    "Fitness",
    "Photography",
    "Art & drawing",
    "History",
    "Science",
    "Entrepreneurship",
    "Languages",
    "Podcasts",
    "Nature & hiking",
    "Anime",
)


def seed_interests(names: Iterable[str] = DEFAULT_INTERESTS) -> int:
    """Insert any missing interests. Safe to run repeatedly. Returns how many were added."""
    wanted = list(dict.fromkeys(name.strip() for name in names if name.strip()))
    existing = set(db.session.scalars(select(Interest.name).where(Interest.name.in_(wanted))))
    missing = [name for name in wanted if name not in existing]
    db.session.add_all(Interest(name=name) for name in missing)
    db.session.commit()
    return len(missing)
