"""Real MongoDB dashboard aggregations, public leaderboard, contests, and admin overview."""

from __future__ import annotations

import json
from typing import Any

from backend.extensions import get_db, get_redis, redis_key
from backend.security import iso_utc, parse_object_id, public_user, utcnow
from backend.services.audit_service import log_audit, serialize_audit


def get_public_leaderboard(limit: int = 50) -> list[dict[str, Any]]:
    """Aggregate public practice leaderboard (excludes private exams completely)."""
    db = get_db()
    cache_key = redis_key("cache", "public_leaderboard")
    try:
        cached = get_redis().get(cache_key)
        if cached:
            return json.loads(cached)[:limit]
    except Exception:
        pass

    public_prob_ids = [
        d["_id"] for d in db.problems.find({"visibility": "public", "status": "published"}, {"_id": 1})
    ]
    if not public_prob_ids:
        return []

    pipeline = [
        {
            "$match": {
                "scope": "practice",
                "verdict": "accepted",
                "problem_id": {"$in": public_prob_ids},
            }
        },
        {
            "$group": {
                "_id": "$user_id",
                "solved_set": {"$addToSet": "$problem_id"},
                "accepted_submissions": {"$sum": 1},
                "last_solved_at": {"$max": "$graded_at"},
            }
        },
        {
            "$project": {
                "solved_count": {"$size": "$solved_set"},
                "accepted_submissions": 1,
                "last_solved_at": 1,
            }
        },
        {"$sort": {"solved_count": -1, "accepted_submissions": -1}},
        {"$limit": 100},
    ]
    agg = list(db.submissions.aggregate(pipeline))
    user_ids = [row["_id"] for row in agg]
    users_map = {
        u["_id"]: u
        for u in db.users.find({"_id": {"$in": user_ids}, "status": "active"})
    }

    board = []
    prev_key = None
    prev_rank = 0
    idx = 0
    for row in agg:
        u = users_map.get(row["_id"])
        if not u:
            continue
        key = (row["solved_count"], row["accepted_submissions"])
        if key == prev_key:
            rank = prev_rank
        else:
            rank = idx + 1
            prev_rank = rank
            prev_key = key
        idx += 1
        visible_name = (
            (u.get("display_name") or u.get("full_name") or u["username"])
            if u.get("show_in_public_standings", True)
            else "Anonymous Learner"
        )
        board.append(
            {
                "rank": rank,
                "user_id": str(u["_id"]),
                "display_name": visible_name,
                "solved_count": int(row["solved_count"]),
                "accepted_submissions": int(row["accepted_submissions"]),
                "last_solved_at": iso_utc(row.get("last_solved_at")),
            }
        )

    try:
        get_redis().set(cache_key, json.dumps(board), ex=30)
    except Exception:
        pass
    return board[:limit]


