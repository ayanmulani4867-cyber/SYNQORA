# CodeZero — Demonstration Script (8–10 Minutes)

> **Safety**: Always run demonstrations using synthetic accounts and local test/demo data. Never reset or modify real student records.

## Pre-Demo Checklist
1. `docker compose up -d mongo redis`
2. Seed sample problem: `ALLOW_LOCAL_SEED=true .venv/bin/python -m flask --app backend.app seed-local`
3. Create synthetic Admin (`flask --app backend.app create-admin`), approve one synthetic Faculty account, and verify two synthetic Student accounts.
4. Start Flask API (`:5000`), React dev server (`:5173`), and Worker (`python -m backend.worker`).
5. Use **two separate browser profiles** (or devices) so Student and Faculty sessions never share cookies or tab switches!

## 8–10 Minute Walkthrough
| Minutes | Flow | What to Show |
| --- | --- | --- |
| 0–2 | Blank editor & draft persistence | Open `Sum of Two Integers` in `/practice/:id`. Show literally **0 source characters**, Java `Main` note, language switch isolation, `Saving… → Saved (rev 1)`, and normal clipboard copy/paste working. If `RUNNER_URL` is configured, run `10 20 → 30`; otherwise show honest `503` / unavailable notice and labeled fixture test output. |
| 2–4 | Test room & 6-digit join code | As approved Faculty, create a 10-min room pinned to v1 with `partial` scoring. Share the 6-digit code. Both Students join via **Join Test** modal (leading zeros preserved). Demonstrate **Lock** blocking a third join attempt and **Rotate Code** invalidating the old code. |
| 4–6 | Timed exam & strict mode | Start exam once (shared UTC deadline). Student 1 types & waits for `Last saved`, finishes normally (`manual_finish`). Student 2 deliberately switches tabs once → editor locks immediately with `visibility_hidden` receipt while Faculty Live Monitor shows the exact event and reason. |
| 6–8 | Results, competition ranks & exports | Publish immutable result version v1. Highlight exact Decimal totals, competition ranking (`1, 1, 3`), source drill-down, audited **Grant Replacement** button, and CSV/XLSX/PDF report downloads (with formula-injection escaping). |
| 8–10 | Architecture & security | Summarize MongoDB (authoritative) vs Redis (ephemeral) vs isolated HTTP runner (never executing code in Flask). Mention honest limitations (no external runner/SMTP configured in offline demo). |

## Fallback If a Live Dependency Fails
- If `RUNNER_URL` is unavailable: show the `503` graceful UI notice and present `backend/tests/test_runner_grading.py` passing against the clearly labeled Judge0 contract fixture.
- If `SMTP_HOST` is unavailable: demonstrate registration OTP capture via `backend/tests/test_auth.py` while keeping zero OTP logging in production code.
