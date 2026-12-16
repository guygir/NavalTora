#!/usr/bin/env python3
"""Local web app: serves web/index.html, its sounds (web/sfx) and one JSON endpoint.

  POST /api/excuse   {"deed": "..."}  ->  {"results": [...], "fallback": bool}

The TypeSafe key stays in this process (TYPESAFE_API_KEY); the page never
sees it. Binds to 127.0.0.1 only. The hosted site (navaltora.vercel.app) does not run this server:
there api/excuse.py answers the same endpoint through handle_excuse() below.

Answers are cached by deed, shared between all visitors. Two daily limits
guard the Jev bill: DAILY_LIMIT questions per visitor (10 on the hosted site,
off here unless set) and DAILY_TOTAL paid lookups for the whole site. An
answer served from the cache carries "cached": true.

Usage:  python3 scripts/server.py [port]      (default 8613)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from excuse import choose_ruling, pick  # noqa: E402
from store import open_store  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MAX_DEED_CHARS = 300
RESULTS = 3
CACHE_SECONDS = 30 * 24 * 3600
DAY_SECONDS = 48 * 3600  # a day's counters outlive the day, then expire by themselves

BOOKS_HE = {
    "Genesis": "בראשית", "Exodus": "שמות", "Leviticus": "ויקרא", "Numbers": "במדבר",
    "Deuteronomy": "דברים", "Judges": "שופטים", "I Samuel": "שמואל א", "II Samuel": "שמואל ב",
    "I Kings": "מלכים א", "II Kings": "מלכים ב", "Job": "איוב", "Isaiah": "ישעיהו", "Jonah": "יונה",
    "Habakkuk": "חבקוק", "Psalms": "תהילים", "Proverbs": "משלי", "Song of Songs": "שיר השירים",
    "Ecclesiastes": "קהלת", "Nehemiah": "נחמיה", "Pirkei Avot": "אבות",
    "Sukkah": "סוכה", "Bava Kamma": "בבא קמא", "Bava Metzia": "בבא מציעא",
    "Bava Batra": "בבא בתרא", "Eruvin": "עירובין", "Yevamot": "יבמות",
    "Sanhedrin": "סנהדרין", "Kiddushin": "קידושין", "Berakhot": "ברכות", "Yoma": "יומא",
    "Taanit": "תענית", "Megillah": "מגילה", "Pesachim": "פסחים",
}


def gematria(n: int) -> str:
    """Hebrew numeral for 1..499, with the usual forms for 15 and 16."""
    out = ""
    for value, letter in ((400, "ת"), (300, "ש"), (200, "ר"), (100, "ק")):
        while n >= value:
            out, n = out + letter, n - value
    if n in (15, 16):
        return out + ("טו" if n == 15 else "טז")
    tens = ["", "י", "כ", "ל", "מ", "נ", "ס", "ע", "פ", "צ"]
    ones = ["", "א", "ב", "ג", "ד", "ה", "ו", "ז", "ח", "ט"]
    return out + tens[n // 10] + ones[n % 10]


def label_he(entry: dict) -> str:
    if entry.get("label_he"):
        return entry["label_he"]
    book, _, where = entry["ref"].rpartition(" ")
    name = BOOKS_HE.get(book, book)
    daf = re.fullmatch(r"(\d+)([ab])", where)
    if daf:  # Talmud page
        return f"{name} {gematria(int(daf[1]))} ע״{'א' if daf[2] == 'a' else 'ב'}"
    chapter, _, verse = where.partition(":")
    return f"{name} {gematria(int(chapter))}, {gematria(int(verse))}"


def source_url(entry: dict) -> str:
    book, _, where = entry["ref"].rpartition(" ")
    return "https://www.sefaria.org/" + quote(book.replace(" ", "_") + "." + where.replace(":", "."))


def build_answer(deed: str, entries: list[dict]) -> dict:
    picks, fallback, _ = pick(deed, entries)
    picks = picks[:RESULTS]
    with ThreadPoolExecutor(max_workers=len(picks)) as pool:
        rulings = list(pool.map(lambda entry: choose_ruling(deed, entry)[0], picks))
    results = [
        {
            "label": label_he(entry),
            "quote": entry["quote_he"],
            "meaning": entry["meaning_he"],
            "ruling": ruling,
            "url": source_url(entry),
        }
        for entry, ruling in zip(picks, rulings)
    ]
    return {"results": results, "fallback": fallback}


def load_data() -> tuple[list[dict], str]:
    """The entries, and a tag that changes whenever they or the questions change.

    The tag is part of every cache key, so editing either one retires old answers.
    """
    raw = (ROOT / "data" / "excuses.json").read_bytes()
    wording = (ROOT / "scripts" / "questions.py").read_bytes()
    return json.loads(raw), hashlib.sha256(raw + wording).hexdigest()[:10]


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def handle_excuse(
    body: bytes, visitor: str, entries: list[dict], tag: str, store, daily_limit: int, daily_total: int
) -> tuple[int, dict]:
    """One POST /api/excuse, from raw body to (status, JSON payload).

    daily_limit: questions one visitor may ask per day, cached or not (0 = no limit).
    daily_total: paid Jev lookups the whole site may make per day (0 = no limit).
    """
    try:
        deed = str(json.loads(body).get("deed", "")).strip()
    except (ValueError, AttributeError):
        return 400, {"error": "bad_request"}
    if not deed:
        return 400, {"error": "empty"}
    if len(deed) > MAX_DEED_CHARS:
        return 413, {"error": "too_long"}
    try:
        day = datetime.now(ZoneInfo("Asia/Jerusalem")).strftime("%Y%m%d")
        if daily_limit and store.incr(f"cap:{day}:{_digest(visitor)}", DAY_SECONDS) > daily_limit:
            return 429, {"error": "limit"}
        same = " ".join(unicodedata.normalize("NFC", deed).casefold().split()).strip(".!?…")
        key = f"ans:{tag}:{_digest(same)}"
        cached = store.get(key)
        if cached:
            return 200, {**json.loads(cached), "cached": True}
        if daily_total and store.incr(f"all:{day}", DAY_SECONDS) > daily_total:
            return 429, {"error": "closed"}
        answer = build_answer(deed, entries)
        store.set(key, json.dumps(answer, ensure_ascii=False), CACHE_SECONDS)
        return 200, answer
    except Exception as exc:  # a failed Jev or store call is an error, never an answer
        print(f"upstream error: {exc!r}", file=sys.stderr)
        return 502, {"error": "upstream"}


class Handler(BaseHTTPRequestHandler):
    entries: list[dict] = []
    tag = ""
    store = None

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?")[0] in ("/", "/index.html"):
            self._send(200, (ROOT / "web" / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif (sound := re.fullmatch(r"/sfx/([a-z]+\.mp3)", self.path.split("?")[0])) and (
            ROOT / "web" / "sfx" / sound[1]
        ).is_file():
            self._send(200, (ROOT / "web" / "sfx" / sound[1]).read_bytes(), "audio/mpeg")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/api/excuse":
            return self._send(404, b"not found", "text/plain")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._json(400, {"error": "bad_request"})
        if length > 4096:
            return self._json(413, {"error": "too_long"})
        self._json(
            *handle_excuse(
                self.rfile.read(length),
                self.client_address[0],
                self.entries,
                self.tag,
                self.store,
                int(os.environ.get("DAILY_LIMIT", "0")),
                int(os.environ.get("DAILY_TOTAL", "0")),
            )
        )

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def main() -> int:
    if not os.environ.get("TYPESAFE_API_KEY"):
        sys.exit("TYPESAFE_API_KEY is not set.")
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8613
    Handler.entries, Handler.tag = load_data()
    Handler.store = open_store()
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Serving on http://localhost:{port}  ({len(Handler.entries)} entries)")
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
