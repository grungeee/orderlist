
from textual.app import ComposeResult
from textual.screen import ModalScreen
from textual.containers import Grid
from textual.widgets import Button, Static, TextArea, DataTable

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

class SelectListScreen(ModalScreen):
    """A screen to select a list."""

    def __init__(self, lists: list[str]) -> None:
        super().__init__()
        self.lists = lists

    def compose(self) -> ComposeResult:
        yield Grid(
            Static("Select a list:", classes="select-list-title"),
            DataTable(
                id="select_list_table",
            ),
            Button("Cancel", variant="default", id="cancel_select_list"),
            id="select-list-grid",
        )

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("File Name")
        table.add_rows([[l] for l in self.lists])

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.dismiss(event.row_key.value)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel_select_list":
            self.dismiss(None)

class ActionsScreen(ModalScreen):
    """A screen to select an action."""

    def compose(self) -> ComposeResult:
        yield Grid(
            Static("Select an action:", classes="select-action-title"),
            Button("Fetch prices", variant="primary", id="fetch_prices"),
            Button("Add to cart", variant="primary", id="add_to_cart"),
            Button("Cancel", variant="default", id="cancel_select_action"),
            id="select-action-grid",
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "fetch_prices":
            self.dismiss("fetch_prices")
        elif event.button.id == "add_to_cart":
            self.dismiss("add_to_cart")
        else:
            self.dismiss(None)

