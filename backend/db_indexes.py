"""Idempotent MongoDB index creation for all SYNQORA collections."""

from __future__ import annotations

from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database


def ensure_indexes(db: Database) -> None:
    # Users & authentication
    db.users.create_index([("email_norm", ASCENDING)], unique=True, name="uq_users_email_norm")
    db.users.create_index([("username_norm", ASCENDING)], unique=True, name="uq_users_username_norm")
    db.users.create_index([("role", ASCENDING), ("faculty_status", ASCENDING)], name="idx_users_role_faculty")
    db.users.create_index([("status", ASCENDING)], name="idx_users_status")
    db.users.create_index([("created_at", DESCENDING)], name="idx_users_created_desc")

    db.pending_registrations.create_index(
        [("email_norm", ASCENDING)], unique=True, name="uq_pending_email_norm"
    )
    db.pending_registrations.create_index(
        [("username_norm", ASCENDING)], unique=True, name="uq_pending_username_norm"
    )
    db.pending_registrations.create_index(
        [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_pending_expires"
    )

    db.sessions.create_index([("token_hash", ASCENDING)], unique=True, name="uq_sessions_token_hash")
    db.sessions.create_index([("user_id", ASCENDING), ("revoked", ASCENDING)], name="idx_sessions_user")
    db.sessions.create_index(
        [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_sessions_expires"
    )

    db.audit_logs.create_index([("created_at", DESCENDING)], name="idx_audit_created")
    db.audit_logs.create_index([("actor_id", ASCENDING), ("created_at", DESCENDING)], name="idx_audit_actor")
    db.audit_logs.create_index([("action", ASCENDING), ("created_at", DESCENDING)], name="idx_audit_action")

    # Problem bank & restricted hidden cases
    db.problems.create_index(
        [("visibility", ASCENDING), ("status", ASCENDING), ("topic", ASCENDING)],
        name="idx_problems_vis_status_topic",
    )
    db.problems.create_index(
        [("visibility", ASCENDING), ("status", ASCENDING), ("updated_at", DESCENDING)],
        name="idx_problems_vis_status_updated",
    )
    db.problems.create_index(
        [("owner_id", ASCENDING), ("status", ASCENDING)], name="idx_problems_owner_status"
    )
    db.problems.create_index(
        [("owner_id", ASCENDING), ("updated_at", DESCENDING)], name="idx_problems_owner_updated"
    )
    db.problems.create_index(
        [("difficulty", ASCENDING), ("status", ASCENDING)], name="idx_problems_diff_status"
    )
    db.problems.create_index(
        [("owner_id", ASCENDING), ("client_form_id", ASCENDING)],
        unique=True,
        partialFilterExpression={"client_form_id": {"$type": "string"}},
        name="uq_problems_client_form_id",
    )

    db.problem_versions.create_index(
        [("problem_id", ASCENDING), ("version_number", ASCENDING)],
        unique=True,
        name="uq_problem_versions",
    )
    db.problem_versions.create_index([("created_at", DESCENDING)], name="idx_problem_versions_created")

    db.problem_hidden_cases.create_index(
        [("problem_id", ASCENDING), ("version_number", ASCENDING), ("case_index", ASCENDING)],
        unique=True,
        name="uq_hidden_cases",
    )

    # Blank coding drafts (separate practice vs exam contexts)
    db.drafts.create_index(
        [
            ("user_id", ASCENDING),
            ("context_type", ASCENDING),
            ("context_id", ASCENDING),
            ("problem_id", ASCENDING),
            ("language", ASCENDING),
        ],
        unique=True,
        name="uq_draft_context",
    )

    # Runs, submissions, and durable grading jobs
    db.runs.create_index([("job_key", ASCENDING)], unique=True, name="uq_runs_job_key")
    db.runs.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)], name="idx_runs_user")

    db.submissions.create_index(
        [("user_id", ASCENDING), ("client_request_id", ASCENDING)],
        unique=True,
        name="uq_submissions_client_req",
    )
    db.submissions.create_index([("job_key", ASCENDING)], unique=True, name="uq_submissions_job_key")
    db.submissions.create_index(
        [("user_id", ASCENDING), ("problem_id", ASCENDING), ("created_at", DESCENDING)],
        name="idx_submissions_user_prob",
    )
    db.submissions.create_index(
        [("user_id", ASCENDING), ("scope", ASCENDING), ("received_at", DESCENDING)],
        name="idx_submissions_user_scope_recv",
    )
    db.submissions.create_index(
        [("user_id", ASCENDING), ("scope", ASCENDING), ("verdict", ASCENDING), ("problem_id", ASCENDING)],
        name="idx_submissions_user_scope_verdict_prob",
    )
    db.submissions.create_index(
        [("test_id", ASCENDING), ("status", ASCENDING)],
        name="idx_submissions_test_status",
    )
    db.submissions.create_index(
        [("scope", ASCENDING), ("verdict", ASCENDING), ("user_id", ASCENDING)],
        name="idx_submissions_scope_verdict",
    )

    db.grading_jobs.create_index([("job_key", ASCENDING)], unique=True, name="uq_grading_jobs_key")
    db.grading_jobs.create_index(
        [("status", ASCENDING), ("next_attempt_at", ASCENDING)],
        name="idx_grading_jobs_status_next",
    )
    db.grading_jobs.create_index(
        [("kind", ASCENDING), ("ref_id", ASCENDING)], name="idx_grading_jobs_kind_ref"
    )

    # Batches and tests
    db.batches.create_index([("invite_code", ASCENDING)], unique=True, name="uq_batches_invite")
    db.batches.create_index([("owner_id", ASCENDING), ("created_at", DESCENDING)], name="idx_batches_owner")

    db.batch_memberships.create_index(
        [("batch_id", ASCENDING), ("user_id", ASCENDING)],
        unique=True,
        name="uq_batch_membership",
    )
    db.batch_memberships.create_index(
        [("batch_id", ASCENDING), ("status", ASCENDING)],
        name="idx_batch_members_batch_status",
    )
    db.batch_memberships.create_index([("user_id", ASCENDING)], name="idx_batch_members_user")

    db.tests.create_index([("owner_id", ASCENDING), ("state", ASCENDING)], name="idx_tests_owner_state")
    db.tests.create_index(
        [("state", ASCENDING), ("scheduled_start_at", ASCENDING)], name="idx_tests_state_sched"
    )
    db.tests.create_index(
        [("active_join_code", ASCENDING)],
        unique=True,
        partialFilterExpression={"active_join_code": {"$type": "string"}},
        name="uq_tests_active_join_code",
    )

    db.test_memberships.create_index(
        [("test_id", ASCENDING), ("user_id", ASCENDING)],
        unique=True,
        name="uq_test_membership",
    )
    db.test_memberships.create_index([("user_id", ASCENDING)], name="idx_test_members_user")

    db.test_attempts.create_index(
        [("test_id", ASCENDING), ("user_id", ASCENDING), ("attempt_number", ASCENDING)],
        unique=True,
        name="uq_test_attempt_num",
    )
    db.test_attempts.create_index(
        [("test_id", ASCENDING), ("user_id", ASCENDING)],
        unique=True,
        partialFilterExpression={"is_current": True},
        name="uq_test_attempt_current",
    )
    db.test_attempts.create_index(
        [("user_id", ASCENDING), ("created_at", DESCENDING)],
        name="idx_test_attempts_user_created",
    )
    db.test_attempts.create_index(
        [("state", ASCENDING), ("deadline_at", ASCENDING)], name="idx_test_attempts_state_deadline"
    )

    db.exam_events.create_index(
        [("test_id", ASCENDING), ("attempt_id", ASCENDING), ("created_at", DESCENDING)],
        name="idx_exam_events_lookup",
    )
    db.exam_events.create_index(
        [("test_id", ASCENDING), ("created_at", DESCENDING)],
        name="idx_exam_events_test_created",
    )

    db.test_results.create_index(
        [("test_id", ASCENDING), ("result_version", ASCENDING)],
        unique=True,
        name="uq_test_results_version",
    )
    db.test_results.create_index(
        [("test_id", ASCENDING), ("is_current", ASCENDING)],
        name="idx_test_results_current",
    )

    db.public_contests.create_index(
        [("status", ASCENDING), ("start_at", ASCENDING)], name="idx_public_contests_sched"
    )
    db.public_contests.create_index([("start_at", DESCENDING)], name="idx_public_contests_start_desc")

    db.worker_heartbeats.create_index([("worker_name", ASCENDING)], unique=True, name="uq_worker_name")
    db.worker_heartbeats.create_index([("last_seen_at", DESCENDING)], name="idx_worker_last_seen")
