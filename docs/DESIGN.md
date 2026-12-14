# TipOut Ledger Agents: design for ContextCon

Status: built; runs on local open-source Meko and on Meko Cloud (free plan), verified Dec 14, 2026 (ET). See README for the verified Cloud feature table and benchmark numbers.

## 1. What the rules require (read from the two ContextCon pages)

- Use **Meko (mekodata.ai) as the context layer**; demo video **under 5 minutes** (screen recording is fine); **public repo with setup steps**. Omar is already registered.
- Prizes: $10K across 5 awards: $4,000, $2,500, $1,500, **$1,000 best shared-memory use**, $1,000 people's choice.
- Judging: Meko use 30, impact 25, tech 20, innovation 15, presentation 10.
- Themes (pick at submission): "Do More With Fewer Tokens" is the primary fit (benchmark), "Show Your Work" is secondary (decision traces).
- Deadline Jan 18, 2:59 AM ET comes from the task text, not the pages; target submission **Jan 16**.
- Eligibility FAQ wording: "working professionals and early-career developers". Confirm Omar qualifies before submitting.

## 2. Idea

Restaurant tip pools are disputed constantly, and an honest answer needs facts spread over time: the shift, who worked what role, the policy in force that date, and the ruling behind a weight change. Three agents hand work to each other **only through Meko**: shift-log -> pool-calc -> dispute explainer. A benchmark shows what shared memory saves versus giving every agent the whole notebook. Real user (a restaurant manager and the staff who ask "why is my share this?"), real problem, extends Omar's own TipOut project. Data is synthetic and labeled.

## 3. Architecture

```
 manager's raw note --> [Shift-log agent] --writes--> Meko  <--reads/writes-- [Pool-calc agent]
                                                      ^  |
                                  policies + rulings  |  |  case file per shift (conversation)
                                  (promoted memory)   |  v
                          staff question ------> [Dispute explainer] --writes--> "explained before" memory
```

- `ContextLayer` interface (`meko/base.py`) with three implementations: MCP client for Meko local/Cloud, and a labeled mock for offline tests.
- Agents hold no state between calls; everything they know comes from Meko.
- Reasoner is pluggable (template by default, OpenAI-compatible optional).

## 4. Meko features, and why each is used (rubric: Meko use, 30)

| Feature | Role | Shared-memory angle |
|---|---|---|
| Conversation per shift ("case file") | exact, ordered record of what each agent did to a shift | all three agents append to and read the same file, tagged by agent id; doubles as the decision trace |
| Memory (`memory_add`) | roster, roles, ops notes, "I already explained this" | written by one agent id, found by another |
| `memory_promote` to Collective Memory | policies and rulings | explicit promotion of private memory to knowledge every agent reads |
| Knowledge base + `context_search` | policy/ruling lookup (two-hop: find the policy id, then fetch it), handbook doc | hybrid search with Meko's relevance bands used for confidence |
| Artifacts | payout sheet by content hash | pool-calc writes, dispute explainer fetches by hash |
| Decision traces | each turn's input, output, reasoning and plan | the UI's "why the agent did that" panel mirrors it |
| Self-learning, `track_token_usage` | Meko's own read-out of weak searches; per-task token accounting | Cloud; verified Dec 14 |

Best shared-memory award angles: cross-agent provenance ("written by shift-log, read by dispute-explainer"), a promoted policy layer, case files, and never solving the same dispute twice (second asker is answered from the first's explanation).

### Retrieval lesson (include in the writeup, it shows real use)

Semantic search over hundreds of near-identical ledger lines is ~85% recall on exact date keys, and `run_id` scoping behaved as a flaky post-filter. Fix: exact things (a shift) go in per-shift case files fetched with `conversation_get`; fuzzy things (policy meaning) go through search, with a second-hop query for the exact policy id. Benchmark quality went from 0.28-0.76 on those tasks to ~0.98-1.00 overall.

## 5. Benchmark method (rubric: tech 20, Meko use 30)

Same agents, same inputs, two arms: whole-notebook context vs Meko recall. 20 runs per arm per scale (30, 60, 120, 240 shifts); each run = 1 ingest + 1 split + 2-4 disputes. Tokens = chars/4 of the prompt that would be sent; quality = required facts present vs generator truth; latency and search counts recorded. Reported honestly: baseline is naive, quality is not always 1.0 for Meko, tokens are estimates, the run used local Meko. Result (local, 30-240 shifts): about 93% to 98% fewer tokens (13x to 47x), quality 0.995 to 1.000. Cloud (60 shifts, 12 runs): 93.4% fewer tokens (15.2x), quality 1.000, but about 14 s per task of latency. Files: `results/benchmark-*.{md,json}`.

## 6. Demo flow (under 5 min, screen recording; Omar need not appear)

Run `python -m tipout_ledger serve` and use the UI, with the Meko portal on a second tab (Cloud) for the trace.

| Time | Show | Line to say |
|---|---|---|
| 0:00-0:25 | UI banner "SYNTHETIC DATA"; the problem | "Tip disputes need facts from three places. Here is what happens when agents share memory." |
| 0:25-0:50 | Import ledger; token meter shows whole-notebook cost | "A normal agent would be handed about 12,000 tokens of notebook every call." |
| 0:50-1:30 | Shift-log agent: paste note, flags found | "It checks the roster in Meko and writes the shift." |
| 1:30-2:00 | Pool-calc: only date and service | "It was never told the shift. It found it in shared memory." |
| 2:00-3:00 | Dispute explainer: amount question, then the provenance and decision trace | "It reads what the other two wrote, plus policy and ruling. Each line shows which agent wrote it." |
| 3:00-3:30 | Ask again, then the weight question twice (different asker) | "Second time it reuses the answer: no recompute." |
| 3:30-4:00 | Ask about an unlogged shift: gap flagged; log it; ask again | "It says what is missing instead of guessing; then it closes the gap." |
| 4:00-4:45 | Benchmark panel / results table; mention failures honestly | "About 96% fewer tokens at 120 shifts, quality not perfect, here is where it missed." |
| 4:45-5:00 | Repo and close | "Open source, runs free on local Meko." |

## 7. Scoring checklist

- [x] Meko use (30): conversations, memory, promote, KB, artifacts, traces, search bands, datapack metrics, cross-agent provenance; verified on real local Meko. [x] Cloud-only paths verified (KB upload, track_token_usage, selflearning, promote, case files).
- [x] Impact (25): real dispute workflow, extends TipOut; no fabricated users or metrics.
- [x] Tech (20): interface + mock, 20 tests (live-Meko tests included), benchmark harness, stdlib-only, no secrets in code.
- [x] Innovation (15): case-file pattern for exact recall, never-solve-twice, gap loop, honest benchmark with failures.
- [ ] Presentation (10): record the screen video, short deck, README screenshots (one UI shot exists).
- [ ] Public GitHub repo, link in the submission; [ ] pick theme; [ ] Omar approves the submission.

## 8. Risks

- Cloud behaviours differ from local (search quality, presigned upload). Mitigation: run the headline benchmark on Cloud, keep the claims scoped to what was run.
- Free Cloud quotas are lifetime (1,000 searches): budget about 250 for the Cloud benchmark; run sweeps locally.
- Baseline critique ("naive"): stated openly in the README.
- Eligibility wording; confirm before submission.
