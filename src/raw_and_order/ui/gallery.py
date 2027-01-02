"""Gallery tab: sort, page size, thumbnail grid and pagination.

Shows one page of the photos matching the sidebar filters as square tiles
sized to fill the window. Clicking a tile opens the photo details dialog
(``ui/detail.py``), which can step through the photos on this page and on
past either end of it, and open a similar photo on its own page. The dialog
loads those pages itself; the gallery follows to the dialog's page on its
next full run.

The grid and pager are drawn by :func:`render_grid`, which the Sets tab uses
too, under its own :class:`GridScope` so the two never share widget keys.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from urllib.parse import quote

import streamlit as st

from raw_and_order.schemas import PhotoRecord
from raw_and_order.schemas.query import PAGE_SIZES, PhotoMarks, PhotoQuery, SortOrder
from raw_and_order.ui.css import clickable_tile, keyed, keyed_prefix, visually_hidden
from raw_and_order.ui.detail import (
    FAVORITE_GOLD,
    TRASH_RED,
    GalleryPage,
    details_open,
    open_details,
    take_page_request,
)
from raw_and_order.ui.formatting import (
    path_digest,
    set_label,
    sets_label,
    thumbnail_tooltip,
)
from raw_and_order.ui.grid import grid_shape, thumbnail_px
from raw_and_order.ui.library import PhotoLibrary
from raw_and_order.ui.navigation import Tab, current_tab

THUMB_KEY_PREFIX = "thumb-"  # container holding the image and the overlay
# The overlay's prefix must not contain the tile's: the CSS selects tiles with
# [class*="st-key-thumb-"], which would also match "thumb-open-".
OPEN_KEY_PREFIX = "thumbopen-"  # the overlay button itself
# Read-only badges over a tile: a star for a favorite, a bin for a photo
# marked for deletion. Toggled only in the photo details. Must not contain
# THUMB_KEY_PREFIX ("thumb-"), like the overlay's prefix.
MARKS_KEY_PREFIX = "thumbmarks-"
# Material icons (24 x 24), the same shapes as the details' star and bin.
STAR_PATH = (
    "M12 17.27L18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24"
    "l5.46 4.73L5.82 21z"
)
SET_CHIP_BACKGROUND = "rgba(0, 0, 0, 0.45)"  # as behind the star
BIN_PATH = (
    "M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z"
)


def icon_url(path: str, colour: str) -> str:
    """A CSS ``url()`` of a 24 x 24 icon filled with ``colour``.

    Drawn from the stylesheet because ``st.html`` strips ``<svg>`` from its
    HTML (but keeps ``<style>``). The SVG is percent-encoded: a raw ``<``
    inside ``<style>`` makes the sanitizer drop the whole stylesheet.
    """
    svg = (
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'>"
        f"<path fill='{colour}' d='{path}'/></svg>"
    )
    return f'url("data:image/svg+xml,{quote(svg, safe="")}")'


GRID_KEY = "gallery-grid"
PAGER_KEY = "gallery-pager"
PAGE_KEY_PREFIX = "g-page-"  # a page number button: g-page-<n>
CURRENT_PAGE_KEY = f"{PAGE_KEY_PREFIX}current"  # the page shown, a filled circle
PAGE_WINDOW = 10  # page numbers shown at once


@dataclass(frozen=True)
class GridScope:
    """Which grid a widget belongs to, so two grids' keys never clash.

    Streamlit draws every tab on every run, so the gallery's grid and the
    Sets tab's grid exist together; each puts its ``name`` into its widget
    keys and Session State keys. The gallery's name is empty, which keeps
    its keys as they always were.

    Attributes:
        name: Part of every key; ``""`` for the gallery.
    """

    name: str = ""

    def key(self, base: str) -> str:
        """``base`` for the gallery, ``base-<name>`` for another grid."""
        return f"{base}-{self.name}" if self.name else base

    def infix(self) -> str:
        """Text put after a per-photo key prefix: ``""`` or ``<name>-``.

        After the prefix, not before, so the CSS prefix selectors still match.
        """
        return f"{self.name}-" if self.name else ""


GALLERY = GridScope()


class GalleryKey(StrEnum):
    """Session State keys of the gallery's controls and paging."""

    SORT = "g_sort"
    PAGE_SIZE = "g_page_size"  # also the URL query parameter: keep it stable
    PAGE = "g_page"
    PAGE_QUERY = "g_signature"  # the query the page number belongs to
    PREVIOUS = "g_prev"
    NEXT = "g_next"
    FIRST = "g_first"
    LAST = "g_last"


