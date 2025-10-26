#!/usr/bin/env python3
"""Minimal local webhook receiver for ILR orderlist events.

Usage:
    python scripts/webhook_receiver.py --port 8000 --path /hooks/orderlist
Then set EVENT_WEBHOOK_URL=http://localhost:8000/hooks/orderlist
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Tuple


class ReceiverHandler(BaseHTTPRequestHandler):
    """Simple handler that logs JSON payloads."""

    server_version = "OrderlistWebhookReceiver/0.1"

    def do_POST(self) -> None:  # noqa: N802 (http.server naming)
        content_length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(content_length) if content_length > 0 else b"{}"

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError:
            payload = {"raw": raw_body.decode("utf-8", errors="replace")}

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"status": "received"}')

        print("--- Webhook Received ---")
        print(json.dumps({"path": self.path, "payload": payload}, indent=2))
        print("------------------------")

    def log_message(self, format: str, *args: Tuple[object, ...]) -> None:  # noqa: A003
        """Suppress default logging; handled in do_POST."""
        return


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a local server to capture webhook events.")
    parser.add_argument("--host", default="0.0.0.0", help="Host interface to bind.")
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on.")
    parser.add_argument(
        "--path",
        default="/hooks/orderlist",
        help="Expected path; requests to other paths return 404.",
    )
    args = parser.parse_args()

    handler = _build_handler(args.path)
    server = HTTPServer((args.host, args.port), handler)

    print(f"Listening on http://{args.host}:{args.port}{args.path}")
    print("Press Ctrl+C to stop.")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Shutting down server.")
    finally:
        server.server_close()


def _build_handler(expected_path: str):
    class CustomHandler(ReceiverHandler):
        def do_POST(self) -> None:  # noqa: N802
            if self.path != expected_path:
                self.send_error(404, "Not Found")
                return
            super().do_POST()

    return CustomHandler


if __name__ == "__main__":
    main()
