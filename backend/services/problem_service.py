"""Problem bank service with immutable versions and restricted hidden cases.

Never stores or returns starter code. Public responses explicitly allowlist fields.
"""

from __future__ import annotations

import re
from typing import Any

from bson import ObjectId
from flask import current_app
from pymongo.errors import DuplicateKeyError

from backend.extensions import get_db
from backend.security import is_approved_faculty_or_admin, iso_utc, parse_object_id, utcnow
from backend.services.audit_service import log_audit

from backend.services.grading_service import CHECKER_MODES, validate_checker_config
from backend.services.harness_service import EXECUTION_MODES, validate_execution_mode, validate_function_spec

SUPPORTED_LANGUAGES = ("c", "cpp", "java", "python")
DIFFICULTIES = ("easy", "medium", "hard")
VISIBILITIES = ("public", "private")
STATUSES = ("draft", "published", "archived")


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", (text or "").strip().lower()).strip("-")
    return s[:80] or "problem"


_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")


def sanitize_io_text(value: Any) -> str:
    """Clean invisible copy-paste chars (BOM, zero-width spaces, NBSP) and normalize newlines."""
    text = "" if value is None else str(value)
    text = text.replace("\u00a0", " ")
    text = _ZERO_WIDTH_RE.sub("", text)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _validate_cases(cases: Any, label: str, allow_empty: bool = False) -> tuple[list[dict[str, str]], str | None]:
    if not isinstance(cases, list):
        return [], f"{label} must be a list."
    if not allow_empty and len(cases) == 0:
        return [], f"At least one {label.lower()} item is required."
    cleaned: list[dict[str, str]] = []
    for idx, item in enumerate(cases):
        if not isinstance(item, dict):
            return [], f"{label} #{idx + 1} must be an object."
        raw_inp = item.get("input", "")
        if raw_inp is not None and not isinstance(raw_inp, str):
            return [], f"{label} #{idx + 1} input must be plain text."
        inp = ("" if raw_inp is None else raw_inp).replace("\r\n", "\n").replace("\r", "\n")
        out = sanitize_io_text(item.get("output", ""))
        if out == "":
            return [], f"{label} #{idx + 1} expected output cannot be empty."
        entry = {"input": inp, "output": out}
        if item.get("explanation"):
            entry["explanation"] = str(item["explanation"]).strip()[:500]
        cleaned.append(entry)
    return cleaned, None


def _validate_problem_payload(payload: dict[str, Any], require_hidden: bool = False) -> tuple[dict[str, Any] | None, list[dict[str, str]], str | None]:
    # Never allow starter_code to be persisted.
    if "starter_code" in payload or "starterCode" in payload or "template" in payload:
        return None, [], "Starter code is forbidden by SYNQORA policy. Every answer starts blank."

    title = str(payload.get("title") or "").strip()[:140]
    if len(title) < 3:
        return None, [], "Title must be at least 3 characters."

    topic = str(payload.get("topic") or "").strip()[:80]
    if not topic:
        return None, [], "Topic is required."

    difficulty = str(payload.get("difficulty") or "easy").strip().lower()
    if difficulty not in DIFFICULTIES:
        return None, [], "Difficulty must be easy, medium, or hard."

    statement = str(payload.get("statement") or "").strip()
    if len(statement) < 10:
        return None, [], "Problem statement must be at least 10 characters."

    input_format = str(payload.get("input_format") or "").strip()
    output_format = str(payload.get("output_format") or "").strip()
    constraints = str(payload.get("constraints") or "").strip()
    if not input_format or not output_format:
        return None, [], "Input format and output format are required."

    allowed_languages = payload.get("allowed_languages") or list(SUPPORTED_LANGUAGES)
    if not isinstance(allowed_languages, list) or not allowed_languages:
        return None, [], "Select at least one allowed language."
    allowed_clean = [str(l).strip().lower() for l in allowed_languages if str(l).strip().lower() in SUPPORTED_LANGUAGES]
    if not allowed_clean:
        return None, [], "Allowed languages must come from c, cpp, java, python."
    allowed_clean = list(dict.fromkeys(allowed_clean))

    try:
        time_limit_ms = int(payload.get("time_limit_ms", 1000))
        memory_limit_mb = int(payload.get("memory_limit_mb", 128))
    except (TypeError, ValueError):
        return None, [], "Resource limits must be valid integers."

    if not (100 <= time_limit_ms <= 10000):
        return None, [], "Time limit must be between 100 ms and 10000 ms."
    if not (16 <= memory_limit_mb <= 1024):
        return None, [], "Memory limit must be between 16 MB and 1024 MB."

    checker_mode = str(payload.get("checker_mode") or "exact").strip().lower()
    if checker_mode not in CHECKER_MODES:
        return None, [], f"Checker mode must be one of: {', '.join(CHECKER_MODES)}."

    checker_config, chk_err = validate_checker_config(checker_mode, payload.get("checker_config"))
    if chk_err:
        return None, [], chk_err

    execution_mode, mode_err = validate_execution_mode(payload.get("execution_mode"), default="auto")
    if mode_err or execution_mode is None:
        return None, [], mode_err or "Invalid execution mode."

    sample_cases, err = _validate_cases(payload.get("sample_cases", []), "Sample case", allow_empty=False)
    if err:
        return None, [], err

    hidden_cases, err = _validate_cases(
        payload.get("hidden_cases", []), "Hidden test case", allow_empty=not require_hidden
    )
    if err:
        return None, [], err

    visibility = str(payload.get("visibility") or "private").strip().lower()
    if visibility not in VISIBILITIES:
        visibility = "private"

    func_spec, spec_err = validate_function_spec(payload.get("function_spec"))
    if spec_err:
        return None, [], spec_err
    if execution_mode == "function" and func_spec is None:
        return None, [], "function_spec is required when execution_mode is 'function'."

    data = {
        "title": title,
        "slug": _slugify(title),
        "topic": topic,
        "difficulty": difficulty,
        "statement": statement,
        "input_format": input_format,
        "output_format": output_format,
        "constraints": constraints,
        "allowed_languages": allowed_clean,
        "time_limit_ms": time_limit_ms,
        "memory_limit_mb": memory_limit_mb,
        "execution_mode": execution_mode,
        "checker_mode": checker_mode,
        "checker_config": checker_config,
        "sample_cases": sample_cases,
        "visibility": visibility,
    }
    if func_spec is not None:
        data["function_spec"] = func_spec
    else:
        data["function_spec"] = None
    return data, hidden_cases, None


