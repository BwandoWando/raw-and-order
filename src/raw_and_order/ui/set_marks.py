"""Set membership in the photo details: Ctrl+0 to Ctrl+9, and the Sets panel.

Over the photo's top-left corner, one button per set (0 to 9) adds the photo
to that set or removes it, also by Ctrl and the set's digit. The sets the
photo is in show there as round numbers (a click removes it); the others'
buttons are hidden but keep their shortcuts. They sit on the photo, not in
a details tab, so the shortcuts work whichever tab is open.

The details' "Sets" tab lists the photo's sets as pills, which can be
clicked too.
"""

from pathlib import Path

import streamlit as st

from raw_and_order.db.set_repository import SET_NUMBERS
from raw_and_order.ui.css import keyed, keyed_prefix, visually_hidden
from raw_and_order.ui.formatting import path_digest, set_title, sets_label
from raw_and_order.ui.library import PhotoLibrary

SETS_KEY = "detail-sets"  # the row of set buttons over the photo
# detail-set-<n>-on / detail-set-<n>-off; must not be contained in SETS_KEY
# (it is not: "detail-sets" has an "s" where this has a "-").
SET_PREFIX = "detail-set-"
PILLS_PREFIX = "detail-setpills-"
CHIP_PX = 30
CHIP_BACKGROUND = "rgba(0, 0, 0, 0.45)"  # as behind the favorite star


def set_button_key(number: int, member: bool) -> str:
    """Key of set ``number``'s button over the photo; it differs by state."""
    return f"{SET_PREFIX}{number}-{'on' if member else 'off'}"


# Buttons of sets the photo is not in stay in the page (their shortcuts
# work) but off screen; the shortcut hints on the others are hidden too.
_HIDDEN = visually_hidden(
    f"{keyed_prefix(SET_PREFIX)} kbd",
    *(keyed(set_button_key(n, member=False)) for n in SET_NUMBERS),
)
SET_CSS = f"""
<style>
{keyed(SETS_KEY)} {{
    position: absolute;
    top: 0.5rem;
    left: 0.5rem;
    right: 4rem;  /* stays clear of the star */
    z-index: 2;
    width: auto;
    flex-wrap: wrap;
    pointer-events: none;  /* the photo under the gaps still opens full screen */
}}
{keyed_prefix(SET_PREFIX)} {{ width: auto; pointer-events: auto; }}
{keyed_prefix(SET_PREFIX)} button {{
    min-width: {CHIP_PX}px;
    width: {CHIP_PX}px;
    height: {CHIP_PX}px;
    min-height: {CHIP_PX}px;
    padding: 0;
    border-radius: 50%;
    border: none;
    background: {CHIP_BACKGROUND};
    color: #fff;
    font-weight: 600;
}}
{keyed_prefix(SET_PREFIX)} button:hover {{
    background: rgba(0, 0, 0, 0.65);
    color: #fff;
}}
{_HIDDEN}
</style>
"""


def set_shortcut(number: int) -> str:
    """The keyboard shortcut of set ``number``: Ctrl and its digit."""
    return f"Ctrl+{number}"


def set_toggles(path: Path, library: PhotoLibrary) -> None:
    """One button per set over the photo: Ctrl+<digit>, or a click, toggles it.

    Buttons of the sets the photo is in show as round numbers; the others
    are hidden (only their shortcuts work), so the corner stays clear.
    """
    member_of = library.sets_of(path)
    names = library.set_names()
    st.html(SET_CSS)
    with st.container(key=SETS_KEY, horizontal=True, gap="xxsmall"):
        for number in SET_NUMBERS:
            title = set_title(number, names)
            _set_button(path, number, title, number in member_of, library)


def _set_button(
    path: Path, number: int, title: str, member: bool, library: PhotoLibrary
) -> None:
    """Set ``number``'s button: removes the photo if in it, else adds it."""
    action = "Remove from" if member else "Add to"
    st.button(
        str(number),
        key=set_button_key(number, member),
        help=f"{action} {title} ({set_shortcut(number)})",
        shortcut=set_shortcut(number),
        on_click=library.set_member,
        args=(path, number, not member),
    )


def sets_panel(path: Path, library: PhotoLibrary) -> None:
    """The details' Sets tab: the photo's sets as pills, clickable to change.

    The pills' key holds the current sets, so a change made with the
    shortcuts redraws them rather than leaving them stale.
    """
    member_of = library.sets_of(path)
    names = library.set_names()
    key = pills_key(path, member_of)
    st.pills(
        "Sets",
        list(SET_NUMBERS),
        selection_mode="multi",
        default=sorted(member_of),
        format_func=lambda n: set_title(n, names),
        key=key,
        on_change=_apply_pills,
        args=(path, member_of, key, library),
        label_visibility="collapsed",
    )
    st.caption(
        f"{sets_label(member_of)}. Press Ctrl+0 to Ctrl+9 to add this photo to "
        "a set; press it again to remove it."
    )


def pills_key(path: Path, member_of: frozenset[int]) -> str:
    """Key of the Sets pills for ``path`` while it is in ``member_of``."""
    numbers = "".join(str(n) for n in sorted(member_of)) or "none"
    return f"{PILLS_PREFIX}{path_digest(path)}-{numbers}"


def _apply_pills(
    path: Path, before: frozenset[int], key: str, library: PhotoLibrary
) -> None:
    """Add or remove the photo from each set clicked in the pills."""
    after = frozenset(st.session_state.get(key) or ())
    for number in sorted(before ^ after):
        library.set_member(path, number, number in after)
