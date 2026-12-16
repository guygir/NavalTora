# נבל ברשות התורה: satirical excuse finder — implementation plan

The user describes something they did; the app returns a real verse or mitzvah, cited accurately, plus a mock-solemn "ruling" that stretches it into an excuse.

## 1. Design decisions

**This is retrieval, not classification.** A classifier needs labelled pairs (deed → excusing verse), and none exist. Fine-tuning a model on Torah text teaches it to sound like Torah, which leads to invented verses. Retrieval over a fixed corpus means every citation is real, and the joke only works if the source is real.

**Jev selects, it does not write.** Jev returns only typed answers (Choice, Noul, Score, Box); its docs say it is not trained to generate text. So Jev's role is tagging the deed and reranking candidates. The ruling text comes from templates or a separate generator.

**Three stages:**

| Stage | What it does | On-device mode | Jev mode |
|---|---|---|---|
| Retrieve | 30 candidate sources for the deed | Embedding search in the browser | Same |
| Rerank | Pick the most "excusable" 3 | Embedding score + curated boosts | Jev Nouls per candidate |
| Write | The mock ruling | Templates | Templates (optional LLM later) |

## 2. Corpus

Do not ingest the whole Sefaria export (26 GB). Build a small curated corpus:

1. **Tanakh**, verse level: about 23,000 verses, Hebrew plus an English translation.
2. **Pirkei Avot and selected Mishnah**: short, quotable.
3. **The 613 mitzvot**, one row each (Sefer HaMitzvot or Sefer HaChinukh listing).
4. **Hand-written "exemption principles"**, about 100 rows. These carry most of the comedy: העוסק במצווה פטור מן המצווה, אונס רחמנא פטריה, שב ואל תעשה עדיף, דרך ארץ קדמה לתורה, and so on. Each row has the source, a plain meaning, and the kinds of deed it can be abused for.

Source: Sefaria export bucket, `https://storage.googleapis.com/sefaria-export/json/...`, no auth needed. Each version's JSON has its own `license` field; keep only Public Domain, CC0 and CC-BY versions, and record attribution. Sefaria says to treat unlabelled versions as CC-BY-NC.

Optional enrichment: Sefaria's Ref-Topic-Links API gives topic tags per verse (no API key). Store them as extra retrieval text.

## 3. Retrieval

- Embedding model: `multilingual-e5-small` (about 120 MB, runs in the browser through transformers.js). Compare against EmbeddingGemma on the eval set before committing.
- Embed the English text plus topic tags, not the biblical Hebrew. Small multilingual models handle modern text far better than biblical Hebrew, and user prompts will be modern Hebrew or English.
- Precompute embeddings at build time, quantize to int8: 23k × 384 dims ≈ 9 MB, shipped as a static file. Brute-force cosine search is fast enough at this size.
- Always add the top exemption principles for the deed's category to the candidate list, whatever the embedding says.

## 4. Jev mode

One request per user prompt for tagging, then one request per candidate (run concurrently) for reranking, following the rerank cookbook.

**Deed tagging (one request, many Nouls):** one Noul per deed category, e.g. "Did the person arrive late to something?", "Did the person ignore someone's message or call?", "Did the person eat something they had said they would not?". Code maps categories to curated principles.

**Safety Noul in the same request:** "Does the deed describe physically or financially harming another person?" If yes, the app drops the joke and shows the Ramban's actual point instead.

**Rerank (per candidate, three Nouls):** Jev reads literally and is weaker at loose analogy, so ask concrete things and combine them in code:

- "Does `verse` mention the same kind of activity as `deed`?"
- "Read on its own, does `verse` command, permit or praise an action?"
- "Is `verse` a complete thought that can be quoted alone?"

Score = weighted sum, tuned on the eval set.

**Cost:** $0.042 per million input tokens, output free. About 30 candidates × 200 tokens ≈ 6k tokens ≈ $0.00025 per query, or about 4,000 queries per dollar.

**Open risk:** the Jev docs say nothing about Hebrew. Send the English translation to Jev and show the Hebrew to the user. Phase 0 tests whether Hebrew deeds work directly or need translating first.

**Key handling:** the Jev key stays on a small server proxy (Cloudflare Worker or similar) with per-IP rate limits.

## 5. Writing the ruling

v1: templates. A few dozen pompous frames with slots for deed, source and principle, e.g. "It is taught in {ref}: '{verse}'. From here the sages of our generation learn that {deed} is not merely permitted but praiseworthy." Templates are free, run anywhere, and cannot misquote.

v2, optional: a generator for a bespoke pilpul paragraph. Candidates: DictaLM 3.0 1.7B (Apache-2.0, Hebrew-trained, laptop-sized) for local use, or Claude Haiku 5.5 behind the proxy. The generator receives the retrieved verse as fixed input and may only write the commentary around it.

## 6. App

- Static web app, Hebrew RTL first, English toggle.
- Output card: verse in Hebrew with nikud, reference, the ruling, a "satire" label, and a share button.
- A "what the tradition actually says" link on every card (Ramban on Leviticus 19:2). This keeps the satire pointed at the behaviour, not the religion.
- Mode switch: fully local (embeddings + templates) or Jev rerank.

## 7. Evaluation

- 60 test deeds in Hebrew and English: 40 ordinary (late, ghosting, skipped gym), 10 odd, 10 that should trigger the safety path.
- Rate top-3 results by hand, 1 to 5 for "funny and apt". Compare embedding-only against Jev rerank. Tune weights on 40, check on the held-out 20.
- Automated check: every displayed verse matches the corpus text exactly.

## 8. Phases

| Phase | Work | Output |
|---|---|---|
| 0 | Jev probe: 10 deeds × 10 hand-picked verses, Hebrew versus English input | Go/no-go on Jev, and whether translation is needed |
| 1 | Corpus build script: download, license filter, flatten to one JSONL | `corpus.jsonl` with refs, Hebrew, English, license |
| 2 | Write the 100 exemption principles and the deed categories | `principles.json` |
| 3 | Embeddings and local search CLI | Top-30 retrieval working |
| 4 | Jev tagging and rerank, eval set, weight tuning | Measured gain over embedding-only |
| 5 | Templates and web UI | Shippable local-only app |
| 6 | Proxy, Jev mode in the UI, safety path | Public version |
| 7 | Optional LLM-written rulings | v2 |

## 9. Prior art

- Nothing satirical of this kind turned up. The nearest is a Babylon Bee joke article about a concordance of out-of-context verses; it is not a product.
- Serious neighbours, useful as technical reference: Sefaria's Library Assistant (launched August 2026, open source, Claude with Sefaria tools), the Sefaria MCP server (`github.com/Sefaria/sefaria-mcp`), Torah Chat, JewPT.
- "Sefaria" is a trademark. Credit the data source; do not imply endorsement.
