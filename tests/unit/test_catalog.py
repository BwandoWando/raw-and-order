from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import literal, select
from sqlalchemy.orm import Session, sessionmaker

from raw_and_order.db.catalog import (
    SqlAlchemyPhotoCatalog,
    escape_like,
    file_name_of,
    filter_conditions,
)
from raw_and_order.db.copy_repository import SqlAlchemyCopyRepository
from raw_and_order.db.favorite_repository import SqlAlchemyFavoriteRepository
from raw_and_order.db.repository import SqlAlchemyPhotoRepository
from raw_and_order.db.set_repository import SqlAlchemySetRepository
from raw_and_order.db.trash_repository import SqlAlchemyTrashRepository
from raw_and_order.schemas import (
    Annotation,
    ExifData,
    GpsCoordinate,
    PhotoCopy,
    PhotoRecord,
    SceneType,
)
from raw_and_order.schemas.query import PhotoQuery, SortOrder


def _photo(
    name: str,
    *,
    scene: SceneType = SceneType.LANDSCAPE,
    tags: tuple[str, ...] = ("sky",),
    description: str = "A photo.",
    people: bool = False,
    camera: str | None = "ILCE-6400",
    lens: str | None = "Sigma 17-40mm F1.8 DC | A",
    captured: datetime | None = datetime(2026, 1, 11, 14, 0),
    gps: bool = False,
    model: str = "ollama:gemma3:12b",
    phash: str | None = "0" * 16,
    processed_day: int = 1,
    kelvin: int | None = None,
) -> PhotoRecord:
    return PhotoRecord(
        path=Path(f"/photos/{name}"),
        sha256=name,
        phash=phash,
        exif=ExifData(
            model=camera,
            lens_model=lens,
            captured_at=captured,
            gps=GpsCoordinate(latitude=14.6, longitude=121.0) if gps else None,
            white_balance_k=kelvin,
        ),
        annotation=Annotation(
            description=description,
            tags=list(tags),
            scene=scene,
            contains_people=people,
        ),
        preview_path=Path(f"/previews/{name}.jpg"),
        annotated_by=model,
        processed_at=datetime(2026, 11, processed_day, tzinfo=UTC),
    )


@pytest.fixture
def catalog(
    session_factory: sessionmaker[Session], repository: SqlAlchemyPhotoRepository
) -> SqlAlchemyPhotoCatalog:
    photos = [
        _photo(
            "beach.arw",
            tags=("sunset", "beach", "sky"),
            description="Sunset over the sea.",
            captured=datetime(2026, 2, 21, 18, 0),
            gps=True,
            phash="0" * 15 + "f",
            kelvin=5400,
        ),
        _photo(
            "street.arw",
            scene=SceneType.STREET,
            tags=("city", "sunset-ish"),
            people=True,
            captured=datetime(2026, 1, 11, 9, 0),
            processed_day=3,
            kelvin=3150,
        ),
        _photo(
            "portrait.jpg",
            scene=SceneType.PORTRAIT,
            tags=("person",),
            people=True,
            camera="Pixel 8",
            lens=None,
            captured=None,
            model="openai:x",
            phash="f" * 16,
            processed_day=2,
        ),
        _photo(
            "odd_100%.arw",
            description="Contains 100% literal",
            captured=datetime(2025, 12, 31),
        ),
    ]
    for photo in photos:
        repository.upsert(photo)
    return SqlAlchemyPhotoCatalog(session_factory)


def _names(catalog: SqlAlchemyPhotoCatalog, **filters: object) -> list[str]:
    page = catalog.search(PhotoQuery(**filters))
    return [record.path.name for record in page.items]


