
from textual.app import App, ComposeResult
from textual.containers import Container
from textual.widgets import Header, Footer, Button, TabbedContent, TabPane, Log, ProgressBar
from textual import work

from orderlist.screens import AddCookiesScreen, SelectListScreen, ActionsScreen
from orderlist.core import load_requests, scrape_requests
from orderlist.config import load_config

import glob
from pathlib import Path
import threading

class OrderlistTUI(App):
    """A Textual app to manage order lists."""

    BINDINGS = [("d", "toggle_dark", "Toggle dark mode")]

    def __init__(self) -> None:
        super().__init__()
        self.selected_list: str | None = None
        self.stop_event = threading.Event()

    def compose(self) -> ComposeResult:
        """Create child widgets for the app."""
        yield Header()
        with TabbedContent(initial="lists"):
            with TabPane("Lists", id="lists"):
                yield Button("Select a list", id="select_list")
            with TabPane("Tasks", id="tasks"):
                yield Button("Stop", variant="error", id="stop_task")
                yield ProgressBar(id="progress_bar", total=100, show_eta=True)
                yield Log(id="task_log")
            with TabPane("Settings", id="settings"):
                yield Button("Add Cookies", id="add_cookies")
        yield Footer()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "add_cookies":
            self.push_screen(AddCookiesScreen(), self.on_add_cookies_finished)
        elif event.button.id == "select_list":
            csv_files = [f for f in glob.glob("*.csv")]
            self.push_screen(SelectListScreen(csv_files), self.on_select_list_finished)
        elif event.button.id == "stop_task":
            self.stop_event.set()

    def on_add_cookies_finished(self, cookie_header: str | None) -> None:
        if cookie_header:
            log = self.query_one(Log)
            log.write(cookie_header)

    def on_select_list_finished(self, list_name: str | None) -> None:
        if list_name:
            self.selected_list = list_name
            self.push_screen(ActionsScreen(), self.on_action_selected)

    def on_action_selected(self, action: str | None) -> None:
        if action == "fetch_prices":
            self.stop_event.clear()
            self.fetch_prices()

    def update_progress(self, current: int, total: int) -> None:
        progress_bar = self.query_one(ProgressBar)
        progress_bar.total = total
        progress_bar.progress = current + 1

    @work(thread=True)
    def fetch_prices(self) -> None:
        log = self.query_one(Log)
        log.write(f"Fetching prices for {self.selected_list}...")
        config = load_config()
        requests, _ = load_requests(Path(self.selected_list))
        quotes = scrape_requests(
            requests,
            config.amazon,
            (500, 500),
            progress_callback=self.update_progress,
            stop_event=self.stop_event,
        )
        if self.stop_event.is_set():
            log.write("Task stopped by user.")
        else:
            log.write(f"Found {len(quotes)} quotes.")

    def action_toggle_dark(self) -> None:
        """An action to toggle dark mode."""
        self.dark = not self.dark


def main():
    app = OrderlistTUI()
    app.run()


if __name__ == "__main__":
    main()
