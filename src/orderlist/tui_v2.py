from __future__ import annotations

import csv
import random
import shutil
import threading
import time
import textwrap
from collections import deque
from collections.abc import Callable, Iterable
from decimal import Decimal
from http.cookies import SimpleCookie
from pathlib import Path
import os

from prompt_toolkit import PromptSession
from prompt_toolkit.application import Application
from prompt_toolkit.application.current import get_app
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout.containers import HSplit, VSplit, Window, WindowAlign
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.layout import Layout
from prompt_toolkit.patch_stdout import patch_stdout
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import Frame

from orderlist.animation import Animation
from orderlist.cart import AmazonCartClient
from orderlist.config import load_config
from orderlist.core import load_requests, scrape_requests
from orderlist.menu import EditableMenu, Menu
from orderlist.models import ProductQuote
from orderlist.wishlist import WishlistItem
from orderlist.wishlist_summary import WishlistSummary, summarize_wishlist


class _InlinePanel:
    def __init__(self, ui: "OrderlistTUI") -> None:
        self.ui = ui

    def open(self) -> None:
        self.refresh()

    def handle_input(self, key: str, data: str | None = None) -> bool:  # pragma: no cover - interface
        raise NotImplementedError

    def close(self) -> None:
        if self.ui.form_panel is self:
            self.ui.form_panel = None
            self.ui._focus_menu()

    def cancel(self, message: str) -> None:
        self.close()
        self.ui.log(message)
        self.ui._set_info_panel(message)

    def refresh(self) -> None:
        if self.ui.form_panel is self:
            self.ui._set_info_panel(self.render_text())

    def render_text(self) -> str:  # pragma: no cover - interface
        raise NotImplementedError


class _CreateListPanel(_InlinePanel):
    """Inline form that collects a wishlist link and creates an empty CSV."""

    def __init__(self, ui: "OrderlistTUI") -> None:
        super().__init__(ui)
        self.url_buffer: str = ""
        self.status: str = "Insert a wishlist link and press Enter."
        self.error: str | None = None
        self.busy: bool = False

    def handle_input(self, key: str, data: str | None = None) -> bool:
        if self.busy:
            return True

        if key == "escape":
            self.cancel("Creation cancelled.")
            return True

        if key == "enter":
            return self._submit()

        if key == "backspace":
            if self.url_buffer:
                self.url_buffer = self.url_buffer[:-1]
                self.error = None
                self.refresh()
            return True

        if key in {"up", "down", "left", "right", "tab"}:
            return True

        if key == "text" and data:
            submitted = False
            for ch in data:
                if ch in {"\r", "\n"}:
                    submitted = True
                    continue
                self.url_buffer += ch
            self.error = None
            self.refresh()
            if submitted:
                return self._submit()
            return True

        return True

    def _submit(self) -> bool:
        url = self.url_buffer.strip()
        if not url:
            self.error = "Wishlist link is required."
            self.status = "Insert a wishlist link and press Enter."
            self.refresh()
            return True

        self.busy = True
        self.error = None
        self.status = "Fetching wishlist details..."
        self.refresh()
        self.ui.log(f"Wishlist link submitted: {url}")

        def worker() -> None:
            self.ui.clear_status()
            self.ui.log("Fetching wishlist details...")
            try:
                summary: WishlistSummary = summarize_wishlist(url, self.ui.config.amazon)
            except Exception as exc:  # pragma: no cover - network errors
                detail = str(exc).strip() or exc.__class__.__name__
                self.ui.log(f"Failed to fetch wishlist: {detail}")
                self._handle_failure(f"Fetch failed: {detail}")
                return

            derived_name = summary.list_name or self.ui._derive_list_name(url) or "Imported List"
            item_count = summary.item_count
            display_name = summary.display_name or derived_name
            preview = f"Wishlist: {display_name}\nItems detected: {item_count}"
            self.ui._set_info_panel(preview)
            self.ui.log(preview)
            self.ui.log(
                f"Wishlist summary ready → name={display_name!r} items={item_count} URL={url}"
            )

            filename = self.ui._ensure_csv_extension(self.ui._slugify(derived_name))
            target_path = self.ui._deduplicate_path(self.ui.lists_dir / filename)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            # Create an empty CSV that still carries the standard header.
            self.ui._write_wishlist_csv(target_path, [])

            self.ui.selected_csv = target_path
            display_path = self.ui._format_path(target_path)
            self.ui.log(
                f"Created empty list {derived_name!r} ({item_count} item(s) discovered)."
            )

            summary = (
                f"{derived_name}\nItems detected: {item_count}\n"
                f"New file: {display_path}"
            )
            self._complete(summary)

        if not self.ui._start_task(worker):
            self.busy = False
            self.status = "Another task is already running. Stop it first."
            self.refresh()

        return True

    def _handle_failure(self, message: str) -> None:
        self.busy = False
        self.error = message
        self.status = "Update the link and press Enter."
        self.refresh()

    def _complete(self, summary: str) -> None:
        self.busy = False
        self.url_buffer = ""
        self.status = "List created."
        self.close()
        self.ui._set_info_panel(summary)

    def render_text(self) -> str:
        display_url = self.url_buffer or "(insert wishlist link)"
        if not self.busy:
            display_url += "|"

        lines: list[str] = ["Create List", "", "Wishlist link:"]
        lines.extend(self._wrap_display_text(display_url))

        if self.error:
            lines.append("")
            lines.append(f"Error: {self.error}")

        if self.status:
            lines.append("")
            lines.append(self.status)

        if self.busy:
            lines.append("")
            lines.append("Working...")

        return "\n".join(lines)

    def _wrap_display_text(self, text: str) -> list[str]:
        try:
            total_columns = shutil.get_terminal_size().columns
        except OSError:
            total_columns = 80
        info_width = max(30, total_columns - (self.ui.menu_width + 12))
        wrapped = textwrap.wrap(text, width=info_width) or [text]
        return wrapped


