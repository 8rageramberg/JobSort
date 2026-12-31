# RAG for Jobbradar: study brief

Purpose: background for a study session (Claude Desktop) before anything RAG-like is built into JobSorter. It describes the system as it is on 2026-12-31, where the quality problems are, where retrieval could plug in, and the decisions that have to be made first. Nothing here is decided yet.

Attach to the session: this file, `docs/PLAN.md` (sections 3, 5, 8), `prompts/score/v001.md`, `config/profile.md` (local only, not in the repo), and optionally `src/jobbsorterer/domain/models.py`.

---

## 1. What Jobbradar is

A personal, daily job sorter for one new graduate (MSc Applied AI, 2026) looking for a first tech job in Oslo/Akershus. Goal: replace reading every FINN ad by hand. Each morning it collects new postings, throws out obvious misfits for free, has Claude score the rest against the candidate's profile, and sends one notification: a push with the top matches and a digest email with everything.

The point of the scoring: judge each posting against the candidate's **actual experience and level** (nyutdannet: no full-time industry experience). Distinguishing "junior, fits" from "says junior but wants 3 years" is where the value is.

### Hard constraints (from `CLAUDE.md`; any design must keep them)
- **Subscription, not API.** Scoring runs `claude -p` on the user's Mac under their Claude subscription. `ANTHROPIC_API_KEY` must never be set. Plan B (`ApiScorer`, own key) only if the user asks.
- **One scoring call per day.** All of today's postings go into one `claude -p` call as one JSON list, `--output-format json`, **no tools** (Claude cannot search, browse or call a retriever during the call). The reply is validated in Python; invalid output means one retry.
- **Caps.** At most 100 postings and 60,000 characters per call; at most 4,000 characters of requirements text per posting. Over the cap, postings are left unscored with a warning. If the subscription limit is hit, the digest goes out unscored with a warning.
- **Data rules.** Never send any request to `*.finn.no` (FINN is read only through its alert emails). Never store FINN posting text. Text from NAV or employers: local cache, at most 30 days. Only derived data (scores, metadata, links) leaves the machine. Personal data never goes into the repo.
- **Network.** All HTTP goes through `PolicyHttpClient`: robots.txt respected, 1 request every 3 s per host, finn.no blocked.
- **Engineering.** Python 3.12, `uv`, `ruff`, `mypy --strict`, `pytest`. New components implement a `typing.Protocol` in `src/jobbsorterer/domain/`. Pydantic models are the only data format. Every expensive-to-change decision gets an ADR. New dependencies need the user's OK.
- **Cost appetite.** Free and local first. Token use matters because the daily call shares the user's subscription limit.

## 2. How it works today

```
launchd (at login + hourly 07:30-21:30, guarded: one success a day, nothing after 22:00)
  -> wait for a stable network
  -> FINN alert emails (IMAP, read-only)            -> PostingRef: title, company, location, FINN link
  -> NAV feed (public API, Oslo + Akershus)         -> local NAV store (metadata + 30-day text cache)
  -> resolver: is this FINN posting also at NAV?    -> if yes: full ad text (NAV), else title only
  -> pre-filter (rules, 0 tokens): seniority words in title, location, deadline, excluded companies
  -> ONE claude -p call: profile + rubric + all postings -> score 1-10, category, match, gaps, exp, senior_risk
  -> experience cap in Python (requires experience -> max 5)
  -> SQLite (derived data only) -> one push (ntfy) + one digest email
  -> job-inbox watch adds "mails worth reading" to the same notification (ADR-0008)
```

### The scoring call, concretely
- System prompt: `prompts/score/v001.md` (~1.8 KB) with two slots: `{{profile}}` (`config/profile.md`, ~1.3 KB: background, wants, avoid, location) and `{{memo}}` (preference memo, empty for now).
- Input per posting (`ScoringItem`): `id`, `t` title, `c` company, `loc`, `req` requirements text (often empty), `dl` deadline, `ab` short role description (sometimes).
- Output per posting (`LlmScore`): `score` 1-10, `cat` (llm/ml/data/swe/other), `match` (max 2 sentences), `gaps` (max 3), `sal`, `senior_risk`, `exp`. Stored as `Assessment` with `prompt_version` and `model`.
- Every call is logged in `llm_calls` (tokens, duration, model, ok/error).
- Evaluation: `make eval` (manual, real calls) against a small hand-labelled golden set (`data/golden/`, local): metrics "within ±2 of the user's label" and "top-5 overlap". First result: 92 % within ±2 on 12 labels (thin).

