"""ORM table definitions. Alembic autogenerates migrations from these."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from raw_and_order.db.base import Base
from raw_and_order.db.types import UtcDateTime


class PhotoRow(Base):
    """One processed photo."""

    __tablename__ = "photos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    path: Mapped[str] = mapped_column(String(1024), unique=True, index=True)
    # Not unique: identical copies in different folders each get a row.
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    # 64-bit perceptual hash as 16 hex characters; None until hashed.
    phash: Mapped[str | None] = mapped_column(String(16), index=True)
    preview_path: Mapped[str] = mapped_column(String(1024))

    # EXIF
    make: Mapped[str | None] = mapped_column(String(128))
    model: Mapped[str | None] = mapped_column(String(128))
    lens_model: Mapped[str | None] = mapped_column(String(256))
    lens_make: Mapped[str | None] = mapped_column(String(128))
    lens_spec: Mapped[str | None] = mapped_column(String(64))
    iso: Mapped[int | None] = mapped_column(Integer)
    exposure_time_s: Mapped[float | None] = mapped_column(Float)
    f_number: Mapped[float | None] = mapped_column(Float)
    focal_length_mm: Mapped[float | None] = mapped_column(Float)
    # The camera's clock as recorded; no time zone (unlike processed_at).
    captured_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    date_source: Mapped[str | None] = mapped_column(String(32))
    white_balance: Mapped[str | None] = mapped_column(String(64))
    white_balance_k: Mapped[int | None] = mapped_column(Integer, index=True)
    white_balance_k_source: Mapped[str | None] = mapped_column(String(16))
    width_px: Mapped[int | None] = mapped_column(Integer)
    height_px: Mapped[int | None] = mapped_column(Integer)
    gps_latitude: Mapped[float | None] = mapped_column(Float)
    gps_longitude: Mapped[float | None] = mapped_column(Float)
    gps_altitude_m: Mapped[float | None] = mapped_column(Float)

    # Annotation
    description: Mapped[str] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    scene: Mapped[str] = mapped_column(String(32), index=True)
    contains_people: Mapped[bool]
    annotated_by: Mapped[str] = mapped_column(String(128))
    processed_at: Mapped[datetime] = mapped_column(UtcDateTime)


class CopyRow(Base):
    """An exact copy (same SHA-256) of a catalogued photo, not annotated again."""

    __tablename__ = "photo_copies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    path: Mapped[str] = mapped_column(String(1024), unique=True, index=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    original_path: Mapped[str] = mapped_column(String(1024), index=True)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime)


class FailureRow(Base):
    """A file that failed processing; removed once it succeeds."""

    __tablename__ = "processing_failures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    path: Mapped[str] = mapped_column(String(1024), unique=True, index=True)
    sha256: Mapped[str | None] = mapped_column(String(64))
    stage: Mapped[str] = mapped_column(String(32))
    error_type: Mapped[str] = mapped_column(String(128))
    message: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    first_failed_at: Mapped[datetime] = mapped_column(UtcDateTime)
    last_failed_at: Mapped[datetime] = mapped_column(UtcDateTime)


class FavoriteRow(Base):
    """A photo marked as a favorite in the photo details.

    Linked by the photo's row id, which stays the same when the photo is
    processed again. Not by its SHA-256: that is not unique (identical copies
    each get a row) and changes when the file is edited.
    """

    __tablename__ = "favorites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    photo_id: Mapped[int] = mapped_column(
        ForeignKey("photos.id", ondelete="CASCADE"), unique=True, index=True
    )
    # Wall-clock time of this computer when the star was set; no time zone.
    favorited_at: Mapped[datetime] = mapped_column(DateTime)


class TrashRow(Base):
    """A photo marked for deletion in the photo details.

    Only a mark: no file or row is deleted. Linked by the photo's row id, as
    :class:`FavoriteRow` is, for the same reasons.
    """

    __tablename__ = "trash"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    photo_id: Mapped[int] = mapped_column(
        ForeignKey("photos.id", ondelete="CASCADE"), unique=True, index=True
    )
    # Wall-clock time of this computer when it was marked; no time zone.
    trashed_at: Mapped[datetime] = mapped_column(DateTime)


class SetMemberRow(Base):
    """A photo placed in one of the numbered sets (0 to 15).

    A photo can be in several sets at once: one row per photo and set.
    Linked by the photo's row id, as :class:`FavoriteRow` is, for the same
    reasons.
    """

    __tablename__ = "set_members"
    __table_args__ = (
        UniqueConstraint("photo_id", "set_number"),
        CheckConstraint("set_number BETWEEN 0 AND 15", name="set_number_range"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    photo_id: Mapped[int] = mapped_column(
        ForeignKey("photos.id", ondelete="CASCADE"), index=True
    )
    set_number: Mapped[int] = mapped_column(Integer, index=True)
    # Wall-clock time of this computer when it was added; no time zone.
    added_at: Mapped[datetime] = mapped_column(DateTime)


class SetDetailRow(Base):
    """The name and description given to one of the numbered sets.

    A set with neither has no row, and is shown as "Set <n>".
    """

    __tablename__ = "set_details"
    __table_args__ = (
        CheckConstraint("set_number BETWEEN 0 AND 15", name="set_number_range"),
    )

    set_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)


class PreferenceRow(Base):
    """One remembered UI choice, e.g. the gallery's sort order.

    Kept in the database, not the browser, so it outlasts a reload or a
    restart of the UI.
    """

    __tablename__ = "preferences"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(256))