class _SelectListPanel(_InlinePanel):
    def __init__(self, ui: "OrderlistTUI", options: list[tuple[str, Path]]) -> None:
        super().__init__(ui)
        self.options = options
        self.index = 0
        self.message = "Use arrow keys to highlight a list, Enter to select, Esc to cancel."

    def handle_input(self, key: str, data: str | None = None) -> bool:
        if key == "escape":
            self.cancel("Selection cancelled.")
            return True
        if key == "backspace":
            self.cancel("Selection cancelled.")
            return True
        if key == "text" and data:
            lowered = data.lower()
            if lowered == "j":
                return self.handle_input("down")
            if lowered == "k":
                return self.handle_input("up")
            if lowered == "h":
                return self.handle_input("escape")
            if lowered == "l":
                return self.handle_input("enter")
            if lowered.isdigit():
                self._jump_to_option(lowered)
                return True
            return True
        if key in {"up", "left"}:
            self.index = (self.index - 1) % len(self.options)
            self.refresh()
            return True
        if key in {"down", "right"}:
            self.index = (self.index + 1) % len(self.options)
            self.refresh()
            return True
        if key == "enter":
            self._apply_selection()
            return True
        return True

    def _jump_to_option(self, digit: str) -> None:
        try:
            target = int(digit) - 1
        except ValueError:
            return
        if 0 <= target < len(self.options):
            self.index = target
            self.refresh()

    def _apply_selection(self) -> None:
        label, path = self.options[self.index]
        self.close()
        self.ui.selected_csv = path
        display_path = self.ui._format_path(path)
        self.ui.log(f"Selected list: {label}")
        self.ui._set_info_panel(f"Selected list: {label}\nLocation: {display_path}")

    def render_text(self) -> str:
        lines = ["Select Wishlist", ""]
        for idx, (label, path) in enumerate(self.options, start=1):
            prefix = ">" if idx - 1 == self.index else " "
            location = self.ui._format_path(path)
            lines.append(f"{prefix} {idx}. {label}")
            if idx - 1 == self.index:
                lines.append(f"    {location}")
        if self.message:
            lines.append("")
            lines.append(self.message)
        return "\n".join(lines)


