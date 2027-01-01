"""Sets: sixteen numbered groups (0 to 15) that photos are placed in.

Like albums, except that one photo can be in several sets at once. The photo
details add and remove photos (one key per set); the Sets tab shows each
set and renames it; the catalog's ``in_set`` filter reads the same
``set_members`` table. Names and descriptions live in ``set_details``; an
unnamed set is just "Set <n>".
"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Protocol

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from raw_and_order.db.errors import database_errors
from raw_and_order.db.models import PhotoRow, SetDetailRow, SetMemberRow
from raw_and_order.exceptions import PersistenceError

SET_NUMBERS = range(16)  # the sets, 0 to 15; each has a key (ui/formatting.py)
MAX_NAME_LENGTH = 100  # the set_details.name column's size
MAX_DESCRIPTION_LENGTH = 2000


class SetStore(Protocol):
    """Places stored photos in numbered sets and says which sets hold them."""

    def sets_of(self, path: Path) -> frozenset[int]:
        """Return the numbers of the sets holding the photo at ``path``."""
        ...

    def set_member(self, path: Path, number: int, member: bool, when: datetime) -> None:
        """Add (``member=True``) or remove the photo at ``path`` from set ``number``.

        ``when`` is the local time it was added; removing ignores it.
        """
        ...

    def sets_among(self, paths: Sequence[Path]) -> dict[Path, frozenset[int]]:
        """Return the sets of those of ``paths`` in any, in one query."""
        ...

    def set_sizes(self) -> dict[int, int]:
        """Return how many photos each set holds; empty sets are left out."""
        ...

    def set_names(self) -> dict[int, str]:
        """Return the names given to sets; unnamed sets are left out."""
        ...

    def rename_set(self, number: int, name: str) -> None:
        """Name set ``number``; a blank name takes its name away."""
        ...

    def set_description(self, number: int) -> str:
        """Return set ``number``'s description, or "" if it has none."""
        ...

    def describe_set(self, number: int, description: str) -> None:
        """Give set ``number`` a description; a blank one removes it."""
        ...


class SqlAlchemySetRepository:
    """:class:`SetStore` backed by the ``set_members`` table.

    Args:
        session_factory: Opens database sessions.
    """

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def sets_of(self, path: Path) -> frozenset[int]:
        """Return the numbers of the sets holding the photo at ``path``.

        Raises:
            PersistenceError: If the query fails.
        """
        return self.sets_among([path]).get(path, frozenset())

    def set_member(self, path: Path, number: int, member: bool, when: datetime) -> None:
        """Add or remove the photo; repeating either does nothing.

        Raises:
            PersistenceError: If ``number`` is not 0 to 15, the photo is not
                stored or the write fails.
        """
        _check_number(number)
        with (
            database_errors(f"update the sets of {path}"),
            self._session_factory.begin() as session,
        ):
            photo_id = session.scalar(
                select(PhotoRow.id).where(PhotoRow.path == str(path))
            )
            if photo_id is None:
                raise PersistenceError(f"{path} is not in the database")
            if member:
                _add(session, photo_id, number, when)
            else:
                _remove(session, photo_id, number)

    def sets_among(self, paths: Sequence[Path]) -> dict[Path, frozenset[int]]:
        """Return the sets of those of ``paths`` in any, in one query.

        For a page of gallery tiles: one query, not one per photo. Photos in
        no set are left out.

        Raises:
            PersistenceError: If the query fails.
        """
        if not paths:
            return {}
        query = (
            select(PhotoRow.path, SetMemberRow.set_number)
            .join(SetMemberRow, SetMemberRow.photo_id == PhotoRow.id)
            .where(PhotoRow.path.in_([str(p) for p in paths]))
        )
        with database_errors("read sets"), self._session_factory() as session:
            rows = session.execute(query).all()
        found: defaultdict[Path, set[int]] = defaultdict(set)
        for path, number in rows:
            found[Path(path)].add(number)
        return {path: frozenset(numbers) for path, numbers in found.items()}

    def set_sizes(self) -> dict[int, int]:
        """Return how many photos each set holds; empty sets are left out.

        Raises:
            PersistenceError: If the query fails.
        """
        query = select(SetMemberRow.set_number, func.count()).group_by(
            SetMemberRow.set_number
        )
        with database_errors("count sets"), self._session_factory() as session:
            return {number: count for number, count in session.execute(query).all()}

    def set_names(self) -> dict[int, str]:
        """Return the names given to sets; unnamed sets are left out.

        Raises:
            PersistenceError: If the query fails.
        """
        query = select(SetDetailRow.set_number, SetDetailRow.name)
        with database_errors("read set names"), self._session_factory() as session:
            rows = session.execute(query).all()
        return {number: name for number, name in rows if name}

    def rename_set(self, number: int, name: str) -> None:
        """Name set ``number``, trimmed; a blank name takes its name away.

        Raises:
            PersistenceError: If ``number`` is not 0 to 15, the name is longer
                than :data:`MAX_NAME_LENGTH` or the write fails.
        """
        self._update(number, name=_trimmed(name, MAX_NAME_LENGTH, "name"))

    def set_description(self, number: int) -> str:
        """Return set ``number``'s description, or "" if it has none.

        Raises:
            PersistenceError: If the query fails.
        """
        query = select(SetDetailRow.description).where(
            SetDetailRow.set_number == number
        )
        with (
            database_errors("read a set description"),
            self._session_factory() as session,
        ):
            return session.scalar(query) or ""

    def describe_set(self, number: int, description: str) -> None:
        """Give set ``number`` a description, trimmed; a blank one removes it.

        Raises:
            PersistenceError: If ``number`` is not 0 to 15, the description is
                longer than :data:`MAX_DESCRIPTION_LENGTH` or the write fails.
        """
        text = _trimmed(description, MAX_DESCRIPTION_LENGTH, "description")
        self._update(number, description=text)

    def _update(self, number: int, **values: str | None) -> None:
        """Set columns of set ``number``'s row; a row left empty is deleted."""
        _check_number(number)
        with (
            database_errors(f"update set {number}"),
            self._session_factory.begin() as session,
        ):
            row = session.get(SetDetailRow, number) or SetDetailRow(set_number=number)
            for column, value in values.items():
                setattr(row, column, value)
            if row.name is None and row.description is None:
                if row in session:
                    session.delete(row)
            else:
                session.add(row)


def _add(session: Session, photo_id: int, number: int, when: datetime) -> None:
    """Insert the membership unless it exists already (keeps its time)."""
    query = select(SetMemberRow.id).where(
        SetMemberRow.photo_id == photo_id, SetMemberRow.set_number == number
    )
    if session.scalar(query) is None:
        session.add(SetMemberRow(photo_id=photo_id, set_number=number, added_at=when))


def _remove(session: Session, photo_id: int, number: int) -> None:
    """Delete the photo's membership of set ``number``, if it has one."""
    session.execute(
        delete(SetMemberRow).where(
            SetMemberRow.photo_id == photo_id, SetMemberRow.set_number == number
        )
    )


def _check_number(number: int) -> None:
    """Raise if ``number`` is not one of the sets (0 to 15)."""
    if number not in SET_NUMBERS:
        raise PersistenceError(f"There is no set {number}; sets are 0 to 15")


def _trimmed(text: str, limit: int, what: str) -> str | None:
    """``text`` without surrounding spaces, ``None`` if blank; checks its length."""
    text = text.strip()
    if len(text) > limit:
        raise PersistenceError(f"A set {what} can have at most {limit} characters")
    return text or None
