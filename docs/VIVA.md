# CodeZero — 15 Viva Questions & Grounded Answers

1. **Why is CodeZero alive (`/api/health` = 200) even when MongoDB or Redis is down (`/api/ready` = 503)?**
   `liveness()` in `backend/routes/health.py` checks only that Flask can respond to HTTP, while `readiness()` calls `check_dependencies()` in `backend/extensions.py` to ping MongoDB and Redis with short timeouts and returns `503` without revealing URIs or credentials.
2. **Why does MongoDB remain authoritative while Redis is temporary?**
   Every durable entity (`users`, `problem_versions`, `grading_jobs`, `test_attempts`, `test_results`) lives in MongoDB (`backend/db_indexes.py`). Redis only holds TTL/ephemeral coordination (`otp`, `rl`, `join_code`, stream delivery, cache). Losing Redis never reopens an exam or erases marks.
3. **How do you prevent untrusted student code from compromising the Flask server?**
   CodeZero never runs `subprocess`, `eval`, or `exec` on student code. `RunnerAdapter` in `backend/services/runner_adapter.py` sends base64-encoded code and stdin only to an operator-configured isolated HTTP endpoint (`RUNNER_URL`), returning `503` when unconfigured.
4. **Why aren't Judge0 language IDs hardcoded?**
   `RunnerAdapter.discover_languages()` queries `GET {RUNNER_URL}/languages` dynamically and resolves Python 3, C, C++, and Java compilers against installed names.
5. **How are OTP codes generated, stored, and protected against brute force?**
   `_issue_otp()` and `_verify_otp()` in `backend/services/auth_service.py` generate a 6-digit code using `secrets.randbelow(1_000_000)`, store only a keyed `HMAC-SHA256(SECRET_KEY, purpose:subject:nonce:code)` digest in Redis (`ttl=300`), cap attempts at 5, enforce a 60s resend cooldown, rotate nonces to invalidate old codes, and never log the OTP.
6. **Why are email verification and faculty approval separate checks?**
   Email OTP proves mailbox ownership; admin approval (`decide_faculty_request()` in `backend/services/auth_service.py`) verifies teaching authority. Verified faculty keep `faculty_status="pending"` and are blocked by `@require_roles(..., approved_faculty=True)` in `backend/security.py`.
7. **Why isn't hiding hidden test cases in the React UI enough?**
   Anyone can inspect network responses in browser DevTools. Hidden cases live in the separate `problem_hidden_cases` collection, and `serialize_public_problem()` / `serialize_submission()` explicitly allowlist public fields only.
8. **How do you stop edits to a problem from corrupting an ongoing exam?**
   `_write_immutable_version()` in `backend/services/problem_service.py` creates a new snapshot in `problem_versions` on every create/update. Tests pin each question to a specific `version_id`.
9. **How does the blank-editor guarantee work across accounts and languages?**
   `problem_service.py` rejects `starter_code` fields. `get_draft()` in `backend/services/draft_service.py` scopes drafts to `(user_id, context_type, context_id, problem_id, language)` and returns `source: ""` for new entries.
10. **How do you prevent stale autosaves from overwriting newer code?**
    Both `save_draft()` (`backend/services/draft_service.py`) and `save_exam_answer()` (`backend/services/exam_service.py`) use conditional MongoDB `find_one_and_update` matching `revision == base_revision` and increment revision atomically, returning `409 stale_revision` otherwise.
11. **How do you prevent two students from taking the last seat simultaneously?**
    `join_test_by_code()` in `backend/services/test_service.py` runs an atomic `find_one_and_update` checking `"joined_count": {"$lt": seat_limit}` and `"locked": {"$ne": True}` with a unique `(test_id, user_id)` index rollback on duplicate clicks.
12. **Why can't a student cheat the timer by changing their laptop clock?**
    `start_test()` sets shared UTC `started_at` and `deadline_at` on the server. `save_exam_answer()` and `record_heartbeat()` compare `utcnow()` against `deadline_at` on the Flask server, never trusting client time.
13. **What happens if tab switch, timer expiry, and Finish Test arrive at the exact same millisecond?**
    `finalize_attempt()` in `backend/services/exam_service.py` executes a single atomic `find_one_and_update({"_id": oid, "state": "active"}, {"$set": {"state": "finalizing", "finalize_reason": reason, ...}})`. Only one transition wins, answers freeze immediately, and subsequent edits return `409`.
14. **Why is an infrastructure grading outage never counted as a Wrong Answer?**
    `grade_against_cases()` in `backend/services/grading_service.py` separates `infra_error` from `wrong_answer`. `process_grading_job()` retries with backoff and marks `infra_error=True`; `calculate_test_results()` displays `pending_infra_error` separately instead of silently grading zero.
15. **How do browser strict-mode limitations and formula-injection CSV risks get handled?**
    `window_blur` alone is ambiguous and logged for review without ending the exam; `visibilitychange` / confirmed `fullscreen_exit` send keepalive finalize events (`frontend/src/pages/ExamPages.jsx`). Exported CSV/XLSX cells pass through `csv_safe_cell()` in `backend/security.py`, prefixing leading `= + - @` with `'`.
