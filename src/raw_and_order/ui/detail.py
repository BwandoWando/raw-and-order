"""Pop-up with everything known about one photo, sized to fit one screen.

Under the file name, the photo sits on the left and its description, tags and
camera settings on the right. The longer sections (similar photos, location,
files) sit in tabs below, full width, so nothing needs scrolling on a normal
screen. Buttons either side of the photo (and the arrow keys) step to the
previous or next photo in the gallery's order (filters and sort) without
closing the dialog. Stepping past the last photo on the page loads the next
page and shows its first photo; stepping back past the first shows the last
photo of the previous page. Similar photos follow the sidebar filters; clicking
one loads the page it is on and shows it here, so stepping carries on from
there. The dialog loads those pages itself, so it stays open (no flicker), with
a spinner if loading takes a moment; the gallery behind follows on the next
full run, e.g. when the dialog closes. A star in the photo's corner marks it as
a favorite (or the F key), and a bin in the bottom-right corner (or the Delete
key) marks it for deletion; click or press again to unmark. The keys 0 to 9
and Q W E A S D add the photo to that set, or take it out again; its sets show
by name in the top-left corner and in the Sets tab (``ui/set_marks.py``).
Clicking the photo shows its preview full screen, on a layer over the dialog
(Streamlit allows only one dialog at a time).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit.delta_generator import DeltaGenerator

from raw_and_order.analysis.similarity import similarity
from raw_and_order.schemas import ExifData, PhotoRecord
from raw_and_order.schemas.query import PhotoPage, PhotoQuery, SimilarPhoto
from raw_and_order.ui.css import (
    clickable_tile,
    keyed,
    keyed_prefix,
    visually_hidden,
)
from raw_and_order.ui.formatting import (
    camera_settings,
    capture_label,
    date_source_label,
    escape_markdown,
    path_digest,
)
from raw_and_order.ui.library import PhotoLibrary
from raw_and_order.ui.set_marks import set_toggles, sets_panel

SIMILAR_COLUMNS = 6
TAB_HEIGHT_PX = 130  # fits a row of similar photos with captions
PHOTO_KEY = "detail-photo"
FRAME_KEY = "detail-frame"
TEXT_KEY = "detail-text"  # description, tags and camera settings
PREVIOUS_KEY = "detail-previous"
NEXT_KEY = "detail-next"
SIMILAR_KEY = "detail-similar"
SIMILAR_TILE_PREFIX = "detail-sim-"  # image plus overlay button
# The overlay's prefix must not contain the tile's: the CSS selects tiles with
# [class*="st-key-detail-sim-"], which would also match "detail-sim-open-".
SIMILAR_OPEN_PREFIX = "detail-simopen-"  # the overlay button
STEP_BUTTON_PX = 44
CURRENT_KEY = "detail_current"  # session state: path of the photo shown
OPEN_KEY = "detail_open"  # session state: True while the dialog is open
ZOOM_KEY = "detail_zoom"  # session state: True while the photo is full screen
PAGE_KEY = "detail_page"  # session state: the GalleryPage the dialog steps on
PENDING_KEY = "detail_pending"  # session state: a Target to load on the next run
# Session state: the page the dialog moved to, for the gallery's next full run.
GALLERY_REQUEST_KEY = "detail_gallery_page"
LOADING_TEXT = "Loading photos..."
ZOOM_TARGET_KEY = "detail-zoom-target"  # the photo plus its zoom-in button
# The star in the photo's top-right corner; one key per state, for the CSS.
FAVORITE_PREFIX = "detail-favorite-"
FAVORITE_ON_KEY = f"{FAVORITE_PREFIX}on"
FAVORITE_OFF_KEY = f"{FAVORITE_PREFIX}off"
FAVORITE_GOLD = "#f5c518"
FAVORITE_SHORTCUT = "F"  # F for Favorite presses the star; again, unstars
# The bin in the photo's bottom-right corner marks it for deletion (only a
# mark; nothing is deleted). One key per state, for the CSS.
TRASH_PREFIX = "detail-trash-"
TRASH_ON_KEY = f"{TRASH_PREFIX}on"
TRASH_OFF_KEY = f"{TRASH_PREFIX}off"
TRASH_RED = "#d93025"  # white bin on it: 4.6:1 contrast
TRASH_SHORTCUT = "Delete"  # the keyboard's Delete key; pressed again, it unmarks
ZOOM_IN_KEY = "detail-zoom-in"
FULL_SCREEN_KEY = "detail-full-screen"
ZOOM_OUT_KEY = "detail-zoom-out"  # click anywhere on the full-screen photo
CLOSE_FULL_SCREEN_KEY = "detail-full-screen-close"  # the visible x
FULL_SCREEN_Z = 1_000_100  # above Streamlit's dialog
# Dims the app behind the dialog so the dialog stands out (Streamlit's own
# backdrop is a faint wash). Black reads as "dimmed" on light and dark themes.
BACKDROP = "rgba(0, 0, 0, 0.6)"
# Room left for the dialog title, file name and tabs (the description and
# camera settings sit beside the photo, so they take no height).
CHROME_REM = 30
# The photo row's fixed height, so the dialog keeps its size from photo to
# photo: portrait and landscape photos fit inside it, and longer text scrolls.
PHOTO_ROW_HEIGHT = f"max(7rem, calc(100vh - {CHROME_REM}rem))"
# Widths of the photo and text columns. Portrait photos are narrow, so the
# text gets more of the width beside them.
LANDSCAPE_SHARE = (3, 2)
PORTRAIT_SHARE = (2, 3)

_LABEL = '[data-testid="stMarkdownContainer"]'  # a button's text label
# Icon-only buttons: their label (and shortcut hint) stays for screen readers.
_ICON_ONLY_BUTTONS = visually_hidden(
    f"{keyed(PREVIOUS_KEY)} {_LABEL}",
    f"{keyed(NEXT_KEY)} {_LABEL}",
    f"{keyed(PREVIOUS_KEY)} kbd",
    f"{keyed(NEXT_KEY)} kbd",
    f"{keyed(CLOSE_FULL_SCREEN_KEY)} {_LABEL}",
    f"{keyed_prefix(FAVORITE_PREFIX)} {_LABEL}",
    f"{keyed_prefix(FAVORITE_PREFIX)} kbd",
    f"{keyed_prefix(TRASH_PREFIX)} {_LABEL}",
    f"{keyed_prefix(TRASH_PREFIX)} kbd",
)
_SIMILAR_TILES = clickable_tile(
    keyed_prefix(SIMILAR_TILE_PREFIX), keyed_prefix(SIMILAR_OPEN_PREFIX)
)

DETAIL_CSS = f"""
<style>
/* The dialog's backdrop; this CSS only exists while the details are open.
   !important: Streamlit's own rule has the same specificity and loads later. */
