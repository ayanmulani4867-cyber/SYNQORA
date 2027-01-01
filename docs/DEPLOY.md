# SYNQORA — Deployment Runbook

> **Important**: Nothing in this repository publishes resources, spends money, or uploads student records automatically. Free-tier hosts are **not** guaranteed to meet live 60-student exam capacity.

## Target Production Topology
```text
Browser (HTTPS same-origin)
   │
   ▼
Nginx / Cloudflare Tunnel / PaaS Router (HTTPS termination -> 127.0.0.1:5000)
   ├──► Gunicorn (deploy/gunicorn.conf.py) serving backend.app:create_app()
   │       ├──► Built React SPA (frontend/dist) when SERVE_FRONTEND=true (single-container mode)
   │       ├──► MongoDB 7.0 (private internal network, authenticated least-privilege user)
   │       └──► Redis 7.4 (private internal network, requirepass + AOF)
   └──► Worker (python -m backend.worker, separate process, stop_grace_period: 30s)
           ├──► MongoDB 7.0 + Redis 7.4
           └──► Approved Isolated Runner API (RUNNER_URL + RUNNER_TOKEN, network-isolated)
```

---

## Option 1 — ₹0, No Card, No Cloud Account: Self-Host + Cloudflare Quick Tunnel
Best when you have **no debit/credit card** and want the **whole stack** (UI + API + worker + MongoDB + Redis) online on a real `https://*.trycloudflare.com` URL for a viva or demo.

1. Copy [`deploy/env.deploy.example`](../deploy/env.deploy.example) to `.env.deploy` (git-ignored) and fill in hex random values:
   ```bash
   python3 -c "import secrets; print(secrets.token_hex(32))"  # SECRET_KEY
   python3 -c "import secrets; print(secrets.token_hex(24))"  # MONGO/REDIS passwords (hex only)
   ```
2. Start the full stack (serves built React UI + `/api/*` same-origin on `127.0.0.1:5000`):
   ```bash
   docker compose --env-file .env.deploy -f deploy/compose.selfhost.yaml up -d --build
   ```
3. Initialize indexes and create your first admin interactively:
   ```bash
   docker compose --env-file .env.deploy -f deploy/compose.selfhost.yaml exec api flask --app backend.app init-indexes
   docker compose --env-file .env.deploy -f deploy/compose.selfhost.yaml exec api flask --app backend.app create-admin
   ```
4. Expose a free public HTTPS URL (no account required):
   ```bash
   cloudflared tunnel --url http://127.0.0.1:5000
   ```
5. Put the printed `https://*.trycloudflare.com` URL into `PUBLIC_ORIGIN` in `.env.deploy`, then restart `api`:
   ```bash
   docker compose --env-file .env.deploy -f deploy/compose.selfhost.yaml up -d api
   ```
- **Caveats**: PC must stay awake/online; the Quick Tunnel URL changes each time `cloudflared` restarts; max ~200 in-flight requests. For local-only HTTP testing (`http://127.0.0.1:5000`), temporarily set `COOKIE_SECURE=false`.

---

## Option 2 — $0, No Card, Cloud URL: Railway Free Plan
Uses root [`Dockerfile`](../Dockerfile) and [`railway.json`](../railway.json). Railway Free gives `$5/month` resource credit (no card required); **a continuously polling worker stays awake and drains that credit**, so monitor usage during demo weeks.

1. Push this repo to GitHub (confirm `.env`, `.env.deploy`, and `docs/dashboard-reference.png` are **not** committed).
2. In a Railway project, add:
   - **MongoDB** template
   - **Redis** template
   - **Service 1 (`api`)** from your GitHub repo — uses `railway.json` (`Dockerfile`, `/api/health` check, generates a public HTTPS domain).
   - **Service 2 (`worker`)** from the same GitHub repo — override Start Command to `python -m backend.worker`, leave public domain disabled, and clear healthcheck path.