def test_no_filters_returns_all_newest_capture_first_undated_last(
    catalog: SqlAlchemyPhotoCatalog,
) -> None:
    assert _names(catalog) == [
        "beach.arw",
        "street.arw",
        "odd_100%.arw",
        "portrait.jpg",
    ]


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"text": "sunset"}, ["beach.arw", "street.arw"]),  # description or tags
        ({"text": "SEA"}, ["beach.arw"]),  # case-insensitive
        ({"text": "100%"}, ["odd_100%.arw"]),  # % is literal, not a wildcard
        ({"file_name": "STREET"}, ["street.arw"]),  # file name, any case
        ({"file_name": ".JPG"}, ["portrait.jpg"]),
        ({"file_name": "_100%"}, ["odd_100%.arw"]),  # _ and % are literal
        ({"file_name": "photos"}, []),  # folders are not searched
        (
            {"file_name": "  "},
            ["beach.arw", "street.arw", "odd_100%.arw", "portrait.jpg"],
        ),
        ({"tags": ("sunset",)}, ["beach.arw"]),  # exact tag, not "sunset-ish"
        ({"tags": ("sunset", "beach")}, ["beach.arw"]),
        ({"tags": ("sunset", "city")}, []),  # must have all
        ({"cameras": ("Pixel 8",)}, ["portrait.jpg"]),
        (
            {"lenses": ("Sigma 17-40mm F1.8 DC | A",)},
            ["beach.arw", "street.arw", "odd_100%.arw"],
        ),
        ({"date_from": date(2026, 1, 1), "date_to": date(2026, 1, 31)}, ["street.arw"]),
        ({"date_to": date(2025, 12, 31)}, ["odd_100%.arw"]),  # end date is inclusive
        ({"annotated_by": ("openai:x",)}, ["portrait.jpg"]),
    ],
)
def test_filters(
    catalog: SqlAlchemyPhotoCatalog, filters: dict[str, object], expected: list[str]
) -> None:
    assert _names(catalog, **filters) == expected


def test_sort_orders(catalog: SqlAlchemyPhotoCatalog) -> None:
    assert _names(catalog, sort=SortOrder.CAPTURED_OLDEST) == [
        "odd_100%.arw",
        "street.arw",
        "beach.arw",
        "portrait.jpg",
    ]
    assert _names(catalog, sort=SortOrder.PROCESSED_NEWEST)[0] == "street.arw"


def test_pagination(catalog: SqlAlchemyPhotoCatalog) -> None:
    first = catalog.search(PhotoQuery(page_size=3))
    second = catalog.search(PhotoQuery(page_size=3, page=2))

    assert (first.total, first.pages, len(first.items)) == (4, 2, 3)
    assert [r.path.name for r in second.items] == ["portrait.jpg"]


def test_filter_options(catalog: SqlAlchemyPhotoCatalog) -> None:
    options = catalog.filter_options()

    assert options.cameras == ["ILCE-6400", "Pixel 8"]
    assert options.lenses == ["Sigma 17-40mm F1.8 DC | A"]
    assert options.tags[0] == "sky"  # most frequent first
    assert options.tag_counts["sky"] == 2
    assert options.tag_counts["sunset"] == 1
    assert (options.earliest, options.latest) == (date(2025, 12, 31), date(2026, 2, 21))


def test_tag_counts_count_each_photo_once(
    session_factory: sessionmaker[Session], repository: SqlAlchemyPhotoRepository
) -> None:
    repository.upsert(_photo("twice.arw", tags=("sea", "sea", "sky")))
    repository.upsert(_photo("once.arw", tags=("sea",)))

    counts = SqlAlchemyPhotoCatalog(session_factory).filter_options().tag_counts

    assert counts == {"sea": 2, "sky": 1}


def test_similar_photos_need_close_phash_and_shared_tags(
    session_factory: sessionmaker[Session], repository: SqlAlchemyPhotoRepository
) -> None:
    tags = ("sea", "sky", "boat", "pier", "sunset")
    photos = [
        _photo("target.arw", tags=tags),
        _photo("burst.arw", tags=tags, phash="0" * 15 + "f"),  # 4 bits, same tags
        _photo("copy.arw", tags=(*tags[:3], "dusk", "calm")),  # 0 bits, 60% tags
        _photo("lookalike.arw", tags=("city", "car", "road")),  # 0 bits, no tags
        _photo("far.arw", tags=tags, phash="f" * 16),  # same tags, 64 bits
    ]
    for photo in photos:
        repository.upsert(photo)
    catalog = SqlAlchemyPhotoCatalog(session_factory)
    target = catalog.get(Path("/photos/target.arw"))
    assert target is not None

    matches = catalog.similar_photos(target)

    assert [(m.record.path.name, m.distance) for m in matches] == [
        ("copy.arw", 0),
        ("burst.arw", 4),
    ]


