#!/usr/bin/env python3
"""Build data/corpus.jsonl from the Sefaria export bucket.

One row per verse / mishnah / mitzvah, with Hebrew and English text and the
license of each version used. Only versions whose `license` field is in
ALLOWED_LICENSES are used; a source with no allowed version is skipped and
reported.

Usage:  python3 scripts/build_corpus.py
Downloads are cached in data/raw/, so reruns are offline.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "corpus.jsonl"
ATTRIBUTION = ROOT / "data" / "ATTRIBUTION.md"

BUCKET = "https://storage.googleapis.com/sefaria-export/json/"
BOOKS_INDEX = "https://raw.githubusercontent.com/Sefaria/Sefaria-Export/master/books.json"

# Sefaria: treat anything unlabelled as CC-BY-NC, so it is excluded here.
ALLOWED_LICENSES = {"Public Domain", "CC0", "CC-BY", "CC-BY-SA"}

TANAKH_SECTIONS = ("Torah", "Prophets", "Writings")

# Version preference, best first. The first one with an allowed license wins.
TANAKH_HE = ["Tanach with Nikkud", "Tanach with Text Only"]
TANAKH_EN = [
    "The Holy Scriptures A New Translation JPS 1917",
    "Modernized Tanakh - Based on JPS 1917, Edited by Adam Cohn",
]

# Non-Tanakh sources: (kind, title, bucket directory, he versions, en versions,
# number of leading Hebrew segments to keep, or None for all)
EXTRA_SOURCES = [
    (
        "mishnah",
        "Pirkei Avot",
        "Mishnah/Seder Nezikin/Pirkei Avot",
        ["Mishnah, ed. Romm, Vilna 1913"],
        ["Mishnah Yomit by Dr. Joshua Kulp", "Sefaria Community Translation"],
        None,
    ),
    (
        "mitzvah",
        "Mishneh Torah, Positive Mitzvot",
        "Halakhah/Mishneh Torah/Introduction/Mishneh Torah, Positive Mitzvot",
        ["Wikisource Mishneh Torah"],
        ["Mishnah Torah, Yod ha-hazakah, trans. by Simon Glazer, 1927"],
        None,
    ),
    (
        "mitzvah",
        "Mishneh Torah, Negative Mitzvot",
        "Halakhah/Mishneh Torah/Introduction/Mishneh Torah, Negative Mitzvot",
        ["Wikisource Mishneh Torah"],
        ["Mishnah Torah, Yod ha-hazakah, trans. by Simon Glazer, 1927"],
        365,  # the Hebrew edition appends a five-paragraph epilogue after mitzvah 365
    ),
]


def fetch_json(url: str):
    """Download a JSON file, caching it under data/raw/."""
    RAW.mkdir(parents=True, exist_ok=True)
    cache = RAW / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".json")
    if not cache.exists():
        try:
            with urllib.request.urlopen(url, timeout=60) as resp:
                cache.write_bytes(resp.read())
        except Exception as exc:  # 404 for a missing version is expected
            print(f"  could not fetch {urllib.parse.unquote(url)}: {exc}", file=sys.stderr)
            return None
    return json.loads(cache.read_text(encoding="utf-8"))


def version_url(directory: str, language: str, version: str) -> str:
    return BUCKET + urllib.parse.quote(f"{directory}/{language}/{version}.json")


def pick_version(directory: str, language: str, versions: list[str]):
    """Return (version_title, license, text) for the first allowed version."""
    for version in versions:
        data = fetch_json(version_url(directory, language, version))
        if data is None:
            continue
        lic = data.get("license")
        if lic not in ALLOWED_LICENSES:
            print(f"  skipped {version!r}: license {lic!r}", file=sys.stderr)
            continue
        return version, lic, data["text"]
    return None


FOOTNOTE = re.compile(r'<sup[^>]*>.*?</sup>|<i class="footnote">.*?</i>', re.S)
TAG = re.compile(r"<[^>]+>")
SPACE = re.compile(r"\s+")


def clean(text) -> str:
    if not isinstance(text, str):
        return ""
    text = FOOTNOTE.sub("", text)
    text = TAG.sub("", text)
    text = html.unescape(text)
    return SPACE.sub(" ", text).strip()


def flatten(text, prefix=()):
    """Yield (address tuple, string) for every leaf of a nested text array."""
    if isinstance(text, list):
        for i, item in enumerate(text, start=1):
            yield from flatten(item, prefix + (i,))
    else:
        yield prefix, clean(text)


def build_rows(kind: str, title: str, directory: str, he_versions, en_versions, notes, he_keep=None):
    he = pick_version(directory, "Hebrew", he_versions)
    en = pick_version(directory, "English", en_versions)
    if he is None and en is None:
        notes.append(f"{title}: no version with an allowed license, skipped")
        return []
    he_map = dict(flatten(he[2][:he_keep] if he_keep else he[2])) if he else {}
    en_map = dict(flatten(en[2])) if en else {}

    # Hebrew and English editions sometimes divide a text differently. When
    # the counts differ, rows cannot be paired safely, so keep English only
    # (English is what the reranker reads).
    if he and en and len(he_map) != len(en_map):
        notes.append(
            f"{title}: Hebrew has {len(he_map)} segments, English {len(en_map)}; "
            "Hebrew left empty for this source"
        )
        he, he_map = None, {}

    rows = []
    for address in sorted(set(he_map) | set(en_map)):
        he_text, en_text = he_map.get(address, ""), en_map.get(address, "")
        if not he_text and not en_text:
            continue
        rows.append(
            {
                "id": f"{title}|{':'.join(map(str, address))}",
                "kind": kind,
                "ref": f"{title} {':'.join(map(str, address))}",
                "he": he_text,
                "en": en_text,
                "he_version": he[0] if he and he_text else None,
                "he_license": he[1] if he and he_text else None,
                "en_version": en[0] if en and en_text else None,
                "en_license": en[1] if en and en_text else None,
            }
        )
    return rows


def tanakh_books():
    index = fetch_json(BOOKS_INDEX)
    books = index["books"] if isinstance(index, dict) else index
    seen = {}
    for book in books:
        cats = book.get("categories", [])
        if len(cats) == 2 and cats[0] == "Tanakh" and cats[1] in TANAKH_SECTIONS:
            seen.setdefault(book["title"], cats[1])
    order = {section: i for i, section in enumerate(TANAKH_SECTIONS)}
    return sorted(seen.items(), key=lambda kv: order[kv[1]])


def main() -> int:
    notes: list[str] = []
    rows: list[dict] = []

    books = tanakh_books()
    print(f"Tanakh books found in index: {len(books)}")
    for title, section in books:
        rows += build_rows("verse", title, f"Tanakh/{section}/{title}", TANAKH_HE, TANAKH_EN, notes)

    for kind, title, directory, he_versions, en_versions, he_keep in EXTRA_SOURCES:
        rows += build_rows(kind, title, directory, he_versions, en_versions, notes, he_keep)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    used = Counter()
    for row in rows:
        for lang in ("he", "en"):
            if row[f"{lang}_version"]:
                used[(row[f"{lang}_version"], row[f"{lang}_license"])] += 1
    lines = [
        "# Text attribution",
        "",
        "Texts come from the Sefaria export (https://github.com/Sefaria/Sefaria-Export).",
        "This project is not affiliated with or endorsed by Sefaria.",
        "",
        "| Version | License | Segments |",
        "|---|---|---|",
    ]
    lines += [f"| {v} | {lic} | {n} |" for (v, lic), n in sorted(used.items())]
    ATTRIBUTION.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"Wrote {len(rows)} rows to {OUT.relative_to(ROOT)}")
    for kind, n in Counter(r["kind"] for r in rows).items():
        print(f"  {kind}: {n}")
    print(f"  missing Hebrew: {sum(not r['he'] for r in rows)}")
    print(f"  missing English: {sum(not r['en'] for r in rows)}")
    for note in notes:
        print(f"NOTE {note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