### Numbers right now (2026-12-31)
- 212 FINN postings seen so far; 72 dropped by the pre-filter (36 of them wrongly, by a location bug fixed on 2026-12-30).
- **Ad text found for 33 of 172 resolved postings (19 %). 137 (80 %) were scored on title + company only.** Only NAV is used as a text source; the employer-careers-page lookup is designed but not built.
- NAV store: about 1,500 ads with details, about 1,000 pending.
- The scoring model is whatever the `claude` CLI defaults to: assessments so far came from Haiku (69), Opus (60) and Sonnet (43). Scores from different models are not comparable.

## 3. Where quality is lost today (be honest about this before adding RAG)

1. **Missing ad text (biggest).** For 80 % of postings Claude sees only a title. No retrieval on the candidate side can fix that: if the posting says nothing, there is nothing to match against. Fix: the careers-page/ATS lookup (proposed, not yet approved).
2. **Model drift.** Three different models scored the postings. Any before/after comparison (RAG or not) is noise until the model is pinned (`--model`).
3. **Thin profile.** 1.3 KB of bullet points. Claude cannot see what was actually built, with what tools, at what depth.
4. **No feedback loop yet.** Step 10 (votes, weekly preference memo) is planned, not built. The system cannot learn what the user likes.
5. **Small eval set.** About 12–30 labels: too few to show a small improvement with confidence.

RAG mainly helps with 3 and 4. Items 1 and 2 should be fixed first, or at least measured separately, or a RAG experiment cannot be judged.

## 4. RAG in this system: what it can and cannot be

Because Claude has no tools during the call, "RAG" here means: **Python retrieves relevant snippets before the call and pastes them into the prompt.** Retrieval is a local step (embedding search, keyword search or both); generation is the one existing `claude -p` call.

### Candidate uses, best first

**A. Candidate evidence ("what have I actually done that matches this?")**
- Corpus: the user's own documents: CV, thesis abstract and chapters, project write-ups, course list, GitHub READMEs, references.
- Per posting: take its requirements, retrieve the 2–3 most relevant chunks of the user's material, add them to that posting's input (for example a field `ev`).
- Gain: specific `match` text ("thesis on false-positive reduction matches 'model evaluation'"), better `exp` judgement, better gaps.
- Cost: tokens scale with postings × chunks. 50 postings × 3 chunks × 300 characters = 45,000 characters, which on its own nearly fills the 60,000-character cap.

**B. Feedback memory ("postings like this one, the user liked or disliked")**
- Corpus: past postings with the user's votes (step 10).
- Per posting: retrieve the 2–3 most similar rated postings and show them as short examples ("similar: X, user rated 👎 too senior").
- Gain: learns taste without fine-tuning. `PLAN.md` already names "embedding similarity to previously liked postings" as plan B for step 10.
- Needs votes first: no data until step 10 is built and used for a few weeks.

**C. Requirement-to-skill matching (structured, partly RAG)**
- Turn the profile into a list of skills with evidence and level, and turn each posting into required/preferred items. Match in Python (embeddings or keywords) and send Claude only the match table.
- More predictable and testable than free-text chunks; less flexible.

**D. Duplicate detection with embeddings.** FINN ↔ NAV matching uses fuzzy string matching on purpose ("don't spend more time tuning the matcher"). Embeddings could help, but this is not a quality bottleneck.

**Not RAG:** getting the posting text (careers pages, NAV). That is resolution: fetching a known document, not retrieving relevant passages.

### The simple alternative to beat
A better **static** profile: 3–5 KB of structured facts (projects, tools, depth, level, what was owned) written once, kept in `config/profile.md`. It costs a few thousand characters **once per call** (not per posting), needs no index, no embeddings and no new dependency. RAG option A only wins if the user's material is much larger than what fits once in the prompt, or if per-posting focus measurably improves scores. **The study session should decide whether A beats this, and how to measure it.**

