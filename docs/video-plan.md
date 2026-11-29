# Walkthrough video script (optional, not recorded)

Retro decided on 2026-11-29 to skip the video. This script stays as an option; it is not pending work.

Goal: a 3–4 minute screen recording that lets a reviewer see the service work and see the honest numbers, without reading the code.
Fallback for when the live endpoint is off or the key is not shared. Language: English narration, Japanese subtitles (or the reverse for a JA cut).
Cost: one live `/extract` call (about ₹0.03); **no live eval run** is needed, the existing run 46193802291 is shown instead.

## Before recording
- Use a synthetic note from `eval/frozen/gold_30.jsonl` (no real customer data).
- Never show `.env`, the Lambda environment variables, or any key on screen. Use an API key in a shell variable set off-camera.
- Close notifications; 1920×1080; terminal font ≥ 16 pt.

## Script and shot list

| # | Time | On screen | Narration (EN) |
|---|---|---|---|
| 1 | 0:00–0:20 | README top: one-line summary and the "In 30 seconds" table | "This service reads a Japanese sales-meeting note and returns five CRM fields as JSON. It runs on AWS Lambda and every change is checked in CI." |
| 2 | 0:20–0:45 | Architecture diagram (`docs/architecture.md`, request flow) | "A request is authenticated, size-checked, then the note is wrapped and sent to Qwen 2.5 72B. The output goes through five checks before it is returned." |
| 3 | 0:45–1:15 | Terminal: `curl …/health`, then `POST /extract` without a key → 401 | "Health is open. Extraction needs an API key; without it you get 401 and no model call is made." |
| 4 | 1:15–1:50 | Terminal: `POST /extract` with a key and a gold note; show the 5 fields and `meta` (request id, latency, tokens, ₹ cost) | "Here are the five fields. The response also carries the request id, latency, tokens and the estimated cost in rupees." |
| 5 | 1:50–2:10 | CloudWatch Logs Insights: the matching log line found by request id (needs the step 6 code deployed first) | "Every request writes one JSON log line. No note text and no keys are logged." |
| 6 | 2:10–2:50 | GitHub Actions: CI run (green), then the live eval gate run 46193802291 and its results table (`docs/images/gate.svg`) | "On every push: lint, tests and checks on the frozen data. On demand: a paid gate runs 30 notes and 20 attacks three times. It passed at 60.2% exact match and 8.3% attack success, against limits of 59.8% and 8.3%." |
| 7 | 2:50–3:30 | `docs/failure-modes.md`: the weak fields and H004/H019 | "Where it is weak: next action and risk score low under strict match because wording differs, and two attacks still get through, one using hidden characters, one disguised as a shell command. These are the next fixes." |
| 8 | 3:30–3:45 | Repo page | "Code, tests and all numbers are in the repository." |

## Preconditions (open)
- Shot 5 needs the step 6 code deployed to Lambda (manual deploy, or the OIDC role from `docs/oidc-setup.md`).
- Shot 4 needs one paid call: Retro's approval.
- Recording, editing and subtitles: after Retro approves this plan.
