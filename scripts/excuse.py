#!/usr/bin/env python3
"""End to end: a deed in, a source and a mock ruling out.

Two steps. First Jev scores the deed against the "situations" of every entry
in data/excuses.json (one question per entry, all in one request). Several entries usually fit,
with near-identical scores, so the best few are then compared side by side in
one more request, and that comparison decides the order.

Usage:  python3 scripts/excuse.py "I skipped the gym again"
        python3 scripts/excuse.py --top 3 "איחרתי לעבודה"
Needs TYPESAFE_API_KEY. About 25,000 tokens per deed, roughly a tenth of a US cent.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from questions import COMPARE_INSTRUCTIONS, MODEL, RULING_QUESTIONS, fits_question  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

# Below this score nothing really fits, so a catch-all entry is shown instead.
FIT_THRESHOLD = 0.7
FALLBACK_REF = "Pirkei Avot 1:6"  # "judge every person favourably"
# An entry's image-specific ruling is shown only when Jev is this sure the
# deed is the case that ruling was written for; otherwise the generic one.
SPECIFIC_THRESHOLD = 0.7
# How many entries that passed FIT_THRESHOLD go on to the side-by-side comparison.
SHORTLIST = 6
# Entries per step-one request. A request holds at most 64k tokens; an entry is about 100.
CHUNK = 300


def choose_ruling(deed: str, entry: dict) -> tuple[str, str]:
    """Return (ruling text, which) where which is 'only', 'specific' or 'generic'."""
    if not entry.get("ruling_generic_he"):
        return entry["ruling_he"], "only"
    response = _client().system_one(
        {"deed": deed, "case": entry["specific_case_en"]}, RULING_QUESTIONS, model=MODEL
    )
    if response.answers["is_specific_case"].noul >= SPECIFIC_THRESHOLD:
        return entry["ruling_he"], "specific"
    return entry["ruling_generic_he"], "generic"


def _client():
    from typesafe_sdk import RetryPolicy, TypeSafeClient

    # A request with hundreds of questions is occasionally refused as overload, so retry.
    return TypeSafeClient(timeout=120.0, retry=RetryPolicy(max_retries=5, backoff_initial=1.0, backoff_max=30.0))


def rank(deed: str, entries: list[dict]) -> tuple[list[tuple[float, dict]], int]:
    """Score every entry against the deed; best first. Also returns the tokens used."""
    client = _client()
    indexed = list(enumerate(entries))
    chunks = [indexed[start : start + CHUNK] for start in range(0, len(indexed), CHUNK)]

    def ask(chunk):
        questions = {f"e{i}": fits_question(entry["excuses_en"]) for i, entry in chunk}
        response = client.system_one({"deed": deed}, questions, model=MODEL)
        return [(response.answers[f"e{i}"].noul, entry) for i, entry in chunk], response.usage.input_tokens or 0

    with ThreadPoolExecutor(max_workers=len(chunks)) as pool:
        results = list(pool.map(ask, chunks))
    tokens = sum(t for _, t in results)
    ranked = sorted((pair for part, _ in results for pair in part), key=lambda pair: -pair[0])
    return ranked, tokens


def _option_name(entry: dict) -> str:
    """Jev sees option names, so give each a descriptive one: its first situation."""
    return re.sub(r"[^a-z0-9]+", "_", entry["excuses_en"].split(",")[0].lower()).strip("_")[:60]


def compare(deed: str, candidates: list[dict]) -> list[tuple[float, dict]]:
    """Ask Jev which candidate the deed is the clearest example of; best first."""
    from typesafe_sdk import Choice

    options: dict[str, dict] = {}
    for entry in candidates:
        name = _option_name(entry)
        while name in options:
            name += "_2"
        options[name] = entry
    question = Choice(
        instructions=COMPARE_INSTRUCTIONS,
        criteria={name: entry["excuses_en"] for name, entry in options.items()},
    )
    answer = _client().system_one({"deed": deed}, {"best": question}, model=MODEL).answers["best"]
    return sorted(((answer.probabilities[name], entry) for name, entry in options.items()), key=lambda pair: -pair[0])


def pick(deed: str, entries: list[dict]) -> tuple[list[dict], bool, int]:
    """Return (entries best first, whether the catch-all was used, tokens of step one)."""
    ranked, tokens = rank(deed, entries)
    shortlist = [entry for score, entry in ranked[:SHORTLIST] if score >= FIT_THRESHOLD]
    if not shortlist:
        return [next(e for e in entries if e["ref"] == FALLBACK_REF)], True, tokens
    if len(shortlist) > 1:
        shortlist = [entry for _, entry in compare(deed, shortlist)]
    return shortlist, False, tokens


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("deed")
    parser.add_argument("--top", type=int, default=1, help="how many results to print")
    args = parser.parse_args()
    if not os.environ.get("TYPESAFE_API_KEY"):
        sys.exit("TYPESAFE_API_KEY is not set.")

    entries = json.loads((ROOT / "data" / "excuses.json").read_text(encoding="utf-8"))
    picks, fallback, tokens = pick(args.deed, entries)
    if fallback:
        print(f"(nothing scored above {FIT_THRESHOLD}; showing the catch-all)\n")

    print(f"שאלה: {args.deed}\n")
    for entry in picks[: args.top]:
        print(f"תשובה ({entry.get('label_he') or entry['ref']}):")
        print(f"  ״{entry['quote_he']}״")
        print(f"  פירוש: {entry['meaning_he']}")
        ruling, which = choose_ruling(args.deed, entry)
        print(f"  פסק ({which}): {ruling}\n")
    print(f"[{tokens} tokens, about ${tokens * 0.042 / 1e6:.4f}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