.stDialog {{ background-color: {BACKDROP} !important; }}
/* min-height, not height: Streamlit sizes this flex item with flex-basis. */
.st-key-{PHOTO_KEY} {{ min-height: {PHOTO_ROW_HEIGHT}; }}
.st-key-{TEXT_KEY} {{
    max-height: {PHOTO_ROW_HEIGHT};
    overflow-y: auto;
}}
.st-key-{FRAME_KEY} img {{
    max-height: {PHOTO_ROW_HEIGHT};
    min-height: 7rem;
    width: auto !important;
    max-width: 100%;
    object-fit: contain;
    border-radius: 0.375rem;
}}
.st-key-{PREVIOUS_KEY}, .st-key-{NEXT_KEY} {{
    opacity: 0;
    transition: opacity 150ms ease-in-out;
}}
.st-key-{PHOTO_KEY}:hover .st-key-{PREVIOUS_KEY},
.st-key-{PHOTO_KEY}:hover .st-key-{NEXT_KEY},
.st-key-{PREVIOUS_KEY}:focus-within,
.st-key-{NEXT_KEY}:focus-within {{ opacity: 1; }}
.st-key-{PREVIOUS_KEY} button, .st-key-{NEXT_KEY} button {{
    width: {STEP_BUTTON_PX}px;
    height: {STEP_BUTTON_PX}px;
    border-radius: 50%;
}}
.st-key-{SIMILAR_KEY} img {{
    height: 4.5rem;
    object-fit: cover;
    border-radius: 0.25rem;
    transition: filter 120ms ease-in-out;
}}
{_SIMILAR_TILES}
.st-key-{ZOOM_TARGET_KEY} {{ position: relative; }}
.st-key-{ZOOM_IN_KEY}, .st-key-{ZOOM_OUT_KEY} {{
    position: absolute;
    inset: 0;
    z-index: 1;
    width: 100% !important;  /* Streamlit sizes button wrappers to content */
    height: 100% !important;
}}
.st-key-{ZOOM_IN_KEY} *, .st-key-{ZOOM_OUT_KEY} * {{
    width: 100%;
    height: 100%;
}}
.st-key-{ZOOM_IN_KEY} button, .st-key-{ZOOM_OUT_KEY} button {{
    opacity: 0;
    cursor: zoom-in;
}}
.st-key-{ZOOM_OUT_KEY} button {{ cursor: zoom-out; }}
/* The favorite star: over the photo's top-right corner, above the zoom-in
   button laid over the whole photo. */
{keyed_prefix(FAVORITE_PREFIX)} {{
    position: absolute;
    top: 0.5rem;
    right: 0.5rem;
    z-index: 2;
    width: auto;
}}
{keyed_prefix(FAVORITE_PREFIX)} button {{
    width: {STEP_BUTTON_PX}px;
    height: {STEP_BUTTON_PX}px;
    border-radius: 50%;
    border: none;
    background: rgba(0, 0, 0, 0.45);
    color: #fff;
}}
{keyed_prefix(FAVORITE_PREFIX)} button:hover {{ background: rgba(0, 0, 0, 0.65); }}
/* The star is a text character, so it can be outlined or filled (the icon
   font has no filled star). Its label stays for screen readers. */
{keyed_prefix(FAVORITE_PREFIX)} button::before {{
    font-size: 1.5rem;
    line-height: 1;
}}
.st-key-{FAVORITE_OFF_KEY} button::before {{ content: "☆"; }}
.st-key-{FAVORITE_ON_KEY} button::before {{
    content: "★";
    color: {FAVORITE_GOLD};
}}
/* The deletion mark: a bin over the photo's bottom-right corner, styled like
   the star; solid red while the photo is marked. */
{keyed_prefix(TRASH_PREFIX)} {{
    position: absolute;
    bottom: 0.5rem;
    right: 0.5rem;
    z-index: 2;
    width: auto;
}}
{keyed_prefix(TRASH_PREFIX)} button {{
    width: {STEP_BUTTON_PX}px;
    height: {STEP_BUTTON_PX}px;
    border-radius: 50%;
    border: none;
    background: rgba(0, 0, 0, 0.45);
    color: #fff;
}}
{keyed_prefix(TRASH_PREFIX)} button:hover {{ background: rgba(0, 0, 0, 0.65); }}
.st-key-{TRASH_ON_KEY} button,
.st-key-{TRASH_ON_KEY} button:hover {{
    background: {TRASH_RED};
    color: #fff;
}}
.st-key-{FULL_SCREEN_KEY} {{
    position: fixed;
    inset: 0;
    z-index: {FULL_SCREEN_Z};
    background: rgba(0, 0, 0, 0.92);
    display: flex;
    align-items: center;
    justify-content: center;
}}
.st-key-{FULL_SCREEN_KEY} [data-testid="stImage"],
.st-key-{FULL_SCREEN_KEY} [data-testid="stImage"] * {{
    width: 100vw;
    height: 100vh;
}}
.st-key-{FULL_SCREEN_KEY} img {{
    width: 100vw !important;
    height: 100vh !important;
    max-width: none;
    object-fit: contain;  /* as large as fits, no scrolling */
}}
.st-key-{ZOOM_OUT_KEY} {{ position: fixed; }}
.st-key-{CLOSE_FULL_SCREEN_KEY} {{
    position: fixed;
    top: 1rem;
    right: 1rem;
    z-index: 2;
    width: auto;
}}
.st-key-{CLOSE_FULL_SCREEN_KEY} button {{
    width: {STEP_BUTTON_PX}px;
    height: {STEP_BUTTON_PX}px;
    border-radius: 50%;
    border: none;
    background: rgba(255, 255, 255, 0.15);
    color: #fff;
}}
.st-key-{CLOSE_FULL_SCREEN_KEY} button:hover {{
    background: rgba(255, 255, 255, 0.3);
    color: #fff;
}}
{_ICON_ONLY_BUTTONS}
</style>
"""


def column_share(size: tuple[int, int] | None) -> tuple[int, int]:
    """Photo and text column widths for a preview of ``size`` (width, height).

    Portrait photos get the narrow column; landscape, square and unknown
    sizes get the wide one.
    """
    if size is not None and size[1] > size[0]:
        return PORTRAIT_SHARE
    return LANDSCAPE_SHARE


class PageTurn(StrEnum):
    """A step past the end of the gallery page; the dialog loads that page."""

    PREVIOUS = "previous"  # show the last photo of the previous page
    NEXT = "next"  # show the first photo of the next page


Step = Path | PageTurn | None  # where a step button goes; None: no button
# Something the dialog must load before showing it: the next or previous
# page, or the page a photo (a similar photo clicked) is on.
Target = PageTurn | Path


@dataclass(frozen=True)
class GalleryPage:
    """The gallery page the details step through.

    Attributes:
        paths: The photos on the page, in gallery order.
        has_previous: True if a page comes before this one.
        has_next: True if a page comes after this one.
        query: The gallery's filters, sort and page size; similar photos
            follow them, and other pages are read with them.
        number: The page's number, from 1.
    """

    paths: tuple[Path, ...]
    has_previous: bool = False
    has_next: bool = False
    query: PhotoQuery = field(default_factory=PhotoQuery)
    number: int = 1

    @classmethod
    def from_result(cls, result: PhotoPage, query: PhotoQuery) -> "GalleryPage":
        """The page in ``result``, read with ``query``'s filters and sort."""
        return cls(
            paths=tuple(record.path for record in result.items),
            has_previous=result.page > 1,
            has_next=result.page < result.pages,
            query=query,
            number=result.page,
        )


