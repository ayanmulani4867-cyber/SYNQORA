# CodeZero

Online programming practice and timed classroom examination platform built strictly with **React.js (JavaScript + Vanilla CSS + Vite)**, **Python Flask**, **MongoDB (PyMongo)**, and **Redis (redis-py)**.

## Quick Start (Windows PowerShell)
```powershell
# 1. Virtual environment & dependencies
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
npm.cmd --prefix frontend ci

# 2. Local environment
if (!(Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
# Copy the output into SECRET_KEY inside .env (and set ALLOW_LOCAL_SEED=true for local demo only)

# 3. Terminal 1: MongoDB + Redis + Flask API
docker compose up -d mongo redis
docker compose ps
.\.venv\Scripts\python.exe -m flask --app backend.app seed-local
.\.venv\Scripts\python.exe -m flask --app backend.app create-admin
.\.venv\Scripts\python.exe -m flask --app backend.app run --port 5000

# 4. Terminal 2: React dev server (proxies /api -> 127.0.0.1:5000)
npm.cmd --prefix frontend run dev

# 5. Terminal 3: Background worker
.\.venv\Scripts\python.exe -m backend.worker
```

## Verification Commands
```powershell
Invoke-RestMethod http://127.0.0.1:5000/api/ready
.\.venv\Scripts\python.exe -m pytest backend/tests -q
npm.cmd --prefix frontend run test:ci
npm.cmd --prefix frontend run build
```

## Documentation
- [Project Specification](docs/PROJECT.md) · [Decisions](docs/DECISIONS.md) · [Progress](docs/PROGRESS.md)
- [REST API](docs/API.md) · [Data Model & Storage Boundary](docs/DATA-MODEL.md)
- [Pilot Report (Local Sim)](docs/PILOT.md) · [Test Report & Audit](docs/TEST-REPORT.md)
- [Deployment Runbook](docs/DEPLOY.md) · [Demo Script](docs/DEMO.md) · [15 Viva Q&A](docs/VIVA.md)

## Docker-Unavailable Recovery
Start Docker Desktop and verify `docker version` shows both Client and Server sections, or run local `mongod` / `redis-server` on `127.0.0.1` and adjust `MONGO_URI` / `REDIS_URL` in `.env`. `/api/health` remains `200` while `/api/ready` returns `503` until dependencies recover.

## Honest External Dependency Note
Without `SMTP_HOST`, registration OTP delivery returns `503`. Without `RUNNER_URL`, code execution (`/api/runs` and `/api/submissions`) returns `503` and student code is **never** executed on the Flask host.