# The current page is a filled circle in the text colour, with the page
# number in the background colour, so it inverts with the theme.
CURRENT_PAGE_COLOURS = {  # theme: (circle, number); from ui/theme.toml
    "light": ("#2F2D2B", "#FFFFFF"),
    "dark": ("#E6E6E6", "#1E1E1E"),
}
_LABEL = '[data-testid="stMarkdownContainer"]'  # a button's text label


def pager_css(theme_type: str | None, scope: GridScope = GALLERY) -> str:
    """Round page buttons, the current page filled; arrows show only their icon.

    The arrows' labels and shortcut hints stay for screen readers.
    """
    circle, number = CURRENT_PAGE_COLOURS.get(
        theme_type or "light", CURRENT_PAGE_COLOURS["light"]
    )
    arrows = (
        keyed(scope.key(GalleryKey.PREVIOUS)),
        keyed(scope.key(GalleryKey.NEXT)),
    )
    hidden = [f"{arrow} {part}" for arrow in arrows for part in (_LABEL, "kbd")]
    current = keyed(scope.key(CURRENT_PAGE_KEY))
    return f"""
<style>
{keyed(scope.key(PAGER_KEY))} button {{
    min-width: 2.25rem;
    height: 2.25rem;
    min-height: 2.25rem;
    padding: 0 0.5rem;
    border-radius: 999px;  /* a circle, or a pill for long numbers */
    justify-content: center;
}}
{current} button,
{current} button:hover {{
    background: {circle};
    border-color: {circle};
    color: {number};
}}
{visually_hidden(*hidden)}
</style>
"""


# Height of everything on the page but the tiles (menu bar, title, tabs, sort
# row, "Showing" caption, pager and page padding), so the grid fills the rest.
# Measured with the padding in ui/theme.toml.
CHROME_REM = 25.25
ROW_GAP_REM = 0.25
# Fill around portrait and landscape photos in their square tile; a
# translucent grey reads as neutral on both the light and dark theme.
LETTERBOX = "rgba(128, 128, 128, 0.12)"


