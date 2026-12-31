# CodeZero — Progress Log

## Status Summary
- **Current Stage**: Phases 01–15 implemented locally; performing final live browser visual review (1440 / 768 / 390 px) and final Git checkpoint.
- **External Dependencies Status**:
  - Docker (`mongo:7.0` & `redis:7.4-alpine`): **Running & verified** (`503 -> 200` recovery tested).
  - External SMTP server: **Unconfigured** (real `smtplib` implemented; tests use local in-process capture stub).
  - Isolated Code Runner API (`RUNNER_URL` / `RUNNER_TOKEN`): **Unconfigured** (Judge0 CE contract adapter implemented; returns HTTP `503` when unset; never runs code inside Flask/worker; contract tested with labeled fixture).

## Phase Checklist
- [x] Planning documents (`docs/PROJECT.md`, `docs/DECISIONS.md`, `docs/PROGRESS.md`)
- [x] Phase 01 — Foundation (`frontend/`, `backend/`, `compose.yaml`, `/api/health`, `/api/ready`)
- [x] Phase 02 — Dashboard Shell (blue-and-white theme, Student/Faculty/Admin variants, responsive)
- [x] Phase 03 — Auth, OTP, Faculty Approval, Admin CLI
- [x] Phase 04 — Question Bank, Immutable Versions, Hidden Cases, Seed
- [x] Phase 05 — Blank Coding Workspace (`/practice/:id`, Monaco + fallback, draft revisions)
- [x] Phase 06 — Runner Adapter & Redis Stream Worker (`POST/GET /api/runs`)
- [x] Phase 07 — Hidden Test Grading & Idempotent Queue (`POST/GET /api/submissions`)
- [x] Phase 08 — Rooms, 6-digit Join Codes & Reusable Batches
- [x] Phase 09 — Timed Examination Lifecycle, Polling, Autosave & Finalize Service
- [x] Phase 10 — Strict Exam Mode, Heartbeats, Conditional Finalize & Audited Replacement
- [x] Phase 11 — Decimal Scoring, Competition Ranks & CSV/XLSX/PDF Exports
- [x] Phase 12 — Real Data Dashboards, Admin Console & Profile Settings
- [x] Phase 13 — Classroom Pilot Suite, Bounded Load Simulation & `docs/PILOT.md` (found & fixed shared-NAT join rate limit bug!)
- [x] Phase 14 — Deployment Artifacts & `docs/DEPLOY.md`
- [x] Phase 15 — Final Documentation, Demo Script, Viva Q&A & Regression Audit

## Next Action (for User / Lab Operator)
1. Configure local `.env` with `SECRET_KEY`, `SMTP_*` (test mailbox), and operator-approved `RUNNER_URL` + `RUNNER_TOKEN`.
2. Run live compiler checks for Python, C, C++, and Java (`10 20 -> 30`) and record exact compiler versions.
3. Run a consenting multi-device classroom rehearsal before any live exam.