def serialize_public_problem(doc: dict[str, Any], include_owner_meta: bool = False, solved: bool = False) -> dict[str, Any]:
    """Explicit public field allowlist — NEVER exposes hidden cases or private answers."""
    result = {
        "id": str(doc["_id"]),
        "title": doc["title"],
        "slug": doc.get("slug", ""),
        "topic": doc["topic"],
        "difficulty": doc["difficulty"],
        "statement": doc["statement"],
        "input_format": doc["input_format"],
        "output_format": doc["output_format"],
        "constraints": doc.get("constraints", ""),
        "allowed_languages": doc.get("allowed_languages", list(SUPPORTED_LANGUAGES)),
        "time_limit_ms": doc.get("time_limit_ms", 1000),
        "memory_limit_mb": doc.get("memory_limit_mb", 128),
        "execution_mode": doc.get("execution_mode", "auto"),
        "checker_mode": doc.get("checker_mode", "exact"),
        "checker_config": doc.get("checker_config") or {},
        "sample_cases": [
            {
                "input": c.get("input", ""),
                "output": c.get("output", ""),
                "explanation": c.get("explanation", ""),
            }
            for c in doc.get("sample_cases", [])
        ],
        "function_spec": doc.get("function_spec"),
        "visibility": doc.get("visibility", "private"),
        "status": doc.get("status", "draft"),
        "latest_version": int(doc.get("latest_version", 1)),
        "hidden_case_count": int(doc.get("hidden_case_count", 0)),
        "solved": bool(solved),
        "updated_at": iso_utc(doc.get("updated_at")),
        "created_at": iso_utc(doc.get("created_at")),
    }
    if include_owner_meta:
        result["owner_id"] = str(doc.get("owner_id", ""))
    return result


def _write_immutable_version(db, problem_doc: dict[str, Any], hidden_cases: list[dict[str, str]], actor_id: ObjectId) -> dict[str, Any]:
    version_number = int(problem_doc.get("latest_version", 0)) + 1
    now = utcnow()
    version_doc = {
        "problem_id": problem_doc["_id"],
        "version_number": version_number,
        "title": problem_doc["title"],
        "topic": problem_doc["topic"],
        "difficulty": problem_doc["difficulty"],
        "statement": problem_doc["statement"],
        "input_format": problem_doc["input_format"],
        "output_format": problem_doc["output_format"],
        "constraints": problem_doc.get("constraints", ""),
        "allowed_languages": problem_doc["allowed_languages"],
        "time_limit_ms": problem_doc["time_limit_ms"],
        "memory_limit_mb": problem_doc["memory_limit_mb"],
        "execution_mode": problem_doc.get("execution_mode", "auto"),
        "checker_mode": problem_doc.get("checker_mode", "exact"),
        "checker_config": problem_doc.get("checker_config") or {},
        "sample_cases": problem_doc["sample_cases"],
        "function_spec": problem_doc.get("function_spec"),
        "hidden_case_count": len(hidden_cases),
        "created_by": str(actor_id),
        "created_at": now,
    }
    res = db.problem_versions.insert_one(version_doc)
    version_doc["_id"] = res.inserted_id

    if hidden_cases:
        hidden_docs = [
            {
                "problem_id": problem_doc["_id"],
                "version_id": version_doc["_id"],
                "version_number": version_number,
                "case_index": idx,
                "input": c["input"],
                "expected_output": c["output"],
                "created_at": now,
            }
            for idx, c in enumerate(hidden_cases)
        ]
        db.problem_hidden_cases.insert_many(hidden_docs)

    db.problems.update_one(
        {"_id": problem_doc["_id"]},
        {
            "$set": {
                "latest_version": version_number,
                "latest_version_id": version_doc["_id"],
                "hidden_case_count": len(hidden_cases),
                "updated_at": now,
            }
        },
    )
    return version_doc


