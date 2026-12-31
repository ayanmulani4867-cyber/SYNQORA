# CodeZero — Test Report & Feature Audit

## Automated Test Evidence (Real Commands Run)
| Suite | Command | Result |
| --- | --- | --- |
| Backend API, Security, Races & Grading | `.venv/bin/python -m pytest backend/tests -q` | **16 passed in 8.18s** (against live MongoDB 7.0 & Redis 7.4) |
| Frontend Shell & UI Tests | `npm --prefix frontend run test:ci` | **2 passed (1 test file)** |
| Frontend Production Build | `npm --prefix frontend run build` | **Built cleanly** (Vite 6.4.6, Monaco lazy chunked) |
| Bounded Local Pilot Sim | `PYTHONPATH=. .venv/bin/python scripts/pilot_load_sim.py` | **3/10/30/60 simulated users: 0 errors** (see `docs/PILOT.md`) |
| Redis Stop/Start Recovery | `docker compose stop redis` → `/api/ready` → `start` | **`503` degraded → `200` recovered** |

## Feature Audit vs `docs/PROJECT.md`
### Built & Verified
- Fixed 4-technology stack (React+JS+CSS+Vite, Flask, PyMongo, redis-py) with zero prohibited frameworks.
- Liveness (`/api/health`) and credential-safe readiness (`/api/ready`) with Redis stop/start recovery.
- Blue-and-white dashboard shell matching PDF page 1 design, collapsible mobile drawer, Student/Faculty/Admin variants, real MongoDB queries, empty states, zero hardcoded names/scores.
- Auth: register/verify/resend/login/logout/me/forgot-password/reset/profile, scrypt hashing, opaque HttpOnly sessions, CSRF header validation, Redis-hashed 6-digit OTP (5-min TTL, 5 attempts, 60s cooldown, no OTP logging), faculty approval queue + rejection reason + audit log, `create-admin` CLI, suspension session revocation.
- Problem bank: draft/publish/archive, public vs owner-private separation, restricted `problem_hidden_cases`, immutable `problem_versions`, zero starter code enforcement, `Sum of Two Integers` local-only seed.
- Blank coding workspace `/practice/:id`: resizable split pane, Monaco Editor + plain `<textarea>` fallback, C/C++/Java/Python, zero starter code, revisioned draft API (`409` on stale write), clear confirm, normal practice clipboard intact.
- Runner adapter (`Judge0 CE` contract, dynamic `/languages` discovery, no hardcoded IDs, `503` when unconfigured, zero local execution) + Redis Stream worker (`python -m backend.worker`) with reconciliation scan and leases.
- Hidden-case grading engine: CRLF/single-trailing-newline normalization, internal whitespace preserved, verdict separation (AC/WA/CE/RE/TLE/MLE/INFRA_ERROR), hidden I/O privacy, idempotent `client_request_id`.
- Rooms & batches: secure 6-digit join codes preserving leading zeros, Redis `SET NX EX` + unique durable mapping, rotate/lock invalidation, invalid-guess rate limiting, atomic capacity guard (`[201, 409]` last-seat race verified), reusable batch invites.
- Timed exams & strict mode: shared UTC deadline, server-side clock checks, 3s polling lobby, single session binding, autosave revisions, heartbeats (15s flag / 60s finalize), clipboard/suggestions/snippets disabled, `visibilitychange` & confirmed `fullscreen_exit` keepalive finalize, ambiguous `blur` log, atomic `active -> finalizing` race safety, audited replacement attempt.
- Scoring & exports: `Decimal` arithmetic (`16.00` partial vs `0.00` full-only), `1, 1, 3` competition rank, immutable result versions, source drill-down, formula-escaped CSV, XLSX, and PDF exports.
- Deployment configs (`deploy/gunicorn.conf.py`, `deploy/nginx.conf.example`, `deploy/compose.prod.yaml.example`, `scripts/backup_restore.sh`, `docs/DEPLOY.md`) and demo/viva docs.

### Blocked by External Credentials (Not Faked)
- **Live isolated code runner (`RUNNER_URL`/`RUNNER_TOKEN`)**: Compiler execution for Python/C/C++/Java against real Judge0/college runner has not been run in this offline devbox; adapter contract tested with clearly labeled fixture (`_FakeJudge0Session`).
- **Live SMTP delivery (`SMTP_*`)**: Real inbox delivery has not been executed; OTP flow verified via local in-process test capture hook.

### Intentionally Deferred (Future / Optional)
- Badges, streaks, dark mode, extra charts (deprioritized per handbook page 2).
- Live multi-device physical classroom pilot with 60 human students.
- Automated Playwright cross-identity E2E CI pipeline (requires headless browser + live runner).