def page_of(position: int, page_size: int) -> int:
    """The page (from 1) showing the photo at ``position`` (from 1)."""
    return (position - 1) // page_size + 1


def neighbours(paths: Sequence[Path], current: Path) -> tuple[Path | None, Path | None]:
    """The photos before and after ``current`` in ``paths`` (None at the ends)."""
    if current not in paths:
        return None, None
    index = paths.index(current)
    previous = paths[index - 1] if index > 0 else None
    following = paths[index + 1] if index + 1 < len(paths) else None
    return previous, following


def steps(page: GalleryPage, current: Path) -> tuple[Step, Step]:
    """Where the previous and next buttons go from ``current``.

    Within the page they go to the neighbouring photo. From the first photo
    "previous" turns to the previous page, and from the last photo "next"
    turns to the next page, if there is one. A photo not on the page (one
    that no longer matches the filters) has no steps.
    """
    if current not in page.paths:
        return None, None
    previous: Step
    following: Step
    previous, following = neighbours(page.paths, current)
    if previous is None and page.has_previous:
        previous = PageTurn.PREVIOUS
    if following is None and page.has_next:
        following = PageTurn.NEXT
    return previous, following


def follow(
    target: Target, page: GalleryPage, library: PhotoLibrary
) -> tuple[GalleryPage, Path | None]:
    """The page and photo to show after stepping to ``target`` from ``page``.

    A turn reads the next or previous page and shows its first or last
    photo. A photo is shown on the page it is on under the same filters and
    sort; one that no longer matches them is shown with ``page`` unchanged
    (it then has no steps). ``None`` as the photo means stay where you are
    (the page read was empty).
    """
    if isinstance(target, PageTurn):
        forward = target is PageTurn.NEXT
        turned = _read_page(page, page.number + (1 if forward else -1), library)
        if not turned.paths:
            return page, None
        return turned, turned.paths[0] if forward else turned.paths[-1]
    position = library.position(target, page.query)
    if position is None:
        return page, target
    number = page_of(position, page.query.page_size)
    if number == page.number:
        return page, target
    return _read_page(page, number, library), target


