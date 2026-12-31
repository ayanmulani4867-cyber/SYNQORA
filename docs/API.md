# CodeZero — REST API Reference

All endpoints live under `/api`. Authenticated writes require `X-CSRF-Token` matching the server session CSRF token (`cz_csrf` cookie / login response).

| Group | Method & Path | Auth / Role | Summary |
| --- | --- | --- | --- |
| Health | `GET /api/health` | Public | App liveness only (`200`). |
| Health | `GET /api/ready` | Public | MongoDB + Redis ping (`200` / `503`), `runner_configured` boolean; no secrets. |
| Auth | `GET /api/auth/csrf` | Public | Issue/read double-submit CSRF token. |
| Auth | `POST /api/auth/register` | Public | Stage pending student/faculty registration & send 6-digit OTP via SMTP. Blocks `role=admin`. |
| Auth | `POST /api/auth/verify` | Public | Verify HMAC OTP digest (5-min TTL, 5 attempts); activate account once (idempotent). |
| Auth | `POST /api/auth/resend` | Public | Rotate OTP & invalidate old code (60s cooldown, neutral enumeration-safe message). |
| Auth | `POST /api/auth/login` | Public | Create opaque server session (`HttpOnly`, `SameSite=Lax`, `Secure` on HTTPS). |
| Auth | `POST /api/auth/logout` | Any | Revoke current session & clear cookies. |
| Auth | `GET /api/auth/me` | Any | Return authenticated profile & CSRF token (or `authenticated: false`). |
| Auth | `POST /api/auth/forgot-password` | Public | Neutral-response reset OTP flow. |
| Auth | `POST /api/auth/reset-password` | Public | Verify reset OTP, update scrypt password hash, revoke all sessions. |
| Auth | `PATCH /api/auth/profile` | Auth | Update full name, display name, PRN, roll number, opt-in public standings. |
| Problems | `GET /api/problems` | Public / Auth | Filterable/paginated problem library (`scope=public|mine|bank`). Public fields only. |
| Problems | `GET /api/problems/<id>` | Public / Owner / Admin | Public problem or owner preview (`?edit=1` returns hidden cases only to owner/admin). |
| Problems | `POST /api/problems` | Approved Faculty / Admin | Create draft problem + immutable v1. Rejects `starter_code`. Supports `client_form_id`. |
| Problems | `PUT /api/problems/<id>` | Owner / Admin | Update problem & write new immutable version. |
| Problems | `POST /api/problems/<id>/publish` | Owner / Admin | Publish problem (requires ≥1 hidden case). |
| Problems | `POST /api/problems/<id>/archive` | Owner / Admin | Archive problem. |
| Problems | `GET /api/problems/<id>/versions` | Owner / Admin | List immutable versions. |
| Drafts | `GET/PUT/DELETE /api/drafts` | Auth | Practice draft per `(user, problem, language)` with `base_revision` check (`409` on stale). |
| Runs | `GET /api/runs/languages` | Public | Dynamically discovered runner languages (or `configured: false`). |
| Runs | `POST /api/runs` | Auth | Queue custom-input practice run (`202`), or `503` if runner unconfigured. |
| Runs | `GET /api/runs/<id>` | Owner / Admin | Poll normalized run output/runtime/memory. |
| Submissions | `GET /api/submissions` | Auth | Owner practice submission history. |
| Submissions | `POST /api/submissions` | Auth | Idempotent hidden-case submission (`client_request_id`, `202`), or `503` if unconfigured. |
| Submissions | `GET /api/submissions/<id>` | Owner / Admin | Aggregate verdict/case counts only (never hidden I/O or stdout). |
| Batches | `GET/POST /api/batches` | Auth / Approved Faculty | List or create reusable invite batch (`CZB-XXXXXX`). |
| Batches | `POST /api/batches/join` | Auth | Join reusable batch. |
| Batches | `POST /api/batches/<id>/rotate-code` | Owner / Admin | Rotate batch invite code. |
| Batches | `DELETE /api/batches/<id>/members/<uid>` | Owner / Admin | Remove member. |
| Tests | `GET/POST /api/tests` | Auth / Approved Faculty | List managed/joined tests or create test room pinned to immutable question versions. |
| Tests | `POST /api/tests/join` | Auth | Atomic seat-guarded join using 6-digit code preserving leading zeros. Rate-limits invalid guesses only. |
| Tests | `POST /api/tests/<id>/(publish|rotate-code|lock|unlock|start|cancel)` | Owner / Admin | Room lifecycle & join-code controls. |
| Tests | `GET /api/tests/<id>/roster` | Owner / Admin | Roster list. |
| Tests | `POST /api/tests/<id>/members/<uid>/(remove|approve)` | Owner / Admin | Remove or re-approve member. |
| Tests | `GET /api/tests/<id>/status` | Member / Host | Waiting-room poll with server UTC time, deadline, state. |
| Tests | `GET /api/tests/<id>/monitor` | Owner / Admin | Live attempted/submitted/flagged counts + recent exam events. |
| Exams | `POST /api/exams/<test_id>/accept-rules` | Member | Record strict-mode consequences acceptance. |
| Exams | `POST /api/exams/<test_id>/attempt` | Member | Start or resume single session-bound attempt (`409` on second session). |
| Exams | `PUT /api/exams/<test_id>/answers` | Member | Revision-checked exam autosave enforcing server deadline & active state. |
| Exams | `POST /api/exams/<test_id>/heartbeat` | Member | Update `last_heartbeat_at` (`>15s` flag, `>60s` sweep finalize). |
| Exams | `POST /api/exams/<test_id>/events` | Member | Keepalive strict event (`visibility_hidden`/`fullscreen_exit` finalize; `window_blur` log only). |
| Exams | `POST /api/exams/<test_id>/finish` | Member | Manual finalize via shared atomic `active -> finalizing` service. |
| Exams | `GET /api/exams/<test_id>/receipt` | Member | Fetch immutable finalization receipt. |
| Results | `GET/POST /api/tests/<id>/results` | Member/Host | View released results or publish immutable result version. |
| Results | `GET /api/tests/<id>/results/export?format=csv|xlsx|pdf` | Owner / Admin | Download formula-safe report. |
| Results | `GET /api/tests/<id>/attempts/<aid>/source` | Owner / Admin | Authorized source drill-down. |
| Results | `POST /api/tests/<id>/attempts/<aid>/grant-replacement` | Owner / Admin | Audited replacement attempt grant (requires reason). |
| Dashboards | `GET /api/dashboard/student`, `GET /api/dashboard/faculty` | Auth / Faculty | Live MongoDB aggregations. |
| Public | `GET /api/leaderboard`, `GET /api/contests` | Public | Public practice standings & contests (private exams excluded). |
| Admin | `/api/admin/(overview|faculty-requests|users|audit-logs|worker-health|contests)` | Admin | Faculty approvals, suspension (revokes sessions), audit logs, worker health, contest scheduling. |
