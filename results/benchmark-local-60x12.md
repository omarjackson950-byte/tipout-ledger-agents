# Benchmark results (2026-12-14 15:19:02 EST)

- Backend for the Meko arm: **Meko local (open source, 127.0.0.1)**
- Data: SYNTHETIC (seed 7); 12 runs per arm per scale; each run = 1 ingest + 1 pool split + 2 to 4 dispute explanations
- Reasoner: template; token counter: chars/4 heuristic; assumed prices: $3.0/M in, $15.0/M out

| Ledger size (shifts) | Arm | Tokens / run | Tokens / task | Total tokens | Est. cost | Latency / task | Quality | Searches |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 60 | baseline | 38,221 | 8,339 | 458,647 | $1.4342 | 0.0 ms | 1.000 | 0 |
| 60 | meko | 2,252 | 491 | 27,021 | $0.1349 | 102.3 ms | 0.973 | 93 |

| Ledger size | Token reduction | Reduction factor | Quality delta (Meko minus baseline) |
|---:|---:|---:|---:|
| 60 | 94.1% | 16.97x | -0.027 |

finished in 11.9s
