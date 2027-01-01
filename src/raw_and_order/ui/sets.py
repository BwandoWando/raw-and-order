"""Sets tab: the ten numbered sets (0 to 9), one shown at a time.

Sets work like albums, except that one photo can be in several. Photos are
added and removed in the photo details (Ctrl+0 to Ctrl+9). Pick a set to see
its photos in the same grid as the gallery, in the gallery's sort and page
size; clicking one opens the details, which step through the set. The
sidebar filters do not apply: a set always shows all of its photos.
"""

import streamlit as st

from raw_and_order.db.set_repository import SET_NUMBERS
from raw_and_order.schemas.query import PhotoQuery, SortOrder
from raw_and_order.ui.gallery import (
    GridScope,
    chosen_page_size,
    chosen_sort,
    render_grid,
)
from raw_and_order.ui.library import PhotoLibrary
from raw_and_order.ui.navigation import Tab, current_tab

CHOSEN_SET_KEY = "sets_chosen"  # Session State: the set shown
SETS_GRID = GridScope("sets")


def set_option_label(number: int, sizes: dict[int, int]) -> str:
    """A set's button: its number and how many photos it holds."""
    return f"Set {number} · {sizes.get(number, 0)}"


def set_query(number: int, sort: SortOrder, page_size: int) -> PhotoQuery:
    """The search for set ``number``'s photos, in the gallery's order."""
    return PhotoQuery(in_set=number, sort=sort, page_size=page_size)


def render_sets(library: PhotoLibrary) -> None:
    """Draw the set picker and the chosen set's photos."""
    sizes = library.set_sizes()
    chosen = st.segmented_control(
        "Set",
        list(SET_NUMBERS),
        default=min(sizes, default=SET_NUMBERS[0]),
        format_func=lambda n: set_option_label(n, sizes),
        key=CHOSEN_SET_KEY,
        label_visibility="collapsed",
    )
    if chosen is None:
        st.info("Pick a set to see its photos.")
        return
    query = set_query(
        chosen, chosen_sort(SortOrder.CAPTURED_NEWEST), chosen_page_size()
    )
    if not render_grid(query, library, SETS_GRID, current_tab() is Tab.SETS):
        st.info(
            f"Set {chosen} is empty. Open a photo and press Ctrl+{chosen} to add it."
        )
