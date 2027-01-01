"""The port the UI depends on for everything stored.

Renderers receive a :class:`PhotoLibrary` instead of reaching for global
services, so tests can hand them an in-memory fake. It only reads, except
for favorites, deletion marks and sets (set in the photo details), set
names (the Sets tab) and remembered choices such as the gallery's sort.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from raw_and_order.schemas import FailureRecord, PhotoRecord
from raw_and_order.schemas.query import (
    FilterOptions,
    PhotoMarks,
    PhotoPage,
    PhotoQuery,
    PhotoStats,
    SimilarPhoto,
)
from raw_and_order.schemas.tags import TagGraph


class PhotoLibrary(Protocol):
    """Everything the UI reads about stored photos and failures."""

    def export_records(self, query: PhotoQuery) -> list[PhotoRecord]:
        """Return every photo matching ``query``'s filters (not cached)."""
        ...

    def search(self, query: PhotoQuery) -> PhotoPage:
        """Return one page of photos matching ``query``."""
        ...

    def filter_options(self) -> FilterOptions:
        """Return the values available for each sidebar filter."""
        ...

    def photo(self, path: Path) -> PhotoRecord | None:
        """Return one photo by path, or ``None`` if it is not stored."""
        ...

    def similar_photos(self, path: Path, query: PhotoQuery) -> list[SimilarPhoto]:
        """Return photos like the one at ``path`` matching ``query``, closest first."""
        ...

    def position(self, path: Path, query: PhotoQuery) -> int | None:
        """Return the photo's place (from 1) in ``query``'s results, or ``None``.

        Counts across all pages, in ``query``'s sort order; ``None`` if the
        photo does not match the filters.
        """
        ...

    def copies_of(self, path: Path) -> list[Path]:
        """Return the exact copies found of the photo at ``path``."""
        ...

    def thumbnail(self, preview_path: Path, max_px: int) -> bytes | None:
        """Return a small JPEG of a preview, or ``None`` if it is missing."""
        ...

    def square_thumbnail(self, preview_path: Path, px: int) -> bytes | None:
        """Return the preview's centre as a ``px`` square JPEG, or ``None``."""
        ...

    def preview_size(self, preview_path: Path) -> tuple[int, int] | None:
        """Return a preview's width and height, or ``None`` if it is missing."""
        ...

    def is_favorite(self, path: Path) -> bool:
        """Return True if the photo at ``path`` is a favorite."""
        ...

    def set_favorite(self, path: Path, favorite: bool) -> None:
        """Mark (``favorite=True``) or unmark the photo at ``path`` as a favorite."""
        ...

    def marks(self, paths: Sequence[Path]) -> PhotoMarks:
        """Return which of ``paths`` are favorites, marked or in sets."""
        ...

    def sets_of(self, path: Path) -> frozenset[int]:
        """Return the numbers (0 to 15) of the sets holding the photo at ``path``."""
        ...

    def set_member(self, path: Path, number: int, member: bool) -> None:
        """Add (``member=True``) or remove the photo at ``path`` from set ``number``."""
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

    def preference(self, key: str) -> str | None:
        """Return the remembered choice saved under ``key``, or ``None``."""
        ...

    def set_preference(self, key: str, value: str) -> None:
        """Remember ``value`` under ``key`` across reloads and restarts."""
        ...

    def is_trashed(self, path: Path) -> bool:
        """Return True if the photo at ``path`` is marked for deletion."""
        ...

    def set_trashed(self, path: Path, trashed: bool) -> None:
        """Mark (``trashed=True``) or unmark the photo at ``path`` for deletion."""
        ...

    def stats(self) -> PhotoStats:
        """Return the totals and breakdowns shown on the Stats tab."""
        ...

    def tag_graph(
        self, filters: PhotoQuery, top_n: int, min_strength: float
    ) -> TagGraph:
        """Return the network of the ``top_n`` most-used tags under ``filters``.

        Args:
            filters: Which photos count; sort and paging are ignored.
            top_n: How many of the most-used tags become nodes.
            min_strength: Smallest link strength (share of the photos with
                either tag that have both) for two tags to be joined.
        """
        ...

    def tag_samples(
        self, filters: PhotoQuery, tags: Sequence[str], per_tag: int, seed: int
    ) -> dict[str, list[Path]]:
        """Return up to ``per_tag`` random previews for each of ``tags``.

        Args:
            filters: Which photos count; sort and paging are ignored.
            tags: The tags to find example photos for.
            per_tag: Most previews returned per tag.
            seed: Fixes the random picks; the same seed gives the same photos.
        """
        ...

    def failures(self) -> list[FailureRecord]:
        """Return every logged failure."""
        ...

    def refresh(self) -> None:
        """Forget cached results so the next read sees fresh data."""
        ...