def get_student_dashboard(user: dict[str, Any]) -> dict[str, Any]:
    """Compute real student metrics directly from MongoDB."""
    db = get_db()
    public_probs = list(
        db.problems.find({"visibility": "public", "status": "published"}).sort("updated_at", -1)
    )
    pub_ids = [p["_id"] for p in public_probs]

    # Distinct solved problems and accepted submissions (ONLY judged practice submissions).
    accepted_subs = list(
        db.submissions.find(
            {
                "user_id": user["_id"],
                "scope": "practice",
                "verdict": "accepted",
                "problem_id": {"$in": pub_ids},
            },
            {"problem_id": 1, "graded_at": 1},
        )
    )
    solved_set = {s["problem_id"] for s in accepted_subs}
    accepted_count = len(accepted_subs)

    tests_attempted = db.test_attempts.count_documents({"user_id": user["_id"]})

    # Public leaderboard rank
    board = get_public_leaderboard(limit=100)
    my_rank = next((row["rank"] for row in board if row["user_id"] == str(user["_id"])), None)

    # Progress breakdown by difficulty
    diff_totals = {"easy": 0, "medium": 0, "hard": 0}
    diff_solved = {"easy": 0, "medium": 0, "hard": 0}
    for p in public_probs:
        d = p.get("difficulty", "easy")
        if d in diff_totals:
            diff_totals[d] += 1
            if p["_id"] in solved_set:
                diff_solved[d] += 1

    continue_practice = []
    for p in public_probs:
        if p["_id"] not in solved_set:
            continue_practice.append(
                {
                    "id": str(p["_id"]),
                    "title": p["title"],
                    "topic": p["topic"],
                    "difficulty": p["difficulty"],
                    "time_limit_ms": p.get("time_limit_ms", 1000),
                    "memory_limit_mb": p.get("memory_limit_mb", 128),
                }
            )
        if len(continue_practice) >= 5:
            break

    # Upcoming tests (joined or public waiting/running)
    joined_ids = [
        m["test_id"] for m in db.test_memberships.find({"user_id": user["_id"], "status": "active"})
    ]
    upcoming_docs = list(
        db.tests.find(
            {
                "state": {"$in": ["waiting", "running"]},
                "$or": [{"_id": {"$in": joined_ids}}, {"visibility": "public"}],
            }
        )
        .sort("scheduled_start_at", 1)
        .limit(5)
    )
    upcoming_tests = [
        {
            "id": str(t["_id"]),
            "title": t["title"],
            "visibility": t.get("visibility", "private"),
            "state": t["state"],
            "duration_minutes": int(t.get("duration_minutes", 60)),
            "scheduled_start_at": iso_utc(t.get("scheduled_start_at")),
            "joined": t["_id"] in joined_ids,
        }
        for t in upcoming_docs
    ]

    # Recent activity (submissions + finalized exam attempts)
    recent_subs = list(
        db.submissions.find({"user_id": user["_id"], "scope": "practice"})
        .sort("received_at", -1)
        .limit(5)
    )
    prob_title_map = {p["_id"]: p["title"] for p in public_probs}
    activity = [
        {
            "id": str(s["_id"]),
            "type": "submission",
            "title": f"{'Solved' if s.get('verdict') == 'accepted' else 'Submitted'} {prob_title_map.get(s['problem_id'], 'Problem')}",
            "status": s.get("verdict") or s.get("status"),
            "timestamp": iso_utc(s.get("received_at")),
        }
        for s in recent_subs
    ]
    recent_atts = list(
        db.test_attempts.find({"user_id": user["_id"]}).sort("created_at", -1).limit(3)
    )
    for a in recent_atts:
        t = db.tests.find_one({"_id": a["test_id"]}, {"title": 1})
        activity.append(
            {
                "id": str(a["_id"]),
                "type": "test",
                "title": f"{'Submitted' if a.get('state') == 'finalized' else 'Started'} {t['title'] if t else 'Test'}",
                "status": a.get("finalize_reason") or a.get("state"),
                "timestamp": iso_utc(a.get("finalized_at") or a.get("created_at")),
            }
        )
    activity.sort(key=lambda x: x["timestamp"] or "", reverse=True)

    return {
        "metrics": {
            "problems_solved": len(solved_set),
            "total_public_problems": len(pub_ids),
            "tests_attempted": tests_attempted,
            "accepted_submissions": accepted_count,
            "leaderboard_rank": my_rank,
        },
        "progress_by_difficulty": {
            "easy": {"solved": diff_solved["easy"], "total": diff_totals["easy"]},
            "medium": {"solved": diff_solved["medium"], "total": diff_totals["medium"]},
            "hard": {"solved": diff_solved["hard"], "total": diff_totals["hard"]},
        },
        "continue_practice": continue_practice,
        "upcoming_tests": upcoming_tests,
        "recent_activity": activity[:6],
    }


def get_faculty_dashboard(user: dict[str, Any]) -> dict[str, Any]:
    db = get_db()
    tests_docs = list(db.tests.find({"owner_id": user["_id"]}).sort("created_at", -1).limit(20))
    batches_docs = list(db.batches.find({"owner_id": user["_id"]}).sort("created_at", -1).limit(20))
    test_ids = [t["_id"] for t in tests_docs]

    pending_evals = db.submissions.count_documents(
        {"test_id": {"$in": test_ids}, "status": {"$in": ["queued", "grading", "infra_error"]}}
    ) if test_ids else 0

    violation_events = list(
        db.exam_events.find(
            {
                "test_id": {"$in": test_ids},
                "event_type": {"$in": ["visibility_hidden", "fullscreen_exit", "window_blur", "attempt_finalized"]},
            }
        )
        .sort("created_at", -1)
        .limit(10)
    ) if test_ids else []

    test_summaries = []
    for t in tests_docs:
        joined = int(t.get("joined_count", 0))
        expected = None
        absent = None
        if t.get("batch_id"):
            expected = db.batch_memberships.count_documents({"batch_id": t["batch_id"], "status": "active"})
            absent = max(0, expected - joined)
        test_summaries.append(
            {
                "id": str(t["_id"]),
                "title": t["title"],
                "state": t["state"],
                "joined_count": joined,
                "expected_roster_count": expected,
                "absent_count": absent,  # None when open room has no known roster
                "active_join_code": t.get("active_join_code"),
                "scheduled_start_at": iso_utc(t.get("scheduled_start_at")),
            }
        )

    private_problems = db.problems.count_documents({"owner_id": user["_id"]})
    return {
        "faculty_status": user.get("faculty_status"),
        "metrics": {
            "owned_tests": len(tests_docs),
            "owned_batches": len(batches_docs),
            "private_problems": private_problems,
            "pending_evaluations": pending_evals,
        },
        "tests": test_summaries,
        "violations": [
            {
                "id": str(e["_id"]),
                "test_id": str(e["test_id"]),
                "event_type": e["event_type"],
                "detail": e.get("detail", ""),
                "created_at": iso_utc(e.get("created_at")),
            }
            for e in violation_events
        ],
    }


