import types

import pytest


pytest.importorskip("prompt_toolkit")


import orderlist.tui_v2 as tui_module
from orderlist.tui_v2 import OrderlistTUI
from orderlist.wishlist import WishlistItem
from orderlist.wishlist_summary import WishlistSummary


def test_create_list_enter_starts_fetch(monkeypatch, tmp_path):
    ui = OrderlistTUI()
    ui.lists_dir = tmp_path / "lists"
    ui.lists_dir.mkdir()
    ui.default_list_path = tmp_path / "parts.csv"
    ui._default_link = None

    summary = WishlistSummary(
        list_name="Debug List",
        display_name="Debug List",
        item_count=2,
        items=[
            WishlistItem("Flux Capacitor", "https://example.com/flux", 2, "urgent"),
            WishlistItem("Spare Bolt", "https://example.com/bolt", 1),
        ],
    )

    captured: dict[str, str] = {}

    def fake_summary(url, config):
        captured["url"] = url
        return summary

    monkeypatch.setattr(tui_module, "summarize_wishlist", fake_summary)

    def run_immediately(self, func):
        func()
        return True

    ui._start_task = types.MethodType(run_immediately, ui)

    ui.create_list()
    panel = ui.form_panel
    assert panel is not None

    panel.handle_input("text", "https://example.com/list")
    panel.handle_input("enter")

    assert captured["url"] == "https://example.com/list"
    assert ui.form_panel is None
    created_files = list(ui.lists_dir.glob("*.csv"))
    assert len(created_files) == 1
    assert ui.selected_csv == created_files[0]


def test_custom_bottom_ratio_increases_layout():
    ui = OrderlistTUI(bottom_ratio=0.5)
    assert ui.bottom_ratio == 0.5


def test_create_list_full_flow_logged(monkeypatch, tmp_path):
    """Logs each stage so failures can be diagnosed when Enter appears to do nothing."""
    ui = OrderlistTUI()
    ui.lists_dir = tmp_path / "lists"
    ui.lists_dir.mkdir()
    ui.default_list_path = tmp_path / "parts.csv"
    ui._default_link = None

    logs: list[str] = []
    info_updates: list[str] = []

    original_log = ui.log

    def debug_log(self, message: str, *, replace: bool = False) -> None:
        logs.append(message)
        print(f"[LOG] {message}")
        original_log(message, replace=replace)

    ui.log = types.MethodType(debug_log, ui)

    original_info = ui._set_info_panel

    def debug_info(self, text: str) -> None:
        info_updates.append(text)
        print("[INFO PANEL]")
        print(text)
        print("[END INFO]")
        original_info(text)

    ui._set_info_panel = types.MethodType(debug_info, ui)

    def instant_task(self, func):
        print("[TASK] running synchronously")
        func()
        return True

    ui._start_task = types.MethodType(instant_task, ui)

    summary = WishlistSummary(
        list_name="Debug List",
        display_name="Debug List",
        item_count=2,
        items=[
            WishlistItem("Flux Capacitor", "https://example.com/flux", 2, "urgent"),
            WishlistItem("Spare Bolt", "https://example.com/bolt", 1),
        ],
    )

    def fake_summary(url, config):
        print(f"[FETCH] requested url={url}")
        return summary

    monkeypatch.setattr(tui_module, "summarize_wishlist", fake_summary)

    ui.create_list()
    panel = ui.form_panel
    assert panel is not None

    panel.handle_input("text", "https://example.com/list")
    panel.handle_input("enter")

    assert ui.form_panel is None
    created_files = list(ui.lists_dir.glob("*.csv"))
    assert len(created_files) == 1
    assert ui.selected_csv == created_files[0]

    assert any("Fetching wishlist" in entry for entry in logs)
    assert any("Created empty list" in entry for entry in logs)
    assert any("Debug List" in text for text in info_updates)
