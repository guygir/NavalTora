#!/usr/bin/env python3
"""Coverage audit: run every deed in data/audit_deeds.txt through the matching.

Writes one JSON line per deed (its area, whether the catch-all was used, and the
best entries with their step-one scores) so gaps and wrong matches can be read.
Each deed is a paid lookup, about a tenth of a US cent.

Usage:  python3 scripts/audit.py OUT.jsonl [--only AREA]
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from excuse import FIT_THRESHOLD, SHORTLIST, compare, rank  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def audit(area: str, deed: str, entries: list[dict]) -> dict:
    ranked, tokens = rank(deed, entries)
    top = ranked[:SHORTLIST]
    passed = [entry for score, entry in top if score >= FIT_THRESHOLD]
    if len(passed) > 1:
        passed = [entry for _, entry in compare(deed, passed)]
    scores = {entry["ref"]: round(score, 2) for score, entry in top}
    return {
        "area": area,
        "deed": deed,
        "fallback": not passed,
        "picked": [[e["ref"], e["quote_he"], scores[e["ref"]]] for e in passed[:3]],
        "near": [[e["ref"], e["quote_he"], round(s, 2)] for s, e in top[:3]],
        "tokens": tokens,
    }


def main() -> int:
    out = Path(sys.argv[1])
    only = sys.argv[3] if len(sys.argv) > 3 and sys.argv[2] == "--only" else None
    entries = json.loads((ROOT / "data" / "excuses.json").read_text(encoding="utf-8"))
    deeds = []
    for line in (ROOT / "data" / "audit_deeds.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            area, deed = line.split("|", 1)
            if only in (None, area):
                deeds.append((area, deed))
    with ThreadPoolExecutor(max_workers=6) as pool, out.open("w", encoding="utf-8") as fh:
        for row in pool.map(lambda pair: audit(*pair, entries), deeds):
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    print(f"{len(rows)} deeds, {sum(r['fallback'] for r in rows)} on the catch-all, {sum(r['tokens'] for r in rows)} tokens")
    return 0


if __name__ == "__main__":
    sys.exit(main())
