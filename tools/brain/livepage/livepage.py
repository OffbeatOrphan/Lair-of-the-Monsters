#!/usr/bin/env python3
"""Live SSE server and standalone article builder for a Codename: Kaiju check.

Usage:
    python3 -I tools/brain/livepage/livepage.py serve <check folder> [--port 8492]
    python3 -I tools/brain/livepage/livepage.py article <check folder> <out.html>
"""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import signal
import sys
import threading
import time
import webbrowser
from typing import Any
from urllib.parse import urlsplit


PAGE_PATH = Path(__file__).resolve().parent / "page.html"
DATA_PLACEHOLDER = '<script id="livepage-data" type="application/json">null</script>'
POLL_INTERVAL_SECONDS = 0.1
HEARTBEAT_SECONDS = 15.0
# The server ends itself this long after the check's `end` line.
AFTER_END_SECONDS = 60.0
# A check that died without one, or never started: this long after the last news of it.
WITHOUT_END_SECONDS = 3600.0
LAST_BYTES = 64 * 1024  # enough of the file for its last line
HOST = "127.0.0.1"
_now = time.monotonic  # the clock of the server's own end


def escape_embedded_json(raw_json: str) -> str:
    """Escape <, U+2028 and U+2029 so embedded JSON is safe inside <script>."""
    return (
        raw_json.replace("<", "\\u003c")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def read_events(jsonl_path: Path) -> list[dict[str, Any]]:
    """Read all complete JSON objects from a live.jsonl file."""
    if not jsonl_path.exists():
        raise FileNotFoundError(f"live.jsonl not found at {jsonl_path}")
    events: list[dict[str, Any]] = []
    with jsonl_path.open("r", encoding="utf-8") as fh:
        for line_no, raw in enumerate(fh, start=1):
            stripped = raw.strip()
            if not stripped:
                continue
            try:
                events.append(json.loads(stripped))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON on line {line_no} of {jsonl_path}: {exc}") from exc
    return events


def last_type(jsonl_path: Path) -> str | None:
    """The type of the file's last line; None while that is not whole."""
    with jsonl_path.open("rb") as fh:
        fh.seek(max(0, fh.seek(0, 2) - LAST_BYTES))
        last = b""
        for last in fh:
            pass
    try:
        return json.loads(last).get("type") if last.endswith(b"\n") else None
    except (ValueError, AttributeError):
        return None


def build_article_html(
    check_folder: Path,
    page_path: Path = PAGE_PATH,
) -> str:
    """Build the single-file HTML article with live.jsonl embedded and escaped."""
    template = page_path.read_text(encoding="utf-8")
    if DATA_PLACEHOLDER not in template:
        raise RuntimeError(f"Placeholder {DATA_PLACEHOLDER!r} missing from {page_path}")
    events = read_events(check_folder / "live.jsonl")
    encoded = escape_embedded_json(json.dumps(events, ensure_ascii=False, separators=(",", ":")))
    replacement = f'<script id="livepage-data" type="application/json">{encoded}</script>'
    return template.replace(DATA_PLACEHOLDER, replacement, 1)


def write_article(check_folder: Path, out_html: Path, page_path: Path = PAGE_PATH) -> Path:
    """Write the standalone single-file HTML article to out_html."""
    html = build_article_html(check_folder, page_path=page_path)
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html, encoding="utf-8")
    return out_html


def _parse_last_event_id(raw: str | None) -> int:
    if not raw:
        return 0
    try:
        val = int(raw.strip())
    except ValueError:
        return 0
    return max(0, val)


class LivePageServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        check_folder: Path,
        port: int = 8492,
        page_path: Path = PAGE_PATH,
        poll_interval: float = POLL_INTERVAL_SECONDS,
    ) -> None:
        self.check_folder = check_folder
        self.jsonl_path = check_folder / "live.jsonl"
        self.page_path = page_path
        self.poll_interval = poll_interval
        self.stop_event = threading.Event()
        self._seen: tuple[int, int, int] | None = None  # as last looked at: which folder, and live.jsonl's size
        self._ended = False
        self._news_at = _now()
        super().__init__((HOST, port), LivePageHandler)

    def service_actions(self) -> None:
        """Called by serve_forever between requests: ends the server once its check is over or gives no more news."""
        try:
            folder = self.check_folder.stat()
            # A new check's folder is there for a while before its file. That is news too, and no end.
            size = self.jsonl_path.stat().st_size if self.jsonl_path.exists() else -1
            look = (folder.st_dev, folder.st_ino, size)
            if look != self._seen:
                self._ended = size >= 0 and last_type(self.jsonl_path) == "end"
                self._seen = look
                self._news_at = _now()
        except OSError:
            pass  # no folder yet, or its link is being moved
        wait = AFTER_END_SECONDS if self._ended else WITHOUT_END_SECONDS
        if _now() - self._news_at >= wait and not self.stop_event.is_set():
            self.stop_event.set()
            # Not from here: shutdown waits for serve_forever, which waits for this.
            threading.Thread(target=self.shutdown, daemon=True).start()

    def shutdown(self) -> None:
        self.stop_event.set()
        super().shutdown()


class LivePageHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: LivePageServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path

        if path == "/":
            self._serve_page()
            return
        if path == "/events":
            self._serve_events()
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        body = b"Not found\n"
        self.send_response(404)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_page(self) -> None:
        body = self.server.page_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_events(self) -> None:
        self.close_connection = True
        last_id = _parse_last_event_id(self.headers.get("Last-Event-ID"))

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        try:
            self.wfile.write(b"retry: 400\n: connected\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

        jsonl_path = self.server.jsonl_path
        poll_interval = self.server.poll_interval
        stop_event = self.server.stop_event

        offset = 0
        line_number = 0
        last_activity = time.monotonic()

        while not stop_event.is_set():
            sent_any = False
            if jsonl_path.exists():
                try:
                    with jsonl_path.open("rb") as fh:
                        fh.seek(offset)
                        while not stop_event.is_set():
                            raw = fh.readline()
                            if not raw:
                                break
                            if not raw.endswith(b"\n"):
                                # Incomplete line still being written; retry on next poll.
                                break
                            offset = fh.tell()
                            text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                            if not text:
                                continue
                            line_number += 1
                            if line_number <= last_id:
                                continue
                            frame = f"id: {line_number}\ndata: {text}\n\n".encode("utf-8")
                            self.wfile.write(frame)
                            self.wfile.flush()
                            sent_any = True
                            last_activity = time.monotonic()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return

            if not sent_any:
                now = time.monotonic()
                if now - last_activity >= HEARTBEAT_SECONDS:
                    try:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        last_activity = now
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        return
                stop_event.wait(poll_interval)


def run_serve(check_folder: Path, port: int = 8492, open_browser: bool = False) -> int:
    server = LivePageServer(check_folder=check_folder, port=port)
    actual_port = server.server_address[1]

    def _handle_signal(_signum: int, _frame: Any) -> None:
        server.stop_event.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    url = f"http://{HOST}:{actual_port}/"
    print(url, flush=True)
    if open_browser:
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.stop_event.set()
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve or export the live page of a check")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Serve the live page over 127.0.0.1 with SSE")
    p_serve.add_argument("folder", type=Path, help="Check folder holding live.jsonl")
    p_serve.add_argument("--port", type=int, default=8492, help="Local port (default: 8492)")
    p_serve.add_argument("--open", dest="open_browser", action="store_true", help="Open the live page in the default browser")

    p_article = sub.add_parser("article", help="Build a standalone single-file HTML article")
    p_article.add_argument("folder", type=Path, help="Check folder holding live.jsonl")
    p_article.add_argument("out_html", type=Path, help="Output HTML file path")

    args = parser.parse_args(argv)
    if args.command == "serve":
        return run_serve(args.folder, port=args.port, open_browser=args.open_browser)
    if args.command == "article":
        write_article(args.folder, args.out_html)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