def get_admin_overview() -> dict[str, Any]:
    db = get_db()
    total_users = db.users.count_documents({})
    pending_faculty = db.users.count_documents({"role": "faculty", "faculty_status": "pending"})
    public_problems = db.problems.count_documents({"visibility": "public", "status": "published"})
    active_tests = db.tests.count_documents({"state": {"$in": ["waiting", "running"]}})
    queued_jobs = db.grading_jobs.count_documents({"status": {"$in": ["queued", "processing"]}})
    failed_jobs = db.grading_jobs.count_documents({"status": "failed"})
    workers = [
        {
            "worker_name": w["worker_name"],
            "last_seen_at": iso_utc(w.get("last_seen_at")),
            "status": w.get("status", "unknown"),
        }
        for w in db.worker_heartbeats.find({}).sort("last_seen_at", -1)
    ]
    recent_audits = [serialize_audit(a) for a in db.audit_logs.find({}).sort("created_at", -1).limit(10)]
    return {
        "metrics": {
            "total_users": total_users,
            "pending_faculty": pending_faculty,
            "public_problems": public_problems,
            "active_tests": active_tests,
            "queued_jobs": queued_jobs,
            "failed_jobs": failed_jobs,
        },
        "workers": workers,
        "recent_audit_logs": recent_audits,
    }


def list_public_contests() -> list[dict[str, Any]]:
    db = get_db()
    docs = list(db.public_contests.find({}).sort("start_at", -1).limit(50))
    return [
        {
            "id": str(d["_id"]),
            "title": d["title"],
            "description": d.get("description", ""),
            "status": d.get("status", "scheduled"),
            "start_at": iso_utc(d.get("start_at")),
            "duration_minutes": int(d.get("duration_minutes", 90)),
            "test_id": str(d["test_id"]) if d.get("test_id") else None,
        }
        for d in docs
    ]


def create_public_contest(admin_user: dict[str, Any], payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    title = str(payload.get("title") or "").strip()[:140]
    if len(title) < 3:
        return {"error": "Contest title must be at least 3 characters."}, 400
    from backend.services.test_service import _parse_iso_dt
    start_at = _parse_iso_dt(payload.get("start_at"))
    try:
        duration = int(payload.get("duration_minutes", 90))
    except (TypeError, ValueError):
        return {"error": "Duration must be a valid integer number of minutes."}, 400
    status_val = str(payload.get("status") or "scheduled").strip().lower()
    if status_val not in {"scheduled", "live", "completed", "cancelled"}:
        status_val = "scheduled"
    doc = {
        "title": title,
        "description": str(payload.get("description") or "").strip()[:500],
        "status": status_val,
        "start_at": start_at,
        "duration_minutes": max(10, min(720, duration)),
        "test_id": parse_object_id(payload.get("test_id")) if payload.get("test_id") else None,
        "created_by": str(admin_user["_id"]),
        "created_at": utcnow(),
    }
    db = get_db()
    res = db.public_contests.insert_one(doc)
    doc["_id"] = res.inserted_id
    log_audit(db, admin_user["_id"], "admin.contest_created", "contest", doc["_id"], {"title": title}, actor_role="admin")
    return {
        "contest": {
            "id": str(doc["_id"]),
            "title": doc["title"],
            "description": doc["description"],
            "status": doc["status"],
            "start_at": iso_utc(doc["start_at"]),
            "duration_minutes": doc["duration_minutes"],
            "test_id": str(doc["test_id"]) if doc.get("test_id") else None,
        }
    }, 201


def delete_public_contest(admin_user: dict[str, Any], contest_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(contest_id)
    if oid is None:
        return {"error": "Contest not found."}, 404
    db = get_db()
    res = db.public_contests.find_one_and_delete({"_id": oid})
    if not res:
        return {"error": "Contest not found."}, 404
    log_audit(db, admin_user["_id"], "admin.contest_deleted", "contest", oid, {"title": res.get("title", "")}, actor_role="admin")
    return {"deleted": True}, 200


def list_all_users(search: str = "", role: str = "", page: int = 1, limit: int = 25) -> dict[str, Any]:
    db = get_db()
    query: dict[str, Any] = {}
    if role and role.strip().lower() in {"student", "faculty", "admin"}:
        query["role"] = role.strip().lower()
    if search:
        import re
        pat = {"$regex": re.escape(search), "$options": "i"}
        query["$or"] = [{"email": pat}, {"username": pat}, {"full_name": pat}]
    total = db.users.count_documents(query)
    safe_page = max(1, page)
    safe_limit = min(100, max(1, limit))
    skip = (safe_page - 1) * safe_limit
    docs = list(db.users.find(query).sort("created_at", -1).skip(skip).limit(safe_limit))
    return {"items": [public_user(d) for d in docs], "total": total, "page": safe_page, "limit": safe_limit}
