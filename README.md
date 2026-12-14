# TipOut Ledger Agents

Three small agents that **share one Meko memory** about a restaurant's shifts, tip pools and payout disputes, plus a benchmark that measures what that shared memory saves in tokens.

Built for ContextCon (Yugabyte x HackerEarth, "Remember Everything"). It extends [TipOut](https://github.com/omarjackson950-byte/tipout) (a tip-splitting tool), whose largest-remainder split logic is ported to Python here (tests share TipOut's vectors, `fixtures/splits.json`).

![UI](docs/ui.png)

> **All data is synthetic.** "Harbor Table" is a generated restaurant (seeded, reproducible). No real staff, tips, users or disputes are used anywhere, and the UI says so.

## The problem

Tip pools get disputed. "Why is my share $52.56 when I expected more?" The honest answer needs the shift record, who worked which role, the policy that was in force that date, and any ruling behind a weight change. In a typical agent setup, either every agent is handed the whole notebook on every call (expensive, and it gets worse with every shift), or each agent keeps its own memory and re-derives what another agent already worked out.

## What it does

| Agent | Reads from shared memory | Writes to shared memory |
|---|---|---|
| **Shift-log** | roster and usual roles, to check a manager's raw close-out note | the shift record, role-cover and early-leave flags |
| **Pool-calc** | the shift record (given only a date and service) and the policy in force | the payout and a per-person line breakdown |
| **Dispute explainer** | what the other two wrote, the policy and the ruling behind a weight change | its explanation (so the next person asking is answered without recomputing); a *gap* line when a shift was never logged |

The agents never call each other. Everything they hand over goes through Meko, and every line records which agent wrote it, so an explanation can say "shift-log logged this, pool-calc split it".

### How Meko is used

| Meko feature | Used for |
|---|---|
| **Conversations** (one per shift, a "case file") | the shared, ordered, exact record of a shift: each agent appends its step with its agent id. Reopened by id, deterministic. This is also the decision trace. |
| **Memory** (`memory_add`, per agent id) | roster, staff roles, ops notes, agents' own findings, "I explained this before" lines |
| **Memory -> Collective Memory** (`memory_promote`) | policies and rulings are promoted so every agent sees them as shared knowledge |
| **Knowledge base** (`context_search`, hybrid search) | policy and ruling lookup (including a second-hop query for the exact policy id), plus a handbook document |
| **Artifacts** (`artifact_put/get`) | the payout sheet as a content-hash addressed file; the payout line carries its hash |
| **Decision traces** | each agent turn is recorded with input, output, reasoning and plan |
| **Self-learning / token tracking** (Cloud) | `selflearning_status` read-out in the demo and `track_token_usage` after each agent task; verified on Cloud |

## Run it

Needs Python 3.10+. No third-party packages (pytest only for tests). Everything costs $0 by default.

```bash
# 1. EITHER a free local Meko (open source, Apache 2.0, one binary, no account)
curl -fsSL https://mekodata.ai/install.sh | sh      # read the script first if you like
meko status                                         # the installer starts it; MCP at http://127.0.0.1:7777/mcp

# 2. this app
git clone https://github.com/omarjackson950-byte/tipout-ledger-agents && cd tipout-ledger-agents
cp .env.example .env                                # optional; auto-detects local Meko
python -m tipout_ledger info                        # shows which backend it will use
python -m tipout_ledger demo                        # scripted walk-through of all three agents
python -m tipout_ledger serve                       # UI at http://127.0.0.1:8080
python -m tipout_ledger bench --runs 20 --scales 30,60,120,240 --save
python -m pytest                                    # 20 tests; live-Meko tests skip if none is reachable (on Cloud: 4 run, 1 is opt-in)
```

**Meko Cloud instead of local:** sign up at https://cloud.mekodata.ai, create a key under Settings > API Keys (starts `mko_tkn_`), then `export MEKO_API_KEY=...` and `MEKO_BACKEND=cloud`. Free Cloud limits are lifetime (1,000 context searches, 1,000 conversation turns, 10 datapacks), so the app reuses one datapack (`MEKO_DATAPACK`) and caps searches per process (`MEKO_MAX_SEARCHES`).

**No Meko at all:** `MEKO_BACKEND=mock` uses an in-memory BM25 stand-in, labeled **"MOCK, not Meko"** in the UI, CLI and benchmark output. It exists for offline tests and CI. Never read its numbers as Meko results.

### Environment variables

See `.env.example`. `MEKO_BACKEND` (auto|cloud|local|mock), `MEKO_API_KEY`, `MEKO_MCP_URL`, `MEKO_LOCAL_TOKEN` (else the app runs `meko token`), `MEKO_DATAPACK`, `MEKO_MAX_SEARCHES`, `LLM_PROVIDER` (template|openai), `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `PRICE_IN_PER_MTOK`, `PRICE_OUT_PER_MTOK`. Extras: `LEDGER_EXAMPLE_OFFSET` (skip synthetic shifts already used on a seeded datapack), `ALLOW_CLOUD_BENCH=1` (the UI's benchmark button is disabled on Cloud to protect free-plan quota), `MEKO_USAGE_LOG=<file>` (append this process's per-tool call counts to a local file, to budget Cloud usage), `MEKO_CLOUD_FULL_TEST=1` (run the full-pipeline live test on Cloud; it spends about 50 turns). On Cloud the ledger import runs once per datapack (marker file in `runs/`, gitignored) and takes about 4 to 9 minutes for 30 to 60 shifts. No secret is in the code; keys come only from the environment or an untracked `.env`.

### LLM

Default is an offline **template reasoner** (no model call, cost $0): the agents' arithmetic and wording are deterministic, so the benchmark isolates the effect of *context*. Set `LLM_PROVIDER=openai` with any OpenAI-compatible endpoint (Ollama, Groq and OpenRouter free models work) to have a model phrase the answers; if the call fails the agent falls back to the template draft.

## Benchmark: same agents, with and without Meko

Method: for each ledger size, 20 independent runs per arm; each run = 1 ingest, 1 pool split, 2 to 4 dispute explanations on new synthetic shifts, with the same inputs in both arms.

- **baseline ("notebook")**: the whole ledger (every shift, payout, policy, ruling, roster and ops note) is placed in every agent's prompt.
- **meko**: each agent retrieves only what it needs from shared Meko memory.
- Tokens are the size of the prompt the agent would send, estimated as characters/4 (a heuristic, not a vendor tokenizer). Cost uses the assumed prices in `.env.example`.
- Quality is scored against the generator's ground truth: required facts (amount, policy id, ruling, gap flagged when a shift is missing) present in the answer.

Results. All data is **synthetic** (seeded, "Harbor Table"); the reasoner is the offline template; tokens are chars/4 estimates.

### A. Meko Cloud (cloud.mekodata.ai, free plan), 12 runs per arm, 60-shift ledger

`results/benchmark-cloud.md` and `results/benchmark-cloud.json` (run 2026-12-14 on the free plan; Cloud usage was budgeted, so this is one ledger size).

| Ledger size (shifts) | Arm | Tokens / run | Tokens / task | Total tokens | Est. cost | Latency / task | Quality | Searches |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 60 | baseline | 38,221 | 8,339 | 458,647 | $1.4342 | 0.0 ms | 1.000 | 0 |
| 60 | meko | 2,512 | 548 | 30,149 | $0.1452 | 14002.8 ms | 1.000 | 94 |

| Ledger size | Token reduction | Reduction factor | Quality delta (Meko minus baseline) |
|---:|---:|---:|---:|
| 60 | 93.4% | 15.21x | +0.000 |

- Meko tasks: 55; every one scored 1.000 (rows in `results/benchmark-cloud-rows.json`).
- **Latency is much higher on Cloud: about 14 s per task**, versus about 90 ms on local Meko. Most of it is network round trips (about 1.5 to 3 s per MCP call from this machine) plus waiting for a written case-file message to become readable (about 5 s on Cloud). The token savings do not depend on latency, but a live agent on Cloud would feel it.
- Meko's own Self-learning view scored the agents' memory searches poorly (for this run: 15 `context_search` calls, 0 rated "high"). Those are the short roster and "explained before" lookups against one-line ledger records; the answers were still right because the facts that matter (the shift, the policy, the ruling) come from exact case-file fetches and the knowledge-base search. Treat the answer-quality score and Meko's search-quality score as two different measurements.
- The Cloud benchmark was run just before one small change to the weight-change path (its "already explained" lookup moved from a semantic search to an exact case-file read, because semantic lookups on Cloud are eventually consistent). That path is 3 of the 55 tasks. The end-to-end Cloud demo and the Cloud tests were re-run after the change.

### B. Local open-source Meko, same 60-shift ledger, 12 runs per arm (apples to apples with A)

`results/benchmark-local-60x12.md`

| Ledger size (shifts) | Arm | Tokens / run | Tokens / task | Total tokens | Est. cost | Latency / task | Quality | Searches |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 60 | baseline | 38,221 | 8,339 | 458,647 | $1.4342 | 0.0 ms | 1.000 | 0 |
| 60 | meko | 2,252 | 491 | 27,021 | $0.1349 | 102.3 ms | 0.973 | 93 |

| Ledger size | Token reduction | Reduction factor | Quality delta (Meko minus baseline) |
|---:|---:|---:|---:|
| 60 | 94.1% | 16.97x | -0.027 |

### C. Local open-source Meko, scale sweep, 20 runs per arm

`results/benchmark-latest.md` (re-run after the change above, so numbers differ slightly from earlier runs: semantic retrieval is not perfectly repeatable).

| Ledger size (shifts) | Arm | Tokens / run | Tokens / task | Total tokens | Est. cost | Latency / task | Quality | Searches |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 30 | baseline | 32,517 | 7,147 | 650,339 | $2.0512 | 0.0 ms | 1.000 | 0 |
| 30 | meko | 2,389 | 525 | 47,777 | $0.2372 | 85.5 ms | 0.995 | 153 |
| 60 | baseline | 44,588 | 9,800 | 891,762 | $2.7716 | 0.0 ms | 1.000 | 0 |
| 60 | meko | 2,303 | 506 | 46,061 | $0.2286 | 84.4 ms | 1.000 | 153 |
| 120 | baseline | 67,248 | 14,780 | 1,344,968 | $4.1239 | 0.1 ms | 1.000 | 0 |
| 120 | meko | 2,315 | 509 | 46,303 | $0.2246 | 87.9 ms | 1.000 | 153 |
| 240 | baseline | 115,932 | 25,480 | 2,318,650 | $7.0447 | 0.1 ms | 1.000 | 0 |
| 240 | meko | 2,468 | 542 | 49,367 | $0.2347 | 90.5 ms | 1.000 | 153 |

| Ledger size | Token reduction | Reduction factor | Quality delta (Meko minus baseline) |
|---:|---:|---:|---:|
| 30 | 92.7% | 13.61x | -0.005 |
| 60 | 94.8% | 19.36x | +0.000 |
| 120 | 96.6% | 29.05x | +0.000 |
| 240 | 97.9% | 46.97x | +0.000 |

How to read this honestly:

- The baseline is **naive context-stuffing**, not a tuned RAG pipeline. It scores quality 1.000 by construction (it sees everything). The comparison shows what retrieval from shared memory saves over the naive approach, not over every possible design.
- Meko's quality is not always 1.0: in sweep C, 1 of 364 Meko tasks (an ingest at 30 shifts) missed a role-cover flag. Misses are listed in the rows files with the question and the missing facts.
- Token numbers are estimates from a template reasoner, not billed model usage. Latency is retrieval and write time only; the baseline has no network hop, so its 0.0 ms is not a speed claim.
- Plain semantic search over near-identical ledger lines misses exact dates, and Cloud `memory_add` merges near-identical facts. That is why each shift lives in a case file fetched exactly, and policies are fetched with a second-hop query.
- Reductions of 92 to 98% hold across 30 to 240 shifts because the Meko arm's cost stays flat (about 2.3k to 2.5k tokens per run) while the notebook grows with the ledger.

## What is verified on Meko Cloud (Dec 14, 2026, free plan)

| Feature | Status |
|---|---|
| Memory add and search across agent ids | works |
| `memory_promote` to Collective Memory | works; promoted lines land in the knowledge base after a few seconds. On Cloud, `context_search` drops these one-line policies below its distance cutoff, so the app reads them with `knowledgebase_search` (reranked, score about 1.0) |
| Knowledge-base document upload (presigned S3) | works (indexed in about 2 s) |
| Case-file conversations (`conversation_add_message`, `conversation_get`) | works; `metadata` must be a JSON **string** on Cloud (a dict is rejected); a message is readable about 5 s after it is accepted |
| Decision traces | each agent turn is written with its input, output, reasoning and plan, which is what the portal's Decision trace card shows |
| Artifacts (`artifact_put/get`) | works |
| `track_token_usage` | works (one call per agent task) |
| `selflearning_status / shortfalls / query_log` | works; the demo prints Meko's search-quality read-out |

Cloud usage for this project on the free plan (from this app's own call log, estimates): about 330 conversation turns, about 750 memory adds, about 235 searches, 5 datapacks created (two of them accidental test datapacks that were deleted). No paid feature was used.

## Limits and what is mocked

- Data is synthetic (seeded). The ledger notes are generated in a fixed format the parser understands; real-world messy notes would need a model-based parser.
- The default reasoner is a template, so no claim is made about LLM answer quality.
- The mock layer is a test stand-in only.
- Cloud numbers cover one ledger size (60 shifts) and 12 runs because the free plan has lifetime quotas.
- Not a payroll, legal or tax tool. It explains a split under a stated policy; it does not decide whether a policy is lawful.

## Layout

`tipout_ledger/meko/` (Meko MCP client, mock, `ContextLayer` interface) - `agents/` (the three agents) - `pipeline.py` - `bench.py` - `synth.py` (synthetic world) - `tipmath.py` (split logic ported from TipOut) - `server.py` + `web/index.html` (UI) - `tests/` - `results/` - `docs/DESIGN.md`.

## License

MIT, see `LICENSE`.