def _read_page(page: GalleryPage, number: int, library: PhotoLibrary) -> GalleryPage:
    """Page ``number`` under ``page``'s filters, sort and page size."""
    query = page.query.model_copy(update={"page": max(1, number)})
    return GalleryPage.from_result(library.search(query), page.query)


def open_details(path: Path, page: GalleryPage) -> None:
    """Open the details of ``path``; ``page`` holds the photos one can step to.

    Call it from a widget callback; :func:`show_details` then draws the
    dialog. Pass the gallery page shown (current filters, sort and page), so
    the dialog steps in the gallery's order and reads further pages the same
    way.
    """
    st.session_state[CURRENT_KEY] = str(path)
    st.session_state[PAGE_KEY] = page
    st.session_state[OPEN_KEY] = True
    st.session_state[ZOOM_KEY] = False
    st.session_state.pop(PENDING_KEY, None)
    st.session_state.pop(GALLERY_REQUEST_KEY, None)  # a page left by earlier details


def show_details(library: PhotoLibrary) -> None:
    """Draw the details dialog if it is open.

    Call it on every run from one fixed place, so a full rerun updates the
    open dialog in place instead of closing and reopening it.
    """
    if details_open() and PAGE_KEY in st.session_state:
        _details(library)


def take_page_request(query: PhotoQuery) -> int | None:
    """The page the details moved to, if they step through ``query``'s photos.

    Cleared once taken, so the grid (the gallery's or a set's) showing
    ``query`` follows once; a request for another grid's query is left for
    that grid.
    """
    request: tuple[PhotoQuery, int] | None = st.session_state.get(GALLERY_REQUEST_KEY)
    if request is None or request[0] != query:
        return None
    del st.session_state[GALLERY_REQUEST_KEY]
    return request[1]