## 5. The plug points: what a RAG component must connect to

| End | Where | What a RAG design must decide |
|---|---|---|
| Interface | `src/jobbsorterer/domain/interfaces.py` | A new `Protocol`, e.g. `Retriever.retrieve(query, k) -> list[Evidence]`, with a docstring and errors. Pydantic `Evidence` model (`id`, `source`, `text`, `score`). |
| Pipeline | `pipeline.DailyRun._run`, between pre-filter and scoring (`_item`) | Which postings get retrieval (all kept, or only some), and a time budget. It runs on a laptop on battery. |
| Scorer input | `ScoringItem` (+ `render_items` in `scoring/prompt.py`) | New field per posting (`ev`), or one shared evidence block in the system prompt. Changing models means `make schemas`. |
| Prompt | `prompts/score/v002.md` | Rules for how to use evidence ("cite evidence ids in match; do not invent experience"). A new version, never an edit of v001. |
| Output | `LlmScore` / `Assessment` | Optional `ev_ids` so each score can be traced to the evidence it used; prompt and index versions stored. |
| Caps | `max_chars_per_call` 60,000, `max_chars_per_posting` 4,000, `max_postings_per_call` 100 | Who gives up characters: posting text or evidence? Should the caps change? (Cost decision: needs the user's OK.) |
| Storage | SQLite `data/jobbsorterer.db` (local) | Where the index lives: a numpy file, `sqlite-vec`, FAISS, or plain BM25 in SQLite FTS5 (built into SQLite, no dependency). |
| Data rules | `CLAUDE.md` | Are embeddings of NAV/employer text "text" (30-day limit)? Personal documents: local only, gitignored, never in fixtures. |
| Dependencies | `pyproject.toml` | e.g. `sentence-transformers` (pulls in torch, hundreds of MB) or a lighter option (`fastembed`/ONNX, `model2vec`). Needs approval. |
| Evaluation | `make eval`, golden set, `scoring/evaluation.py` | A/B: same postings, same pinned model, v001 vs v002 with evidence. Metrics and the size of the set. |
| Logging | `llm_calls`, run report | Characters added by retrieval per run; retrieval time; which index version. |
| Tests | `make test` (no network, no LLM) | A fake retriever; tests that personal documents never reach logs, the repo or fixtures. |

## 6. Decisions to make before building

### Goal and scope
1. **What exactly should improve?** Pick one or two: score accuracy against your labels, better `match`/`gaps` text, better experience-level judgement, fewer missed good jobs (recall), fewer bad pushes (precision). Each needs a different metric.
2. **Which use first: A (your evidence), B (feedback memory) or C (structured skills)?** B needs step 10 data; A needs your documents; C needs a one-off structuring effort.
3. **Is the bigger static profile enough?** Decide the bar RAG must beat (e.g. +10 percentage points within ±2 on 40+ labels).
4. **Order against other work.** Careers-page text lookup (fixes the 80 % title-only problem) and model pinning probably come first. Agree on the order.

### Corpus (option A)
5. **Which documents go in?** CV, thesis, project READMEs, course descriptions, transcripts, recommendation letters, LinkedIn text. Who writes or cleans them?
6. **Language.** Postings are Norwegian and English; your documents may be either. That needs a multilingual embedding model, or translation, or keyword search plus Claude.
7. **Truthfulness.** Claude must not upgrade evidence ("used Python in one course" becoming "strong Python"). Decide the prompt rule and how to check it.
8. **Upkeep.** How the index is rebuilt when documents change (a `make index` target, a hash of the inputs, a version string).
9. **Privacy.** Documents live outside the repo (`data/` is gitignored). Snippets go to Claude inside the existing call, which is fine under the subscription. Are there documents you don't want sent at all?

### Retrieval design
10. **Chunking.** Size (200–500 characters?), overlap, by heading or by paragraph, one chunk per project?
11. **Query.** What is the query: the posting title, the requirements text, each requirement line separately, or a short summary? Postings with only a title make weak queries.
12. **Method.** Dense embeddings, keyword (BM25/FTS5), or hybrid. Keyword search is free, built in and good for tool names (Kubernetes, PyTorch); embeddings handle paraphrases ("model evaluation" vs "testing ML models").
13. **Embedding model.** Small multilingual local model (e.g. multilingual-e5-small, paraphrase-multilingual-MiniLM; around 100–500 MB) or larger (BGE-M3; slower). Runs on CPU on a Mac.
14. **k and thresholds.** How many chunks per posting; a minimum similarity below which nothing is added ("no evidence" is useful information too).
15. **Reranking.** None, or a small cross-encoder (another model), or let Claude ignore weak evidence.

### Prompt and token budget
16. **Per posting or shared.** Per-posting evidence is precise but multiplies tokens. One shared evidence block (the union of the top chunks for the whole batch, deduplicated) costs far less. Decide which, or a hybrid.
17. **Budget split.** Within 60,000 characters: how much for posting text and how much for evidence? With real ad text (up to 4,000 characters each) the cap already limits a batch to about 15 postings with full text. Do the caps go up (more tokens a day) or the evidence down?
18. **Output.** Should Claude cite evidence ids? Should `match` stay at 2 sentences?
19. **Model.** Pin the scoring model (`--model sonnet`?) before any comparison. Decide which, and accept its token cost.

### Data rules and storage
20. **Embeddings of NAV/employer text:** treat them as text (delete after 30 days) or as derived data? The safe default is to treat them as text.
21. **Index location and format:** SQLite (FTS5 or `sqlite-vec`) keeps everything in one file; a separate file is simpler to rebuild.
22. **New dependency approval:** which library, its size, its license, the download of model weights.

### Evaluation
23. **Golden set size.** Grow it to 40–60 labelled postings with full text, including tricky ones (says junior but asks for years; consulting; title says "engineer" but it's IT support).
24. **Protocol.** Same postings, same pinned model, prompt v001 vs v002 (+evidence), run with `make eval`; compare within ±2, top-5 overlap, experience-flag accuracy, and read 10 `match` texts side by side.
25. **When to stop.** If the gain is within noise, keep the static profile and drop RAG.

### Operations
26. **Runtime.** Embedding 50 postings on CPU takes seconds; building the index once takes minutes. Fine, but set a time budget so the daily run never hangs.
27. **Failure behaviour.** If retrieval fails, score without evidence and warn in the digest. Never fail the run.

## 7. Risks and failure modes
- **Garbage in.** With title-only postings, retrieval returns generic chunks and Claude sounds more confident without being more right.
- **Hallucinated fit.** Evidence invites over-matching; the experience cap and `senior_risk` rules must stay stronger than any evidence.
- **Token creep.** Evidence silently eats the daily budget and pushes postings over the cap (unscored). Log characters per part.
- **Untrusted text.** Posting text is untrusted (prompt-injection rule in v001). Your documents are trusted; keep them in separate, clearly labelled prompt sections.
- **Unmeasurable change.** Without a pinned model and enough labels you can't tell whether RAG helped.
- **Maintenance.** An index nobody rebuilds goes stale.

## 8. Suggested study session agenda (about 2 hours)
1. RAG basics in this setting: retrieve, then generate in one call; why there is no tool use here. (15 min)
2. Walk through `prompts/score/v001.md` and one real batch: what Claude sees, and where it fails. (20 min)
3. Decide the goal and the metric (decisions 1–4). (20 min)
4. Corpus and chunking on your real documents (decisions 5–11): try chunking your CV by hand. (25 min)
5. Keyword vs embedding vs hybrid on 5 real postings, compared by hand. (20 min)
6. Token budget math for a 50-posting day (decisions 16–17). (10 min)
7. Write the eval protocol and the ADR outline (decisions 23–25). (10 min)

Bring back: one page of answers to section 6, plus the documents you want in the corpus. Then the implementation gets planned here like any other step (plan first, your approval, then build).

## 9. Builder's view (input for the session, not a decision)
- First fix what RAG can't: careers-page text lookup and a pinned scoring model.
- Then try the cheap option: a richer, structured static profile (3–5 KB), measured on a bigger golden set.
- If that plateaus, try option A with **keyword search (SQLite FTS5) plus a shared evidence block**: no new dependency and bounded tokens. Add embeddings only if keywords miss obvious paraphrases.
- Option B (feedback memory) belongs to step 10, once there are votes.
