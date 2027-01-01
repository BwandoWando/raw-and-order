from sqlalchemy.orm import Session, sessionmaker

from raw_and_order.db.preference_repository import SqlAlchemyPreferenceRepository


def test_a_preference_is_saved_and_replaced(
    session_factory: sessionmaker[Session],
) -> None:
    preferences = SqlAlchemyPreferenceRepository(session_factory)
    assert preferences.preference("gallery.sort") is None

    preferences.set_preference("gallery.sort", "captured_oldest")
    preferences.set_preference("gallery.sort", "processed_newest")
    preferences.set_preference("gallery.page_size", "72")

    assert preferences.preference("gallery.sort") == "processed_newest"
    assert preferences.preference("gallery.page_size") == "72"
