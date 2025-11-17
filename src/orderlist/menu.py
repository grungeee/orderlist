from __future__ import annotations

from collections.abc import Callable

from prompt_toolkit.formatted_text import FormattedText


class Menu:
    """A class to manage the menu."""

    def __init__(
        self,
        menu_items: list[str],
        parent: Menu | None = None,
        label: str | None = None,
    ) -> None:
        self.menu_items = menu_items
        self.selected_item = 0
        self.parent = parent
        self.submenus: dict[str, Menu] = {}
        self.actions: dict[str, Callable[[], None]] = {}
        self.label = label or "Menu"

    def get_formatted_text(self) -> FormattedText:
        """Get the formatted text for the menu."""
        result: list[tuple[str, str]] = []
        for i, item in enumerate(self.menu_items):
            label = item.replace("_", " ")
            if i == self.selected_item:
                result.append(("class:menu-item.selected", f"> {label}\n"))
            else:
                result.append(("class:menu-item", f"  {label}\n"))
        return FormattedText(result)

    def move_up(self) -> None:
        """Move the selection up."""
        self.selected_item = (self.selected_item - 1) % len(self.menu_items)

    def move_down(self) -> None:
        """Move the selection down."""
        self.selected_item = (self.selected_item + 1) % len(self.menu_items)

    def handle_enter(self) -> Menu | None:
        """Handle the enter key."""
        selected_item_text = self.get_selected_item()
        submenu = self.submenus.get(selected_item_text)
        if submenu:
            return submenu
        action = self.actions.get(selected_item_text)
        if action:
            action()
        return None

    def get_selected_item(self) -> str:
        """Return the currently highlighted item."""

        return self.menu_items[self.selected_item]

    def register_action(self, item: str, action: Callable[[], None]) -> None:
        """Associate an action callback with an item label."""

        if item not in self.menu_items:
            raise ValueError(f"Unknown menu item '{{item}}' for menu {{self.label!r}}")
        self.actions[item] = action

    def breadcrumbs(self) -> list[str]:
        """Return the menu breadcrumb trail up to the root."""

        trail: list[str] = []
        current: Menu | None = self
        while current is not None:
            trail.append(current.label)
            current = current.parent
        return list(reversed(trail))


class EditableMenu(Menu):
    def __init__(
        self,
        menu_items: list[str],
        parent: Menu | None = None,
        label: str | None = None,
        get_value: Callable[[str], str] | None = None,
        set_value: Callable[[str, str], None] | None = None,
    ) -> None:
        super().__init__(menu_items, parent, label)
        self.get_value = get_value
        self.set_value = set_value
        self.editing_item: str | None = None
        self.editing_buffer: str = ""

    def get_formatted_text(self) -> FormattedText:
        result: list[tuple[str, str]] = []
        for i, item in enumerate(self.menu_items):
            label = item.replace("_", " ")
            if item == "back":
                if i == self.selected_item:
                    result.append(("class:menu-item.selected", f"> {label}\n"))
                else:
                    result.append(("class:menu-item", f"  {label}\n"))
                continue

            value = self.get_value(item) if self.get_value else ""
            if self.editing_item == item:
                display_value = self.editing_buffer
                style = "class:menu-item.selected"
                line = f"> {label}: {display_value}_"
            elif i == self.selected_item:
                display_value = value
                style = "class:menu-item.selected"
                line = f"> {label}: {display_value}"
            else:
                display_value = value
                style = "class:menu-item"
                line = f"  {label}: {display_value}"
            result.append((style, line + "\n"))
        return FormattedText(result)

    def handle_enter(self) -> Menu | None:
        selected_item = self.get_selected_item()
        if selected_item == "back":
            action = self.actions.get(selected_item)
            if action:
                action()
            return None

        if self.editing_item:
            if self.set_value:
                self.set_value(self.editing_item, self.editing_buffer)
            self.editing_item = None
            self.editing_buffer = ""
        else:
            if self.get_value:
                self.editing_item = selected_item
                self.editing_buffer = self.get_value(selected_item)
        return None

    def handle_key(self, key: str) -> None:
        if self.editing_item:
            if key == "backspace":
                self.editing_buffer = self.editing_buffer[:-1]
            else:
                self.editing_buffer += key

    def exit_edit_mode(self) -> None:
        self.editing_item = None
        self.editing_buffer = ""
