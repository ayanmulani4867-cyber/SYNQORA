# CodeZero — Architecture & Technology Decisions

This log records locked stack decisions, pinned supporting dependencies, and design rationales.

## ADR-001: Fixed Four-Technology Stack
- **Decision**: React.js (JavaScript/JSX + Vanilla CSS, built by Vite), Python Flask, MongoDB via PyMongo, Redis via `redis-py`.
- **Rationale**: Matches the CSE Mega Project constraint—no Node backend, Next.js, TypeScript, alternative API frameworks (FastAPI/Django), SQL application DB, Firebase, or Tailwind CSS.

## ADR-002: MongoDB as Authoritative Store, Redis as Ephemeral Coordination
- **Decision**: Every durable entity (users, pending registrations, faculty applications, problems, immutable problem versions, hidden test cases, drafts, execution jobs, submissions, tests, batches, memberships, attempts, exam events, result versions, audit logs) lives in MongoDB. Redis holds only ephemeral TTL/coordination state (OTP keyed digests, rate-limit buckets, session mirror/fast lookup, active 6-digit room-code reservations via `SET NX EX`, presence heartbeats, short-TTL dashboard cache, and Redis Stream delivery).
- **Rationale**: Losing Redis must never erase marks, lose submitted code, reopen a closed exam, or corrupt capacity counts. Worker reconciliation scans MongoDB for queued jobs missing from Redis.

## ADR-003: Strict Isolated Execution Boundary
- **Decision**: Student source code is never executed via `subprocess`, `exec`, `eval`, or container-in-container inside Flask or `backend.worker`. `backend/services/runner_adapter.py` talks exclusively to an operator-configured HTTP runner endpoint (`RUNNER_URL` + `RUNNER_TOKEN`) implementing the Judge0 CE API contract (`GET /languages`, `POST /submissions?base64_encoded=true&wait=false`, `GET /submissions/{token}?base64_encoded=true`). When `RUNNER_URL` is absent, execution APIs return `503 Service Unavailable`.
- **Rationale**: Running untrusted student code on the API host risks credential theft, fork bombs, filesystem destruction, and cross-student answer leakage. Language IDs are resolved dynamically from `/languages`, never hardcoded.

## ADR-004: Zero Starter Code Policy
- **Decision**: Problem schemas intentionally forbid any `starter_code` field. Drafts start as `""` (0 characters) per `(user_id, context_type, context_id, problem_id, language)`. Java `public class Main` entry requirements are documented inside the problem statement text.
- **Rationale**: CodeZero assesses complete program writing including input parsing, data structures, and output formatting.

## ADR-005: Opaque Server Sessions + Double-Submit CSRF + Keyed OTP Digests
- **Decision**: Sessions use 32-byte cryptographically random opaque tokens stored hashed (SHA-256) in MongoDB `sessions` (with Redis lookup cache), sent as `HttpOnly`, `SameSite=Lax`, and `Secure` (when HTTPS / production) cookies. All mutating requests require `X-CSRF-Token` matching the session/cookie CSRF token (`hmac.compare_digest`). OTP codes are generated with `secrets.randbelow(1_000_000)` formatted with leading zeros, stored only as `HMAC-SHA256(SECRET_KEY, purpose:applicant_id:code)` in Redis with 300s TTL, max 5 attempts, 60s resend cooldown, and never logged.
- **Rationale**: Server-side sessions enable instant revocation on logout, password reset, or admin suspension; keyed HMAC prevents brute-forcing or reading raw OTPs if Redis is inspected.

## ADR-006: Immutable Question Versions & Restricted Hidden Cases
- **Decision**: Problem metadata and public sample cases live in `problems`. Every publish/save snapshot writes an immutable document in `problem_versions` referenced by exams (`test.questions[].version_id`). Hidden inputs and expected outputs live in `problem_hidden_cases` and are never projected by public endpoints or stored in client state/localStorage.
- **Rationale**: Editing a problem later cannot retroactively invalidate an existing exam or leak private grading keys to browsers.

## ADR-007: Conditional Atomic Attempt Finalization
- **Decision**: Manual finish, timer expiry sweep, heartbeat disconnect timeout (>60s), `visibilitychange` to hidden, and confirmed fullscreen exit all route through one `finalize_attempt()` service that executes an atomic MongoDB `find_one_and_update` matching `{"_id": attempt_id, "state": "active"}` -> `{"state": "finalizing", "finalize_reason": reason, ...}`.
- **Rationale**: Under concurrent tab-switch + expiry + Finish click, exactly one reason wins, answers freeze immediately, further writes are rejected, and grading is queued once per problem.

## ADR-008: Decimal Arithmetic & Competition Ranking
- **Decision**: Scores use Python `Decimal` (rounded only at final total to 2 decimal places using `ROUND_HALF_UP`). Partial mode computes `marks * passed / total` per question; full-only awards marks only when `passed == total`. Zero-case questions cannot be published into tests. Infrastructure errors are surfaced separately and never silently coerced to `0`. Ranking sorts by `rounded_total DESC, elapsed_server_seconds ASC` with standard competition ranks (`1, 1, 3`).

## ADR-009: Docker Compose Services & Test Isolation
- **Decision**: Root `compose.yaml` runs **only** `mongo` (`mongo:7.0`) and `redis` (`redis:7.4-alpine`) with named volumes, health checks, and `127.0.0.1`-only port bindings. Automated tests run against dedicated database `codezero_test` and Redis key prefix `codezero_test:`, and destructive pilot fixtures refuse to run against non-test database names.

## ADR-010: Supporting Library Inventory
Exact pinned versions are maintained in `backend/requirements.txt` and `frontend/package-lock.json` (updated as phases install packages).
| Package | Side | Purpose |
| --- | --- | --- |
| `Flask` | Backend | HTTP routing, request lifecycle, CLI commands |
| `pymongo` | Backend | MongoDB driver and index/atomic operations |
| `redis` | Backend | Redis client, `SET NX EX`, Streams consumer groups |
| `python-dotenv` | Backend | Explicit root `.env` loading |
| `Werkzeug` | Backend | `scrypt` password hashing & HTTP utilities (installed with Flask) |
| `requests` | Backend | HTTP client for isolated runner API |
| `openpyxl` | Backend | Safe XLSX report generation |
| `reportlab` | Backend | Clean PDF report generation |
| `gunicorn` | Backend | Production WSGI server configuration |
| `pytest` | Backend (dev) | Unit, API, integration, and race tests |
| `react`, `react-dom` | Frontend | UI rendering |
| `react-router-dom` | Frontend | Client-side routes |
| `@monaco-editor/react`, `monaco-editor` | Frontend | Code editor (with accessible `<textarea>` fallback) |
| `lucide-react` | Frontend | Consistent crisp UI icons |
| `vite`, `@vitejs/plugin-react` | Frontend (dev) | Dev proxy and production static build |
| `vitest`, `@testing-library/react`, `@testing-library/jest-dom`, `jsdom` | Frontend (dev) | Frontend smoke and component tests |