def details_open() -> bool:
    """True while the photo details are open (they own the arrow keys then)."""
    return bool(st.session_state.get(OPEN_KEY, False))


def _closed() -> None:
    """Note the dialog is shut, so the gallery pager gets the arrow keys back."""
    st.session_state[OPEN_KEY] = False
    st.session_state[ZOOM_KEY] = False


@st.dialog("Photo details", width="large", on_dismiss=_closed)
def _details(library: PhotoLibrary) -> None:
    """Render the current photo. The buttons rerun only this dialog.

    Layout: the file name, then the photo (left) beside its text (right),
    then the tabs. If the photo has left the database, only the previous and
    next buttons and a warning are shown, so one can step on.

    A step past the page's end, or a click on a similar photo, first loads
    that page here, under Streamlit's spinner if it takes a moment; the
    dialog stays open over the dimmed app throughout.

    Args:
        library: Where the photo, its pages, preview size and tabs are read.
    """
    if PENDING_KEY in st.session_state:
        with st.spinner(LOADING_TEXT):
            _load_pending(library)
    page: GalleryPage = st.session_state[PAGE_KEY]
    paths = page.paths
    current = Path(st.session_state[CURRENT_KEY])
    record = library.photo(current)
    st.html(DETAIL_CSS)
    _file_heading(current)
    size = library.preview_size(record.preview_path) if record else None
    photo_column, text_column = st.columns(column_share(size), gap="medium")
    with photo_column:
        _stepper(page, current, record, library)
    if record is None:
        st.warning("This photo is no longer in the database.")
        return
    if st.session_state.get(ZOOM_KEY):
        _full_screen(record.preview_path)
    with text_column, st.container(key=TEXT_KEY):
        _summary(record, page_position(paths, current), len(paths))
        _camera(record.exif, size)
    _sections(record, page.query, library)


def _load_pending(library: PhotoLibrary) -> None:
    """Load the page a step asked for and make it, and its photo, current.

    The gallery is told the new page number, so it shows the same page on
    its next full run (e.g. once the dialog closes).
    """
    target: Target = st.session_state.pop(PENDING_KEY)
    page, path = follow(target, st.session_state[PAGE_KEY], library)
    st.session_state[PAGE_KEY] = page
    st.session_state[GALLERY_REQUEST_KEY] = (page.query, page.number)
    if path is not None:
        st.session_state[CURRENT_KEY] = str(path)


def page_position(paths: Sequence[Path], current: Path) -> int | None:
    """``current``'s number on the gallery page (from 1), or None if not on it.

    A photo that left the filters since the page was drawn is on none.
    """
    return paths.index(current) + 1 if current in paths else None


def _stepper(
    page: GalleryPage,
    current: Path,
    record: PhotoRecord | None,
    library: PhotoLibrary,
) -> None:
    """The photo between its previous and next buttons."""
    previous, following = steps(page, current)
    with st.container(
        key=PHOTO_KEY, horizontal=True, vertical_alignment="center", gap="small"
    ):
        _step_button("Previous photo", previous, PREVIOUS_KEY, "chevron_left", "Left")
        with st.container(key=FRAME_KEY, horizontal_alignment="center"):
            _photo(record, library)
        _step_button("Next photo", following, NEXT_KEY, "chevron_right", "Right")


