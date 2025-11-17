"""Alternate TUI layout with a larger form pane for confirmations."""

from __future__ import annotations

from orderlist.tui_v2 import OrderlistTUI


class OrderlistTUIV3(OrderlistTUI):
    """Orderlist TUI variant that allocates more space to the info pane."""

    def __init__(self) -> None:
        # Allocate roughly half the terminal height to the menu/info area so
        # confirmations and forms always have room to render.
        super().__init__(bottom_ratio=0.5)


def main() -> None:
    app = OrderlistTUIV3()
    app.run()


if __name__ == "__main__":
    main()