class _DeleteListPanel(_InlinePanel):
    def __init__(self, ui: "OrderlistTUI", options: list[tuple[str, Path]]) -> None:
        super().__init__(ui)
        self.options = options
        self.index = 0
        self.step = "choose"
        self.confirm_index = 1  # default to No for safety
        self.message = "Select a list to delete. Enter to review, Esc to cancel."

    def handle_input(self, key: str, data: str | None = None) -> bool:
        if key == "escape":
            if self.step == "confirm":
                self.step = "choose"
                self.confirm_index = 1
                self.message = "Select a list to delete. Enter to review, Esc to cancel."
                self.refresh()
            else:
                self.cancel("Deletion cancelled.")
            return True
        if key == "text" and data:
            lowered = data.lower()
            if self.step == "choose":
                if lowered == "j":
                    return self.handle_input("down")
                if lowered == "k":
                    return self.handle_input("up")
                if lowered == "h":
                    return self.handle_input("escape")
                if lowered == "l":
                    return self.handle_input("enter")
                if lowered.isdigit():
                    self._jump_to_option(lowered)
                return True
            else:
                if lowered in {"y", "n"}:
                    self.confirm_index = 0 if lowered == "y" else 1
                    if self.confirm_index == 0:
                        self._delete_selected()
                    else:
                        self.step = "choose"
                        self.message = "Deletion cancelled. Select another list."
                        self.refresh()
                return True
        if self.step == "choose":
            return self._handle_choose_input(key, data)
        return self._handle_confirm_input(key, data)

    def _handle_choose_input(self, key: str, data: str | None) -> bool:
        if key == "backspace":
            self.cancel("Deletion cancelled.")
            return True
        if key in {"up", "left"}:
            self.index = (self.index - 1) % len(self.options)
            self.refresh()
            return True
        if key in {"down", "right"}:
            self.index = (self.index + 1) % len(self.options)
            self.refresh()
            return True
        if key == "enter":
            self.step = "confirm"
            self.confirm_index = 1
            self.message = "Confirm deletion? Use arrows to choose."
            self.refresh()
            return True
        return True

    def _handle_confirm_input(self, key: str, data: str | None) -> bool:
        if key in {"left", "right", "up", "down", "tab"}:
            self.confirm_index = 1 - self.confirm_index
            self.refresh()
            return True
        if key == "backspace":
            self.step = "choose"
            self.message = "Select a list to delete. Enter to review, Esc to cancel."
            self.refresh()
            return True
        if key == "enter":
            if self.confirm_index == 0:
                self._delete_selected()
            else:
                self.step = "choose"
                self.message = "Deletion cancelled. Select another list."
                self.refresh()
            return True
        return True

    def _jump_to_option(self, digit: str) -> None:
        try:
            target = int(digit) - 1
        except ValueError:
            return
        if 0 <= target < len(self.options):
            self.index = target
            self.refresh()

    def _delete_selected(self) -> None:
        label, path = self.options[self.index]
        display_path = self.ui._format_path(path)
        try:
            path.unlink()
        except OSError as exc:
            self.ui.log(f"Failed to delete {label}: {exc}")
            self.step = "choose"
            self.confirm_index = 1
            self.message = f"Failed to delete {label}. Select another list."
            self.refresh()
            return

        if self.ui.selected_csv and self.ui._paths_equal(self.ui.selected_csv, path):
            self.ui.selected_csv = None
        self.close()
        self.ui.log(f"Deleted list: {label}")
        self.ui._set_info_panel(f"Deleted list: {label}\nLocation: {display_path}")

    def render_text(self) -> str:
        lines = ["Delete Wishlist", ""]
        for idx, (label, path) in enumerate(self.options, start=1):
            prefix = ">" if idx - 1 == self.index else " "
            location = self.ui._format_path(path)
            lines.append(f"{prefix} {idx}. {label}")
            if idx - 1 == self.index:
                lines.append(f"    {location}")
        if self.step == "confirm":
            lines.append("")
            confirm_indicator = ">"
            yes_selected = self.confirm_index == 0
            no_selected = self.confirm_index == 1
            yes_label = "[Yes]" if yes_selected else " Yes "
            no_label = "[No]" if no_selected else " No "
            lines.append(f"{confirm_indicator} Confirm: {yes_label}  {no_label}")
        if self.message:
            lines.append("")
            lines.append(self.message)
        return "\n".join(lines)