def thumbnail_css(rows: int, scope: GridScope = GALLERY) -> str:
    """CSS that sizes square tiles so ``rows`` rows fill the rest of the window.

    Tiles are square, as on Instagram; each photo is scaled to fit inside its
    tile whole (``object-fit: contain``), so portrait and landscape shots are
    letterboxed rather than cropped.

    Each tile is clickable through a transparent button laid over it (see
    :func:`~raw_and_order.ui.css.clickable_tile`). Favorite and deletion
    badges sit above that button in a square frame as wide as the image, so
    they land on its corners; clicks pass through them to the button. The
    numbers of the sets a photo is in sit in its top-left corner.
    """
    tile_height = (
        f"calc((100vh - {CHROME_REM}rem - {rows - 1} * {ROW_GAP_REM}rem) / {rows})"
    )
    tile = keyed_prefix(THUMB_KEY_PREFIX)
    return f"""
<style>
{keyed(scope.key(GRID_KEY))} {{ gap: {ROW_GAP_REM}rem; }}
{tile} img {{
    display: block;
    width: min(100%, {tile_height});
    height: auto;
    aspect-ratio: 1 / 1;
    margin-inline: auto;
    object-fit: contain;
    background: {LETTERBOX};
    border-radius: 0.375rem;
    transition: filter 120ms ease-in-out;
}}
{clickable_tile(tile, keyed_prefix(OPEN_KEY_PREFIX))}
/* The badges' wrapper leaves the tile's flow (else the tile's gap makes it
   taller) and lies over the image; clicks pass through to the open button. */
{tile} > :has(> {keyed_prefix(MARKS_KEY_PREFIX)}) {{
    position: absolute;
    inset: 0;
    z-index: 2;
    pointer-events: none;  /* read-only: a click opens the details */
}}
/* st.image draws the photo at the tile's full width, square. */
.ro-tile-frame {{
    position: relative;
    width: 100%;
    aspect-ratio: 1 / 1;
    container-type: inline-size;  /* the set numbers scale with the tile */
}}
.ro-tile-mark {{
    position: absolute;
    right: 5%;
    width: clamp(16px, 15%, 34px);
    aspect-ratio: 1 / 1;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
}}
.ro-tile-mark::before {{
    content: "";
    width: 62%;
    height: 62%;
    background: center / contain no-repeat;
}}
.ro-tile-favorite {{ top: 5%; background: rgba(0, 0, 0, 0.45); }}
.ro-tile-favorite::before {{ background-image: {icon_url(STAR_PATH, FAVORITE_GOLD)}; }}
.ro-tile-trash {{ bottom: 5%; background: {TRASH_RED}; }}
.ro-tile-trash::before {{ background-image: {icon_url(BIN_PATH, "#ffffff")}; }}
/* Set numbers: translucent round chips in a row from the top-left corner,
   wrapping before the star's corner. */
.ro-tile-sets {{
    position: absolute;
    top: 5%;
    left: 5%;
    right: 25%;
    display: flex;
    flex-wrap: wrap;
    gap: 2cqw;
}}
.ro-tile-set {{
    width: clamp(14px, 11cqw, 26px);
    aspect-ratio: 1 / 1;
    border-radius: 50%;
    background: {SET_CHIP_BACKGROUND};
    color: #fff;
    font-size: clamp(9px, 7cqw, 15px);
    font-weight: 600;
    line-height: 1;
    display: flex;
    align-items: center;
    justify-content: center;
}}
</style>
"""


def tile_marks_html(
    favorite: bool, trashed: bool, sets: frozenset[int] = frozenset()
) -> str:
    """The badges over a tile: a gold star, a red bin and the set numbers.

    An empty string when the photo has none of them, so nothing is drawn.
    """
    badges = []
    if sets:
        badges.append(_set_chips(sets))
    if favorite:
        badges.append(_badge("ro-tile-favorite", "Favorite"))
    if trashed:
        badges.append(_badge("ro-tile-trash", "Marked for deletion"))
    if not badges:
        return ""
    return f'<div class="ro-tile-frame">{"".join(badges)}</div>'


def _badge(css_class: str, label: str) -> str:
    """One round badge, named for screen readers; the CSS draws its icon."""
    return (
        f'<span class="ro-tile-mark {css_class}" role="img" aria-label="{label}">'
        "</span>"
    )


def _set_chips(sets: frozenset[int]) -> str:
    """The set numbers in a row, smallest first, named for screen readers."""
    chips = "".join(
        f'<span class="ro-tile-set">{set_label(n)}</span>' for n in sorted(sets)
    )
    return (
        f'<div class="ro-tile-sets" role="img" aria-label="{sets_label(sets)}">'
        f"{chips}</div>"
    )


def open_label(
    name: str, favorite: bool, trashed: bool, sets: frozenset[int] = frozenset()
) -> str:
    """The tile button's label, which also says how the photo is marked."""
    marks = [
        m for m, on in (("favorite", favorite), ("marked for deletion", trashed)) if on
    ]
    if sets:
        marks.append(sets_label(sets).lower())
    return f"Open details for {name}" + "".join(f", {m}" for m in marks)


