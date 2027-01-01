from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from raw_and_order.db.models import PhotoRow, SetMemberRow
from raw_and_order.db.repository import SqlAlchemyPhotoRepository
from raw_and_order.db.set_repository import SqlAlchemySetRepository
from raw_and_order.exceptions import PersistenceError
from raw_and_order.schemas import ExifData, PhotoRecord
from tests.fakes import SAMPLE_ANNOTATION

FIRST = Path("/photos/a.arw")
SECOND = Path("/photos/b.arw")
MORNING = datetime(2026, 11, 22, 9, 30)  # local wall-clock time, no zone
EVENING = datetime(2026, 11, 22, 21, 0)


@pytest.fixture
def sets(
    session_factory: sessionmaker[Session], repository: SqlAlchemyPhotoRepository
) -> SqlAlchemySetRepository:
    for path in (FIRST, SECOND):
        repository.upsert(
            PhotoRecord(
                path=path,
                exif=ExifData(),
                annotation=SAMPLE_ANNOTATION,
                preview_path=Path(f"/previews/{path.stem}.jpg"),
                annotated_by="test",
                processed_at=datetime(2026, 11, 1, tzinfo=UTC),
            )
        )
    return SqlAlchemySetRepository(session_factory)


def _stored(session_factory: sessionmaker[Session]) -> list[tuple[int, datetime]]:
    query = select(SetMemberRow.set_number, SetMemberRow.added_at)
    with session_factory() as session:
        return [(n, t) for n, t in session.execute(query)]


def test_a_photo_can_be_in_several_sets(sets: SqlAlchemySetRepository) -> None:
    assert sets.sets_of(FIRST) == frozenset()

    sets.set_member(FIRST, 0, True, when=MORNING)
    sets.set_member(FIRST, 7, True, when=MORNING)

    assert sets.sets_of(FIRST) == {0, 7}
    assert sets.sets_of(SECOND) == frozenset()


def test_removing_leaves_the_other_sets(
    sets: SqlAlchemySetRepository, session_factory: sessionmaker[Session]
) -> None:
    sets.set_member(FIRST, 1, True, when=MORNING)
    sets.set_member(FIRST, 2, True, when=MORNING)

    sets.set_member(FIRST, 1, False, when=EVENING)
    sets.set_member(FIRST, 5, False, when=EVENING)  # not in it: nothing to do

    assert sets.sets_of(FIRST) == {2}
    assert _stored(session_factory) == [(2, MORNING)]


def test_adding_again_keeps_the_first_time(
    sets: SqlAlchemySetRepository, session_factory: sessionmaker[Session]
) -> None:
    sets.set_member(FIRST, 3, True, when=MORNING)
    sets.set_member(FIRST, 3, True, when=EVENING)

    assert _stored(session_factory) == [(3, MORNING)]


@pytest.mark.parametrize("number", [-1, 16])
def test_only_sets_0_to_15_exist(sets: SqlAlchemySetRepository, number: int) -> None:
    with pytest.raises(PersistenceError, match="sets are 0 to 15"):
        sets.set_member(FIRST, number, True, when=MORNING)


def test_only_stored_photos_can_join_a_set(sets: SqlAlchemySetRepository) -> None:
    with pytest.raises(PersistenceError, match="not in the database"):
        sets.set_member(Path("/photos/unknown.arw"), 1, True, when=MORNING)


def test_deleting_the_photo_deletes_its_memberships(
    sets: SqlAlchemySetRepository, session_factory: sessionmaker[Session]
) -> None:
    sets.set_member(FIRST, 4, True, when=MORNING)

    with session_factory.begin() as session:
        session.execute(delete(PhotoRow).where(PhotoRow.path == str(FIRST)))

    assert _stored(session_factory) == []


def test_sets_among_and_sizes(sets: SqlAlchemySetRepository) -> None:
    sets.set_member(FIRST, 1, True, when=MORNING)
    sets.set_member(FIRST, 9, True, when=MORNING)
    sets.set_member(SECOND, 1, True, when=MORNING)
    unknown = Path("/photos/not-stored.arw")

    assert sets.sets_among([FIRST, SECOND, unknown]) == {
        FIRST: {1, 9},
        SECOND: {1},
    }
    assert sets.sets_among([unknown]) == {}
    assert sets.sets_among([]) == {}
    assert sets.set_sizes() == {1: 2, 9: 1}


def test_sets_can_be_named_renamed_and_unnamed(
    sets: SqlAlchemySetRepository,
) -> None:
    assert sets.set_names() == {}

    sets.rename_set(2, "  Birthdays ")
    sets.rename_set(5, "Trips")
    sets.rename_set(2, "Family")
    assert sets.set_names() == {2: "Family", 5: "Trips"}

    sets.rename_set(5, "   ")  # blank: back to "Set 5"
    assert sets.set_names() == {2: "Family"}


def test_set_names_are_checked(sets: SqlAlchemySetRepository) -> None:
    with pytest.raises(PersistenceError, match="sets are 0 to 15"):
        sets.rename_set(16, "Nope")
    with pytest.raises(PersistenceError, match="at most 100"):
        sets.rename_set(1, "x" * 101)


def test_sets_can_be_described(sets: SqlAlchemySetRepository) -> None:
    assert sets.set_description(2) == ""

    sets.describe_set(2, "  Summer trip \n")
    sets.rename_set(2, "Trips")
    assert sets.set_description(2) == "Summer trip"
    assert sets.set_names() == {2: "Trips"}

    sets.rename_set(2, "")  # the description stays without a name
    assert sets.set_names() == {}
    assert sets.set_description(2) == "Summer trip"

    sets.describe_set(2, "")
    assert sets.set_description(2) == ""


def test_set_descriptions_are_checked(sets: SqlAlchemySetRepository) -> None:
    with pytest.raises(PersistenceError, match="at most 2000"):
        sets.describe_set(1, "x" * 2001)