def test_stats(catalog: SqlAlchemyPhotoCatalog) -> None:
    stats = catalog.stats()

    assert (stats.total, stats.with_gps, stats.with_people) == (4, 1, 2)
    assert stats.by_scene[0].label == "landscape"
    assert {r.label: r.count for r in stats.by_lens} == {
        "Sigma 17-40mm F1.8 DC | A": 3,
        "Unknown": 1,
    }
    assert [r.label for r in stats.by_month] == [
        "2025-12",
        "2026-01",
        "2026-02",
        "Unknown",
    ]


def test_escape_like() -> None:
    assert escape_like("50%_off\\") == "50\\%\\_off\\\\"


def test_white_balance_buckets(catalog: SqlAlchemyPhotoCatalog) -> None:
    stats = catalog.stats()

    assert [(r.label, r.count) for r in stats.by_white_balance] == [
        ("3000", 1),
        ("3500", 0),  # empty bands are kept so gaps are visible
        ("4000", 0),
        ("4500", 0),
        ("5000", 1),
    ]


def test_tag_lists_follow_the_filters(catalog: SqlAlchemyPhotoCatalog) -> None:
    everything = catalog.tag_lists(PhotoQuery())
    pixel = catalog.tag_lists(PhotoQuery(cameras=("Pixel 8",)))

    assert ["sunset", "beach", "sky"] in everything
    assert len(everything) == len(_names(catalog))
    assert pixel == [["person"]]


def test_copies_of_and_stats_count(
    catalog: SqlAlchemyPhotoCatalog, copies: SqlAlchemyCopyRepository
) -> None:
    original = Path("/photos/beach.arw")
    copies.record(
        [
            PhotoCopy(path=Path("/backup/beach.arw"), sha256="x", original=original),
            PhotoCopy(path=Path("/card/beach.arw"), sha256="x", original=original),
        ],
        datetime(2026, 11, 21, tzinfo=UTC),
    )

    assert catalog.copies_of(original) == [
        Path("/backup/beach.arw"),
        Path("/card/beach.arw"),
    ]
    assert catalog.copies_of(Path("/photos/street.arw")) == []
    assert catalog.stats().copies == 2


def test_matching_returns_every_filtered_photo_unpaged(
    catalog: SqlAlchemyPhotoCatalog,
) -> None:
    everything = catalog.matching(PhotoQuery(page_size=1))
    sony = catalog.matching(PhotoQuery(cameras=("ILCE-6400",)))

    assert len(everything) == 4  # page_size does not limit it
    assert {r.path.name for r in sony} == {"beach.arw", "street.arw", "odd_100%.arw"}


def test_favorites_only_filter(
    catalog: SqlAlchemyPhotoCatalog, session_factory: sessionmaker[Session]
) -> None:
    assert _names(catalog, only_favorites=True) == []
    favorites = SqlAlchemyFavoriteRepository(session_factory)
    for name in ("street.arw", "portrait.jpg"):
        favorites.set_favorite(
            Path("/photos") / name, True, when=datetime(2026, 11, 22, 9)
        )

    assert _names(catalog, only_favorites=True) == ["street.arw", "portrait.jpg"]
    assert _names(catalog, only_favorites=True, cameras=("Pixel 8",)) == [
        "portrait.jpg"
    ]
    assert sorted(catalog.tag_lists(PhotoQuery(only_favorites=True))) == [
        ["city", "sunset-ish"],
        ["person"],
    ]


def test_in_set_filter(
    catalog: SqlAlchemyPhotoCatalog, session_factory: sessionmaker[Session]
) -> None:
    assert _names(catalog, in_set=2) == []
    sets = SqlAlchemySetRepository(session_factory)
    when = datetime(2026, 11, 22, 9)
    sets.set_member(Path("/photos/street.arw"), 2, True, when=when)
    sets.set_member(Path("/photos/portrait.jpg"), 2, True, when=when)
    sets.set_member(Path("/photos/portrait.jpg"), 5, True, when=when)

    assert _names(catalog, in_set=2) == ["street.arw", "portrait.jpg"]
    assert _names(catalog, in_set=5) == ["portrait.jpg"]
    assert _names(catalog, in_set=0) == []