SORT_LABELS = {
    SortOrder.CAPTURED_NEWEST: "Capture date, newest first",
    SortOrder.CAPTURED_OLDEST: "Capture date, oldest first",
    SortOrder.PROCESSED_NEWEST: "Recently processed",
}


# Preference keys (PhotoLibrary.preference) of the remembered sort and size.
SORT_PREFERENCE = "gallery.sort"
PAGE_SIZE_PREFERENCE = "gallery.page_size"


def render_gallery(filters: PhotoQuery, library: PhotoLibrary) -> None:
    """Draw the gallery for the given filters.

    The sort and page size start as last chosen (kept in the database), and
    each new choice is remembered; a page size in the URL wins over it.
    """
    restore_choices(library)
    sort_col, size_col, _ = st.columns([2, 1, 3])
    sort = sort_col.selectbox(
        "Sort",
        list(SORT_LABELS),
        format_func=SORT_LABELS.__getitem__,
        key=GalleryKey.SORT,
        on_change=_remember,
        args=(library, GalleryKey.SORT, SORT_PREFERENCE),
    )
    page_size = size_col.selectbox(
        "Per page",
        PAGE_SIZES,
        key=GalleryKey.PAGE_SIZE,
        bind="query-params",
        on_change=_remember,
        args=(library, GalleryKey.PAGE_SIZE, PAGE_SIZE_PREFERENCE),
    )
    query = filters.model_copy(update={"sort": sort, "page_size": page_size})
    arrow_keys = current_tab() is Tab.GALLERY
    if not render_grid(query, library, GALLERY, arrow_keys):
        st.info("No photos match these filters.")


def restore_choices(library: PhotoLibrary) -> None:
    """Start the sort and page size at the remembered choices, once a session.

    Only before the controls hold a value, so a choice made in this session
    stays; a page size in the URL (``?g_page_size=``) is left to win.
    Remembered values that are no longer offered are ignored.
    """
    if GalleryKey.SORT not in st.session_state:
        sort = library.preference(SORT_PREFERENCE)
        if sort in set(SortOrder):
            st.session_state[GalleryKey.SORT] = SortOrder(sort)
    if (
        GalleryKey.PAGE_SIZE not in st.session_state
        and GalleryKey.PAGE_SIZE not in st.query_params
    ):
        size = library.preference(PAGE_SIZE_PREFERENCE)
        if size is not None and size.isdigit() and int(size) in PAGE_SIZES:
            st.session_state[GalleryKey.PAGE_SIZE] = int(size)


def _remember(library: PhotoLibrary, key: str, preference: str) -> None:
    """Save the control ``key``'s new value as the preference ``preference``."""
    library.set_preference(preference, str(st.session_state[key]))


def render_grid(
    query: PhotoQuery, library: PhotoLibrary, scope: GridScope, arrow_keys: bool
) -> bool:
    """Draw one page of ``query``'s photos and the pager; False if none match.

    Args:
        query: Filters, sort and page size (its page is ignored: the grid
            keeps its own page number, back to 1 when the query changes).
        library: Where photos, thumbnails and marks are read.
        scope: Which grid this is, for its widget keys and page number.
        arrow_keys: True if the left and right arrow keys turn its pages;
            give them to one grid only, or both would turn.
    """
    page_number = _current_page(query, take_page_request(query), scope)
    result = library.search(query.model_copy(update={"page": page_number}))
    if result.total == 0:
        return False
    first = (result.page - 1) * result.page_size + 1
    last = first + len(result.items) - 1
    st.caption(f"Showing {first}–{last} of {result.total} photos")
    page = GalleryPage.from_result(result, query)
    marks = library.marks(page.paths)  # one lookup for the whole page
    _grid(result.items, query.page_size, page, marks, library, scope)
    _pager(page_number, result.pages, scope, arrow_keys)
    return True


