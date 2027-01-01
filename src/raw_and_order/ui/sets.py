"""Sets tab: the ten numbered sets (0 to 9) beside the chosen set's photos.

Sets work like albums, except that one photo can be in several. Photos are
added and removed in the photo details (Ctrl+0 to Ctrl+9). The view is split:
the sets are listed on the left, each with its name and size; the chosen
set's name (editable) and photos fill the right, in the same grid as the
gallery, with its sort and page size. Clicking a photo opens the details,
which step through the set. The sidebar filters do not apply: a set always
shows all of its photos.
"""

import streamlit as st

from raw_and_order.db.set_repository import MAX_NAME_LENGTH, SET_NUMBERS
from raw_and_order.schemas.query import PhotoQuery, SortOrder
from raw_and_order.ui.formatting import escape_markdown, set_title
from raw_and_order.ui.gallery import (
    GridScope,
    chosen_page_size,
    chosen_sort,
    render_grid,
)
from raw_and_order.ui.library import PhotoLibrary
from raw_and_order.ui.navigation import Tab, current_tab

CHOSEN_SET_KEY = "sets_chosen"  # Session State: the set shown
NAME_KEY_PREFIX = "sets_name_"  # the name box of set <n>
SETS_GRID = GridScope("sets")
LIST_SHARE = (1, 4)  # widths of the set list and the chosen set


def set_option_label(number: int, names: dict[int, str], sizes: dict[int, int]) -> str:
    """A set in the list: its name, then (greyed) its number if named and size."""
    count = sizes.get(number, 0)
    if number not in names:
        return f"Set {number} :gray[· {count}]"
    return f"{escape_markdown(names[number])} :gray[· set {number} · {count}]"


def set_query(number: int, sort: SortOrder, page_size: int) -> PhotoQuery:
    """The search for set ``number``'s photos, in the gallery's order."""
    return PhotoQuery(in_set=number, sort=sort, page_size=page_size)


def name_key(number: int) -> str:
    """Key of set ``number``'s name box."""
    return f"{NAME_KEY_PREFIX}{number}"


def render_sets(library: PhotoLibrary) -> None:
    """Draw the list of sets on the left and the chosen set on the right."""
    sizes = library.set_sizes()
    names = library.set_names()
    list_column, set_column = st.columns(LIST_SHARE, gap="medium")
    with list_column:
        chosen = st.radio(
            "Sets",
            list(SET_NUMBERS),
            index=min(sizes, default=SET_NUMBERS[0]),
            format_func=lambda n: set_option_label(n, names, sizes),
            key=CHOSEN_SET_KEY,
        )
    with set_column:
        _chosen_set(chosen, names, sizes.get(chosen, 0), library)


def _chosen_set(
    number: int, names: dict[int, str], size: int, library: PhotoLibrary
) -> None:
    """The set's name box and size above its photos."""
    name_column, facts_column = st.columns([2, 3], vertical_alignment="bottom")
    key = name_key(number)
    name_column.text_input(
        "Name",
        value=names.get(number, ""),
        placeholder=f"Set {number}",
        max_chars=MAX_NAME_LENGTH,
        key=key,
        on_change=_rename,
        args=(library, number, key),
        help=f"Press Enter to save. Clear it to go back to “Set {number}”.",
    )
    photos = "photo" if size == 1 else "photos"
    facts_column.caption(
        f"{size} {photos} · Ctrl+{number} in the photo details adds a photo "
        "or takes it out"
    )
    query = set_query(
        number, chosen_sort(SortOrder.CAPTURED_NEWEST), chosen_page_size()
    )
    if not render_grid(query, library, SETS_GRID, current_tab() is Tab.SETS):
        st.info(
            f"{set_title(number, names)} is empty. Open a photo and press "
            f"Ctrl+{number} to add it."
        )


def _rename(library: PhotoLibrary, number: int, key: str) -> None:
    """Save the name typed for set ``number`` (blank: back to "Set <n>")."""
    library.rename_set(number, st.session_state.get(key, ""))
