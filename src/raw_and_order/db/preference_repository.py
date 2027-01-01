"""Remembered UI choices, such as the gallery's sort order and page size.

Stored as text under a key in the ``preferences`` table, so they outlast a
browser reload or a restart of the UI. The UI reads and writes them through
its ``PhotoLibrary``.
"""

from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from raw_and_order.db.errors import database_errors
from raw_and_order.db.models import PreferenceRow


class PreferenceStore(Protocol):
    """Keeps one text value per key."""

    def preference(self, key: str) -> str | None:
        """Return the value saved under ``key``, or ``None`` if there is none."""
        ...

    def set_preference(self, key: str, value: str) -> None:
        """Save ``value`` under ``key``, replacing any earlier value."""
        ...


class SqlAlchemyPreferenceRepository:
    """:class:`PreferenceStore` backed by the ``preferences`` table.

    Args:
        session_factory: Opens database sessions.
    """

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def preference(self, key: str) -> str | None:
        """Return the value saved under ``key``, or ``None`` if there is none.

        Raises:
            PersistenceError: If the query fails.
        """
        query = select(PreferenceRow.value).where(PreferenceRow.key == key)
        with database_errors("read preferences"), self._session_factory() as session:
            return session.scalar(query)

    def set_preference(self, key: str, value: str) -> None:
        """Save ``value`` under ``key``, replacing any earlier value.

        Raises:
            PersistenceError: If the write fails.
        """
        with (
            database_errors(f"save the preference {key}"),
            self._session_factory.begin() as session,
        ):
            session.merge(PreferenceRow(key=key, value=value))