def chosen_sort(default: SortOrder) -> SortOrder:
    """The sort order picked in the gallery, or ``default`` before it is drawn."""
    sort = st.session_state.get(GalleryKey.SORT, default)
    return SortOrder(sort)


def chosen_page_size() -> int:
    """The page size picked in the gallery, or the first size before it is drawn."""
    return int(st.session_state.get(GalleryKey.PAGE_SIZE, PAGE_SIZES[0]))


def thumbnail_key(path: Path | str, scope: GridScope = GALLERY) -> str:
    """Stable key of the container around a photo's thumbnail."""
    return f"{THUMB_KEY_PREFIX}{scope.infix()}{path_digest(path)}"


def marks_key(path: Path | str, scope: GridScope = GALLERY) -> str:
    """Stable key of the read-only badges over a photo's thumbnail."""
    return f"{MARKS_KEY_PREFIX}{scope.infix()}{path_digest(path)}"


def open_button_key(path: Path | str, scope: GridScope = GALLERY) -> str:
    """Stable key of the invisible button laid over a photo's thumbnail."""
    return f"{OPEN_KEY_PREFIX}{scope.infix()}{path_digest(path)}"


def _grid(
    items: list[PhotoRecord],
    page_size: int,
    page: GalleryPage,
    marks: PhotoMarks,
    library: PhotoLibrary,
    scope: GridScope,
) -> None:
    """Thumbnails only, sized so a full page fits the window.

    The shape comes from the page size, not the item count, so a short last
    page keeps the same tile size.
    """
    columns, rows = grid_shape(page_size)
    max_px = thumbnail_px(columns)
    st.html(thumbnail_css(rows, scope))
    with st.container(key=scope.key(GRID_KEY)):
        for start in range(0, len(items), columns):
            cells = st.columns(columns, gap="xxsmall")
            for cell, record in zip(
                cells, items[start : start + columns], strict=False
            ):
                with cell:
                    _thumbnail(record, page, max_px, marks, library, scope)


def _thumbnail(
    record: PhotoRecord,
    page: GalleryPage,
    max_px: int,
    marks: PhotoMarks,
    library: PhotoLibrary,
    scope: GridScope,
) -> None:
    """The photo itself, clickable to open its details.

    Hovering shows its file name, description, capture date and scene. A
    star or bin shows if it is a favorite or marked for deletion, and the
    numbers of its sets show top left; those are changed only in the details.

    ``page`` holds the photos on this page, which the details can step through.
    """
    favorite = record.path in marks.favorites
    trashed = record.path in marks.trashed
    sets = marks.sets_of(record.path)
    with st.container(key=thumbnail_key(record.path, scope)):
        image = library.thumbnail(record.preview_path, max_px)
        if image is None:
            st.caption("Preview missing")
        else:
            st.image(image, width="stretch")
        if badges := tile_marks_html(favorite, trashed, sets):
            with st.container(key=marks_key(record.path, scope)):
                st.html(badges)
        st.button(
            open_label(record.path.name, favorite, trashed, sets),
            key=open_button_key(record.path, scope),
            help=thumbnail_tooltip(record),
            on_click=open_details,
            args=(record.path, page),
        )


def _current_page(
    query: PhotoQuery, followed: int | None = None, scope: GridScope = GALLERY
) -> int:
    """Keep the page number, but go back to page 1 when the query changes.

    ``query`` holds the filters, sort and page size (not the page), so a
    change to any of them starts again from page 1. ``followed`` is the page
    the photo details moved to, if any; the gallery then shows it too.
    """
    signature = query.model_dump_json()
    page_key, query_key = scope.key(GalleryKey.PAGE), scope.key(GalleryKey.PAGE_QUERY)
    if st.session_state.get(query_key) != signature:
        st.session_state[query_key] = signature
        st.session_state[page_key] = 1
    elif followed is not None:
        st.session_state[page_key] = followed
    return int(st.session_state.get(page_key, 1))


