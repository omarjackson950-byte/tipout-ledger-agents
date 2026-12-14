# Benchmark results (2026-12-14 14:50:41 EST)

- Backend for the Meko arm: **Meko Cloud (cloud.mekodata.ai)**
- Data: SYNTHETIC (seed 7); 12 runs per arm per scale; each run = 1 ingest + 1 pool split + 2 to 4 dispute explanations
- Reasoner: template; token counter: chars/4 heuristic; assumed prices: $3.0/M in, $15.0/M out

| Ledger size (shifts) | Arm | Tokens / run | Tokens / task | Total tokens | Est. cost | Latency / task | Quality | Searches |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 60 | baseline | 38,221 | 8,339 | 458,647 | $1.4342 | 0.0 ms | 1.000 | 0 |
| 60 | meko | 2,512 | 548 | 30,149 | $0.1452 | 14002.8 ms | 1.000 | 94 |

| Ledger size | Token reduction | Reduction factor | Quality delta (Meko minus baseline) |
|---:|---:|---:|---:|
| 60 | 93.4% | 15.21x | +0.000 |
