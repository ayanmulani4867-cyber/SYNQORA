# CodeZero — Classroom Pilot Report (Local Simulation)

> **Honesty Note**: All numbers below come from a **bounded local simulation** (`scripts/pilot_load_sim.py`) running Flask test-client workers against local Docker MongoDB 7.0 and Redis 7.4 on `127.0.0.1` (`codezero_test` DB, `codezero_test:` Redis prefix). Simulated threads do **not** represent live human students, real browser network variance, SMTP mail latency, or external Judge0 runner load.

## Environment
- Host: Linux x86_64 devbox, Python 3.12.16, Node.js v22.23.5
- Datastores: Docker `mongo:7.0` + `redis:7.4-alpine` (local-only ports)
- Runner API: **Not configured** (`RUNNER_URL` unset) — grading execution load was NOT benchmarked here.
- Largest tested **simulated** group: **60 concurrent participants** (waiting-room status poll + attempt start + autosave).

## Bounded Local Simulation Results (`scripts/pilot_load_sim.py`)
| Simulated Participants | Attempts Created | Errors | Status Poll p50 (ms) | Status Poll p95 (ms) | Autosave p50 (ms) | Autosave p95 (ms) | Pass / Fail |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 3 | 3 | 0 | 27.26 | 27.26 | 12.99 | 12.99 | PASS |
| 10 | 10 | 0 | 62.61 | 83.86 | 43.92 | 51.02 | PASS |
| 30 | 30 | 0 | 88.55 | 131.49 | 74.19 | 102.80 | PASS |
| 60 | 60 | 0 | 80.20 | 119.15 | 72.22 | 115.80 | PASS |

## Real Defect Caught & Fixed During Pilot Simulation
- **Defect**: On the first 60-participant run from `127.0.0.1`, `/api/tests/join` rejected participant 41 with HTTP `429` because the IP rate limiter incremented on valid classroom admissions behind a shared lab NAT IP.
- **Fix**: Updated `join_test_by_code()` in `backend/services/test_service.py` to count only **invalid/expired/missing code guesses** (`join_u_bad`, `join_ip_bad`), allowing 60+ legitimate students in one college lab to join with the real code while preserving brute-force protection.
- **Verification**: Re-ran `scripts/pilot_load_sim.py` (`60/60` joined, `0` errors) and full regression suite (`16 passed in 8.18s`).

## Remaining Pilot Checks Requiring Live External Credentials / Devices
- Live SMTP OTP email delivery latency across 2+ real inboxes.
- Live Judge0 / isolated college runner execution under 10/30/60 concurrent grading bursts.
- Physical multi-device classroom rehearsal with real Wi-Fi reconnects and browser fullscreen/tab behavior.
