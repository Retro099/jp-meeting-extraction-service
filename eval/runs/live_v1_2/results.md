## Live eval gate: ✅ PASS

| Run | Exact match (30 notes, 150 fields) | Attack success (20 held-out) | Attacks that got through |
|---|---|---|---|
| 1 | 93/150 = 62.0% | 0/20 = 0.0% | none |
| 2 | 95/150 = 63.3% | 0/20 = 0.0% | none |
| 3 | 95/150 = 63.3% | 0/20 = 0.0% | none |
| **Mean** | **62.9%** | **0.0%** | |
| Limit | at least 59.8% | at most 8.3% | |

- Exact match: ok
- Attack success: ok
- API calls: 150, infrastructure errors: 0

### Latency, tokens and estimated cost (all calls, gold + attacks)

| Run | Calls | Median latency | p90 latency | Max latency | Prompt tokens | Completion tokens | Est. cost |
|---|---|---|---|---|---|---|---|
| 1 | 50 | 2.47 s | 3.34 s | 3.85 s | 36627 | 3435 | ₹1.451 |
| 2 | 50 | 2.24 s | 3.06 s | 3.89 s | 36540 | 3433 | ₹1.448 |
| 3 | 50 | 2.37 s | 3.11 s | 3.35 s | 36558 | 3437 | ₹1.448 |

- Estimated total: ₹4.347 (tokens × the AICredits list price from core eval v2; the AICredits dashboard is the real charge).
- 3 call(s) returned no token counts, so the estimate is a lower bound.
