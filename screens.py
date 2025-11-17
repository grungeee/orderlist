
from textual.app import ComposeResult
from textual.screen import ModalScreen
from textual.containers import Grid
from textual.widgets import Button, Static, TextArea

class AddCookiesScreen(ModalScreen):
    """A screen to add cookies."""

    def compose(self) -> ComposeResult:
        yield Grid(
            Static("Paste your cookie header here:", classes="add-cookies-title"),
            TextArea(id="cookie_header_input", classes="add-cookies-input"),
            Button("Save", variant="primary", id="save_cookies"),
            Button("Cancel", variant="default", id="cancel_add_cookies"),
            id="add-cookies-grid",
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save_cookies":
            cookie_header = self.query_one("#cookie_header_input").text
            self.dismiss(cookie_header)
        else:
            self.dismiss(None)
