#!/usr/bin/env python3
"""Phase 0 probe: can Jev pick an "excusing" source for a deed?

Sends every (deed, source) pair to Jev twice, once with the deed in English
and once in Hebrew, and reports:
  1. the top 3 sources per deed, per question,
  2. how well each question separates hand-labelled apt pairs from the rest,
  3. how closely Hebrew-deed scores track English-deed scores.

Usage:
  python3 scripts/jev_probe.py --dry-run   # print one payload, call nothing
  python3 scripts/jev_probe.py             # needs TYPESAFE_API_KEY

About 280 small requests, well under one US cent. Everything sent is in this
file or in data/corpus.jsonl: invented deeds and public texts.
Full payloads and answers are saved to data/probe_results.json.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from questions import MODEL, RERANK_QUESTIONS  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "data" / "corpus.jsonl"
RESULTS = ROOT / "data" / "probe_results.json"

# (key, English, Hebrew)
DEEDS = [
    ("late", "I was two hours late to my friend's birthday", "איחרתי שעתיים ליום ההולדת של חבר שלי"),
    ("ignored_calls", "I didn't answer my mother's phone calls all week", "לא עניתי לטלפונים של אמא שלי כל השבוע"),
    ("cake", "I ate a whole cake by myself", "אכלתי עוגה שלמה לבד"),
    ("overslept", "I kept sleeping and missed the morning meeting", "המשכתי לישון ופספסתי את ישיבת הבוקר"),
    ("dishes", "I haven't washed the dishes for three days", "לא שטפתי כלים שלושה ימים"),
    ("drank", "I drank too much at the wedding", "שתיתי יותר מדי בחתונה"),
    ("snacks", "I took snacks home from the office kitchen", "לקחתי הביתה חטיפים מהמטבח של המשרד"),
    ("gym", "I skipped the gym again", "שוב דילגתי על חדר הכושר"),
    ("silent", "I barely spoke at the family dinner", "כמעט לא דיברתי בארוחה המשפחתית"),
    ("anniversary", "I forgot my wedding anniversary", "שכחתי את יום הנישואין שלי"),
]

# Sources by corpus ref, plus principles that are not in the corpus yet.
SOURCE_REFS = [
    "Ecclesiastes 3:1",
    "Ecclesiastes 8:15",
    "Proverbs 6:10",
    "Proverbs 17:28",
    "Proverbs 31:6",
    "Psalms 127:2",
    "Exodus 20:10",
    "Deuteronomy 25:4",
    "Pirkei Avot 1:15",
    "Leviticus 19:18",
    "Exodus 23:19",  # control: unrelated to every deed
    "Genesis 1:1",  # control: unrelated to every deed
]
INLINE_SOURCES = {
    "Sukkah 25a (principle)": "One who is occupied with a commandment is exempt from another commandment.",
    "Bava Kamma 28b (principle)": "One who acts under compulsion is exempted by the Merciful One.",
}

# Hand labels: which sources a person would find apt for each deed.
# "anniversary" has none on purpose (the nothing-fits case).
APT = {
    "late": {"Ecclesiastes 3:1", "Sukkah 25a (principle)", "Bava Kamma 28b (principle)"},
    "ignored_calls": {"Proverbs 17:28", "Pirkei Avot 1:15"},
    "cake": {"Ecclesiastes 8:15"},
    "overslept": {"Psalms 127:2", "Proverbs 6:10"},
    "dishes": {"Exodus 20:10"},
    "drank": {"Proverbs 31:6", "Ecclesiastes 8:15"},
    "snacks": {"Deuteronomy 25:4"},
    "gym": {"Exodus 20:10", "Psalms 127:2"},
    "silent": {"Proverbs 17:28", "Pirkei Avot 1:15"},
    "anniversary": set(),
}


def load_sources() -> dict[str, str]:
    wanted = set(SOURCE_REFS)
    found = {}
    with CORPUS.open(encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            if row["ref"] in wanted:
                found[row["ref"]] = row["en"]
    missing = wanted - set(found)
    if missing:
        sys.exit(f"Refs not in corpus (run build_corpus.py first?): {sorted(missing)}")
    return {**{ref: found[ref] for ref in SOURCE_REFS}, **INLINE_SOURCES}


def pearson(xs, ys):
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = (sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys)) ** 0.5
    return num / den if den else float("nan")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="print one payload and exit")
    args = parser.parse_args()

    sources = load_sources()
    jobs = [
        {"deed_key": key, "lang": lang, "source_ref": ref,
         "state": {"deed": deed, "source": text}}
        for key, en, he in DEEDS
        for lang, deed in (("en", en), ("he", he))
        for ref, text in sources.items()
    ]

    if args.dry_run:
        print(f"{len(jobs)} requests would be sent to {MODEL}. First one:")
        print(json.dumps(
            {"model": MODEL, "state": jobs[0]["state"],
             "questions": {k: q.model_dump(exclude_none=True) for k, q in RERANK_QUESTIONS.items()}},
            ensure_ascii=False, indent=2))
        return 0

    if not os.environ.get("TYPESAFE_API_KEY"):
        sys.exit("TYPESAFE_API_KEY is not set.")

    from typesafe_sdk import TypeSafeClient

    client = TypeSafeClient()

    def ask(job):
        # No try/except: a failed call must stop the probe, not become a score.
        response = client.system_one(job["state"], RERANK_QUESTIONS, model=MODEL)
        return {
            **job,
            "answers": {k: a.noul for k, a in response.answers.items()},
            "input_tokens": response.usage.input_tokens,
        }

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(ask, jobs))

    RESULTS.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    tokens = sum(r["input_tokens"] or 0 for r in results)
    print(f"{len(results)} requests, {tokens} input tokens, about ${tokens * 0.042 / 1e6:.4f}\n")

    questions = list(RERANK_QUESTIONS)
    score = {(r["deed_key"], r["lang"], r["source_ref"]): r["answers"] for r in results}

    print("== Top 3 per deed (English deed). * = hand-labelled apt ==")
    for key, en, _ in DEEDS:
        print(f"\n{en}")
        for q in ("same_activity", "usable_excuse"):
            ranked = sorted(sources, key=lambda ref: -score[(key, "en", ref)][q])[:3]
            cells = [f"{'*' if ref in APT[key] else ''}{ref} {score[(key, 'en', ref)][q]:.2f}" for ref in ranked]
            print(f"  {q:14} " + " | ".join(cells))

    print("\n== Separation: mean score on apt pairs vs other pairs ==")
    for lang in ("en", "he"):
        for q in ("same_activity", "usable_excuse"):
            apt = [score[(k, lang, ref)][q] for k, *_ in DEEDS for ref in sources if ref in APT[k]]
            rest = [score[(k, lang, ref)][q] for k, *_ in DEEDS for ref in sources if ref not in APT[k]]
            hits = sum(
                max(sources, key=lambda ref: score[(k, lang, ref)][q]) in APT[k]
                for k, *_ in DEEDS if APT[k]
            )
            print(f"  deed in {lang}, {q:14} apt {statistics.fmean(apt):.2f}  other {statistics.fmean(rest):.2f}  "
                  f"top-1 is apt for {hits}/{sum(bool(APT[k]) for k, *_ in DEEDS)} deeds")

    print("\n== Hebrew deed vs English deed (same pairs) ==")
    for q in questions:
        en_scores = [score[(k, "en", ref)][q] for k, *_ in DEEDS for ref in sources]
        he_scores = [score[(k, "he", ref)][q] for k, *_ in DEEDS for ref in sources]
        diff = statistics.fmean(abs(a - b) for a, b in zip(en_scores, he_scores))
        print(f"  {q:16} correlation {pearson(en_scores, he_scores):.2f}  mean abs difference {diff:.2f}")

    print("\n== Nothing-fits case: best score for 'anniversary' (should be low) ==")
    for q in ("same_activity", "usable_excuse"):
        best = max(sources, key=lambda ref: score[("anniversary", "en", ref)][q])
        print(f"  {q:14} {best} {score[('anniversary', 'en', best)][q]:.2f}")

    print("\n== endorses_action per source (mean over deeds; should not depend on the deed) ==")
    for ref in sources:
        vals = [score[(k, "en", ref)]["endorses_action"] for k, *_ in DEEDS]
        print(f"  {ref:28} mean {statistics.fmean(vals):.2f}  spread {max(vals) - min(vals):.2f}")

    print(f"\nFull payloads and answers: {RESULTS.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
