"""The hosted site's only server code: POST /api/excuse, run by Vercel.

Same logic as the local server (scripts/server.py, handle_excuse). Needs
TYPESAFE_API_KEY and a connected Upstash Redis database in the project's
environment. Without the database it refuses to answer, because nothing would
then limit the Jev bill.
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from server import handle_excuse, load_data  # noqa: E402
from store import open_store  # noqa: E402

ENTRIES, TAG = load_data()
DAILY_LIMIT = int(os.environ.get("DAILY_LIMIT", "10"))
DAILY_TOTAL = int(os.environ.get("DAILY_TOTAL", "1000"))


class handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 4096:
                status, payload = 413, {"error": "too_long"}
            else:
                # Vercel sets these two itself, so a visitor cannot forge them.
                visitor = (
                    self.headers.get("x-real-ip")
                    or (self.headers.get("x-forwarded-for") or "").split(",")[0].strip()
                    or self.client_address[0]
                )
                status, payload = handle_excuse(
                    self.rfile.read(length), visitor, ENTRIES, TAG,
                    open_store(require_remote=True), DAILY_LIMIT, DAILY_TOTAL,
                )
        except Exception as exc:
            print(f"refused: {exc!r}", file=sys.stderr)
            status, payload = 503, {"error": "upstream"}
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
