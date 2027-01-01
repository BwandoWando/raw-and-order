"""A row of tabs, one per set, that can be renamed by double-clicking.

Streamlit's own tabs cannot be renamed in place, so this is a small custom
component (``st.components.v2``) drawn like them: the chosen tab is
underlined in the theme's primary colour. A click picks a tab. A
double-click turns its name into a text box: Enter or leaving the box saves
the name, Escape cancels, and a blank name goes back to "Set <n>".

A click on another tab waits a moment before picking it, so that a
double-click (which starts with a click) renames it instead of being cut
short by the rerun the pick causes.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import streamlit as st

from raw_and_order.db.set_repository import MAX_NAME_LENGTH
from raw_and_order.ui.formatting import set_label

_HTML = """<div class="strip" role="tablist" aria-label="Sets"></div>"""

_CSS = """
.strip {
  display: flex;
  flex-wrap: wrap;
  gap: 0 1.5rem;
  border-bottom: 1px solid var(--st-border-color, rgba(128, 128, 128, 0.3));
  font-family: var(--st-font, sans-serif);
  font-size: 0.875rem;  /* as the app's own tabs */
}
.tab {
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
  padding: 0.5rem 0;
  color: var(--st-text-color, inherit);
  font: inherit;
  cursor: pointer;
  white-space: nowrap;
}
.tab:hover { color: var(--st-primary-color, inherit); }
.tab[aria-selected="true"] {
  border-bottom-color: var(--st-primary-color, currentColor);
  color: var(--st-primary-color, inherit);
}
.count { opacity: 0.6; margin-left: 0.35rem; }
.rename {
  font: inherit;
  color: var(--st-text-color, inherit);
  background: var(--st-secondary-background-color, transparent);
  border: 1px solid var(--st-primary-color, currentColor);
  border-radius: var(--st-base-radius, 0.25rem);
  padding: 0.15rem 0.35rem;
  margin: 0.3rem 0;
  width: 12rem;
}
"""

_JS = """
const PICK_DELAY_MS = 250;  // long enough for the second click of a double-click
const editing = new WeakSet();  // parentElements with a name being typed

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const strip = parentElement.querySelector(".strip");
  if (!strip || !data) return;
  if (editing.has(parentElement)) return;  // keep the open text box as it is
  let timer = null;
  draw();

  function draw() {
    strip.replaceChildren(...data.tabs.map(tabButton));
  }

  function tabButton(tab) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "tab";
    button.setAttribute("role", "tab");
    button.setAttribute("aria-selected", String(tab.number === data.chosen));
    button.title = tab.hint;
    const name = document.createElement("span");
    name.textContent = tab.title;
    const count = document.createElement("span");
    count.className = "count";
    count.textContent = String(tab.count);
    button.append(name, count);
    button.onclick = () => {
      if (tab.number === data.chosen) return;
      clearTimeout(timer);
      timer = setTimeout(() => setTriggerValue("selected", tab.number), PICK_DELAY_MS);
    };
    button.ondblclick = () => {
      clearTimeout(timer);
      rename(button, tab);
    };
    return button;
  }

  function rename(button, tab) {
    editing.add(parentElement);
    const input = document.createElement("input");
    input.className = "rename";
    input.value = tab.name;
    input.placeholder = tab.placeholder;
    input.maxLength = data.maxLength;
    input.setAttribute("aria-label", "Set name");
    let done = false;
    const finish = (save) => {
      if (done) return;
      done = true;
      editing.delete(parentElement);
      const changed = save && input.value.trim() !== tab.name;
      draw();  // the tabs again; the next run brings the new name
      if (changed) {
        setTriggerValue("renamed", { number: tab.number, name: input.value });
      } else if (tab.number !== data.chosen) {
        setTriggerValue("selected", tab.number);
      }
    };
    input.onkeydown = (event) => {
      if (event.key === "Enter") finish(true);
      if (event.key === "Escape") finish(false);
      event.stopPropagation();  // typed keys are not app shortcuts
    };
    input.onblur = () => finish(true);
    button.replaceWith(input);
    input.focus();
    input.select();
  }
}
"""

_SET_TABS = st.components.v2.component(
    "raw_and_order_set_tabs", html=_HTML, css=_CSS, js=_JS
)


@dataclass(frozen=True)
class SetTab:
    """One tab in the row.

    Attributes:
        number: The set's number, 0 to 15.
        name: The name given to the set, or "" if none.
        count: How many photos it holds.
    """

    number: int
    name: str
    count: int

    def as_data(self) -> dict[str, Any]:
        """The tab as the component's JavaScript reads it."""
        return {
            "number": self.number,
            "name": self.name,
            "title": self.name or f"Set {set_label(self.number)}",
            "placeholder": f"Set {set_label(self.number)}",
            "count": self.count,
            "hint": f"Double-click to rename · the {set_label(self.number)} key "
            "in the photo details adds or removes a photo",
        }


def set_tabs(
    tabs: list[SetTab],
    chosen: int,
    *,
    key: str,
    on_select: Callable[[int], None],
    on_rename: Callable[[int, str], None],
) -> None:
    """Draw the row of set tabs; picks and renames are passed to the callbacks.

    Args:
        tabs: The tabs in order.
        chosen: The number of the tab shown as open.
        key: The component's key; its events are read from Session State.
        on_select: Called with a set's number when its tab is clicked.
        on_rename: Called with a set's number and the name typed for it.
    """
    _SET_TABS(
        key=key,
        data={
            "tabs": [tab.as_data() for tab in tabs],
            "chosen": chosen,
            "maxLength": MAX_NAME_LENGTH,
        },
        on_selected_change=lambda: _picked(key, on_select),
        on_renamed_change=lambda: _renamed(key, on_rename),
    )


def _picked(key: str, on_select: Callable[[int], None]) -> None:
    number = _event(key, "selected")
    if isinstance(number, int):
        on_select(number)


def _renamed(key: str, on_rename: Callable[[int, str], None]) -> None:
    event = _event(key, "renamed")
    if isinstance(event, dict) and isinstance(event.get("number"), int):
        on_rename(event["number"], str(event.get("name", "")))


def _event(key: str, name: str) -> object:
    """The value the component's trigger ``name`` fired with on this run."""
    state = st.session_state.get(key)
    return getattr(state, name, None) if state is not None else None