def _step_button(label: str, target: Step, key: str, icon: str, shortcut: str) -> None:
    """A round button beside the photo, shown on hover; also an arrow key.

    ``target`` is a photo on the page or a turn to the next or previous page.
    Past the first or last photo of all there is no button, only a spacer of
    the same width, so the photo stays centred.
    """
    if target is None:
        st.space(STEP_BUTTON_PX)
        return
    st.button(
        label,
        key=key,
        icon=f":material/{icon}:",
        shortcut=shortcut,
        on_click=_turn_page if isinstance(target, PageTurn) else _show,
        args=(target,),
    )


def _file_heading(path: Path) -> None:
    """The file name in bold with its folder after it, above the photo."""
    st.markdown(
        f"**{escape_markdown(path.name)}** :gray[{escape_markdown(str(path.parent))}]"
    )


def _show(path: Path) -> None:
    """Make ``path`` the photo shown; the dialog then reruns with it."""
    st.session_state[CURRENT_KEY] = str(path)


def _turn_page(turn: PageTurn) -> None:
    """Load the next or previous page on the dialog's rerun."""
    st.session_state[PENDING_KEY] = turn


def _show_on_its_page(path: Path) -> None:
    """Load the page ``path`` is on, and show it, on the dialog's rerun."""
    st.session_state[PENDING_KEY] = path


def _photo(record: PhotoRecord | None, library: PhotoLibrary) -> None:
    """The preview with its star, bin and sets; a click shows it full screen.

    Nothing is drawn for a photo no longer in the database: ``_details``
    says so below, and a second message here would only repeat it.
    """
    if record is None:
        return
    if not record.preview_path.is_file():
        st.info("Preview file not found.")
        return
    with st.container(key=ZOOM_TARGET_KEY, width="content"):
        st.image(str(record.preview_path), width="content")
        st.button("Show full screen", key=ZOOM_IN_KEY, on_click=_zoom, args=(True,))
        _favorite_star(record.path, library)
        _trash_button(record.path, library)
        set_toggles(record.path, library)


def _favorite_star(path: Path, library: PhotoLibrary) -> None:
    """A star that marks the photo as a favorite, or unmarks it, on click.

    The F key (for Favorite) does the same, so pressing it twice stars and
    then unstars.
    Filled and gold for a favorite, outlined otherwise (drawn by the CSS);
    the label (read by screen readers, shown as a tooltip) says what a click
    will do.
    """
    favorite = library.is_favorite(path)
    label = "Remove from favorites" if favorite else "Add to favorites"
    st.button(
        label,
        key=FAVORITE_ON_KEY if favorite else FAVORITE_OFF_KEY,
        help=f"{label} (F key)",
        shortcut=FAVORITE_SHORTCUT,
        on_click=library.set_favorite,
        args=(path, not favorite),
    )


def _trash_button(path: Path, library: PhotoLibrary) -> None:
    """A bin that marks the photo for deletion, or unmarks it, on click.

    The Delete key does the same, so pressing it twice marks and then
    unmarks. Red while marked (drawn by the CSS); the label (read by screen
    readers, shown as a tooltip) says what a click will do. It is only a
    mark: no file or database row is deleted.
    """
    trashed = library.is_trashed(path)
    label = "Unmark for deletion" if trashed else "Mark for deletion"
    st.button(
        label,
        key=TRASH_ON_KEY if trashed else TRASH_OFF_KEY,
        icon=":material/delete:",
        help=f"{label} (Delete key)",
        shortcut=TRASH_SHORTCUT,
        on_click=library.set_trashed,
        args=(path, not trashed),
    )


def _full_screen(preview_path: Path) -> None:
    """The preview as large as the window allows, over the dialog.

    A click on it or the x closes it; the arrow keys keep stepping photos.
    """
    if not preview_path.is_file():
        return
    with st.container(key=FULL_SCREEN_KEY):
        st.image(str(preview_path), width="content")
        st.button("Close full screen", key=ZOOM_OUT_KEY, on_click=_zoom, args=(False,))
        st.button(
            "Close full screen",
            key=CLOSE_FULL_SCREEN_KEY,
            icon=":material/close:",
            on_click=_zoom,
            args=(False,),
        )


def _zoom(full_screen: bool) -> None:
    st.session_state[ZOOM_KEY] = full_screen


