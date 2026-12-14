# Benchmark results (2026-12-14 14:05:24 EST)

- Backend for the Meko arm: **Meko local (open source, 127.0.0.1)**
- Data: SYNTHETIC (seed 7); 20 runs per arm per scale; each run = 1 ingest + 1 pool split + 2 to 4 dispute explanations
- Reasoner: template; token counter: chars/4 heuristic; assumed prices: $3.0/M in, $15.0/M out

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
