# CodeZero — Deployment Runbook

> **Important**: Nothing in this repository publishes resources, spends money, or uploads student records automatically. Free-tier hosts are **not** guaranteed to meet live 60-student exam capacity.

## Target Production Topology
```text
Browser (HTTPS same-origin)
   │
   ▼
Nginx (HTTPS termination, security headers, static frontend/dist, proxy /api -> 127.0.0.1:5000)
   ├──► Gunicorn (deploy/gunicorn.conf.py) serving backend.app:create_app()
   │       ├──► MongoDB 7.0 (private internal network, authenticated least-privilege user)
   │       └──► Redis 7.4 (private internal network, requirepass + AOF)
   └──► Worker (python -m backend.worker, separate process, stop_grace_period: 30s)
           ├──► MongoDB 7.0 + Redis 7.4
           └──► Approved Isolated Runner API (RUNNER_URL + RUNNER_TOKEN, network-isolated)
```

## Required Configuration Names (Store Outside Git in `/etc/codezero/app.env`)
- `APP_ENV=production`, `FLASK_DEBUG=0`, `COOKIE_SECURE=true`, `ALLOW_LOCAL_SEED=false`
- `SECRET_KEY` (generated via `secrets.token_hex(32)`)
- `PUBLIC_ORIGIN` (HTTPS origin)
- `MONGO_URI` (authenticated least-privilege URI), `MONGO_DB=codezero`
- `REDIS_URL` (authenticated `redis://:password@...`), `REDIS_NAMESPACE=codezero`
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_USE_TLS`, `SMTP_FROM` (**operator credentials required**)
- `RUNNER_URL`, `RUNNER_TOKEN`, `RUNNER_AUTH_HEADER` (**operator credentials required**)

## Build, Start Order, Graceful Drain & Rollback
1. **Build frontend**: `npm --prefix frontend ci && npm --prefix frontend run build` → serve `frontend/dist` from Nginx.
2. **Start data layer**: `mongo` and `redis` (wait until healthy).
3. **Initialize indexes**: `.venv/bin/python -m flask --app backend.app init-indexes`.
4. **Create first admin interactively**: `.venv/bin/python -m flask --app backend.app create-admin`.
5. **Start API WSGI** (`gunicorn -c deploy/gunicorn.conf.py "backend.app:create_app()"`) — never use `flask run` for live exams.
6. **Start worker separately**: `.venv/bin/python -m backend.worker`.
7. **Graceful worker drain**: send `SIGTERM` so the worker completes the active job and marks `worker_heartbeats.status = "stopped"`.
8. **Rollback**: deploy previous release tag/dist bundle, restart Gunicorn + worker; MongoDB schema additions remain backward-compatible and immutable result/problem versions are never overwritten.

## Backup, Restore & Data Retention
- Run `scripts/backup_restore.sh codezero ./backups` before upgrades or exams.
- Rehearse restore into a separate DB (`codezero_restore_check`) and verify collection counts before overwriting anything.
- **Retention guidance** (confirm with college guide): delete raw student email/PRN/source code after the academic retention period via scoped MongoDB queries; keep anonymized aggregate metrics and audit logs without raw source code or secrets.
- **Runner isolation checklist**: runner host must have no outbound internet (`enable_network: false`), no host credentials, no application volume mounts, CPU/memory/PID limits enforced, and container cleanup after each job.

## No-Cost Local Lab Demo Path
When public hosting is unavailable, demonstrate locally with Docker Compose (`mongo` + `redis`), Flask on `127.0.0.1:5000`, Vite on `127.0.0.1:5173`, worker in a third terminal, and separate browser profiles for Student / Faculty / Admin. Clearly label it a **local demo**.

## Staging Verification Checklist (Operator-Gated)
- [ ] `GET /api/ready` returns HTTP `200` with `mongo: ok`, `redis: ok`, and `runner_configured: true`.
- [ ] Live SMTP delivers 6-digit registration OTP to a test mailbox (**requires SMTP credentials**).
- [ ] Verified student runs Python `a, b = map(int, input().split()); print(a + b)` with `10 20` → `30` (**requires isolated runner**).
- [ ] Second device joins by 6-digit code, completes attempt, triggers expiry sweep, and faculty downloads CSV/XLSX/PDF report.
- [ ] Restore rehearsal from `backups/` into `codezero_restore_check` succeeds and matches document counts.
