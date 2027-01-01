"""Real MongoDB dashboard aggregations, public leaderboard, contests, and admin overview."""

from __future__ import annotations

import json
from typing import Any

from backend.extensions import get_db, get_redis, redis_key
from backend.security import iso_utc, parse_object_id, public_user, utcnow
from backend.services.audit_service import log_audit, serialize_audit


def _pub_mem_key(name: str) -> str:
    from flask import current_app
    ns = current_app.config.get("REDIS_NAMESPACE", "synqora")
    db_name = current_app.config.get("MONGO_DB", "synqora")
    return f"pub:{ns}:{db_name}:{name}"


def get_public_leaderboard(limit: int = 50, db=None, r_client=None, cache_key: str | None = None, mem_key: str | None = None, testing: bool | None = None) -> list[dict[str, Any]]:
    """Aggregate public practice leaderboard (excludes private exams completely)."""
    from flask import current_app
    from backend.cache_utils import cache_get_or_compute

    if testing is None:
        testing = bool(current_app.config.get("TESTING"))
    if mem_key is None:
        mem_key = _pub_mem_key("leaderboard")
    if cache_key is None:
        cache_key = redis_key("cache", "public_leaderboard")
    if r_client is None:
        try:
            r_client = get_redis()
        except Exception:
            r_client = None
    local_db = db if db is not None else get_db()

    def _compute() -> list[dict[str, Any]]:
        try:
            if r_client is not None:
                cached = r_client.get(cache_key)
                if cached:
                    return json.loads(cached)
        except Exception:
            pass

        public_prob_ids = [
            d["_id"] for d in local_db.problems.find({"visibility": "public", "status": "published"}, {"_id": 1})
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
        agg = list(local_db.submissions.aggregate(pipeline))
        user_ids = [row["_id"] for row in agg]
        users_map = {
            u["_id"]: u
            for u in local_db.users.find(
                {"_id": {"$in": user_ids}, "status": "active"},
                {"display_name": 1, "full_name": 1, "username": 1, "show_in_public_standings": 1},
            )
        } if user_ids else {}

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
            if r_client is not None:
                r_client.set(cache_key, json.dumps(board), ex=30)
        except Exception:
            pass
        return board

    if testing:
        return _compute()[:limit]
    return cache_get_or_compute(mem_key, 12.0, _compute)[:limit]


def get_student_dashboard(user: dict[str, Any]) -> dict[str, Any]:
    """Compute real student metrics using SHARED_IO_POOL and strictly user-namespaced Redis cache."""
    from flask import current_app
    from backend.cache_utils import SHARED_IO_POOL
    from backend.services.problem_service import get_public_problems_catalog
    from bson import ObjectId

    db = get_db()
    uid = user["_id"]
    my_uid_str = str(uid)
    testing = bool(current_app.config.get("TESTING"))
    lb_cache_key = redis_key("cache", "public_leaderboard")
    dash_cache_key = redis_key("cache", "dash_student", my_uid_str)
    lb_mem_key = _pub_mem_key("leaderboard")
    try:
        r_client = get_redis()
    except Exception:
        r_client = None

    # Strictly per-user Redis cache (never in shared process memory) cuts repeat dashboard RTT to 1 Redis GET.
    if not testing and r_client is not None:
        try:
            raw_dash = r_client.get(dash_cache_key)
            if raw_dash:
                return json.loads(raw_dash)
        except Exception:
            pass

    cached_catalog = get_public_problems_catalog(db) if not testing else None
    if cached_catalog is not None:
        cat_items, _ = cached_catalog
        public_probs = [
            {
                "_id": ObjectId(it["id"]),
                "title": it["title"],
                "topic": it["topic"],
                "difficulty": it["difficulty"],
                "time_limit_ms": it.get("time_limit_ms", 1000),
                "memory_limit_mb": it.get("memory_limit_mb", 128),
            }
            for it in cat_items
        ]
    else:
        public_probs = list(
            db.problems.find(
                {"visibility": "public", "status": "published"},
                {"title": 1, "topic": 1, "difficulty": 1, "time_limit_ms": 1, "memory_limit_mb": 1},
            ).sort("updated_at", -1)
        )
    pub_ids = [p["_id"] for p in public_probs]

    def _get_accepted():
        if not pub_ids:
            return []
        return list(
            db.submissions.find(
                {
                    "user_id": uid,
                    "scope": "practice",
                    "verdict": "accepted",
                    "problem_id": {"$in": pub_ids},
                },
                {"problem_id": 1, "_id": 0},
            )
        )

    def _get_joined():
        return [
            m["test_id"]
            for m in db.test_memberships.find({"user_id": uid, "status": "active"}, {"test_id": 1, "_id": 0})
        ]

    def _get_recent_subs():
        return list(
            db.submissions.find(
                {"user_id": uid, "scope": "practice"},
                {"problem_id": 1, "verdict": 1, "status": 1, "received_at": 1},
            )
            .sort("received_at", -1)
            .limit(5)
        )

    def _get_recent_atts():
        return list(
            db.test_attempts.find(
                {"user_id": uid},
                {"test_id": 1, "state": 1, "finalize_reason": 1, "finalized_at": 1, "created_at": 1},
            )
            .sort("created_at", -1)
            .limit(3)
        )

    f_acc = SHARED_IO_POOL.submit(_get_accepted)
    f_att_cnt = SHARED_IO_POOL.submit(db.test_attempts.count_documents, {"user_id": uid})
    f_lb = SHARED_IO_POOL.submit(get_public_leaderboard, 100, db, r_client, lb_cache_key, lb_mem_key, testing)
    f_joined = SHARED_IO_POOL.submit(_get_joined)
    f_rsubs = SHARED_IO_POOL.submit(_get_recent_subs)
    f_ratts = SHARED_IO_POOL.submit(_get_recent_atts)

    accepted_subs = f_acc.result()
    tests_attempted = f_att_cnt.result()
    board = f_lb.result()
    joined_ids = f_joined.result()
    recent_subs = f_rsubs.result()
    recent_atts = f_ratts.result()

    solved_set = {s["problem_id"] for s in accepted_subs}
    accepted_count = len(accepted_subs)
    my_rank = next((row["rank"] for row in board if row["user_id"] == my_uid_str), None)

    diff_totals = {"easy": 0, "medium": 0, "hard": 0}
    diff_solved = {"easy": 0, "medium": 0, "hard": 0}
    continue_practice = []
    prob_title_map: dict[Any, str] = {}
    for p in public_probs:
        pid = p["_id"]
        prob_title_map[pid] = p["title"]
        d = p.get("difficulty", "easy")
        is_solved = pid in solved_set
        if d in diff_totals:
            diff_totals[d] += 1
            if is_solved:
                diff_solved[d] += 1
        if not is_solved and len(continue_practice) < 5:
            continue_practice.append(
                {
                    "id": str(pid),
                    "title": p["title"],
                    "topic": p["topic"],
                    "difficulty": p["difficulty"],
                    "time_limit_ms": p.get("time_limit_ms", 1000),
                    "memory_limit_mb": p.get("memory_limit_mb", 128),
                }
            )

    joined_set = set(joined_ids)
    upcoming_query: dict[str, Any] = {
        "state": {"$in": ["waiting", "running"]},
        "$or": [{"_id": {"$in": joined_ids}}, {"visibility": "public"}] if joined_ids else [{"visibility": "public"}],
    }
    att_test_ids = list({a["test_id"] for a in recent_atts if a.get("test_id")})

    def _get_upcoming():
        return list(
            db.tests.find(
                upcoming_query,
                {"title": 1, "visibility": 1, "state": 1, "duration_minutes": 1, "scheduled_start_at": 1},
            )
            .sort("scheduled_start_at", 1)
            .limit(5)
        )

    def _get_test_titles():
        if not att_test_ids:
            return {}
        return {
            t["_id"]: t.get("title", "Test")
            for t in db.tests.find({"_id": {"$in": att_test_ids}}, {"title": 1})
        }

    f_up = SHARED_IO_POOL.submit(_get_upcoming)
    f_titles = SHARED_IO_POOL.submit(_get_test_titles) if att_test_ids else None
    upcoming_docs = f_up.result()
    tests_title_map = f_titles.result() if f_titles is not None else {}

    upcoming_tests = [
        {
            "id": str(t["_id"]),
            "title": t["title"],
            "visibility": t.get("visibility", "private"),
            "state": t["state"],
            "duration_minutes": int(t.get("duration_minutes", 60)),
            "scheduled_start_at": iso_utc(t.get("scheduled_start_at")),
            "joined": t["_id"] in joined_set,
        }
        for t in upcoming_docs
    ]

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
    for a in recent_atts:
        activity.append(
            {
                "id": str(a["_id"]),
                "type": "test",
                "title": f"{'Submitted' if a.get('state') == 'finalized' else 'Started'} {tests_title_map.get(a['test_id'], 'Test')}",
                "status": a.get("finalize_reason") or a.get("state"),
                "timestamp": iso_utc(a.get("finalized_at") or a.get("created_at")),
            }
        )
    activity.sort(key=lambda x: x["timestamp"] or "", reverse=True)

    payload = {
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
    if not testing and r_client is not None:
        try:
            r_client.set(dash_cache_key, json.dumps(payload), ex=10)
        except Exception:
            pass
    return payload


def get_faculty_dashboard(user: dict[str, Any]) -> dict[str, Any]:
    from backend.cache_utils import SHARED_IO_POOL

    db = get_db()
    uid = user["_id"]

    def _get_tests():
        return list(
            db.tests.find(
                {"owner_id": uid},
                {"title": 1, "state": 1, "joined_count": 1, "batch_id": 1, "active_join_code": 1, "scheduled_start_at": 1},
            )
            .sort("created_at", -1)
            .limit(20)
        )

    def _get_batches():
        return list(db.batches.find({"owner_id": uid}, {"_id": 1}).sort("created_at", -1).limit(20))

    f_tests = SHARED_IO_POOL.submit(_get_tests)
    f_batches = SHARED_IO_POOL.submit(_get_batches)
    f_pprobs = SHARED_IO_POOL.submit(db.problems.count_documents, {"owner_id": uid})
    tests_docs = f_tests.result()
    batches_docs = f_batches.result()
    private_problems = f_pprobs.result()

    test_ids = [t["_id"] for t in tests_docs]
    batch_ids = list({t["batch_id"] for t in tests_docs if t.get("batch_id")})

    def _get_pending():
        if not test_ids:
            return 0
        return db.submissions.count_documents(
            {"test_id": {"$in": test_ids}, "status": {"$in": ["queued", "grading", "infra_error"]}}
        )

    def _get_violations():
        if not test_ids:
            return []
        return list(
            db.exam_events.find(
                {
                    "test_id": {"$in": test_ids},
                    "event_type": {"$in": ["visibility_hidden", "fullscreen_exit", "window_blur", "attempt_finalized"]},
                },
                {"test_id": 1, "event_type": 1, "detail": 1, "created_at": 1},
            )
            .sort("created_at", -1)
            .limit(10)
        )

    def _get_batch_counts():
        counts: dict[Any, int] = {}
        if not batch_ids:
            return counts
        for row in db.batch_memberships.aggregate(
            [
                {"$match": {"batch_id": {"$in": batch_ids}, "status": "active"}},
                {"$group": {"_id": "$batch_id", "count": {"$sum": 1}}},
            ]
        ):
            counts[row["_id"]] = int(row["count"])
        return counts

    if test_ids:
        f_pend = SHARED_IO_POOL.submit(_get_pending)
        f_viol = SHARED_IO_POOL.submit(_get_violations)
        f_bc = SHARED_IO_POOL.submit(_get_batch_counts) if batch_ids else None
        pending_evals = f_pend.result()
        violation_events = f_viol.result()
        batch_counts = f_bc.result() if f_bc is not None else {}
    else:
        pending_evals = 0
        violation_events = []
        batch_counts = {}

    test_summaries = []
    for t in tests_docs:
        joined = int(t.get("joined_count", 0))
        expected = None
        absent = None
        if t.get("batch_id"):
            expected = batch_counts.get(t["batch_id"], 0)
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
    from backend.cache_utils import SHARED_IO_POOL

    cache_key = redis_key("cache", "admin_overview")
    try:
        cached = get_redis().get(cache_key)
        if cached:
            return json.loads(cached)
    except Exception:
        pass

    db = get_db()

    def _get_workers():
        return [
            {
                "worker_name": w["worker_name"],
                "last_seen_at": iso_utc(w.get("last_seen_at")),
                "status": w.get("status", "unknown"),
            }
            for w in db.worker_heartbeats.find({}, {"worker_name": 1, "last_seen_at": 1, "status": 1}).sort("last_seen_at", -1)
        ]

    def _get_audits():
        return [serialize_audit(a) for a in db.audit_logs.find({}).sort("created_at", -1).limit(10)]

    f_users = SHARED_IO_POOL.submit(db.users.count_documents, {})
    f_pfac = SHARED_IO_POOL.submit(db.users.count_documents, {"role": "faculty", "faculty_status": "pending"})
    f_pprob = SHARED_IO_POOL.submit(db.problems.count_documents, {"visibility": "public", "status": "published"})
    f_atests = SHARED_IO_POOL.submit(db.tests.count_documents, {"state": {"$in": ["waiting", "running"]}})
    f_qjobs = SHARED_IO_POOL.submit(db.grading_jobs.count_documents, {"status": {"$in": ["queued", "processing"]}})
    f_fjobs = SHARED_IO_POOL.submit(db.grading_jobs.count_documents, {"status": "failed"})
    f_workers = SHARED_IO_POOL.submit(_get_workers)
    f_audits = SHARED_IO_POOL.submit(_get_audits)

    payload = {
        "metrics": {
            "total_users": f_users.result(),
            "pending_faculty": f_pfac.result(),
            "public_problems": f_pprob.result(),
            "active_tests": f_atests.result(),
            "queued_jobs": f_qjobs.result(),
            "failed_jobs": f_fjobs.result(),
        },
        "workers": f_workers.result(),
        "recent_audit_logs": f_audits.result(),
    }
    try:
        get_redis().set(cache_key, json.dumps(payload), ex=10)
    except Exception:
        pass
    return payload


def _invalidate_contests_cache() -> None:
    try:
        from backend.cache_utils import cache_delete
        cache_delete(_pub_mem_key("contests"))
    except Exception:
        pass
    try:
        get_redis().delete(redis_key("cache", "public_contests"))
    except Exception:
        pass


def list_public_contests() -> list[dict[str, Any]]:
    from flask import current_app
    from backend.cache_utils import cache_get_or_compute

    testing = bool(current_app.config.get("TESTING"))
    mem_key = _pub_mem_key("contests")
    cache_key = redis_key("cache", "public_contests")
    db = get_db()

    def _compute():
        try:
            cached = get_redis().get(cache_key)
            if cached:
                return json.loads(cached)
        except Exception:
            pass
        docs = list(db.public_contests.find({}).sort("start_at", -1).limit(50))
        items = [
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
        try:
            get_redis().set(cache_key, json.dumps(items), ex=30)
        except Exception:
            pass
        return items

    if testing:
        return _compute()
    return cache_get_or_compute(mem_key, 15.0, _compute)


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
    _invalidate_contests_cache()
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
    _invalidate_contests_cache()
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
    docs = list(
        db.users.find(query, {"password_hash": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(safe_limit)
    )
    return {"items": [public_user(d) for d in docs], "total": total, "page": safe_page, "limit": safe_limit}