class OrderlistTUI:
    fetch_delay_range_ms: tuple[int, int] = (500, 500)
    cart_delay_range_ms: tuple[int, int] = (2000, 2000)
    animation_delay_ms: int = 80

    def __init__(self, *, bottom_ratio: float = 0.25) -> None:
        if not 0.1 <= bottom_ratio <= 0.9:
            bottom_ratio = max(0.1, min(bottom_ratio, 0.9))
        self.bottom_ratio = bottom_ratio
        self.config = load_config()
        self._build_menus()
        self.current_menu = self.main_menu

        self.status_lines: deque[str] = deque(maxlen=18)
        self.selected_csv: Path | None = None
        self.cookie_header: str | None = None
        self.latest_quotes: list[ProductQuote] = []
        self.stop_event = threading.Event()
        self.active_task: threading.Thread | None = None
        self.display_lock = threading.Lock()
        self.info_lock = threading.Lock()

        self.lists_dir = Path.cwd() / "lists"
        self.lists_dir.mkdir(parents=True, exist_ok=True)
        self.default_list_path = Path.cwd() / "parts.csv"
        self._default_link: Path | None = None
        self._ensure_default_list_entry()
        self.prompt_session = PromptSession()

        self.log_file_path = self._init_external_log()

        self.display_control = FormattedTextControl("", focusable=False)
        self.menu_control = FormattedTextControl("", focusable=False)
        self.info_control = FormattedTextControl("", focusable=True)
        self.app: Application | None = None
        self.form_panel: _InlinePanel | None = None

        _, screen_height = shutil.get_terminal_size()
        bottom_height = max(12, int(screen_height * self.bottom_ratio))

        self.menu_width = 24
        self.menu_window = Window(
            content=self.menu_control,
            align=WindowAlign.LEFT,
            height=Dimension.exact(7),
            width=Dimension.exact(self.menu_width),
        )

        self.breadcrumb_control = FormattedTextControl(self._format_breadcrumb())
        breadcrumb_window = Window(
            self.breadcrumb_control,
            height=1,
            align=WindowAlign.LEFT,
        )

        centered_menu = VSplit(
            [
                Window(width=Dimension(weight=1)),
                self.menu_window,
                Window(width=Dimension(weight=1)),
            ],
            align=WindowAlign.CENTER,
        )

        left_bottom_pane_content = HSplit(
            [
                Window(height=Dimension(weight=1)),
                breadcrumb_window,
                Window(height=1),
                centered_menu,
                Window(height=Dimension(weight=1)),
            ]
        )

        menu_frame_width = self.menu_width + 6  # keep borders and padding consistent
        left_pane = Frame(
            left_bottom_pane_content,
            style="class:frame",
            width=Dimension.exact(menu_frame_width),
        )
        self.info_window = Window(
            content=self.info_control,
            always_hide_cursor=True,
        )
        right_pane = Frame(
            self.info_window,
            style="class:frame",
            width=Dimension(weight=1),
        )

        self.menu_area = VSplit(
            [left_pane, right_pane],
            height=Dimension.exact(bottom_height),
            padding=1,
            padding_char=" ",
        )

        self.display_window = Window(
            content=self.display_control,
            style="class:display",
            align=WindowAlign.CENTER,
        )
        self.display_area = Frame(
            self.display_window,
            style="class:frame",
        )

        self.container = HSplit([self.display_area, self.menu_area])

        self._refresh_menu()

        self.style = Style.from_dict(
            {
                "frame": "border:rounded fg:#0efad4",
                "menu-item": "fg:#6ef7c7",
                "menu-item.selected": "fg:#0efad4 bold",
                "display": "fg:#0efad4",
            }
        )

        self.bindings = KeyBindings()
        self._register_bindings()

        self.animation = Animation()
        self._current_frame = self.animation.frames[0]
        self.display_control.text = self._compose_display(self._current_frame)

        self.shutdown_animation = threading.Event()
        self.animation_thread = threading.Thread(target=self._animate, daemon=True)

    def _build_menus(self) -> None:
        self.main_menu = Menu(
            ["wishlists", "fetch", "settings", "cookies", "exit"], label="Orderlist"
        )
        self.wishlists_menu = Menu(
            ["select list", "create list", "delete list", "back"],
            parent=self.main_menu,
            label="Wishlists",
        )
        self.fetch_menu = Menu(
            ["select list", "fetch prices", "add to cart", "stop task", "back"],
            parent=self.main_menu,
            label="Operations",
        )
        self.settings_menu = Menu(
            ["delays", "show selection", "clear messages", "back"],
            parent=self.main_menu,
            label="Settings",
        )
        self.cookies_menu = Menu(
            ["paste header", "load from file", "clear header", "back"],
            parent=self.main_menu,
            label="Cookies",
        )

        self.delay_menu = EditableMenu(
            menu_items=["fetch_min", "fetch_max", "cart_min", "cart_max", "animation", "back"],
            parent=self.settings_menu,
            label="Delays",
            get_value=self.get_delay_value,
            set_value=self.set_delay_value,
        )

        self.main_menu.submenus["wishlists"] = self.wishlists_menu
        self.main_menu.submenus["fetch"] = self.fetch_menu
        self.main_menu.submenus["settings"] = self.settings_menu
        self.main_menu.submenus["cookies"] = self.cookies_menu

        self.settings_menu.submenus["delays"] = self.delay_menu

        self.wishlists_menu.register_action("select list", self.select_list)
        self.wishlists_menu.register_action("create list", self.create_list)
        self.wishlists_menu.register_action("delete list", self.delete_list)
        self.fetch_menu.register_action("select list", self.select_list)
        self.fetch_menu.register_action("fetch prices", self.fetch_prices)
        self.fetch_menu.register_action("add to cart", self.add_to_cart)
        self.fetch_menu.register_action("stop task", self.stop_task)

        self.settings_menu.register_action("show selection", self.show_selection)
        self.settings_menu.register_action("clear messages", self.clear_status)
        self.cookies_menu.register_action("paste header", self.paste_cookie_header)
        self.cookies_menu.register_action("load from file", self.load_cookie_from_file)
        self.cookies_menu.register_action("clear header", self.clear_cookie_header)

        for menu in (
            self.wishlists_menu,
            self.fetch_menu,
            self.settings_menu,
            self.cookies_menu,
            self.delay_menu,
        ):
            menu.register_action("back", self.go_back)

        self.main_menu.register_action("exit", self.exit_app)

    def get_delay_value(self, item: str) -> str:
        if item == "fetch_min":
            return str(self.fetch_delay_range_ms[0])
        if item == "fetch_max":
            return str(self.fetch_delay_range_ms[1])
        if item == "cart_min":
            return str(self.cart_delay_range_ms[0])
        if item == "cart_max":
            return str(self.cart_delay_range_ms[1])
        if item == "animation":
            return str(self.animation_delay_ms)
        return ""

    def set_delay_value(self, item: str, value: str) -> None:
        try:
            int_value = int(value)
        except ValueError:
            self.log(f"Invalid value: {value}")
            return

        if item == "fetch_min":
            if int_value > self.fetch_delay_range_ms[1]:
                self.log("Min delay cannot be greater than max delay.")
                return
            self.fetch_delay_range_ms = (int_value, self.fetch_delay_range_ms[1])
        elif item == "fetch_max":
            if int_value < self.fetch_delay_range_ms[0]:
                self.log("Max delay cannot be less than min delay.")
                return
            self.fetch_delay_range_ms = (self.fetch_delay_range_ms[0], int_value)
        elif item == "cart_min":
            if int_value > self.cart_delay_range_ms[1]:
                self.log("Min delay cannot be greater than max delay.")
                return
            self.cart_delay_range_ms = (int_value, self.cart_delay_range_ms[1])
        elif item == "cart_max":
            if int_value < self.cart_delay_range_ms[0]:
                self.log("Max delay cannot be less than min delay.")
                return
            self.cart_delay_range_ms = (self.cart_delay_range_ms[0], int_value)
        elif item == "animation":
            self.animation_delay_ms = int_value


    def _register_bindings(self) -> None:
        @self.bindings.add("c-c")
        @self.bindings.add("c-q")
        def _(event) -> None:
            self.exit_app()

        @self.bindings.add("up")
        @self.bindings.add("k")
        def _(event) -> None:
            key = event.key_sequence[0].key
            if key == "k" and self._panel_input("text", "k"):
                return
            if self._panel_input("up"):
                return
            if isinstance(self.current_menu, EditableMenu) and self.current_menu.editing_item:
                return
            self.current_menu.move_up()
            self._refresh_menu()

        @self.bindings.add("down")
        @self.bindings.add("j")
        def _(event) -> None:
            key = event.key_sequence[0].key
            if key == "j" and self._panel_input("text", "j"):
                return
            if self._panel_input("down"):
                return
            if isinstance(self.current_menu, EditableMenu) and self.current_menu.editing_item:
                return
            self.current_menu.move_down()
            self._refresh_menu()

        @self.bindings.add("enter")
        @self.bindings.add("l")
        def _(event) -> None:
            key = event.key_sequence[0].key
            if key == "l":
                if self._panel_input("text", "l"):
                    return
                # Fall through to treat 'l' as 'enter' for panel
                if self._panel_input("enter"):
                    return
            elif key == "enter":
                if self._panel_input("enter"):
                    return

            submenu = self.current_menu.handle_enter()
            if submenu:
                self.current_menu = submenu
            self._refresh_menu()

        @self.bindings.add("h")
        def _(event) -> None:
            key = event.key_sequence[0].key
            if key == "h" and self._panel_input("text", "h"):
                return
            if self._panel_input("escape"):
                return
            if isinstance(self.current_menu, EditableMenu) and self.current_menu.editing_item:
                self.current_menu.exit_edit_mode()
                self._refresh_menu()
            elif not self.go_back():
                self.exit_app()

        @self.bindings.add("escape")
        def _(event) -> None:
            if self._panel_input("escape"):
                return
            if isinstance(self.current_menu, EditableMenu) and self.current_menu.editing_item:
                self.current_menu.exit_edit_mode()
                self._refresh_menu()
            elif not self.go_back():
                self.exit_app()

        @self.bindings.add("<any>")
        def _(event) -> None:
            if self._panel_input("text", event.data):
                return
            if isinstance(self.current_menu, EditableMenu) and self.current_menu.editing_item:
                self.current_menu.handle_key(event.data)
                self._refresh_menu()

        @self.bindings.add("backspace")
        def _(event) -> None:
            if self._panel_input("backspace"):
                return
            if isinstance(self.current_menu, EditableMenu) and self.current_menu.editing_item:
                self.current_menu.handle_key("backspace")
                self._refresh_menu()

        @self.bindings.add("tab")
        def _(event) -> None:
            if self._panel_input("tab"):
                return

        @self.bindings.add("left")
        def _(event) -> None:
            if self._panel_input("left"):
                return
            if isinstance(self.current_menu, EditableMenu) and self.current_menu.editing_item:
                self.current_menu.exit_edit_mode()
                self._refresh_menu()
            elif not self.go_back():
                self.exit_app()

        @self.bindings.add("right")
        def _(event) -> None:
            if self._panel_input("right"):
                return
            submenu = self.current_menu.handle_enter()
            if submenu:
                self.current_menu = submenu
            self._refresh_menu()

    def _init_external_log(self) -> Path | None:
        log_target = os.environ.get("ORDERLIST_TUI_LOG")
        if not log_target:
            return None
        path = Path(log_target).expanduser()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch(exist_ok=True)
        except OSError as exc:
            print(f"[orderlist] Failed to initialize log file {path}: {exc}")
            return None
        return path

    def _activate_panel(self, panel: _InlinePanel) -> bool:
        existing = self.form_panel
        if existing:
            if getattr(existing, "busy", False):
                self.log("Another action is already running.")
                return False
            existing.close()
        self.form_panel = panel
        self._focus_info_pane()
        return True

    def _panel_input(self, key: str, data: str | None = None) -> bool:
        if not self.form_panel:
            return False
        return self.form_panel.handle_input(key, data)

    def _focus_info_pane(self) -> None:
        if not self.app:
            return
        try:
            self.app.layout.focus(self.info_window)
        except ValueError:
            pass

    def _focus_menu(self) -> None:
        if not self.app:
            return
        try:
            self.app.layout.focus(self.menu_window)
        except ValueError:
            pass

    def _ensure_default_list_entry(self) -> None:
        if not self.default_list_path.exists():
            return
        link_path = self.lists_dir / self.default_list_path.name
        if link_path.exists():
            self._default_link = link_path
            return
        # Respect user preference: do not auto-recreate the symlink if manually removed.
        self._default_link = None
    def _animate(self) -> None:
        while not self.shutdown_animation.is_set():
            with self.display_lock:
                self._current_frame = self.animation.get_frame()
                self.display_control.text = self._compose_display(self._current_frame)
            if self.app:
                self.app.invalidate()
            time.sleep(self.animation_delay_ms / 1000)

    def _compose_display(self, frame: str) -> str:
        if self.status_lines:
            status = "\n".join(self.status_lines)
            return f"{frame}\n\n{status}"
        return frame

    def log(self, message: str, *, replace: bool = False) -> None:
        with self.display_lock:
            if replace and self.status_lines:
                self.status_lines[-1] = message
            else:
                self.status_lines.append(message)
            self.display_control.text = self._compose_display(self._current_frame)
        if self.log_file_path:
            try:
                with self.log_file_path.open("a", encoding="utf-8") as handle:
                    handle.write(message + "\n")
            except OSError:
                pass
        if self.app:
            self.app.invalidate()

    def clear_status(self) -> None:
        with self.display_lock:
            self.status_lines.clear()
            self.display_control.text = self._compose_display(self._current_frame)
        if self.app:
            self.app.invalidate()

    def _set_info_panel(self, text: str) -> None:
        with self.info_lock:
            self.info_control.text = text
        if self.app:
            self.app.invalidate()

    def show_selection(self) -> None:
        selected = self.selected_csv.name if self.selected_csv else "(none)"
        location = self._format_path(self.selected_csv) if self.selected_csv else "(none)"
        cookie_info = "loaded" if self.cookie_header else "missing"
        details = [
            f"Current list: {selected}",
            f"Location: {location}",
            f"Cookies: {cookie_info}",
            f"Fetch delay: {self.fetch_delay_range_ms[0]}-{self.fetch_delay_range_ms[1]} ms",
            f"Cart delay: {self.cart_delay_range_ms[0]}-{self.cart_delay_range_ms[1]} ms",
            f"Animation delay: {self.animation_delay_ms} ms",
        ]

        self.clear_status()
        self._set_info_panel("\n".join(details))

    def select_list(self) -> None:
        available_lists = self._get_available_lists()
        if not available_lists:
            message = "No lists available. Create one first."
            self.log(message)
            self._set_info_panel(message)
            return

        panel = _SelectListPanel(self, available_lists)
        if self.selected_csv:
            for idx, (_, path) in enumerate(available_lists):
                if self._paths_equal(path, self.selected_csv):
                    panel.index = idx
                    break

        if not self._activate_panel(panel):
            return

        self.clear_status()
        panel.open()
        self.log("Choose a list in the right pane.")

    def fetch_prices(self) -> None:
        if not self.selected_csv:
            self.log("Select a CSV list first.")
            return

        def worker() -> None:
            self.stop_event.clear()
            self.clear_status()
            self.log(f"Loading requests from {self.selected_csv}...")
            try:
                requests, _cached_rows = load_requests(self.selected_csv)
            except FileNotFoundError:
                self.log("CSV file not found.")
                return

            if not requests:
                self.log("No products found to scrape.")
                return

            total = len(requests)
            self.log(f"Scraping {total} item(s)...")

            def progress(current: int, total_requests: int) -> None:
                self.log(f"Scraping {current + 1}/{total_requests}...", replace=True)

            quotes = scrape_requests(
                requests,
                self.config.amazon,
                self.fetch_delay_range_ms,
                progress_callback=progress,
                stop_event=self.stop_event,
            )

            if self.stop_event.is_set():
                self.log("Fetch cancelled.")
                return

            self.latest_quotes = quotes
            if not quotes:
                self.log("Finished without results. Check logs for errors.")
                return

            summary = self._summarize_quotes(quotes)
            self.log(summary)

        self._start_task(worker)

    def _summarize_quotes(self, quotes: Iterable[ProductQuote]) -> str:
        priced = [quote for quote in quotes if quote.total_price is not None]
        if not priced:
            return f"Fetched {len(quotes)} quote(s)."

        total_currency = priced[0].currency or ""
        total_value = sum((quote.total_price or Decimal("0")) for quote in priced)
        total_display = f"{total_currency} {total_value.quantize(Decimal('0.01'))}".strip()
        return f"Fetched {len(quotes)} quote(s). Estimated subtotal {total_display}."

    def stop_task(self) -> None:
        if not self.active_task or not self.active_task.is_alive():
            self.log("No task is currently running.")
            return
        self.stop_event.set()
        self.log("Stop requested...")

    def add_to_cart(self) -> None:
        if not self.selected_csv:
            self.log("Select a list first.")
            return
        if not self.cookie_header:
            self.log("Load an Amazon cookie header in the Cookies menu.")
            return

        def worker() -> None:
            self.stop_event.clear()
            self.clear_status()
            self.log(f"Loading requests from {self.selected_csv}...")
            try:
                requests, _ = load_requests(self.selected_csv)
            except FileNotFoundError:
                self.log("CSV file not found.")
                return

            if not requests:
                self.log("No products found to add to cart.")
                return

            cookies = self._parse_cookie_header(self.cookie_header)
            if not cookies:
                self.log("Cookie header is invalid.")
                return

            client = AmazonCartClient(self.config.amazon, cookies, reporter=self._cart_report)
            added = 0
            failed = 0
            unknown = 0
            try:
                for item in requests:
                    if self.stop_event.is_set():
                        self.log("Cart run cancelled.")
                        return

                    cart_quantity = max(item.quantity, 1)
                    total_units = cart_quantity * max(item.items_quantity, 1)
                    self.log(f"Submitting {item.name} (cart qty {cart_quantity})")

                    try:
                        success = client.add_to_cart(item, cart_quantity)
                    except Exception as exc:  # pragma: no cover - network errors
                        failed += 1
                        self.log(f"Failed: {item.name} ({exc})")
                    else:
                        if success:
                            added += 1
                            self.log(f"Added: {item.name} ({total_units} units)")
                        else:
                            unknown += 1
                            self.log(f"Check response for {item.name}")

                    self._sleep_with_delay(self.cart_delay_range_ms)
            finally:
                client.close()

            self.log(f"Cart summary → added:{added} failed:{failed} review:{unknown}")

        self._start_task(worker)

    def _cart_report(self, message: str, style: str | None = None) -> None:
        prefix = style.upper() + " » " if style else "» "
        self.log(prefix + message)

    def paste_cookie_header(self) -> None:
        header = self._prompt("Paste Cookie header (empty to cancel): ")
        if header is None or not header.strip():
            self.log("Cookie header unchanged.")
            return
        self.cookie_header = header.strip()
        self.log("Cookie header stored.")

    def load_cookie_from_file(self) -> None:
        path_text = self._prompt("Cookie file path: ")
        if path_text is None or not path_text.strip():
            self.log("Cookie load cancelled.")
            return
        path = Path(path_text.strip()).expanduser()
        if not path.exists():
            self.log(f"Cookie file not found: {path}")
            return
        content = path.read_text(encoding="utf-8").strip()
        if not content:
            self.log("Cookie file was empty.")
            return
        self.cookie_header = content
        self.log(f"Loaded cookies from {path}")

    def clear_cookie_header(self) -> None:
        self.cookie_header = None
        self.log("Cleared stored cookie header.")


    def create_list(self) -> None:
        panel = _CreateListPanel(self)
        if not self._activate_panel(panel):
            return
        self.clear_status()
        panel.open()
        self.log("Use the bottom-right prompt to insert a wishlist link.")

    def delete_list(self) -> None:
        managed_lists = self._get_available_lists(include_default=False)
        if not managed_lists:
            message = "No managed lists found to delete."
            self.log(message)
            self._set_info_panel(message)
            return

        panel = _DeleteListPanel(self, managed_lists)
        if self.selected_csv:
            for idx, (_, path) in enumerate(managed_lists):
                if self._paths_equal(path, self.selected_csv):
                    panel.index = idx
                    break

        if not self._activate_panel(panel):
            return

        self.clear_status()
        panel.open()
        self.log("Review and confirm deletion in the right pane.")

    def _write_wishlist_csv(self, path: Path, items: Iterable[WishlistItem]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["name", "order_qty", "items_qty", "notes", "url"])
            for item in items:
                writer.writerow([item.name, item.requested, 1, item.note or "wishlist", item.url])

    def go_back(self) -> bool:
        if self.current_menu.parent is None:
            return False
        self.current_menu = self.current_menu.parent
        self._refresh_menu()
        return True

    def _refresh_menu(self) -> None:
        centered_menu = self._center_menu_text(self.current_menu.get_formatted_text())
        self.menu_control.text = centered_menu
        self.breadcrumb_control.text = self._format_breadcrumb()
        if self.app:
            self.app.invalidate()

    def _format_breadcrumb(self) -> str:
        return " > ".join(name.upper() for name in self.current_menu.breadcrumbs())

    def _center_menu_text(self, formatted_text: FormattedText) -> FormattedText:
        centered_segments: list[tuple[str, str]] = []
        for style, text in formatted_text:
            # splitlines keeps alignment consistent for multi-line entries
            for line in text.splitlines(keepends=True):
                if not line:
                    centered_segments.append((style, line))
                    continue
                newline = "\n" if line.endswith("\n") else ""
                content = line[:-1] if newline else line
                centered_line = self._center_line(content)
                centered_segments.append((style, centered_line + newline))
        return FormattedText(centered_segments)

    def _center_line(self, line: str) -> str:
        if not self.menu_width or len(line) >= self.menu_width:
            return line
        padding = self.menu_width - len(line)
        left = padding // 2
        right = padding - left
        return " " * left + line + " " * right

    def _prompt(self, message: str) -> str | None:
        def ask() -> str | None:
            result: list[str | None] = [None]
            error: list[BaseException] = []

            def worker() -> None:
                try:
                    with patch_stdout():
                        result[0] = self.prompt_session.prompt(message)
                except (KeyboardInterrupt, EOFError):
                    result[0] = None
                except BaseException as exc:  # pragma: no cover - interactive safeguard
                    error.append(exc)

            prompt_thread = threading.Thread(target=worker, daemon=True)
            prompt_thread.start()
            prompt_thread.join()
            if error:
                raise error[0]
            return result[0]

        app = get_app()
        if app:
            suspend = getattr(app, "suspend", None)
            if callable(suspend):
                with suspend():
                    return ask()
            runner = getattr(app, "run_in_terminal", None)
            if callable(runner):
                result_box: list[str | None] = [None]

                def callback() -> None:
                    result_box[0] = ask()

                runner(callback)
                return result_box[0]
        return ask()

    def _prompt_yes_no(self, message: str) -> bool:
        while True:
            response = self._prompt(message)
            if response is None:
                return False
            lowered = response.strip().lower()
            if lowered in {"yes", "y"}:
                return True
            if lowered in {"no", "n", ""}:
                return False
            self._set_info_panel(
                f"{message}\nPlease answer Yes or No."
            )

    def _get_available_lists(self, include_default: bool = True) -> list[tuple[str, Path]]:
        lists: list[tuple[str, Path]] = []
        for csv_path in sorted(self.lists_dir.glob("*.csv")):
            if not include_default and self._paths_equal(csv_path, self.default_list_path):
                continue
            lists.append((csv_path.name, csv_path))
        if include_default:
            default_candidate = self._default_link or self.default_list_path
            if default_candidate.exists() and all(
                not self._paths_equal(path, default_candidate) for _, path in lists
            ):
                lists.insert(0, (default_candidate.name, default_candidate))
        return lists

    def _format_path(self, path: Path | None) -> str:
        if path is None:
            return "(none)"
        try:
            return str(path.resolve().relative_to(Path.cwd()))
        except ValueError:
            return str(path.resolve())

    def _paths_equal(self, left: Path, right: Path) -> bool:
        return left.resolve() == right.resolve()

    def _ensure_csv_extension(self, filename: str) -> str:
        cleaned = filename.strip()
        if not cleaned:
            return "list.csv"
        if not cleaned.lower().endswith(".csv"):
            cleaned += ".csv"
        return cleaned

    def _slugify(self, value: str) -> str:
        normalized = value.lower().strip()
        cleaned_chars = [
            ch if ch.isalnum() or ch in {"-", "_"} else "-" for ch in normalized
        ]
        cleaned = "".join(cleaned_chars)
        while "--" in cleaned:
            cleaned = cleaned.replace("--", "-")
        cleaned = cleaned.strip("-_")
        return cleaned or "list"

    def _derive_list_name(self, wishlist_url: str) -> str | None:
        from urllib.parse import unquote, urlparse

        parsed = urlparse(wishlist_url)
        path = parsed.path.rstrip("/")
        if path:
            segment = path.split("/")[-1]
            if segment:
                decoded = unquote(segment).replace("-", " ").replace("_", " ").strip()
                if decoded:
                    return decoded.title()
        if parsed.netloc:
            return parsed.netloc
        return None

    def _deduplicate_path(self, path: Path) -> Path:
        if not path.exists():
            return path
        counter = 2
        stem = path.stem
        suffix = path.suffix
        while True:
            candidate = path.with_name(f"{stem}-{counter}{suffix}")
            if not candidate.exists():
                return candidate
            counter += 1

    def _parse_cookie_header(self, header: str) -> dict[str, str]:
        cookie = SimpleCookie()
        cookie.load(header)
        return {key: morsel.value for key, morsel in cookie.items()}

    def _sleep_with_delay(self, delay_range_ms: tuple[int, int]) -> None:
        low, high = delay_range_ms
        if high <= 0:
            return
        wait_ms = random.uniform(low, high)
        if wait_ms <= 0:
            return
        time.sleep(wait_ms / 1000.0)

    def _start_task(self, func: Callable[[], None]) -> bool:
        if self.active_task and self.active_task.is_alive():
            self.log("Another task is already running. Stop it first.")
            return False

        def runner() -> None:
            try:
                func()
            finally:
                self.active_task = None
                self.stop_event.clear()

        self.active_task = threading.Thread(target=runner, daemon=True)
        self.active_task.start()
        return True

    def exit_app(self) -> None:
        self.shutdown_animation.set()
        if self.app:
            self.app.exit()

    def run(self) -> None:
        self.animation_thread.start()
        self.app = Application(
            layout=Layout(self.container),
            key_bindings=self.bindings,
            style=self.style,
            full_screen=True,
        )
        try:
            self.app.run()
        finally:
            self.shutdown_animation.set()
            if self.animation_thread.is_alive():
                self.animation_thread.join(timeout=0.5)


def main() -> None:
    app = OrderlistTUI()
    app.run()


if __name__ == "__main__":
    main()