def test_marked_for_deletion_only_filter(
    catalog: SqlAlchemyPhotoCatalog, session_factory: sessionmaker[Session]
) -> None:
    assert _names(catalog, only_trashed=True) == []
    trash = SqlAlchemyTrashRepository(session_factory)
    for name in ("beach.arw", "portrait.jpg"):
        trash.set_trashed(Path("/photos") / name, True, when=datetime(2026, 11, 23, 9))

    assert _names(catalog, only_trashed=True) == ["beach.arw", "portrait.jpg"]
    assert _names(catalog, only_trashed=True, cameras=("Pixel 8",)) == ["portrait.jpg"]
    assert (
        catalog.position(Path("/photos/portrait.jpg"), PhotoQuery(only_trashed=True))
        == 2
    )

    trash.set_trashed(Path("/photos/beach.arw"), False, when=datetime(2026, 11, 23))
    assert _names(catalog, only_trashed=True) == ["portrait.jpg"]


def test_filter_conditions_add_one_condition_per_filter_set() -> None:
    assert filter_conditions(PhotoQuery()) == []
    assert filter_conditions(PhotoQuery(text="   ")) == []  # blank search: no filter

    query = PhotoQuery(
        text="sea",
        tags=("sunset", "sky"),  # one condition per tag (all of them)
        cameras=("ILCE-6400",),
        date_from=date(2026, 1, 1),  # a range: one condition per bound
        date_to=date(2026, 2, 1),
        only_favorites=True,
        only_trashed=True,
        file_name="DSC",
    )

    assert len(filter_conditions(query)) == 9


def test_similar_photos_follow_the_filters(
    session_factory: sessionmaker[Session], repository: SqlAlchemyPhotoRepository
) -> None:
    for name in ("target.arw", "kept.arw", "hidden.arw"):
        repository.upsert(_photo(name))
    catalog = SqlAlchemyPhotoCatalog(session_factory)
    target = catalog.get(Path("/photos/target.arw"))
    assert target is not None

    unfiltered = catalog.similar_photos(target)
    filtered = catalog.similar_photos(target, PhotoQuery(file_name="kept"))

    assert {m.record.path.name for m in unfiltered} == {"kept.arw", "hidden.arw"}
    assert [m.record.path.name for m in filtered] == ["kept.arw"]


def test_position_counts_in_sort_order_across_pages(
    catalog: SqlAlchemyPhotoCatalog,
) -> None:
    query = PhotoQuery(page_size=1)
    names = [r.path for r in catalog.matching(query)]

    positions = [catalog.position(path, query) for path in names]

    assert positions == list(range(1, len(names) + 1))
    oldest = query.model_copy(update={"sort": SortOrder.CAPTURED_OLDEST})
    assert catalog.position(catalog.matching(oldest)[0].path, oldest) == 1


def test_position_counts_only_photos_matching_the_filters(
    catalog: SqlAlchemyPhotoCatalog,
) -> None:
    sony = PhotoQuery(cameras=("ILCE-6400",))
    matching = catalog.matching(sony)
    hidden = Path("/photos/portrait.jpg")  # taken with a Pixel 8

    assert [catalog.position(r.path, sony) for r in matching] == [1, 2, 3]
    assert catalog.position(hidden, sony) is None
    assert catalog.position(Path("/photos/not-stored.arw"), sony) is None


def test_tagged_previews_follow_the_filters_in_path_order(
    catalog: SqlAlchemyPhotoCatalog,
) -> None:
    every = catalog.tagged_previews(PhotoQuery())
    sony = catalog.tagged_previews(PhotoQuery(cameras=("ILCE-6400",)))

    previews = [preview for preview, _ in every]
    assert previews == sorted(previews)
    assert len(every) == 4 and len(sony) == 3
    stored = {r.preview_path: r.annotation.tags for r in catalog.matching(PhotoQuery())}
    assert all(stored[preview] == tags for preview, tags in every)


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("/photos/2026/DONE/_DSC0812.ARW", "_DSC0812.ARW"),
        ("C:\\Photos\\2026\\IMG_1.JPG", "IMG_1.JPG"),  # Windows separators
        ("relative.jpg", "relative.jpg"),  # no folder at all
    ],
)
def test_file_name_of_takes_the_last_part_of_a_path(
    session_factory: sessionmaker[Session], path: str, name: str
) -> None:
    with session_factory() as session:
        assert session.scalar(select(file_name_of(literal(path)))) == name