def create_problem(actor: dict[str, Any], payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    if not is_approved_faculty_or_admin(actor):
        return {"error": "Only admins and approved faculty may create problems."}, 403

    data, hidden_cases, err = _validate_problem_payload(payload, require_hidden=False)
    if err:
        return {"error": err}, 400

    # Faculty can only create private problems; admin can create public or private.
    if actor["role"] != "admin":
        data["visibility"] = "private"

    client_form_id = str(payload.get("client_form_id") or "").strip()[:80] or None
    now = utcnow()
    db = get_db()

    problem_doc = {
        **data,
        "owner_id": actor["_id"],
        "status": "draft",
        "latest_version": 0,
        "hidden_case_count": len(hidden_cases),
        "client_form_id": client_form_id,
        "created_at": now,
        "updated_at": now,
    }
    try:
        res = db.problems.insert_one(problem_doc)
        problem_doc["_id"] = res.inserted_id
    except DuplicateKeyError:
        existing = db.problems.find_one({"owner_id": actor["_id"], "client_form_id": client_form_id})
        if existing:
            return {"problem": serialize_public_problem(existing, include_owner_meta=True), "duplicate": True}, 200
        return {"error": "Duplicate problem submission."}, 409

    version_doc = _write_immutable_version(db, problem_doc, hidden_cases, actor["_id"])
    problem_doc["latest_version"] = version_doc["version_number"]
    problem_doc["latest_version_id"] = version_doc["_id"]

    log_audit(
        db,
        actor["_id"],
        "problem.created",
        "problem",
        problem_doc["_id"],
        {"visibility": problem_doc["visibility"], "version": version_doc["version_number"]},
        actor_role=actor["role"],
    )
    return {"problem": serialize_public_problem(problem_doc, include_owner_meta=True)}, 201


def _can_edit_problem(actor: dict[str, Any] | None, doc: dict[str, Any]) -> bool:
    if not actor:
        return False
    if actor.get("role") == "admin":
        return True
    if actor.get("role") == "faculty" and actor.get("faculty_status") == "approved":
        return doc.get("owner_id") == actor["_id"]
    return False


def update_problem(actor: dict[str, Any], problem_id: str, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(problem_id)
    if oid is None:
        return {"error": "Invalid problem ID."}, 400
    db = get_db()
    existing = db.problems.find_one({"_id": oid})
    if not existing:
        return {"error": "Problem not found."}, 404
    if not _can_edit_problem(actor, existing):
        return {"error": "You do not have permission to edit this problem."}, 403

    merged = {
        "title": payload.get("title", existing["title"]),
        "topic": payload.get("topic", existing["topic"]),
        "difficulty": payload.get("difficulty", existing["difficulty"]),
        "statement": payload.get("statement", existing["statement"]),
        "input_format": payload.get("input_format", existing["input_format"]),
        "output_format": payload.get("output_format", existing["output_format"]),
        "constraints": payload.get("constraints", existing.get("constraints", "")),
        "allowed_languages": payload.get("allowed_languages", existing["allowed_languages"]),
        "time_limit_ms": payload.get("time_limit_ms", existing["time_limit_ms"]),
        "memory_limit_mb": payload.get("memory_limit_mb", existing["memory_limit_mb"]),
        "execution_mode": payload.get("execution_mode", existing.get("execution_mode", "auto")),
        "checker_mode": payload.get("checker_mode", existing.get("checker_mode", "exact")),
        "checker_config": payload.get("checker_config", existing.get("checker_config") or {}),
        "sample_cases": payload.get("sample_cases", existing["sample_cases"]),
        "function_spec": payload.get("function_spec", existing.get("function_spec")),
        "visibility": payload.get("visibility", existing["visibility"]),
        "hidden_cases": payload.get("hidden_cases"),
    }
    if "starter_code" in payload or "starterCode" in payload or "template" in payload:
        return {"error": "Starter code is forbidden by SYNQORA policy."}, 400

    # Preserve existing hidden cases for the new immutable version if omitted.
    if merged["hidden_cases"] is None:
        prev_hidden = list(
            db.problem_hidden_cases.find(
                {"problem_id": oid, "version_number": int(existing.get("latest_version", 1))}
            ).sort("case_index", 1)
        )
        merged["hidden_cases"] = [
            {"input": h["input"], "output": h["expected_output"]} for h in prev_hidden
        ]

    data, hidden_cases, err = _validate_problem_payload(merged, require_hidden=False)
    if err:
        return {"error": err}, 400

    if actor["role"] != "admin":
        data["visibility"] = "private"

    now = utcnow()
    db.problems.update_one({"_id": oid}, {"$set": {**data, "updated_at": now}})
    _invalidate_public_topics_cache()
    updated = db.problems.find_one({"_id": oid})
    version_doc = _write_immutable_version(db, updated, hidden_cases, actor["_id"])
    updated = db.problems.find_one({"_id": oid})

    log_audit(
        db,
        actor["_id"],
        "problem.updated",
        "problem",
        oid,
        {"version": version_doc["version_number"]},
        actor_role=actor["role"],
    )
    return {"problem": serialize_public_problem(updated, include_owner_meta=True)}, 200


def publish_problem(actor: dict[str, Any], problem_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(problem_id)
    if oid is None:
        return {"error": "Invalid problem ID."}, 400
    db = get_db()
    doc = db.problems.find_one({"_id": oid})
    if not doc:
        return {"error": "Problem not found."}, 404
    if not _can_edit_problem(actor, doc):
        return {"error": "Forbidden."}, 403
    if int(doc.get("hidden_case_count", 0)) < 1:
        return {"error": "Add at least one hidden test case before publishing."}, 400

    db.problems.update_one(
        {"_id": oid},
        {"$set": {"status": "published", "updated_at": utcnow()}},
    )
    _invalidate_public_topics_cache()
    updated = db.problems.find_one({"_id": oid})
    log_audit(db, actor["_id"], "problem.published", "problem", oid, {"visibility": updated["visibility"]}, actor_role=actor["role"])
    return {"problem": serialize_public_problem(updated, include_owner_meta=True)}, 200


def archive_problem(actor: dict[str, Any], problem_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(problem_id)
    if oid is None:
        return {"error": "Invalid problem ID."}, 400
    db = get_db()
    doc = db.problems.find_one({"_id": oid})
    if not doc:
        return {"error": "Problem not found."}, 404
    if not _can_edit_problem(actor, doc):
        return {"error": "Forbidden."}, 403

    db.problems.update_one(
        {"_id": oid},
        {"$set": {"status": "archived", "updated_at": utcnow()}},
    )
    _invalidate_public_topics_cache()
    updated = db.problems.find_one({"_id": oid})
    log_audit(db, actor["_id"], "problem.archived", "problem", oid, {}, actor_role=actor["role"])
    return {"problem": serialize_public_problem(updated, include_owner_meta=True)}, 200


def _public_cache_prefix() -> str:
    ns = current_app.config.get("REDIS_NAMESPACE", "synqora")
    db_name = current_app.config.get("MONGO_DB", "synqora")
    return f"pub:{ns}:{db_name}:"


def _invalidate_public_topics_cache() -> None:
    try:
        from backend.cache_utils import cache_delete_prefix
        cache_delete_prefix(_public_cache_prefix())
    except Exception:
        pass
    try:
        from backend.extensions import get_redis, redis_key
        r = get_redis()
        r.delete(redis_key("cache", "public_topics"), redis_key("cache", "public_catalog"))
    except Exception:
        pass


def get_public_problems_catalog(db=None) -> tuple[list[dict[str, Any]], list[str]] | None:
    """Return cached list of serialized public published problem summaries + sorted topics.

    Returns None if catalog exceeds 500 problems so callers fall back to paginated MongoDB queries.
    Strictly contains public published metadata — never private drafts or hidden cases.
    """
    import json
    from backend.cache_utils import cache_get_or_compute
    from backend.extensions import get_redis, redis_key

    testing = bool(current_app.config.get("TESTING"))
    mem_key = f"{_public_cache_prefix()}catalog"
    r_key = redis_key("cache", "public_catalog")
    local_db = db if db is not None else get_db()

    def _compute():
        if not testing:
            try:
                raw = get_redis().get(r_key)
                if raw:
                    parsed = json.loads(raw)
                    return (parsed["items"], parsed["topics"])
            except Exception:
                pass
        docs = list(
            local_db.problems.find({"visibility": "public", "status": "published"}, PROBLEM_LIST_PROJECTION)
            .sort("updated_at", -1)
            .limit(501)
        )
        if len(docs) > 500:
            return None
        items = [serialize_problem_summary(d, include_owner_meta=False, solved=False) for d in docs]
        topics = sorted({it["topic"] for it in items if it.get("topic")})
        if not testing:
            try:
                get_redis().set(r_key, json.dumps({"items": items, "topics": topics}), ex=45)
            except Exception:
                pass
        return (items, topics)

    if testing:
        return _compute()
    return cache_get_or_compute(mem_key, 15.0, _compute)


PROBLEM_LIST_PROJECTION = {
    "title": 1,
    "slug": 1,
    "topic": 1,
    "difficulty": 1,
    "allowed_languages": 1,
    "time_limit_ms": 1,
    "memory_limit_mb": 1,
    "execution_mode": 1,
    "checker_mode": 1,
    "visibility": 1,
    "status": 1,
    "latest_version": 1,
    "hidden_case_count": 1,
    "owner_id": 1,
    "updated_at": 1,
    "created_at": 1,
}


def serialize_problem_summary(doc: dict[str, Any], include_owner_meta: bool = False, solved: bool = False) -> dict[str, Any]:
    """Lean list serializer omitting bulky statements, formats, and sample cases."""
    result = {
        "id": str(doc["_id"]),
        "title": doc["title"],
        "slug": doc.get("slug", ""),
        "topic": doc["topic"],
        "difficulty": doc["difficulty"],
        "allowed_languages": doc.get("allowed_languages", list(SUPPORTED_LANGUAGES)),
        "time_limit_ms": doc.get("time_limit_ms", 1000),
        "memory_limit_mb": doc.get("memory_limit_mb", 128),
        "execution_mode": doc.get("execution_mode", "auto"),
        "checker_mode": doc.get("checker_mode", "exact"),
        "visibility": doc.get("visibility", "private"),
        "status": doc.get("status", "draft"),
        "latest_version": int(doc.get("latest_version", 1)),
        "hidden_case_count": int(doc.get("hidden_case_count", 0)),
        "solved": bool(solved),
        "updated_at": iso_utc(doc.get("updated_at")),
        "created_at": iso_utc(doc.get("created_at")),
    }
    if include_owner_meta:
        result["owner_id"] = str(doc.get("owner_id", ""))
    return result


def list_problems(actor: dict[str, Any] | None, args: dict[str, Any]) -> dict[str, Any]:
    from backend.cache_utils import SHARED_IO_POOL

    db = get_db()
    scope = str(args.get("scope") or "public").strip().lower()
    topic = str(args.get("topic") or "").strip()
    difficulty = str(args.get("difficulty") or "").strip().lower()
    search = str(args.get("q") or "").strip()
    solved_filter = str(args.get("solved") or "").strip().lower()
    status_filter = str(args.get("status") or "").strip().lower()

    try:
        page = max(1, int(args.get("page", 1)))
        limit = min(50, max(1, int(args.get("limit", 12))))
    except (TypeError, ValueError):
        page, limit = 1, 12

    # Fast cached path for public problem library (zero private data cached).
    if scope == "public" and not bool(current_app.config.get("TESTING")):
        catalog = get_public_problems_catalog(db)
        if catalog is not None:
            all_items, topics = catalog
            solved_ids: set[str] = set()
            if actor:
                solved_ids = {
                    str(pid)
                    for pid in db.submissions.distinct(
                        "problem_id",
                        {"user_id": actor["_id"], "verdict": "accepted", "scope": "practice"},
                    )
                }
            filtered = all_items
            if topic:
                t_low = topic.lower()
                filtered = [it for it in filtered if (it.get("topic") or "").lower() == t_low]
            if difficulty in DIFFICULTIES:
                filtered = [it for it in filtered if it.get("difficulty") == difficulty]
            if search:
                q_low = search.lower()
                filtered = [
                    it for it in filtered
                    if q_low in (it.get("title") or "").lower() or q_low in (it.get("topic") or "").lower()
                ]
            if solved_filter == "solved":
                filtered = [it for it in filtered if it["id"] in solved_ids]
            elif solved_filter == "unsolved":
                filtered = [it for it in filtered if it["id"] not in solved_ids]
            total = len(filtered)
            skip = (page - 1) * limit
            page_items = [
                {**it, "solved": it["id"] in solved_ids}
                for it in filtered[skip : skip + limit]
            ]
            return {"items": page_items, "total": total, "page": page, "limit": limit, "topics": topics}

    query: dict[str, Any] = {}
    if scope == "mine" and is_approved_faculty_or_admin(actor):
        if actor["role"] == "admin":
            pass
        else:
            query["owner_id"] = actor["_id"]
        if status_filter in STATUSES:
            query["status"] = status_filter
    elif scope == "bank" and is_approved_faculty_or_admin(actor):
        if actor["role"] == "admin":
            pass
        else:
            query["$or"] = [
                {"owner_id": actor["_id"]},
                {"visibility": "public", "status": "published"},
            ]
        if status_filter in STATUSES:
            query["status"] = status_filter
    else:
        # Public library: published public problems ONLY.
        query["visibility"] = "public"
        query["status"] = "published"

    if topic:
        query["topic"] = {"$regex": f"^{re.escape(topic)}$", "$options": "i"}
    if difficulty in DIFFICULTIES:
        query["difficulty"] = difficulty
    if search:
        query["$and"] = query.get("$and", []) + [
            {
                "$or": [
                    {"title": {"$regex": re.escape(search), "$options": "i"}},
                    {"topic": {"$regex": re.escape(search), "$options": "i"}},
                ]
            }
        ]

    solved_ids = set()
    if actor:
        solved_cursor = db.submissions.distinct(
            "problem_id",
            {"user_id": actor["_id"], "verdict": "accepted", "scope": "practice"},
        )
        solved_ids = {str(pid) for pid in solved_cursor}

    if solved_filter == "solved":
        if not solved_ids:
            return {"items": [], "total": 0, "page": page, "limit": limit, "topics": []}
        query["_id"] = {"$in": [ObjectId(pid) for pid in solved_ids]}
    elif solved_filter == "unsolved" and solved_ids:
        query["_id"] = {"$nin": [ObjectId(pid) for pid in solved_ids]}

    skip = (page - 1) * limit
    include_owner = is_approved_faculty_or_admin(actor) and scope in {"mine", "bank"}

    if scope == "public":
        topics_query: dict[str, Any] = {"visibility": "public", "status": "published"}
    elif actor and actor.get("role") == "admin":
        topics_query = {}
    elif scope == "mine" and actor:
        topics_query = {"owner_id": actor["_id"]}
    elif actor:
        topics_query = {"$or": [{"owner_id": actor["_id"]}, {"visibility": "public", "status": "published"}]}
    else:
        topics_query = {"visibility": "public", "status": "published"}

    def _fetch_topics() -> list[str]:
        if scope == "public":
            try:
                import json
                from backend.extensions import get_redis, redis_key
                raw_topics = get_redis().get(redis_key("cache", "public_topics"))
                if raw_topics:
                    return json.loads(raw_topics)
            except Exception:
                pass
        vals = sorted(t for t in db.problems.distinct("topic", topics_query) if t)
        if scope == "public":
            try:
                import json
                from backend.extensions import get_redis, redis_key
                get_redis().set(redis_key("cache", "public_topics"), json.dumps(vals), ex=60)
            except Exception:
                pass
        return vals

    def _fetch_docs() -> list[dict[str, Any]]:
        return list(
            db.problems.find(query, PROBLEM_LIST_PROJECTION)
            .sort("updated_at", -1)
            .skip(skip)
            .limit(limit)
        )

    f_total = SHARED_IO_POOL.submit(db.problems.count_documents, query)
    f_docs = SHARED_IO_POOL.submit(_fetch_docs)
    f_topics = SHARED_IO_POOL.submit(_fetch_topics) if scope != "public" else None
    total = f_total.result()
    docs = f_docs.result()
    topics = f_topics.result() if f_topics is not None else _fetch_topics()

    return {
        "items": [
            serialize_problem_summary(d, include_owner_meta=include_owner, solved=(str(d["_id"]) in solved_ids))
            for d in docs
        ],
        "total": total,
        "page": page,
        "limit": limit,
        "topics": topics,
    }


def get_problem_detail(actor: dict[str, Any] | None, problem_id: str, include_hidden_for_owner: bool = False) -> tuple[dict[str, Any], int]:
    from backend.cache_utils import cache_get, cache_set

    oid = parse_object_id(problem_id)
    if oid is None:
        return {"error": "Problem not found."}, 404

    testing = bool(current_app.config.get("TESTING"))
    db = get_db()
    detail_mem_key = f"{_public_cache_prefix()}detail:{problem_id}"

    # Fast path for published public problem details (never caches hidden cases or private drafts).
    if not include_hidden_for_owner and not testing:
        cached_pub = cache_get(detail_mem_key)
        if cached_pub is not None:
            solved = False
            if actor:
                solved = (
                    db.submissions.count_documents(
                        {"user_id": actor["_id"], "problem_id": oid, "verdict": "accepted", "scope": "practice"},
                        limit=1,
                    )
                    > 0
                )
            payload = {**cached_pub, "solved": solved}
            if actor and (actor.get("role") == "admin" or cached_pub.get("_owner_id") == str(actor["_id"])):
                payload["owner_id"] = cached_pub.get("_owner_id", "")
            payload.pop("_owner_id", None)
            return {"problem": payload}, 200

    doc = db.problems.find_one({"_id": oid})
    if not doc:
        return {"error": "Problem not found."}, 404

    is_owner_or_admin = _can_edit_problem(actor, doc)
    is_public_published = doc.get("visibility") == "public" and doc.get("status") == "published"

    if not is_public_published and not is_owner_or_admin:
        # Return 404 so private or draft problem IDs cannot be probed.
        return {"error": "Problem not found."}, 404

    if is_public_published and not testing:
        pub_snapshot = serialize_public_problem(doc, include_owner_meta=False, solved=False)
        pub_snapshot["_owner_id"] = str(doc.get("owner_id", ""))
        cache_set(detail_mem_key, pub_snapshot, ttl_seconds=15.0)

    solved = False
    if actor:
        solved = (
            db.submissions.count_documents(
                {"user_id": actor["_id"], "problem_id": oid, "verdict": "accepted", "scope": "practice"},
                limit=1,
            )
            > 0
        )

    payload = serialize_public_problem(doc, include_owner_meta=is_owner_or_admin, solved=solved)
    if include_hidden_for_owner and is_owner_or_admin:
        hidden = list(
            db.problem_hidden_cases.find(
                {"problem_id": oid, "version_number": int(doc.get("latest_version", 1))}
            ).sort("case_index", 1)
        )
        payload["hidden_cases"] = [
            {"input": h["input"], "output": h["expected_output"]} for h in hidden
        ]
    return {"problem": payload}, 200


def get_problem_versions(actor: dict[str, Any], problem_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(problem_id)
    if oid is None:
        return {"error": "Problem not found."}, 404
    db = get_db()
    doc = db.problems.find_one({"_id": oid})
    if not doc or not _can_edit_problem(actor, doc):
        return {"error": "Forbidden."}, 403
    versions = list(db.problem_versions.find({"problem_id": oid}).sort("version_number", -1))
    return {
        "versions": [
            {
                "version_id": str(v["_id"]),
                "version_number": v["version_number"],
                "title": v["title"],
                "hidden_case_count": v.get("hidden_case_count", 0),
                "created_at": iso_utc(v.get("created_at")),
            }
            for v in versions
        ]
    }, 200


def seed_sum_of_two_integers(actor_id: ObjectId | None = None) -> dict[str, Any]:
    """Local-only seed for 'Sum of Two Integers' specified in handbook Phase 04.

    Refuses to run when APP_ENV is production or ALLOW_LOCAL_SEED is false.
    """
    app_env = current_app.config.get("APP_ENV", "development")
    if app_env == "production" or not current_app.config.get("ALLOW_LOCAL_SEED"):
        raise RuntimeError("Local seed is disabled in production or when ALLOW_LOCAL_SEED is false.")

    db = get_db()
    existing = db.problems.find_one({"slug": "sum-of-two-integers", "visibility": "public"})
    if existing:
        return {"seeded": False, "problem_id": str(existing["_id"]), "title": existing["title"]}

    if actor_id is None:
        admin = db.users.find_one({"role": "admin"})
        actor_id = admin["_id"] if admin else ObjectId("000000000000000000000001")

    now = utcnow()
    sample_cases = [
        {"input": "10 20\n", "output": "30", "explanation": "10 + 20 equals 30."}
    ]
    hidden_cases = [
        {"input": "0 0\n", "output": "0"},
        {"input": "-4 9\n", "output": "5"},
        {"input": "1000 1000\n", "output": "2000"},
    ]
    doc = {
        "title": "Sum of Two Integers",
        "slug": "sum-of-two-integers",
        "topic": "Basics",
        "difficulty": "easy",
        "statement": (
            "Write a complete program that reads two integers separated by whitespace from standard input "
            "and prints their sum to standard output.\n\n"
            "Java requirement: place your solution in a public class named `Main` with `public static void main(String[] args)`."
        ),
        "input_format": "A single line containing two integers a and b separated by whitespace.",
        "output_format": "Print a single integer representing a + b.",
        "constraints": "-1000 <= a, b <= 1000",
        "allowed_languages": ["c", "cpp", "java", "python"],
        "time_limit_ms": 1000,
        "memory_limit_mb": 128,
        "checker_mode": "exact",
        "sample_cases": sample_cases,
        "visibility": "public",
        "status": "published",
        "owner_id": actor_id,
        "latest_version": 0,
        "hidden_case_count": len(hidden_cases),
        "created_at": now,
        "updated_at": now,
    }
    res = db.problems.insert_one(doc)
    doc["_id"] = res.inserted_id
    _write_immutable_version(db, doc, hidden_cases, actor_id)
    _invalidate_public_topics_cache()
    return {"seeded": True, "problem_id": str(doc["_id"]), "title": doc["title"]}


BEGINNER_PROBLEMS: tuple[dict[str, Any], ...] = (
    {
        "title": "Add Two Numbers",
        "topic": "Basic Programming",
        "difficulty": "easy",
        "statement": (
            "Given two integers `a` and `b`, return their sum (`a + b`).\n\n"
            "You do not need to call `input()` or assign `a = 10`, `b = 20` yourself — SYNQORA passes each test case automatically through the function parameters.\n"
            "Standard `stdin/stdout` programs are also accepted (print only the final number)."
        ),
        "input_format": "Two integers a and b (passed as function parameters, or space-separated on one line via stdin).",
        "output_format": "Return a single integer representing a + b (or print only the result in stdin/stdout mode).",
        "constraints": "-1000000 <= a, b <= 1000000",
        "allowed_languages": ["c", "cpp", "java", "python"],
        "time_limit_ms": 1000,
        "memory_limit_mb": 128,
        "checker_mode": "token",
        "visibility": "public",
        "sample_cases": [
            {"input": "10 20\n", "output": "30", "explanation": "add(10, 20) = 30."}
        ],
        "function_spec": {
            "name": "add",
            "params": [{"name": "a", "type": "int"}, {"name": "b", "type": "int"}],
            "return_type": "int",
        },
        "hidden_cases": [
            {"input": "0 0\n", "output": "0"},
            {"input": "-5 10\n", "output": "5"},
            {"input": "-12 -8\n", "output": "-20"},
            {"input": "1000 2500\n", "output": "3500"},
            {"input": "1000000 -1000000\n", "output": "0"},
        ],
    },
    {
        "title": "Subtract Two Numbers",
        "topic": "Basic Programming",
        "difficulty": "easy",
        "statement": (
            "Given two integers `a` and `b`, return the first number minus the second number (`a - b`).\n\n"
            "You do not need to call `input()` or assign `a = 20`, `b = 10` yourself — SYNQORA passes each test case automatically through the function parameters.\n"
            "Standard `stdin/stdout` programs are also accepted (print only the final number)."
        ),
        "input_format": "Two integers a and b (passed as function parameters, or space-separated on one line via stdin).",
        "output_format": "Return a single integer representing a - b (or print only the result in stdin/stdout mode).",
        "constraints": "-1000000 <= a, b <= 1000000",
        "allowed_languages": ["c", "cpp", "java", "python"],
        "time_limit_ms": 1000,
        "memory_limit_mb": 128,
        "checker_mode": "token",
        "visibility": "public",
        "sample_cases": [
            {"input": "20 10\n", "output": "10", "explanation": "subtract(20, 10) = 10."}
        ],
        "function_spec": {
            "name": "subtract",
            "params": [{"name": "a", "type": "int"}, {"name": "b", "type": "int"}],
            "return_type": "int",
        },
        "hidden_cases": [
            {"input": "10 20\n", "output": "-10"},
            {"input": "0 0\n", "output": "0"},
            {"input": "-5 -15\n", "output": "10"},
            {"input": "500 125\n", "output": "375"},
            {"input": "-100 50\n", "output": "-150"},
        ],
    },
    {
        "title": "Multiply Two Numbers",
        "topic": "Basic Programming",
        "difficulty": "easy",
        "statement": (
            "Given two integers `a` and `b`, return their product (`a * b`).\n\n"
            "You do not need to call `input()` or assign `a = 5`, `b = 4` yourself — SYNQORA passes each test case automatically through the function parameters.\n"
            "Standard `stdin/stdout` programs are also accepted (print only the final number)."
        ),
        "input_format": "Two integers a and b (passed as function parameters, or space-separated on one line via stdin).",
        "output_format": "Return a single integer representing a * b (or print only the result in stdin/stdout mode).",
        "constraints": "-10000 <= a, b <= 10000",
        "allowed_languages": ["c", "cpp", "java", "python"],
        "time_limit_ms": 1000,
        "memory_limit_mb": 128,
        "checker_mode": "token",
        "visibility": "public",
        "sample_cases": [
            {"input": "5 4\n", "output": "20", "explanation": "multiply(5, 4) = 20."}
        ],
        "function_spec": {
            "name": "multiply",
            "params": [{"name": "a", "type": "int"}, {"name": "b", "type": "int"}],
            "return_type": "int",
        },
        "hidden_cases": [
            {"input": "0 99\n", "output": "0"},
            {"input": "-6 7\n", "output": "-42"},
            {"input": "-8 -9\n", "output": "72"},
            {"input": "100 250\n", "output": "25000"},
            {"input": "1 1\n", "output": "1"},
        ],
    },
    {
        "title": "Find the Square of a Number",
        "topic": "Basic Programming",
        "difficulty": "easy",
        "statement": (
            "Given an integer `n`, return its square (`n * n`).\n\n"
            "You do not need to call `input()` or assign `n = 6` yourself — SYNQORA passes each test case automatically through parameter `n`.\n"
            "Standard `stdin/stdout` programs are also accepted (print only the final number)."
        ),
        "input_format": "One integer n (passed as a function parameter, or via stdin).",
        "output_format": "Return a single integer representing n * n (or print only the result in stdin/stdout mode).",
        "constraints": "-10000 <= n <= 10000",
        "allowed_languages": ["c", "cpp", "java", "python"],
        "time_limit_ms": 1000,
        "memory_limit_mb": 128,
        "checker_mode": "token",
        "visibility": "public",
        "sample_cases": [
            {"input": "6\n", "output": "36", "explanation": "square(6) = 36."}
        ],
        "function_spec": {
            "name": "square",
            "params": [{"name": "n", "type": "int"}],
            "return_type": "int",
        },
        "hidden_cases": [
            {"input": "0\n", "output": "0"},
            {"input": "-7\n", "output": "49"},
            {"input": "1\n", "output": "1"},
            {"input": "12\n", "output": "144"},
            {"input": "-100\n", "output": "10000"},
        ],
    },
    {
        "title": "Find the Cube of a Number",
        "topic": "Basic Programming",
        "difficulty": "easy",
        "statement": (
            "Given an integer `n`, return its cube (`n * n * n`).\n\n"
            "You do not need to call `input()` or assign `n = 3` yourself — SYNQORA passes each test case automatically through parameter `n`.\n"
            "Standard `stdin/stdout` programs are also accepted (print only the final number)."
        ),
        "input_format": "One integer n (passed as a function parameter, or via stdin).",
        "output_format": "Return a single integer representing n * n * n (or print only the result in stdin/stdout mode).",
        "constraints": "-1000 <= n <= 1000",
        "allowed_languages": ["c", "cpp", "java", "python"],
        "time_limit_ms": 1000,
        "memory_limit_mb": 128,
        "checker_mode": "token",
        "visibility": "public",
        "sample_cases": [
            {"input": "3\n", "output": "27", "explanation": "cube(3) = 27."}
        ],
        "function_spec": {
            "name": "cube",
            "params": [{"name": "n", "type": "int"}],
            "return_type": "int",
        },
        "hidden_cases": [
            {"input": "0\n", "output": "0"},
            {"input": "-3\n", "output": "-27"},
            {"input": "1\n", "output": "1"},
            {"input": "5\n", "output": "125"},
            {"input": "-10\n", "output": "-1000"},
        ],
    },
)


def seed_beginner_problems(actor: dict[str, Any] | None = None, admin_identifier: str | None = None) -> list[dict[str, Any]]:
    """Idempotently create and publish the 5 Basic Programming beginner problems via standard workflow.

    Deduplicates by slug and case-insensitive title. Never modifies or deletes existing problems.
    """
    db = get_db()
    if actor is None:
        query: dict[str, Any] = {"role": "admin", "status": "active"}
        if admin_identifier:
            ident = admin_identifier.strip().lower()
            query["$or"] = [{"username_norm": ident}, {"email_norm": ident}]
        actor = db.users.find_one(query, sort=[("created_at", 1)])
        if actor is None:
            raise RuntimeError(
                "No active admin user found to own seeded problems. "
                "Create an admin first (or pass --admin <username_or_email>)."
            )
    if actor.get("role") != "admin":
        raise RuntimeError("seed_beginner_problems requires an admin actor so problems can be published publicly.")

    results: list[dict[str, Any]] = []
    for spec in BEGINNER_PROBLEMS:
        slug = _slugify(spec["title"])
        existing = db.problems.find_one(
            {
                "$or": [
                    {"slug": slug},
                    {"title": {"$regex": f"^{re.escape(spec['title'])}$", "$options": "i"}},
                ]
            }
        )
        if existing:
            results.append(
                {
                    "created": False,
                    "title": existing["title"],
                    "problem_id": str(existing["_id"]),
                    "status": existing.get("status", "draft"),
                }
            )
            continue

        payload = {**spec, "client_form_id": f"seed-beginner:{slug}"}
        body, status = create_problem(actor, payload)
        if status not in (200, 201):
            raise RuntimeError(f"Failed to create '{spec['title']}': {body.get('error', status)}")
        prob = body["problem"]
        prob_id = prob["id"]
        if prob.get("status") != "published":
            pub_body, pub_status = publish_problem(actor, prob_id)
            if pub_status != 200:
                raise RuntimeError(f"Failed to publish '{spec['title']}': {pub_body.get('error', pub_status)}")
            prob = pub_body["problem"]
        results.append(
            {
                "created": not bool(body.get("duplicate")),
                "title": prob["title"],
                "problem_id": prob_id,
                "status": prob.get("status", "published"),
            }
        )
    return results


def repair_malformed_sample_addition_problem(actor: dict[str, Any] | None = None) -> dict[str, Any]:
    """Surgically repair 'Addition of Two Numbers' if Sample 1 still holds pasted label text.

    Uses update_problem() so prior immutable versions remain intact and caches are invalidated.
    Strict signature match ensures clean or later-edited records are never touched.
    """
    db = get_db()
    doc = db.problems.find_one({"slug": "addition-of-two-numbers"})
    if not doc:
        return {"repaired": False, "reason": "not_found"}

    samples = doc.get("sample_cases") or []
    first_input = str(samples[0].get("input", "")) if samples and isinstance(samples[0], dict) else ""
    first_low = first_input.lower()
    if "sample 1:" not in first_low or "hidden 1:" not in first_low:
        return {"repaired": False, "reason": "already_clean", "problem_id": str(doc["_id"])}

    if actor is None:
        actor = db.users.find_one({"role": "admin", "status": "active"}, sort=[("created_at", 1)])
        if actor is None:
            return {"repaired": False, "reason": "no_admin", "problem_id": str(doc["_id"])}
    if actor.get("role") != "admin":
        raise RuntimeError("repair_malformed_sample_addition_problem requires an admin actor.")

    body, status = update_problem(
        actor,
        str(doc["_id"]),
        {
            "memory_limit_mb": max(128, int(doc.get("memory_limit_mb") or 128)),
            "checker_mode": "token",
            "sample_cases": [
                {"input": "10 20\n", "output": "30", "explanation": "10 + 20 = 30."}
            ],
            "hidden_cases": [
                {"input": "5 7\n", "output": "12"},
                {"input": "-5 10\n", "output": "5"},
                {"input": "0 0\n", "output": "0"},
            ],
        },
    )
    if status != 200:
        raise RuntimeError(f"Failed to repair 'Addition of Two Numbers': {body.get('error', status)}")
    return {
        "repaired": True,
        "problem_id": str(doc["_id"]),
        "version": body["problem"]["latest_version"],
    }


_SPEC_BY_SLUG: dict[str, dict[str, Any]] = {
    _slugify(spec["title"]): spec for spec in BEGINNER_PROBLEMS
}
_DEFAULT_FUNCTION_SPECS: dict[str, dict[str, Any]] = {
    slug: spec["function_spec"] for slug, spec in _SPEC_BY_SLUG.items() if spec.get("function_spec")
}
_DEFAULT_FUNCTION_SPECS["addition-of-two-numbers"] = {
    "name": "add",
    "params": [{"name": "a", "type": "int"}, {"name": "b", "type": "int"}],
    "return_type": "int",
}


def ensure_beginner_function_specs(actor: dict[str, Any] | None = None) -> int:
    """Idempotently attach function_spec and dual-mode instructions to the 6 beginner/basic problems.

    Preserves version history and skips any problem already up to date.
    """
    db = get_db()
    upgraded = 0
    for slug, fn_spec in _DEFAULT_FUNCTION_SPECS.items():
        doc = db.problems.find_one({"slug": slug})
        if not doc:
            continue
        updates: dict[str, Any] = {}
        if not doc.get("function_spec"):
            updates["function_spec"] = fn_spec

        spec = _SPEC_BY_SLUG.get(slug)
        cur_stmt = str(doc.get("statement") or "")
        if spec and "Use standard input and standard output with no prompt messages." in cur_stmt:
            updates.update(
                {
                    "statement": spec["statement"],
                    "input_format": spec["input_format"],
                    "output_format": spec["output_format"],
                    "sample_cases": spec["sample_cases"],
                }
            )
        elif slug == "addition-of-two-numbers" and "read two integers from the user" in cur_stmt.lower():
            updates.update(
                {
                    "statement": (
                        "Given two integers `a` and `b`, return their sum (`a + b`).\n\n"
                        "You do not need to call `input()` or assign `a = 10`, `b = 20` yourself — SYNQORA passes each test case automatically through the function parameters.\n"
                        "Standard `stdin/stdout` programs are also accepted (print only the final number)."
                    ),
                    "input_format": "Two integers a and b (passed as function parameters, or space-separated on one line via stdin).",
                    "output_format": "Return a single integer representing a + b (or print only the result in stdin/stdout mode).",
                }
            )

        if not updates:
            continue
        if actor is None:
            actor = db.users.find_one({"role": "admin", "status": "active"}, sort=[("created_at", 1)])
            if actor is None:
                return upgraded
        if actor.get("role") != "admin":
            raise RuntimeError("ensure_beginner_function_specs requires an admin actor.")
        _, status = update_problem(actor, str(doc["_id"]), updates)
        if status == 200:
            upgraded += 1
    return upgraded




