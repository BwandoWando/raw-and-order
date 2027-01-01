"""Sets: ten numbered groups (0 to 9) that photos are placed in.

Like albums, except that one photo can be in several sets at once. The photo
details add and remove photos (Ctrl+0 to Ctrl+9); the Sets tab shows each
set and renames it; the catalog's ``in_set`` filter reads the same
``set_members`` table. Names live in ``set_names``; an unnamed set is just
"Set <n>".
"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Protocol

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from raw_and_order.db.errors import database_errors
from raw_and_order.db.models import PhotoRow, SetMemberRow, SetNameRow
from raw_and_order.exceptions import PersistenceError

SET_NUMBERS = range(10)  # the sets, 0 to 9, one per digit key
MAX_NAME_LENGTH = 100  # the set_names.name column's size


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
            PersistenceError: If ``number`` is not 0 to 9, the photo is not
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
        query = select(SetNameRow.set_number, SetNameRow.name)
        with database_errors("read set names"), self._session_factory() as session:
            return {number: name for number, name in session.execute(query).all()}

    def rename_set(self, number: int, name: str) -> None:
        """Name set ``number``, trimmed; a blank name takes its name away.

        Raises:
            PersistenceError: If ``number`` is not 0 to 9, the name is longer
                than :data:`MAX_NAME_LENGTH` or the write fails.
        """
        _check_number(number)
        name = name.strip()
        if len(name) > MAX_NAME_LENGTH:
            raise PersistenceError(
                f"A set name can have at most {MAX_NAME_LENGTH} characters"
            )
        with (
            database_errors(f"rename set {number}"),
            self._session_factory.begin() as session,
        ):
            session.execute(delete(SetNameRow).where(SetNameRow.set_number == number))
            if name:
                session.add(SetNameRow(set_number=number, name=name))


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
    """Raise if ``number`` is not one of the sets (0 to 9)."""
    if number not in SET_NUMBERS:
        raise PersistenceError(f"There is no set {number}; sets are 0 to 9")