3. Set shared environment variables on **both** `api` and `worker`:
   - `APP_ENV=production`, `FLASK_DEBUG=0`, `ALLOW_LOCAL_SEED=false`, `COOKIE_SECURE=true`, `TRUST_PROXY=true`, `SERVE_FRONTEND=true`
   - `SECRET_KEY=<64-hex-chars>`
   - `PUBLIC_ORIGIN=https://<your-api-service>.up.railway.app`
   - `MONGO_URI=${{MongoDB.MONGO_URL}}`, `MONGO_DB=synqora`
   - `REDIS_URL=${{Redis.REDIS_URL}}`, `REDIS_NAMESPACE=synqora`
   - `WORKER_BLOCK_MS=5000` (optional: lowers idle Redis polling)
   - `SMTP_HOST`, `SMTP_PORT=587`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_USE_TLS=true`, `SMTP_FROM`
   - `RUNNER_URL`, `RUNNER_TOKEN`, `RUNNER_AUTH_HEADER` (optional; leave blank for safe HTTP `503`)
4. Run once via Railway CLI or shell inside `api`:
   ```bash
   flask --app backend.app init-indexes
   flask --app backend.app create-admin
   ```

---

## Option 3 — ₹0 Forever 24/7 VPS (Requires Card Verification): Oracle Cloud Always Free
Oracle Cloud Always Free requires a credit/debit card (international online verification; refundable hold) and gives Ubuntu VMs (Mumbai/Hyderabad).
- **Docker path**: Copy secrets to `/etc/synqora/{mongo,redis,app}.env` and run `docker compose -f deploy/compose.prod.yaml.example up -d --build` behind [`nginx.conf.example`](../deploy/nginx.conf.example) + Certbot TLS. (Both `api` and `worker` join `internal` for DB/Redis and `egress` for outbound SMTP/runner; `mongo` and `redis` stay strictly `internal`.)
- **Native Ubuntu path**: Install Python 3.12 + `.venv`, build `frontend/dist`, copy [`systemd/synqora-api.service`](../deploy/systemd/synqora-api.service) and [`systemd/synqora-worker.service`](../deploy/systemd/synqora-worker.service) into `/etc/systemd/system/`, enable them with `systemctl enable --now`, and serve `frontend/dist` + `/api` via Nginx.

---

## Option 4 — \$0, No Card, 1-Click Blueprint: Render Free Tier
Uses [`render.yaml`](../render.yaml), [`Dockerfile`](../Dockerfile), and [`deploy/start_combined.sh`](../deploy/start_combined.sh) (runs both Gunicorn with `1` worker / `4` threads **and** `backend.worker` inside Render's single free `512 MB` Web Service, using your external MongoDB Atlas, Upstash Redis, Brevo HTTP API, and OnlineCompiler.io).

1. Sign in at **https://render.com** with GitHub (no credit card required).
2. Click **New → Blueprint** and select **`ayanmulani4867-cyber/SYNQORA`**.
3. Render automatically fills non-secret settings and generates `SECRET_KEY`. Paste your **4 secret values** when prompted:
   - `MONGO_URI` (Atlas URI with real password, no `<` `>`)
   - `REDIS_URL` (Upstash URI starting with **`rediss://`**)
   - `BREVO_API_KEY` (`xkeysib-...` — *Render Free blocks SMTP ports `25`/`465`/`587`, so Brevo HTTP API on `443` is required!*)
   - `ONLINECOMPILER_API_KEY`
4. Click **Apply** and wait for the build to complete (`PUBLIC_ORIGIN` automatically falls back to `RENDER_EXTERNAL_URL`).
5. **Create your first Admin** *(Render Free has no dashboard Shell)*: run this once from your own laptop/PC (or GitHub Codespaces) after cloning the repo:
   ```bash
   MONGO_URI="<your-atlas-uri>" MONGO_DB="synqora" flask --app backend.app create-admin
   ```
   *(MongoDB indexes are created automatically on app startup.)*
- **Caveats**: Render Free spins down after 15 min without inbound HTTP traffic (~50–60s cold start), during which background sweeps pause until the next visit. Not recommended for live 60-student exams.

