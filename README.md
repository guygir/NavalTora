# נבל ברשות התורה (NavalTora)

A satire web app. You type something you did; it answers with a real verse, mishnah or Talmudic saying that mock-"excuses" it, plus a mock-solemn ruling.

Live: https://navaltora.vercel.app

The quotes are real and cited. The rulings are invented, and written in advance: no text is generated at runtime.

## How it works

- **Content:** `data/excuses.json` holds 285 hand-picked sources. Each has the Hebrew quote, its meaning, a list of situations it could "excuse" (in English), and one or two pre-written rulings.
- **Front end:** `web/index.html`, a single static file. No framework, no build step.
- **Server:** one function, `POST /api/excuse`, which holds the API key and does the matching.
- **Storage:** a Redis database for the answer cache and the daily counters.

### Matching a deed

Matching is done by [TypeSafe](https://typesafe.ai)'s Jev model, which answers typed questions with probabilities and cannot write text.

1. **Fit.** One request asks 285 yes/no questions at once, one per source: does the deed fit these situations? Sources scoring below 0.7 are dropped; the best six go on.
2. **Compare.** Several sources usually pass with near-identical scores, so a second request compares the shortlist side by side and asks which the deed is the clearest example of. That sets the order.
3. **Ruling.** For a source with both a specific and a generic ruling, one more yes/no question decides which applies.
4. **Fallback.** If nothing scores 0.7, a catch-all source is shown and labelled as such.

All question wording lives in `scripts/questions.py`.

### Why this design

- **Not a classifier:** that needs labelled deed-to-verse pairs, and none exist.
- **Not an LLM:** it can invent verses, and the joke only works if the citation is real. It also costs far more per request.
- **Selection only:** the model picks among fixed options, so every citation is real. A deed costs about a tenth of a US cent.

### Trade-offs

- Rulings are pre-written, so they are reliable but not tailored to the exact deed.
- Coverage is limited to the 285 sources; anything else gets the catch-all.
- Every source is asked about on every deed. That is cheap at this size and avoids a search step that could miss the right source; it would need rethinking at thousands of sources.

### Cost controls

- **Cache:** shared between all visitors, keyed by the deed (spacing, case and closing punctuation ignored), kept 30 days. Editing the sources or the questions retires old answers.
- **Limits:** 10 questions per visitor per day, and 1,000 paid lookups per day across the site.
- **Fail closed:** the hosted function refuses to answer when no database is connected.

## Layout

| Path | What it is |
|---|---|
| `web/index.html` | The page |
| `web/sfx/` | Sound effects and their sources |
| `api/excuse.py` | The Vercel function |
| `scripts/server.py` | Local server, and the request logic both share |
| `scripts/excuse.py` | The two-step matching |
| `scripts/questions.py` | All question wording |
| `scripts/store.py` | Cache and counters (Redis, or memory locally) |
| `scripts/build_corpus.py`, `scripts/check_excuses.py` | Rebuild the source texts and check the quotes against them |
| `scripts/audit.py`, `data/audit_deeds.txt` | Coverage audit: runs about 300 everyday and serious deeds through the matching to find gaps (about 35 US cents a run) |

## Run locally

```bash
pip install -r requirements.txt
export TYPESAFE_API_KEY=...
python3 scripts/server.py
```

Then open http://localhost:8613. The local server caches in memory and has no daily limit unless `DAILY_LIMIT` is set.

## Deploy

Hosted on Vercel as a static site plus one Python function (`vercel.json`). The project needs:

- `TYPESAFE_API_KEY`
- a Redis database: `REDIS_URL`, or Upstash's `KV_REST_API_URL` and `KV_REST_API_TOKEN`
- optionally `DAILY_LIMIT` (default 10) and `DAILY_TOTAL` (default 1000)

## Credits

- Texts from the [Sefaria export](https://github.com/Sefaria/Sefaria-Export); see `data/ATTRIBUTION.md`. This project is not affiliated with or endorsed by Sefaria.
- Sound effects from freesound.org, Creative Commons 0; see `web/sfx/SOURCES.txt`.
