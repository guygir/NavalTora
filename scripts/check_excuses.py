#!/usr/bin/env python3
"""Check data/excuses.json against the corpus.

For every entry that is not a principle, the ref must exist in
data/corpus.jsonl and quote_he must appear in that row's Hebrew text
(compared without vowel points and punctuation). Talmudic principles are not
in the corpus; they were checked by hand against Sefaria's Talmud text on
2026-12-09 and are only listed here, so recheck any principle you edit.

Usage:  python3 scripts/check_excuses.py
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIRED = ("ref", "quote_he", "meaning_he", "excuses_en", "ruling_he")


def bare(text: str) -> str:
    """Strip vowel points, cantillation and punctuation; keep letters only."""
    text = re.sub(r"\[[^\]]*\]", " ", text)  # qere notes in the Tanakh text
    text = text.replace("־", " ")  # maqaf joins words
    text = re.sub(r"[֑-ׇ]", "", text)
    text = re.sub(r"[^א-ת ]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def main() -> int:
    entries = json.loads((ROOT / "data" / "excuses.json").read_text(encoding="utf-8"))
    wanted = {e["ref"] for e in entries if not e.get("principle")}
    corpus = {}
    with (ROOT / "data" / "corpus.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            if row["ref"] in wanted:
                corpus[row["ref"]] = row["he"]

    problems, unverified = [], []
    seen = set()
    for entry in entries:
        ref = entry.get("ref", "?")
        missing = [k for k in REQUIRED if not entry.get(k)]
        if missing:
            problems.append(f"{ref}: missing fields {missing}")
        if bool(entry.get("specific_case_en")) != bool(entry.get("ruling_generic_he")):
            problems.append(f"{ref}: specific_case_en and ruling_generic_he must come together")
        if ref in seen:
            problems.append(f"{ref}: duplicate")
        seen.add(ref)
        if entry.get("principle"):
            unverified.append(ref)
        elif ref not in corpus:
            problems.append(f"{ref}: not in corpus")
        elif bare(entry["quote_he"]) not in bare(corpus[ref]):
            problems.append(f"{ref}: quote not found in verse.\n    quote: {bare(entry['quote_he'])}\n    verse: {bare(corpus[ref])}")

    print(f"{len(entries)} entries, {len(entries) - len(unverified)} checked against the corpus")
    print(f"{len(unverified)} principles not checked by this script: {', '.join(unverified)}")
    for problem in problems:
        print("PROBLEM", problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