def page_window(page: int, pages: int, size: int = PAGE_WINDOW) -> range:
    """The page numbers to show: ``size`` of them around ``page``.

    ``page`` sits just right of the middle (14 shows 9-18), and the window
    slides rather than shrinks near either end.
    """
    first = max(1, min(page - size // 2, pages - size + 1))
    return range(first, min(pages, first + size - 1) + 1)


def end_buttons(window: range, pages: int) -> tuple[bool, bool]:
    """Whether page 1 and the last page need their own buttons.

    Each gets one only when ``window`` (the row of page numbers) leaves it
    out, so no number shows twice.
    """
    return window.start > 1, window.stop <= pages


def page_button_key(page: int, scope: GridScope = GALLERY) -> str:
    """Stable key of the button for page ``page`` (not the current page)."""
    return f"{PAGE_KEY_PREFIX}{scope.infix()}{page}"


def _pager(page: int, pages: int, scope: GridScope, arrow_keys: bool) -> None:
    """Arrows either side of a row of page numbers, the current one filled.

    Page 1 sits left of the back arrow and the last page right of the
    forward arrow, unless the row already shows them, so either end is one
    click away. The arrows are also the left and right arrow keys if
    ``arrow_keys``. While the photo details are open the arrow keys step
    photos instead, so these shortcuts are off then (Streamlit would fire
    both). A thumbnail click opens the details in its callback, before the
    run, so that is already known here.
    """
    if pages <= 1:
        return
    st.html(pager_css(getattr(st.context.theme, "type", None), scope))
    keys_free = arrow_keys and not details_open()
    window = page_window(page, pages)
    first, last = end_buttons(window, pages)
    with st.container(
        key=scope.key(PAGER_KEY),
        horizontal=True,
        horizontal_alignment="center",
        vertical_alignment="center",
        gap="xsmall",
    ):
        if first:
            _end(GalleryKey.FIRST, 1, scope)
        _arrow(GalleryKey.PREVIOUS, page - 1, page <= 1, scope, keys_free)
        for number in window:
            current = number == page
            st.button(
                str(number),
                key=(
                    scope.key(CURRENT_PAGE_KEY)
                    if current
                    else page_button_key(number, scope)
                ),
                type="primary" if current else "tertiary",
                on_click=_go,
                args=(scope, number),
            )
        _arrow(GalleryKey.NEXT, page + 1, page >= pages, scope, keys_free)
        if last:
            _end(GalleryKey.LAST, pages, scope)


_ENDS = {GalleryKey.FIRST: "First page", GalleryKey.LAST: "Last page"}


def _end(key: GalleryKey, target: int, scope: GridScope) -> None:
    """A numbered button for the first or last page."""
    st.button(
        str(target),
        key=scope.key(key),
        type="tertiary",
        help=_ENDS[key],
        on_click=_go,
        args=(scope, target),
    )


_ARROWS = {  # arrow button: (label, icon, keyboard shortcut)
    GalleryKey.PREVIOUS: ("Previous page", "arrow_back", "Left"),
    GalleryKey.NEXT: ("Next page", "arrow_forward", "Right"),
}


def _arrow(
    key: GalleryKey, target: int, disabled: bool, scope: GridScope, keys_free: bool
) -> None:
    """An icon-only arrow button that goes to page ``target``."""
    label, icon, shortcut = _ARROWS[key]
    st.button(
        label,
        key=scope.key(key),
        icon=f":material/{icon}:",
        type="tertiary",
        shortcut=shortcut if keys_free else None,
        on_click=_go,
        args=(scope, target),
        disabled=disabled,
    )


def _go(scope: GridScope, page: int) -> None:
    st.session_state[scope.key(GalleryKey.PAGE)] = page
