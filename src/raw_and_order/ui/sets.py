"""Sets tab: a row of tabs for the ten sets, then the chosen set.

Sets work like albums, except that one photo can be in several. Photos are
added and removed in the photo details (one key per set). Under the app's
tabs, one tab per set (``ui/set_tabs.py``) shows its name and size; a click
opens it and a double-click renames it. Below, the set's photos fill the left,
in the same grid as the gallery with its sort and page size, and its name and
description sit on the right. Clicking a photo opens the details, which step
through the set. The sidebar filters do not apply: a set always shows all of
its photos. Only the chosen set's photos are read.
"""

from functools import partial

import streamlit as st

from raw_and_order.db.set_repository import MAX_DESCRIPTION_LENGTH, SET_NUMBERS
from raw_and_order.schemas.query import PhotoQuery, SortOrder
from raw_and_order.ui.formatting import escape_markdown, set_label, set_title
from raw_and_order.ui.gallery import (
    GridScope,
    chosen_page_size,
    chosen_sort,
    render_grid,
)
from raw_and_order.ui.library import PhotoLibrary
from raw_and_order.ui.navigation import Tab, current_tab
from raw_and_order.ui.set_tabs import SetTab, set_tabs

CHOSEN_SET_KEY = "sets_chosen"  # Session State: the number of the set shown
SET_TABS_KEY = "sets-tabs"  # the row of set tabs
DESCRIPTION_KEY_PREFIX = "sets_description_"  # the description box of set <n>
SETS_GRID = GridScope("sets")
SPLIT = (4, 1)  # widths of the photos and of the name and description


def set_query(number: int, sort: SortOrder, page_size: int) -> PhotoQuery:
    """The search for set ``number``'s photos, in the gallery's order."""
    return PhotoQuery(in_set=number, sort=sort, page_size=page_size)


def description_key(number: int) -> str:
    """Key of set ``number``'s description box."""
    return f"{DESCRIPTION_KEY_PREFIX}{number}"


def chosen_set(sizes: dict[int, int]) -> int:
    """The set shown: the one last picked, else the first with photos."""
    number = st.session_state.get(CHOSEN_SET_KEY)
    if isinstance(number, int) and number in SET_NUMBERS:
        return number
    first = min(sizes, default=SET_NUMBERS[0])
    st.session_state[CHOSEN_SET_KEY] = first
    return first


def choose_set(number: int) -> None:
    """Show set ``number`` on the next run."""
    st.session_state[CHOSEN_SET_KEY] = number


def rename_set(library: PhotoLibrary, number: int, name: str) -> None:
    """Save the name typed in set ``number``'s tab, and show that set."""
    library.rename_set(number, name)
    choose_set(number)


def render_sets(library: PhotoLibrary) -> None:
    """Draw the set tabs, then the chosen set's photos beside its details."""
    sizes = library.set_sizes()
    names = library.set_names()
    chosen = chosen_set(sizes)
    tabs = [SetTab(n, names.get(n, ""), sizes.get(n, 0)) for n in SET_NUMBERS]
    set_tabs(
        tabs,
        chosen,
        key=SET_TABS_KEY,
        on_select=choose_set,
        on_rename=partial(rename_set, library),
    )
    title = set_title(chosen, names)
    photos_column, about_column = st.columns(SPLIT, gap="medium")
    with about_column:
        _about(chosen, title, sizes.get(chosen, 0), library)
    with photos_column:
        sort = chosen_sort(SortOrder.CAPTURED_NEWEST)
        query = set_query(chosen, sort, chosen_page_size())
        if not render_grid(query, library, SETS_GRID, current_tab() is Tab.SETS):
            st.info(
                f"{title} is empty. Open a photo and press "
                f"{set_label(chosen)} to add it."
            )


def _about(number: int, title: str, size: int, library: PhotoLibrary) -> None:
    """The set's name, size and description (edited in place)."""
    st.subheader(escape_markdown(title), anchor=False)
    photos = "photo" if size == 1 else "photos"
    st.caption(f"{size} {photos} · double-click the tab to rename")
    key = description_key(number)
    st.text_area(
        "Description",
        value=library.set_description(number),
        placeholder="Add a description",
        max_chars=MAX_DESCRIPTION_LENGTH,
        height=200,
        key=key,
        on_change=_describe,
        args=(library, number, key),
        help="Saved when you click away or press Ctrl+Enter.",
    )


def _describe(library: PhotoLibrary, number: int, key: str) -> None:
    """Save the description typed for set ``number`` (blank removes it)."""
    library.describe_set(number, st.session_state.get(key, ""))
