"""Decimal scoring, competition ranking, immutable result versions, and CSV/XLSX/PDF exports."""

from __future__ import annotations

import csv
import io
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from backend.extensions import get_db
from backend.security import csv_safe_cell, iso_utc, parse_object_id, utcnow
from backend.services.audit_service import log_audit
from backend.services.test_service import can_manage_test


def compute_question_score(marks: Decimal, passed_count: int, total_count: int, scoring_mode: str = "partial") -> Decimal:
    """Calculate unrounded Decimal score for one question."""
    if total_count <= 0:
        return Decimal("0")
    passed = max(0, min(passed_count, total_count))
    if scoring_mode == "full":
        return marks if passed == total_count else Decimal("0")
    return (marks * Decimal(passed)) / Decimal(total_count)


def round_two(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def assign_competition_ranks(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort by rounded total DESC, elapsed_server_seconds ASC; equal pairs share ranks (1, 1, 3)."""
    ordered = sorted(
        entries,
        key=lambda e: (-Decimal(str(e["total_score"])), int(e.get("elapsed_server_seconds", 0))),
    )
    prev_key = None
    prev_rank = 0
    for idx, entry in enumerate(ordered):
        key = (Decimal(str(entry["total_score"])), int(entry.get("elapsed_server_seconds", 0)))
        if key == prev_key:
            rank = prev_rank
        else:
            rank = idx + 1
            prev_rank = rank
            prev_key = key
        entry["rank"] = rank
    return ordered


def calculate_test_results(test_doc: dict[str, Any], db) -> dict[str, Any]:
    """Compute rankings from current finalized attempts & frozen submission outcomes."""
    scoring_mode = test_doc.get("scoring_mode", "partial")
    questions = test_doc.get("questions", [])
    max_marks = round_two(sum((Decimal(str(q.get("marks", 0))) for q in questions), Decimal("0")))

    attempts = list(db.test_attempts.find({"test_id": test_doc["_id"], "is_current": True}))
    user_ids = [a["user_id"] for a in attempts]
    users_map = {u["_id"]: u for u in db.users.find({"_id": {"$in": user_ids}})}
    mem_map = {
        m["user_id"]: m
        for m in db.test_memberships.find({"test_id": test_doc["_id"], "user_id": {"$in": user_ids}})
    }

    rows: list[dict[str, Any]] = []
    pending_infra_count = 0

    for att in attempts:
        user = users_map.get(att["user_id"]) or {}
        mem = mem_map.get(att["user_id"]) or {}
        unrounded_total = Decimal("0")
        has_pending_infra = False
        question_scores = []

        for q in questions:
            pid = q["problem_id"]
            marks = Decimal(str(q.get("marks", 0)))
            sub = db.submissions.find_one(
                {"attempt_id": att["_id"], "problem_id": pid, "scope": "exam"}
            )
            if not sub:
                q_score = Decimal("0")
                q_status = "unanswered"
                passed = 0
                total_cases = 0
            elif sub.get("status") in {"queued", "grading"}:
                q_score = Decimal("0")
                q_status = "pending_grading"
                passed = 0
                total_cases = int(sub.get("total_count", 0))
                has_pending_infra = True
            elif sub.get("infra_error") or sub.get("verdict") == "infra_error":
                q_score = Decimal("0")
                q_status = "infra_error"
                passed = int(sub.get("passed_count", 0))
                total_cases = int(sub.get("total_count", 0))
                has_pending_infra = True
            else:
                passed = int(sub.get("passed_count", 0))
                total_cases = int(sub.get("total_count", 0))
                q_score = compute_question_score(marks, passed, total_cases, scoring_mode)
                q_status = sub.get("verdict", "graded")

            unrounded_total += q_score
            question_scores.append(
                {
                    "problem_id": str(pid),
                    "title": q.get("title", ""),
                    "passed_count": passed,
                    "total_count": total_cases,
                    "max_marks": str(round_two(marks)),
                    "score": str(round_two(q_score)),
                    "status": q_status,
                }
            )

        if has_pending_infra:
            pending_infra_count += 1

        total_rounded = round_two(unrounded_total)
        rows.append(
            {
                "attempt_id": str(att["_id"]),
                "user_id": str(att["user_id"]),
                "name": user.get("full_name") or user.get("username") or "Student",
                "display_name": user.get("display_name") or user.get("full_name") or user.get("username") or "Student",
                "roll_number": mem.get("roll_number") or user.get("roll_number", ""),
                "total_score": str(total_rounded),
                "max_marks": str(max_marks),
                "elapsed_server_seconds": int(att.get("elapsed_server_seconds") or 0),
                "completion_status": att.get("state", "active"),
                "finalize_reason": att.get("finalize_reason") or ("in_progress" if att.get("state") == "active" else "manual_finish"),
                "pending_infra_error": has_pending_infra,
                "question_scores": question_scores,
            }
        )

    ranked = assign_competition_ranks(rows)
    return {
        "rows": ranked,
        "max_marks": str(max_marks),
        "scoring_mode": scoring_mode,
        "pending_infra_count": pending_infra_count,
    }


def publish_result_version(actor: dict[str, Any], test_id: str, release_to_students: bool = True) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    test_doc = db.tests.find_one({"_id": oid})
    if not test_doc or not can_manage_test(actor, test_doc):
        return {"error": "Forbidden."}, 403

    computed = calculate_test_results(test_doc, db)
    prev = db.test_results.find_one({"test_id": oid}, sort=[("result_version", -1)])
    next_version = int(prev["result_version"]) + 1 if prev else 1
    now = utcnow()

    db.test_results.update_many({"test_id": oid, "is_current": True}, {"$set": {"is_current": False}})
    res_doc = {
        "test_id": oid,
        "test_title": test_doc["title"],
        "result_version": next_version,
        "is_current": True,
        "scoring_mode": computed["scoring_mode"],
        "max_marks": computed["max_marks"],
        "pending_infra_count": computed["pending_infra_count"],
        "rows": computed["rows"],
        "published_by": str(actor["_id"]),
        "published_at": now,
        "released": bool(release_to_students),
    }
    db.test_results.insert_one(res_doc)

    if release_to_students and test_doc.get("state") in {"running", "grading"}:
        db.tests.update_one(
            {"_id": oid},
            {
                "$set": {
                    "state": "completed",
                    "ended_at": test_doc.get("ended_at") or now,
                    "result_visibility": "public" if test_doc.get("public_ranking_enabled") else "released",
                    "updated_at": now,
                }
            },
        )
    elif release_to_students:
        db.tests.update_one(
            {"_id": oid},
            {
                "$set": {
                    "result_visibility": "public" if test_doc.get("public_ranking_enabled") else "released",
                    "updated_at": now,
                }
            },
        )

    log_audit(
        db,
        actor["_id"],
        "results.published",
        "test",
        oid,
        {"result_version": next_version, "released": bool(release_to_students)},
        actor_role=actor["role"],
    )
    return {"result": _serialize_result(res_doc, is_host=True, actor_id=str(actor["_id"]), public_ranking=True)}, 201


def _serialize_result(res_doc: dict[str, Any], is_host: bool, actor_id: str, public_ranking: bool) -> dict[str, Any]:
    rows = res_doc.get("rows", [])
    if not is_host:
        if public_ranking:
            # Students see public standings (opt-in display name, no attempt IDs or roll numbers of peers).
            sanitized = []
            for r in rows:
                is_self = r["user_id"] == actor_id
                sanitized.append(
                    {
                        "rank": r["rank"],
                        "display_name": r["display_name"],
                        "total_score": r["total_score"],
                        "max_marks": r["max_marks"],
                        "elapsed_server_seconds": r["elapsed_server_seconds"],
                        "is_self": is_self,
                        "completion_status": r["completion_status"] if is_self else "completed",
                        "finalize_reason": r["finalize_reason"] if is_self else None,
                        "pending_infra_error": r["pending_infra_error"],
                        "question_scores": r["question_scores"] if is_self else [],
                    }
                )
            rows = sanitized
        else:
            rows = [r for r in rows if r["user_id"] == actor_id]

    return {
        "test_id": str(res_doc["test_id"]),
        "test_title": res_doc["test_title"],
        "result_version": int(res_doc["result_version"]),
        "scoring_mode": res_doc["scoring_mode"],
        "max_marks": res_doc["max_marks"],
        "pending_infra_count": int(res_doc.get("pending_infra_count", 0)),
        "released": bool(res_doc.get("released", False)),
        "published_at": iso_utc(res_doc.get("published_at")),
        "rows": rows,
    }


def get_test_results(actor: dict[str, Any], test_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    test_doc = db.tests.find_one({"_id": oid})
    if not test_doc:
        return {"error": "Test not found."}, 404

    is_host = can_manage_test(actor, test_doc)
    res_doc = db.test_results.find_one({"test_id": oid, "is_current": True})

    if not is_host:
        mem = db.test_memberships.find_one({"test_id": oid, "user_id": actor["_id"]})
        if not mem:
            return {"error": "Forbidden."}, 403
        if not res_doc or not res_doc.get("released"):
            return {"error": "Results have not been released yet.", "code": "results_unreleased"}, 403
        return {
            "result": _serialize_result(
                res_doc,
                is_host=False,
                actor_id=str(actor["_id"]),
                public_ranking=bool(test_doc.get("public_ranking_enabled", False)),
            )
        }, 200

    if not res_doc:
        try:
            from backend.services.exam_service import recover_stuck_exam_submissions
            recover_stuck_exam_submissions(db, test_id=oid)
        except Exception:
            pass
        live = calculate_test_results(test_doc, db)
        return {
            "result": {
                "test_id": str(oid),
                "test_title": test_doc["title"],
                "result_version": 0,
                "scoring_mode": live["scoring_mode"],
                "max_marks": live["max_marks"],
                "pending_infra_count": live["pending_infra_count"],
                "released": False,
                "published_at": None,
                "rows": live["rows"],
            },
            "preview": True,
        }, 200

    stale_snapshot = False
    live_pending_count = int(res_doc.get("pending_infra_count", 0))
    if live_pending_count > 0:
        try:
            from backend.services.exam_service import recover_stuck_exam_submissions
            recover_stuck_exam_submissions(db, test_id=oid)
        except Exception:
            pass
        live = calculate_test_results(test_doc, db)
        live_pending_count = int(live["pending_infra_count"])
        if live_pending_count < int(res_doc.get("pending_infra_count", 0)):
            stale_snapshot = True

    return {
        "result": _serialize_result(res_doc, is_host=True, actor_id=str(actor["_id"]), public_ranking=True),
        "stale_snapshot": stale_snapshot,
        "live_pending_count": live_pending_count,
    }, 200


def get_attempt_source_drilldown(actor: dict[str, Any], test_id: str, attempt_id: str) -> tuple[dict[str, Any], int]:
    """Authorized host/admin source drill-down (never leaks hidden test cases)."""
    tid = parse_object_id(test_id)
    aid = parse_object_id(attempt_id)
    if tid is None or aid is None:
        return {"error": "Invalid ID."}, 400
    db = get_db()
    test_doc = db.tests.find_one({"_id": tid})
    if not test_doc or not can_manage_test(actor, test_doc):
        return {"error": "Forbidden."}, 403
    att = db.test_attempts.find_one({"_id": aid, "test_id": tid})
    if not att:
        return {"error": "Attempt not found."}, 404
    user = db.users.find_one({"_id": att["user_id"]}) or {}
    frozen = att.get("frozen_answers") or att.get("answers") or {}
    items = []
    for q in test_doc.get("questions", []):
        pid_str = str(q["problem_id"])
        ans = frozen.get(pid_str) or {}
        sub = db.submissions.find_one({"attempt_id": aid, "problem_id": q["problem_id"], "scope": "exam"})
        items.append(
            {
                "problem_id": pid_str,
                "title": q.get("title", ""),
                "language": ans.get("language", ""),
                "source": ans.get("source", ""),
                "verdict": sub.get("verdict") if sub else "unanswered",
                "passed_count": int(sub.get("passed_count", 0)) if sub else 0,
                "total_count": int(sub.get("total_count", 0)) if sub else 0,
            }
        )
    return {
        "attempt": {
            "attempt_id": str(aid),
            "student_name": user.get("full_name") or user.get("username") or "Student",
            "state": att["state"],
            "finalize_reason": att.get("finalize_reason"),
            "elapsed_server_seconds": att.get("elapsed_server_seconds"),
            "blur_count": int(att.get("blur_count", 0)),
            "answers": items,
        }
    }, 200


def build_export_bytes(actor: dict[str, Any], test_id: str, fmt: str) -> tuple[bytes | None, str | None, str | None, int]:
    """Export test results as CSV, XLSX, or PDF with spreadsheet formula escaping."""
    payload, status = get_test_results(actor, test_id)
    if status != 200:
        return None, None, payload.get("error", "Export failed."), status
    res = payload["result"]
    is_host = actor.get("role") == "admin"
    db = get_db()
    test_doc = db.tests.find_one({"_id": parse_object_id(test_id)})
    if test_doc and can_manage_test(actor, test_doc):
        is_host = True
    if not is_host:
        return None, None, "Only the test host or administrator may export test reports.", 403

    title = res["test_title"]
    version = res["result_version"]
    max_marks = res["max_marks"]
    pub_date = res["published_at"] or iso_utc(utcnow())
    headers = ["Rank", "Roll Number", "Name", "Score", "Max Marks", "Elapsed (s)", "Status", "Finalization Reason", "Infra Pending"]
    data_rows = [
        [
            r["rank"],
            csv_safe_cell(r.get("roll_number", "")),
            csv_safe_cell(r.get("name", "")),
            r["total_score"],
            r["max_marks"],
            r["elapsed_server_seconds"],
            csv_safe_cell(r["completion_status"]),
            csv_safe_cell(r["finalize_reason"]),
            "Yes" if r.get("pending_infra_error") else "No",
        ]
        for r in res["rows"]
    ]

    fmt_clean = (fmt or "csv").strip().lower()
    if fmt_clean == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Test Title", csv_safe_cell(title), "Max Marks", max_marks, "Result Version", f"v{version}", "Date", pub_date])
        writer.writerow([])
        writer.writerow(headers)
        writer.writerows(data_rows)
        return buf.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8", f"synqora-results-v{version}.csv", 200

    if fmt_clean == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = "Results"
        ws.append(["Test Title", csv_safe_cell(title), "Max Marks", max_marks, "Result Version", f"v{version}", "Date", pub_date])
        ws.append([])
        ws.append(headers)
        for row in data_rows:
            ws.append(row)
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"synqora-results-v{version}.xlsx", 200

    if fmt_clean == "pdf":
        out = io.BytesIO()
        doc = SimpleDocTemplate(out, pagesize=landscape(letter), topMargin=36, bottomMargin=36)
        styles = getSampleStyleSheet()
        elements = [
            Paragraph(f"SYNQORA Test Report — {title}", styles["Title"]),
            Paragraph(f"Max Marks: {max_marks} | Scoring: {res['scoring_mode']} | Version: v{version} | Date: {pub_date}", styles["Normal"]),
            Spacer(1, 14),
        ]
        table_data = [headers] + [[str(c) for c in row] for row in data_rows]
        if len(table_data) == 1:
            table_data.append(["—", "—", "No participants", "—", "—", "—", "—", "—", "—"])
        tbl = Table(table_data, repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0055FF")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                ]
            )
        )
        elements.append(tbl)
        doc.build(elements)
        return out.getvalue(), "application/pdf", f"synqora-results-v{version}.pdf", 200

    return None, None, "Unsupported export format. Use csv, xlsx, or pdf.", 400
