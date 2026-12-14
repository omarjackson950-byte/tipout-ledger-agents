# Benchmark results (2026-12-14 15:17:51 EST)

- Backend for the Meko arm: **Meko local (open source, 127.0.0.1)**
- Data: SYNTHETIC (seed 7); 20 runs per arm per scale; each run = 1 ingest + 1 pool split + 2 to 4 dispute explanations
- Reasoner: template; token counter: chars/4 heuristic; assumed prices: $3.0/M in, $15.0/M out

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