def _summary(record: PhotoRecord, position: int | None, count: int) -> None:
    """Description, tags and one caption line of facts about the photo."""
    annotation = record.annotation
    # Trimmed (a space before the closing ** stops it being bold) and escaped,
    # so a * or _ in the text cannot end the bold early.
    st.markdown(f"**{escape_markdown(annotation.description.strip())}**")
    st.markdown(" ".join(f"`{tag}`" for tag in annotation.tags) or "_No tags_")
    people = "yes" if annotation.contains_people else "no"
    source = date_source_label(record.exif.date_source)
    st.caption(
        f"Scene: {annotation.scene.value} · People: {people} · "
        f"Taken {capture_label(record)} (from {source}) · "
        f"Annotated by {record.annotated_by}"
        + (
            f" · Photo {position} of {count} on this page"
            if position is not None
            else ""
        )
    )


def _camera(exif: ExifData, preview_size: tuple[int, int] | None) -> None:
    """Camera settings as small label-value pairs that wrap across lines."""
    rows = camera_settings(exif, preview_size)
    if not rows:
        return
    with st.container(horizontal=True, gap="small"):
        for label, value in rows:
            st.markdown(f":small[:gray[{label}] **{value}**]", width="content")


def _sections(record: PhotoRecord, query: PhotoQuery, library: PhotoLibrary) -> None:
    """Tabs of equal height, so switching tabs never resizes the dialog.

    ``query`` holds the gallery's filters, which the similar photos follow.
    """
    names = ["Similar photos", "Sets", "Files"]
    if record.exif.gps is not None:
        names.insert(1, "Location")
    tabs = dict(zip(names, st.tabs(names), strict=True))
    with tabs["Similar photos"], _panel():
        _similar_photos(record.path, query, library)
    with tabs["Sets"], _panel():
        sets_panel(record.path, library)
    if "Location" in tabs:
        with tabs["Location"], _panel():
            _location(record)
    with tabs["Files"], _panel():
        _files(record, library.copies_of(record.path))


def _panel() -> DeltaGenerator:
    """A fixed-height tab body; longer content scrolls inside it."""
    return st.container(height=TAB_HEIGHT_PX, border=False)


def _location(record: PhotoRecord) -> None:
    gps = record.exif.gps
    if gps is None:
        return
    map_column, text_column = st.columns([4, 1])
    with map_column:
        st.map(
            pd.DataFrame({"lat": [gps.latitude], "lon": [gps.longitude]}),
            zoom=11,
            height=TAB_HEIGHT_PX,
        )
    with text_column:
        st.caption(f"{gps.latitude:.5f}, {gps.longitude:.5f}")


def _files(record: PhotoRecord, copies: list[Path]) -> None:
    """The file's path and hashes, then any exact copies found elsewhere."""
    st.code(
        f"File     {record.path}\n"
        f"SHA-256  {record.sha256 or '-'}\n"
        f"pHash    {record.phash or '-'}",
        language=None,
    )
    if copies:
        st.caption("Also stored at (exact copies, same SHA-256; not annotated again)")
        st.code("\n".join(str(p) for p in copies), language=None)


def _similar_photos(path: Path, query: PhotoQuery, library: PhotoLibrary) -> None:
    """Up to a row of similar photos matching the filters; click one to show it.

    The click loads the page the photo is on, so stepping works from it.
    """
    matches = library.similar_photos(path, query)[:SIMILAR_COLUMNS]
    if not matches:
        st.caption("No similar photos found.")
        return
    with st.container(key=SIMILAR_KEY):
        columns = st.columns(SIMILAR_COLUMNS, gap="small")
        for column, match in zip(columns, matches, strict=False):
            with column:
                _similar_tile(match)


def _similar_tile(match: SimilarPhoto) -> None:
    """A similar photo under an invisible button, captioned with its similarity."""
    record = match.record
    with st.container(key=f"{SIMILAR_TILE_PREFIX}{path_digest(record.path)}"):
        if record.preview_path.is_file():
            st.image(str(record.preview_path), width="stretch")
        st.button(
            f"Show {record.path.name}",
            key=similar_button_key(record.path),
            on_click=_show_on_its_page,
            args=(record.path,),
        )
    st.caption(f"{record.path.name} · {similarity(match.distance)}")


def similar_button_key(path: Path | str) -> str:
    """Stable key of the invisible button over a similar photo."""
    return f"{SIMILAR_OPEN_PREFIX}{path_digest(path)}"
