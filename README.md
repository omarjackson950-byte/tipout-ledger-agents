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
| **Self-learning / token tracking** | Cloud-only calls (`selflearning_status`, `track_token_usage`) are wired in but **not verified**, see "What is verified" |

## Run it

Needs Python 3.10+. No third-party packages (pytest only for tests). Everything costs $0 by default.

```bash
# 1. a free local Meko (open source, Apache 2.0, one binary, no account)
curl -fsSL https://mekodata.ai/install.sh | sh      # read the script first if you like
meko status                                         # the installer starts it; MCP at http://127.0.0.1:7777/mcp

# 2. this app
git clone <this repo> && cd tipout-ledger-agents
cp .env.example .env                                # optional; auto-detects local Meko
python -m tipout_ledger info                        # shows which backend it will use
python -m tipout_ledger demo                        # scripted walk-through of all three agents
python -m tipout_ledger serve                       # UI at http://127.0.0.1:8080
python -m tipout_ledger bench --runs 20 --scales 30,60,120,240 --save
python -m pytest                                    # 20 tests; live-Meko tests skip if none is running
```

**Meko Cloud instead of local:** sign up at https://cloud.mekodata.ai, create a key under Settings > API Keys (starts `mko_tkn_`), then `export MEKO_API_KEY=...` and `MEKO_BACKEND=cloud`. Free Cloud limits are lifetime (1,000 context searches, 1,000 conversation turns, 10 datapacks), so the app reuses one datapack (`MEKO_DATAPACK`) and caps searches per process (`MEKO_MAX_SEARCHES`).

**No Meko at all:** `MEKO_BACKEND=mock` uses an in-memory BM25 stand-in, labeled **"MOCK, not Meko"** in the UI, CLI and benchmark output. It exists for offline tests and CI. Never read its numbers as Meko results.

### Environment variables

See `.env.example`. `MEKO_BACKEND` (auto|cloud|local|mock), `MEKO_API_KEY`, `MEKO_MCP_URL`, `MEKO_LOCAL_TOKEN` (else the app runs `meko token`), `MEKO_DATAPACK`, `MEKO_MAX_SEARCHES`, `LLM_PROVIDER` (template|openai), `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `PRICE_IN_PER_MTOK`, `PRICE_OUT_PER_MTOK`. No secret is in the code; keys come only from the environment or an untracked `.env`.

### LLM

Default is an offline **template reasoner** (no model call, cost $0): the agents' arithmetic and wording are deterministic, so the benchmark isolates the effect of *context*. Set `LLM_PROVIDER=openai` with any OpenAI-compatible endpoint (Ollama, Groq and OpenRouter free models work) to have a model phrase the answers; if the call fails the agent falls back to the template draft.

## Benchmark: same agents, with and without Meko

Method: for each ledger size, 20 independent runs per arm; each run = 1 ingest, 1 pool split, 2 to 4 dispute explanations on new synthetic shifts, with the same inputs in both arms.

- **baseline ("notebook")**: the whole ledger (every shift, payout, policy, ruling, roster and ops note) is placed in every agent's prompt.
- **meko**: each agent retrieves only what it needs from shared Meko memory.
- Tokens are the size of the prompt the agent would send, estimated as characters/4 (a heuristic, not a vendor tokenizer). Cost uses the assumed prices in `.env.example`.
- Quality is scored against the generator's ground truth: required facts (amount, policy id, ruling, gap flagged when a shift is missing) present in the answer.

Results from the committed run (`results/benchmark-latest.md`, local open-source Meko, 2026-12-14):

| Ledger size (shifts) | Arm | Tokens / run | Tokens / task | Total tokens | Est. cost | Latency / task | Quality | Searches |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 30 | baseline | 32,517 | 7,147 | 650,339 | $2.0512 | 0.0 ms | 1.000 | 0 |
| 30 | meko | 2,451 | 539 | 49,029 | $0.2411 | 94.4 ms | 1.000 | 153 |
| 60 | baseline | 44,588 | 9,800 | 891,762 | $2.7716 | 0.0 ms | 1.000 | 0 |
| 60 | meko | 2,380 | 523 | 47,605 | $0.2328 | 96.4 ms | 0.978 | 154 |
| 120 | baseline | 67,248 | 14,780 | 1,344,968 | $4.1239 | 0.1 ms | 1.000 | 0 |
| 120 | meko | 2,360 | 519 | 47,200 | $0.2265 | 100.6 ms | 0.989 | 154 |
| 240 | baseline | 115,932 | 25,480 | 2,318,650 | $7.0447 | 0.1 ms | 1.000 | 0 |
| 240 | meko | 2,424 | 533 | 48,470 | $0.2320 | 96.5 ms | 1.000 | 153 |

| Ledger size | Token reduction | Reduction factor | Quality delta (Meko minus baseline) |
|---:|---:|---:|---:|
| 30 | 92.5% | 13.26x | +0.000 |
| 60 | 94.7% | 18.73x | -0.022 |
| 120 | 96.5% | 28.5x | -0.011 |
| 240 | 97.9% | 47.84x | +0.000 |

How to read this honestly:

- The baseline is **naive context-stuffing**, not a tuned RAG pipeline. It scores quality 1.000 by construction (it sees everything). The comparison shows what retrieval-from-shared-memory saves over the naive approach, not over every possible design.
- Meko's quality is **not** 1.0 at every size: 4 of the 364 Meko tasks in this run missed a fact (a dropped policy or ruling line, one calc where the shift record was not found). The failures are in `results/benchmark-rows.json` with the question and the missing facts. A plain semantic search over near-identical ledger lines misses exact dates; that is why shifts live in per-shift case files that are fetched exactly, and policies are fetched with a second-hop query.
- Token numbers are estimates from a template reasoner, not billed model usage. Latency is Meko's retrieval only (about 95 ms per task here), the baseline has no network hop.
- These numbers are from the **open-source local Meko**, not Meko Cloud.

## Limits and what is mocked

- Data is synthetic (seeded). The ledger notes are generated in a fixed format the parser understands; real-world messy notes would need a model-based parser.
- The default reasoner is a template, so no claim is made about LLM answer quality.
- The mock layer is a test stand-in only.
- Cloud-only paths (presigned knowledge-base upload, `track_token_usage`, `selflearning_*`) are written to Meko's documented API but were not exercised against Cloud when this was written. The knowledge-base upload for local Meko uses its file-path tool (verified locally); the Cloud presigned-URL upload is the unverified path.
- Not a payroll, legal or tax tool. It explains a split under a stated policy; it does not decide whether a policy is lawful.

## Layout

`tipout_ledger/meko/` (Meko MCP client, mock, `ContextLayer` interface) - `agents/` (the three agents) - `pipeline.py` - `bench.py` - `synth.py` (synthetic world) - `tipmath.py` (split logic ported from TipOut) - `server.py` + `web/index.html` (UI) - `tests/` - `results/` - `docs/DESIGN.md`.

## License

MIT, see `LICENSE`.
