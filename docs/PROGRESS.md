# CodeZero — Progress Log

## Status Summary
- **Current Stage**: Initializing project planning documents and repository checkpoint.
- **External Dependencies Status**:
  - Docker (`mongo:7.0` & `redis:7.4-alpine`): Pulling / verifying locally.
  - External SMTP server: Not configured in this environment (tests use an in-process local SMTP capture stub; production/dev reads `SMTP_*` from `.env`).
  - Isolated Code Runner API (`RUNNER_URL` / `RUNNER_TOKEN`): Not configured in this environment (runner adapter implements full Judge0 CE contract and returns HTTP `503 Service Unavailable` when unconfigured; unit/integration tests test the adapter using clearly labeled fixtures and local mock HTTP contract tests without executing student code inside Flask).

## Phase Checklist
- [x] Planning documents (`docs/PROJECT.md`, `docs/DECISIONS.md`, `docs/PROGRESS.md`)
- [ ] Phase 01 — Foundation (`frontend/`, `backend/`, `compose.yaml`, `/api/health`, `/api/ready`)
- [ ] Phase 02 — Dashboard Shell (blue-and-white theme, Student/Faculty/Admin variants, responsive)
- [ ] Phase 03 — Auth, OTP, Faculty Approval, Admin CLI
- [ ] Phase 04 — Question Bank, Immutable Versions, Hidden Cases, Seed
- [ ] Phase 05 — Blank Coding Workspace (`/practice/:id`, Monaco + fallback, draft revisions)
- [ ] Phase 06 — Runner Adapter & Redis Stream Worker (`POST/GET /api/runs`)
- [ ] Phase 07 — Hidden Test Grading & Idempotent Queue (`POST/GET /api/submissions`)
- [ ] Phase 08 — Rooms, 6-digit Join Codes & Reusable Batches
- [ ] Phase 09 — Timed Examination Lifecycle, Polling, Autosave & Finalize Service
- [ ] Phase 10 — Strict Exam Mode, Heartbeats, Conditional Finalize & Audited Replacement
- [ ] Phase 11 — Decimal Scoring, Competition Ranks & CSV/XLSX/PDF Exports
- [ ] Phase 12 — Real Data Dashboards, Admin Console & Profile Settings
- [ ] Phase 13 — Classroom Pilot Suite, Bounded Load Simulation & `docs/PILOT.md`
- [ ] Phase 14 — Deployment Artifacts & `docs/DEPLOY.md`
- [ ] Phase 15 — Final Documentation, Demo Script, Viva Q&A & Regression Audit

## Next Action
Complete Phase 01: verify `mongo:7.0` + `redis:7.4-alpine` containers, scaffold `backend/` and `frontend/`, wire `/api/health` and `/api/ready`, run backend pytest + frontend Vitest + build, verify Mongo/Redis stop/start recovery, and record checkpoint.
