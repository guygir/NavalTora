#!/usr/bin/env python3
"""Try one deed end to end, the brute-force way: ask Jev about every source
in a slice of the corpus (no embedding shortlist yet) and print the best.

Usage:  python3 scripts/try_deed.py "I told my boss I was sick and went to the beach"

Slice: the 613 mitzvot, Pirkei Avot, Proverbs and Ecclesiastes (about 1,860
sources, roughly 2 US cents per deed). Needs TYPESAFE_API_KEY.
"""
from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from questions import MODEL, RERANK_QUESTIONS  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BOOKS = ("Proverbs ", "Ecclesiastes ")
QUESTIONS = {k: RERANK_QUESTIONS[k] for k in ("same_activity", "usable_excuse")}


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    if not os.environ.get("TYPESAFE_API_KEY"):
        sys.exit("TYPESAFE_API_KEY is not set.")
    deed = sys.argv[1]

    rows = []
    with (ROOT / "data" / "corpus.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            if row["kind"] in ("mitzvah", "mishnah") or row["ref"].startswith(BOOKS):
                rows.append(row)

    from typesafe_sdk import TypeSafeClient

    client = TypeSafeClient()
    tokens = 0

    def ask(row):
        response = client.system_one({"deed": deed, "source": row["en"]}, QUESTIONS, model=MODEL)
        return row, {k: a.noul for k, a in response.answers.items()}, response.usage.input_tokens or 0

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(ask, rows))
    tokens = sum(t for *_, t in results)

    results.sort(key=lambda r: -r[1]["same_activity"])
    print(f"Deed: {deed}")
    print(f"{len(rows)} sources scored, {tokens} tokens, about ${tokens * 0.042 / 1e6:.3f}\n")
    for row, answers, _ in results[:8]:
        print(f"{answers['same_activity']:.2f} same activity, {answers['usable_excuse']:.2f} excuse | {row['ref']}")
        if row["he"]:
            print(f"    {row['he']}")
        print(f"    {row['en']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
