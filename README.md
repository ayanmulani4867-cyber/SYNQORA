# CodeZero

CodeZero is an online programming practice and timed classroom examination platform built strictly with **React.js (JavaScript + CSS + Vite)**, **Python Flask**, **MongoDB (PyMongo)**, and **Redis (redis-py)**.

## Quick Start (Windows PowerShell)

```powershell
# 1. Create virtual environment & install dependencies
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
npm.cmd --prefix frontend ci

# 2. Configure local environment
if (!(Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
# Copy the generated value into SECRET_KEY inside .env

# 3. Terminal 1: Data services + Flask API
docker compose up -d mongo redis
docker compose ps
.\.venv\Scripts\python.exe -m flask --app backend.app run --port 5000

# 4. Terminal 2: React dev server (proxies /api -> 127.0.0.1:5000)
npm.cmd --prefix frontend run dev

# 5. Terminal 3 (Phase 06+): Background worker
.\.venv\Scripts\python.exe -m backend.worker
```

## Verification Commands

```powershell
Invoke-RestMethod http://127.0.0.1:5000/api/ready
.\.venv\Scripts\python.exe -m pytest backend/tests -q
npm.cmd --prefix frontend run test:ci
npm.cmd --prefix frontend run build
```

## Recovery When Docker Is Unavailable
If `docker compose up -d mongo redis` fails because Docker Desktop is not running:
1. Launch Docker Desktop and wait until the engine status shows running (`docker version` must show both Client and Server sections).
2. Confirm ports `27017` and `6379` are free on `127.0.0.1`.
3. If Docker cannot be used on the machine, run local community `mongod` and `redis-server` bound to `127.0.0.1` and set `MONGO_URI` / `REDIS_URL` in `.env` accordingly.
4. `GET /api/health` continues returning `200 OK` (liveness) while `GET /api/ready` returns `503 Service Unavailable` until MongoDB and Redis respond.
