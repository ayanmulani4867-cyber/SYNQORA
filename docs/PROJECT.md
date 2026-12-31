# CodeZero — Project Specification

## Problem Statement
Academic programming exams often rely on loose scripts, local compilers, or cluttered platforms that leak boilerplate code and lack strict classroom workflows. CodeZero is a focused online programming exam and practice platform where students write complete programs from a blank editor, faculty run timed classroom tests using six-digit join codes, an isolated runner grades hidden test cases, and admins govern accounts, approvals, and public content.

## Objectives
1. Enforce full-program problem solving: every new user, question, language, and attempt starts with zero starter code characters.
2. Provide a clean, accessible blue-and-white workspace for Students, Faculty, and Admins.
3. Run secure, race-safe classroom exams with email-verified identities, atomic capacity guards, server-authoritative UTC timing, autosave revision control, and strict-mode monitoring.
4. Keep permanent state authoritative in MongoDB, temporary coordination in Redis, and untrusted code execution strictly isolated outside Flask and its worker.
5. Produce transparent, reproducible reports (CSV, XLSX, PDF) with exact Decimal arithmetic and competition ranking.

## Locked Application Stack
| Layer | Technology | Rules |
| --- | --- | --- |
| Frontend | React.js, JavaScript (JSX), Standard CSS, Vite | Vite is build/dev tooling only; no Node backend, Next.js, or Tailwind. |
| Backend | Python 3.12, Flask | REST API under `/api`; separate Python worker (`python -m backend.worker`) shares codebase. |
| Primary Datastore | MongoDB (via PyMongo) | Authoritative permanent records, unique indexes, conditional updates, UTC timestamps. |
| Coordination Store | Redis (via redis-py) | Ephemeral OTP digests, rate limits, room-code reservations, sessions/presence cache, streams. Losing Redis must never reopen an exam or erase marks. |
| Code Execution | Approved isolated HTTP runner API (Judge0 CE contract) | Controlled via `RUNNER_URL` and `RUNNER_TOKEN`. Never execute student code inside Flask or worker. When unconfigured, return HTTP 503. |

## Supporting Libraries (Minimal Set)
Exact pinned versions are recorded in `backend/requirements.txt` and `frontend/package-lock.json` and documented in `docs/DECISIONS.md`.
- **Backend**: `Flask`, `pymongo`, `redis`, `python-dotenv`, `Werkzeug` (scrypt/pbkdf2 password hashing), `requests` (runner HTTP client), `openpyxl` (XLSX export), `reportlab` (PDF export), `gunicorn` (production WSGI config), `pytest` (tests).
- **Frontend**: `react`, `react-dom`, `react-router-dom`, `monaco-editor` + `@monaco-editor/react` (with plain accessible `<textarea>` fallback), `lucide-react` (icons), `vitest` + `@testing-library/react` + `@testing-library/jest-dom` + `jsdom` (tests).

## Roles & Permissions (Only 3 Roles)
| Capability | Student | Faculty (Pending) | Faculty (Approved) | Admin |
| --- | --- | --- | --- | --- |
| Public practice problems & blank editor | Yes | Yes | Yes | Yes |
| Run & submit practice code (when runner configured) | Yes | Yes | Yes | Yes |
| Join test room by 6-digit code / batch invite | Yes | Yes (if not host) | Yes (if not host) | Yes |
| Create/edit/archive private question bank | No | No | Yes (own only) | Yes (all) |
| Create/manage private classroom tests & batches | No | No | Yes (own only) | Yes (all) |
| Create/publish public problems & public contests | No | No | No | Yes |
| Approve/reject faculty applications | No | No | No | Yes |
| Suspend/reinstate users, inspect audit logs & worker health | No | No | No | Yes |
| View released personal results | Yes | Yes | Yes | Yes |
| View test host reports & source drill-down | No | No | Own tests only | All tests |

## Core Product Invariants
- **Blank Editor Guarantee**: Zero starter code, imports, signatures, comments, or `main` stubs are stored or injected. Java `Main` class rules are shown only in the problem statement pane.
- **Role & Faculty Gate**: Email verification (OTP) and admin approval for faculty are separate checks. Verified faculty remain `faculty_status: "pending"` and cannot create tests or private bank questions until approved.
- **Hidden Test Isolation**: Sample cases live in the problem document; hidden cases live in a restricted `problem_hidden_cases` collection. Hidden inputs, expected outputs, raw stdout, and echoed diagnostics are never returned to students or logged.
- **Server Timing & Single Transition**: All timestamps are UTC ISO-8601. Device clocks are never trusted. Formal exam attempts finalize via a conditional `active -> finalizing` MongoDB update so exactly one finalization reason wins.
- **Redis Ephemerality**: MongoDB stores durable jobs, receipts, results, and exam states. Redis accelerates OTP expiry, rate limits, active room lookups, and stream queuing with reconciliation from MongoDB.
- **No Unapproved Execution**: Without a configured `RUNNER_URL` (e.g., Judge0 CE or college runner), `/api/runs` and `/api/submissions` refuse execution with HTTP `503 Service Unavailable`.