---

## OTP Email (Brevo HTTP API or SMTP)
[`mail_service.py`](../backend/services/mail_service.py) supports **Brevo HTTP API** (preferred when `BREVO_API_KEY` is set) and **SMTP** (`STARTTLS` port `587` or implicit `SMTP_SSL` port `465`):
- **Brevo HTTP API** (`xkeysib-...` key): set `BREVO_API_KEY`, `BREVO_SENDER_NAME=SYNQORA`, and `SMTP_FROM=<verified-brevo-sender>`. Uses HTTPS port `443` (never blocked on cloud hosts). **Important:** in Brevo → **Security → Authorized IPs**, allow your server IP or disable IP restriction if your host uses dynamic outbound IPs.
- **Brevo SMTP** (`xsmtpsib-...` SMTP key — *not* `xkeysib-`), **Gmail App Password**, **Resend**, **Zoho**, or **AWS SES**: leave `BREVO_API_KEY` blank and set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_USE_TLS`, `SMTP_USE_SSL`.

## Isolated Code Execution Runner (OnlineCompiler.io or Judge0 CE)
- **OnlineCompiler.io (recommended managed API)**: set `RUNNER_PROVIDER=onlinecompiler` (or `auto`), `ONLINECOMPILER_API_KEY=<key>`, and `ONLINECOMPILER_URL=https://api.onlinecompiler.io/api/run-code-sync/` (defaults: `python-3.14`, `gcc-15`, `g++-15`, `openjdk-25`). Java automatically uses a `512` MB limit so OpenJDK 25 does not OOM.
- **Self-hosted Judge0 CE**: set `RUNNER_URL`, `RUNNER_TOKEN`, and `RUNNER_AUTH_HEADER=X-Auth-Token`.
- **RapidAPI Judge0 CE**: set `RUNNER_URL=https://judge0-ce.p.rapidapi.com`, `RUNNER_TOKEN=<your-rapidapi-key>`, and `RUNNER_RAPIDAPI_HOST=judge0-ce.p.rapidapi.com`.
- **Upstash Redis (TLS)**: always use `rediss://` (double `s`) in `REDIS_URL`, not plain `redis://`, and set `WORKER_BLOCK_MS=15000` (or `30000`) to stay inside the 500K commands/month free tier.
- **Production fail-fast guards**: `APP_ENV=production` refuses to boot with weak/placeholder `SECRET_KEY` (<32 chars) or `ALLOW_LOCAL_SEED=true`. The `seed-local` CLI refuses production.

## Backup, Restore & Data Retention
- Run `MONGO_URI="<prod-uri>" ./scripts/backup_restore.sh synqora ./backups` (or `MONGO_CONTAINER=...`) before upgrades or exams.
- Rehearse restore into a separate DB (`synqora_restore_check`) and verify collection counts before overwriting anything.
- **Retention guidance** (confirm with college guide): delete raw student email/PRN/source code after the academic retention period via scoped MongoDB queries; keep anonymized aggregate metrics and audit logs without raw source code or secrets.
- **Runner isolation checklist**: runner host must have no outbound internet (`enable_network: false`), no host credentials, no application volume mounts, CPU/memory/PID limits enforced, and container cleanup after each job.

## Staging Verification Checklist (Operator-Gated)
- [ ] `GET /api/ready` returns HTTP `200` with `mongo: ok`, `redis: ok`, and `runner_configured: true` (or `false` if runner intentionally omitted).
- [ ] Live SMTP delivers 6-digit registration OTP to a test mailbox (**requires SMTP credentials**).
- [ ] Verified student runs Python `a, b = map(int, input().split()); print(a + b)` with `10 20` → `30` (**requires isolated runner**).
- [ ] Second device joins by 6-digit code, completes attempt, triggers expiry sweep, and faculty downloads CSV/XLSX/PDF report.
- [ ] Restore rehearsal from `backups/` into `synqora_restore_check` succeeds and matches document counts.
