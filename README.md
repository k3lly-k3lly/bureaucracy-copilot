# Bureaucracy Copilot

> A bilingual (English/German) assistant that answers international students' questions about German bureaucracy, and cites the official source for every claim.

**Try it:** https://k3lly-k3lly.github.io/bureaucracy-copilot/

![CI](https://github.com/k3lly-k3lly/bureaucracy-copilot/actions/workflows/ci.yml/badge.svg)
![Eval](https://github.com/k3lly-k3lly/bureaucracy-copilot/actions/workflows/eval.yml/badge.svg)

> ⚠️ Not legal advice. Answers can be incomplete or out of date: always check the linked official source before you act.

The first question after a quiet period takes up to a minute: the free server goes to sleep and has to wake up.

## The problem

New arrivals in Germany lose weeks to address registration (Anmeldung), residence permits, health insurance, blocked accounts and rental contracts. The official information is spread across dozens of mostly German-language pages, and forums often give confident but wrong answers.

## What it does

- Answers questions in English or German, using **only** official and semi-official sources (berlin.de, federal laws and ministries, the Federal Foreign Office, universities, consumer advice centres, a Berlin tenants' association)
- Links every claim to the passage it came from
- Says "I don't know" when the sources don't cover a question, instead of guessing
- Measures its own accuracy on 74 test questions, and checks that on every push in CI
- Lets users rate each answer (👍/👎), so I can find weak answers

Scope for v1: Berlin, five topics (Anmeldung, student residence permit, health insurance, renting, banking).

## How it works

```mermaid
flowchart LR
    U[Browser<br/>Next.js on GitHub Pages] -->|question| A[FastAPI on Render<br/>Docker, free 512 MB]
    A -->|embed question| J[Jina API]
    A -->|hybrid search| D[(Neon Postgres<br/>+ pgvector)]
    A -->|question + top 5 passages| G[Groq<br/>gpt-oss-120b]
    G -->|answer with citations| A
    A -->|answer + sources| U
```

1. **Ingestion** (offline, `copilot.ingest`): download 56 official pages, extract the main text with trafilatura, split it into passages of up to 1,500 characters, embed each with `jina-embeddings-v2-base-de` (a German/English model) and store them in Postgres with pgvector.
2. **Search**: the question is embedded and matched two ways: by meaning (vector similarity) and by words (Postgres full-text search). The two rankings are merged with Reciprocal Rank Fusion, and the top 5 passages are kept.
3. **Answer**: an open model on Groq writes the answer using only those passages, citing them as [1], [2]. If no passage is similar enough (cosine similarity below 0.40) or the passages don't contain the answer, it refuses.
4. **Protection**: each visitor can ask 5 questions a minute and 30 a day, so no one can use up the free Groq budget for everyone.

Everything runs on free tiers: GitHub Pages, Render, Neon, Groq and Jina. Hosting costs €0.

## Results

Measured with `uv run python -m copilot.evaluate` on 74 test questions I wrote (59 answerable, 15 that should be refused, e.g. "Should I invest my blocked account money in ETFs?").

| Change | Retrieval hit@5 | Answered | Answer correct | Cites expected source | All key facts | Correct refusals |
|---|---|---|---|---|---|---|
| Baseline (Nov 25) | 82% | — | 50% | 88% | 90% | 100% |
| Fix passage truncation (Nov 26) | 82% | 61% | 55% | 97% | 92% | 100% |
| Renting sources, page-extraction fix, Jina embeddings, refusal cut-off 0.40 (Nov 27) | 88% | 80% | 63% | 85% | 94% | 100% |
| Partial-answer prompt rule, more sources, passage-level checks (Nov 29) | 88% | **90%** | **71%** | 89% | 91% | 93% |

"Answer correct" means the answer contains every key fact, cites an expected source and is in the question's language. The first two runs had 12 refusal questions instead of 15. LLM answers vary between runs, so differences of a few points are within noise.

**Where it still fails:** the search finds the right *page* for about 90% of questions, but the passage that actually contains the answer for only about 70%. Most wrong refusals are honest: the model was given the right page but not the right part of it, so it said it didn't know. For 10 test questions, the answer isn't in any source yet.

Every push that changes the copilot also runs `uv run python -m copilot.evaluate --ci` in GitHub Actions ([eval.yml](.github/workflows/eval.yml)): retrieval on all 74 questions, answers on a fixed set of 20 ([ci.yaml](data/eval/ci.yaml)). The build fails if any score drops below its minimum, so a change that makes answers worse can't slip through unnoticed.

## Decisions I measured

Most choices were made by running an experiment rather than guessing. The scripts are in `src/copilot/` so anyone can rerun them.

| Question | What I measured | Decision |
|---|---|---|
| Which embedding model? | `compare_models`: retrieval hit@5 with `jina-embeddings-v2-base-de` 92% vs `paraphrase-multilingual-mpnet` 75% | Jina |
| How long should passages be? | answer passage found@5: 1,500 chars 76%, 1,000 chars 67%, 700 chars 67% | 1,500 |
| Weight meaning-search higher than word-search? | `compare_search`: ×2 looked better (76% vs 73%), but after a bug fix both scored 76% | Equal weights |
| Translate English questions to German before searching? | `compare_search`: one extra question found out of 49 | Not worth an extra LLM call |
| How to fit a 1 GB model on a 512 MB server? | 8-bit quantization cut memory to 701 MB, but answer passages found fell from 34/49 to 21/49 | Embed questions through Jina's API instead. `check_jina` showed the same vectors (cosine ≥ 0.993) and the same 34/49 |

## Privacy

- Questions are sent to **Groq** (to write the answer) and **Jina** (to embed the question). Don't type personal details into it.
- Feedback stores the question, the answer and the vote. It does **not** store IP addresses.
- The rate limiter keeps IP addresses in memory only, for at most a day, and never writes them to disk.

## Run it locally

Requirements: [Docker Desktop](https://www.docker.com/products/docker-desktop/), [uv](https://docs.astral.sh/uv/), Node.js 20+, and a free [Groq API key](https://console.groq.com/keys).

```bash
cp .env.example .env                       # then add your GROQ_API_KEY
docker compose up -d db                    # Postgres + pgvector
uv sync
uv run python -m copilot.ingest load       # embed the committed passages (~4 min, downloads the model once)
uv run uvicorn copilot.main:app --reload   # API on http://localhost:8000 (docs at /docs)

cd frontend && npm install && npm run dev  # chat page on http://localhost:3000
```

## Development

```bash
uv run pre-commit install                            # lint automatically on every commit
uv run pytest -v                                     # tests (DB tests run when DATABASE_URL is set)
uv run python -m copilot.evaluate --retrieval-only   # search scores, no Groq tokens used
uv run python -m copilot.evaluate                    # full eval (~150k Groq tokens)
uv run python -m copilot.feedback                    # recent 👍/👎 from users
```

## Deployment

- **API:** Render web service from the [Dockerfile](Dockerfile), Frankfurt region. Secrets (`DATABASE_URL`, `GROQ_API_KEY`, `JINA_API_KEY`) are set as environment variables on Render, never in the repository.
- **Database:** Neon free plan, Frankfurt. Loaded from my machine with `DATABASE_URL=<neon url> uv run python -m copilot.ingest load`.
- **Frontend:** built into static files and published to GitHub Pages by [pages.yml](.github/workflows/pages.yml).

## Roadmap

- [x] Week 1: Foundations (API skeleton, Docker, CI)
- [x] Week 2: Ingestion pipeline
- [x] Week 3: Retrieval + cited answers
- [x] Week 4: Evaluation harness
- [x] Weeks 5–6: Frontend + feedback
- [x] Week 7: Improve with data (rate limiting, passage-level evaluation, search experiments)
- [x] Week 8: Deploy + launch

Next: cover the 10 questions whose answers aren't in the sources yet, and improve finding the right passage within a page.

## Acknowledgments

I built this project with help from Claude (Anthropic's AI assistant) as a pair programmer. It helped with writing some of the code and explained concepts; I ran every experiment, tested and evaluated the system, wrote the test questions, and chose between options based on the measurements.