## Design Reference
Visual layout follows page 1 of `CodeZero-Antigravity-Guide-m6trpp.pdf` (blue-and-white theme):
- 224 px white sidebar (collapsible drawer on mobile/tablet)
- Slim top bar with search (`Ctrl/⌘ K`), notification bell, and profile menu
- Colors: `#0055FF` primary, `#F8FAFC` canvas, `#0F172A` dark navy text, 12 px border radius, thin `#E2E8F0` borders, subtle shadows, `Inter` font with system fallback
- Pale blue welcome banner with `Explore Problems` CTA and an original laptop illustration (never embedding personal screenshots or personal names/scores)
- Four KPI summary tiles, two-column `Continue Practice` + `Your Progress` ring (with text labels below), `Upcoming Tests` with `Join Test`, and `Recent Activity`
- `docs/dashboard-reference.png` is git-ignored so personal reference screenshots are never committed.

## Phase Roadmap (01–15)
1. **01 — Foundation**: `frontend/`, `backend/`, `compose.yaml` (`mongo` & `redis` only), `.env.example`, `/api/health`, `/api/ready`, Vite proxy, smoke tests.
2. **02 — Dashboard Shell**: Reusable blue-and-white app shell, Student/Faculty/Admin variants, collapsible drawer, empty states, keyboard/focus/responsive layout (390/768/1440 px).
3. **03 — Auth & Roles**: `/api/auth/*`, normalized unique email/username, password hashing, opaque server sessions, HttpOnly/SameSite/Secure cookies, CSRF protection, Redis-hashed 6-digit OTP via SMTP (5-min TTL, 5 attempts, 60s resend), faculty approval queue, `create-admin` CLI, session revocation.
4. **04 — Question Bank**: Admin editor, student library, approved faculty private bank, draft/publish/archive, immutable versions, restricted hidden-case collection, indexes, pagination, local seed (`Sum of Two Integers`).
5. **05 — Blank Coding Workspace**: `/practice/:id`, resizable split pane, Monaco + textarea fallback, C/C++/Java/Python, zero starter code, authenticated draft APIs with increasing `revision` and stale-write rejection.
6. **06 — Runner Adapter & Worker**: `discover_languages`, `submit`, `poll`, `normalize_result` (Judge0 CE contract, dynamic language resolution), `POST/GET /api/runs`, `python -m backend.worker` Redis Stream consumer group, 503 when unconfigured.
7. **07 — Hidden Grading**: `POST/GET /api/submissions` with client request ID, frozen snapshot, CRLF/final-newline normalization, exact internal whitespace, verdict separation (AC/WA/CE/RE/TLE/MLE/INFRA_ERROR), leases, retries, reconciliation scan.
8. **08 — Rooms & Batches**: Faculty pages (`My Tests`, `Question Bank`, `My Batches`, `Create Test`), `POST /api/tests`, `POST /api/tests/join`, secure 6-digit codes preserving leading zeros, Redis `SET NX EX` + durable mapping, atomic seat guard, Remove/Lock/Start, reusable batch invites.
9. **09 — Timed Exams**: `draft`/`waiting`/`running`/`grading`/`completed`/`cancelled`, shared UTC start/deadline, scheduled start worker check, rules/readiness/waiting room polling every 3s with backoff, single active session per attempt, autosave revisions, Finish Test, overdue sweep, immutable receipt.
10. **10 — Strict Exam Mode**: Consent dialog, user-gesture fullscreen (graceful unsupported explanation), disabled suggestions/snippets/drop/cut/copy/paste in exam UI & Monaco commands, `visibilitychange` & fullscreen-exit keepalive finalize, ambiguous `blur` review log, 15s flag / 60s disconnect heartbeat policy, single-editor reload guard, conditional `active -> finalizing` update, audited replacement.
11. **11 — Scoring, Ranks & Exports**: `Decimal` arithmetic, partial vs full-only, zero-case publish rejection, competition rank (`1, 1, 3`), separate infra-error & violation display, host table & authorized source drill-down, CSV/XLSX/PDF exports with formula escaping.
12. **12 — Real Data Dashboards**: Live MongoDB queries for Student/Faculty/Admin views, distinct solved vs accepted judged submissions, attendance (absent only for known roster), admin account/moderation/audit/worker health controls, profile & opt-in display name in public standings, scoped caching & pagination, no preview routes or hardcoded counts.
13. **13 — Classroom Pilot**: Guarded test-DB pilot fixtures, integration suite covering races/recovery/strict mode/privacy, bounded local load simulation script, `docs/PILOT.md`.
14. **14 — Deployment Prep**: Production WSGI (`gunicorn`), same-origin reverse-proxy sample (`nginx`), `compose.prod.yaml`, backup/restore scripts, retention policy, `docs/DEPLOY.md`.
15. **15 — Final Demonstration**: `docs/DEMO.md`, `docs/TEST-REPORT.md`, `docs/API.md`, `docs/DATA-MODEL.md`, `docs/VIVA.md` (15 grounded viva Q&A), updated `README.md`, honest feature audit.
