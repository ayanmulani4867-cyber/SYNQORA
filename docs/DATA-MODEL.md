# CodeZero — Data Model & Storage Boundary

## MongoDB (Authoritative Permanent Store)
| Collection | Purpose | Key Unique / Query Indexes |
| --- | --- | --- |
| `users` | Active accounts (only `admin`, `faculty`, `student`) | `uq_users_email_norm`, `uq_users_username_norm`, `idx_users_role_faculty`, `idx_users_status` |
| `pending_registrations` | Unverified applicants separated from active users | `uq_pending_email_norm`, `uq_pending_username_norm`, `ttl_pending_expires` |
| `sessions` | Hashed opaque session tokens + CSRF tokens | `uq_sessions_token_hash`, `idx_sessions_user`, `ttl_sessions_expires` |
| `audit_logs` | Privileged actions without secrets/raw source code | `idx_audit_created`, `idx_audit_actor`, `idx_audit_action` |
| `problems` | Problem metadata, public samples, owner, visibility | `idx_problems_vis_status_topic`, `idx_problems_owner_status`, `uq_problems_client_form_id` |
| `problem_versions` | Immutable problem snapshots referenced by tests | `uq_problem_versions` `(problem_id, version_number)` |
| `problem_hidden_cases` | **Restricted** hidden inputs & expected outputs | `uq_hidden_cases` `(problem_id, version_number, case_index)` |
| `drafts` | Blank-start practice drafts separated by context | `uq_draft_context` `(user_id, context_type, context_id, problem_id, language)` |
| `runs` | Custom-input practice execution requests/outputs | `uq_runs_job_key`, `idx_runs_user` |
| `submissions` | Frozen source snapshots, aggregate verdicts, case statuses | `uq_submissions_client_req`, `uq_submissions_job_key`, `idx_submissions_user_prob` |
| `grading_jobs` | Durable MongoDB-first queue records with leases/retries | `uq_grading_jobs_key`, `idx_grading_jobs_status_next` |
| `batches` & `batch_memberships` | Reusable student rosters surviving individual tests | `uq_batches_invite`, `uq_batch_membership` |
| `tests` | Test rooms, pinned versions, UTC window, atomic `joined_count` | `uq_tests_active_join_code` (partial string), `idx_tests_owner_state`, `idx_tests_state_sched` |
| `test_memberships` | Atomic room admission records & rule acceptance | `uq_test_membership` `(test_id, user_id)` |
| `test_attempts` | Isolated attempts, single session hash, frozen answers, receipt | `uq_test_attempt_num`, `idx_test_attempt_current`, `idx_test_attempts_state_deadline` |
| `exam_events` | Strict-mode event timeline (blurs, tab switches, exits) | `idx_exam_events_lookup` |
| `test_results` | Immutable versioned published rankings (`result_version`) | `uq_test_results_version`, `idx_test_results_current` |
| `public_contests` | Scheduled public contests | `idx_public_contests_sched` |
| `worker_heartbeats` | Worker liveness for admin health view | `uq_worker_name` |

## Redis (Temporary Coordination Only)
All keys are prefixed by `REDIS_NAMESPACE` (`codezero:` in dev/prod, `codezero_test:` in tests).
- `<ns>:otp:<purpose>:<subject_id>` (hash, TTL 300s): keyed HMAC-SHA256 digest, nonce, attempt counter (max 5).
- `<ns>:otp_cd:<purpose>:<subject_id>` (TTL 60s): resend cooldown.
- `<ns>:sess:<token_hash>` (hash, session TTL): fast session mirror (MongoDB remains authoritative for revocation).
- `<ns>:rl:<bucket>` (fixed-window counter): rate limiting (`reg_ip`, `login_ip`, `join_u_bad`, `join_ip_bad`, `run`, `submit`).
- `<ns>:join_code:<code>` (`SET NX EX`): fast room-code collision guard backing MongoDB's unique `active_join_code`.
- `<ns>:<WORKER_STREAM_NAME>`: Redis Stream consumer group (`codezero-workers`) delivering grading jobs persisted first in MongoDB.
- `<ns>:cache:public_leaderboard` (TTL 30s): short-TTL leaderboard read cache.

## Scoring & Submission Lifecycle
```text
Student Submit -> POST /api/submissions (202, client_request_id)
  -> Insert MongoDB submissions (status=queued, frozen snapshot)
  -> Insert MongoDB grading_jobs (status=queued, unique job_key)
  -> Redis XADD stream (if Redis fails, worker reconciles from MongoDB)
  -> Worker XREADGROUP -> claim_job_lease -> Isolated Runner HTTP API (input ONLY, no answer key)
  -> Compare output in Python (CRLF -> LF, strip 1 trailing newline)
  -> Persist verdicts in MongoDB (never leak hidden I/O) -> XACK
```
Example: On a 20-mark question with 8/10 hidden cases passing:
- Partial mode: `Decimal(20) * Decimal(8) / Decimal(10) = 16.00`
- Full-only mode: `0.00`
- Tie-break: `rounded_total DESC, elapsed_server_seconds ASC` with standard competition ranks (`1, 1, 3`).
