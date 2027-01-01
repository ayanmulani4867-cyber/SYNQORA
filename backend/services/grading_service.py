"""Output comparison and hidden test verdict evaluation (never leaks hidden data)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from backend.services.runner_adapter import (
    RunnerAdapter,
    RunnerLanguageError,
    RunnerPermanentError,
    RunnerUnavailableError,
)


def normalize_output(text: str, checker_mode: str = "exact") -> str:
    """Normalize BOM, zero-width chars, NBSP, CRLF, trailing spaces/tabs per line, and one final newline.

    Internal whitespace and extra trailing blank lines are preserved unless checker_mode == 'token'.
    """
    normalized = (
        (text or "")
        .replace("\u00a0", " ")
        .replace("\ufeff", "")
        .replace("\u200b", "")
        .replace("\u200c", "")
        .replace("\u200d", "")
        .replace("\u2060", "")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )
    if normalized.endswith("\n"):
        normalized = normalized[:-1]
    if checker_mode == "token":
        return " ".join(normalized.split())
    return "\n".join(line.rstrip(" \t") for line in normalized.split("\n"))


def compare_output(actual: str, expected: str, checker_mode: str = "exact") -> bool:
    return normalize_output(actual, checker_mode) == normalize_output(expected, checker_mode)


def _eval_single_case(
    runner: RunnerAdapter,
    language: str,
    source_code: str,
    idx: int,
    case: dict[str, Any],
    time_limit_ms: int,
    memory_limit_mb: int,
    checker_mode: str,
) -> dict[str, Any]:
    clean_stdin = (
        str(case.get("input", "") or "")
        .replace("\u00a0", " ")
        .replace("\ufeff", "")
        .replace("\u200b", "")
        .replace("\u200c", "")
        .replace("\u200d", "")
        .replace("\u2060", "")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )
    try:
        res = runner.execute(
            language=language,
            source_code=source_code,
            stdin=clean_stdin,
            time_limit_ms=time_limit_ms,
            memory_limit_mb=memory_limit_mb,
        )
    except (RunnerPermanentError, RunnerLanguageError) as exc:
        return {
            "case_index": idx,
            "verdict": "infra_error",
            "runtime_ms": None,
            "memory_kb": None,
            "error_summary": str(exc),
            "infra_error": True,
            "permanent_error": True,
        }
    except RunnerUnavailableError as exc:
        return {
            "case_index": idx,
            "verdict": "infra_error",
            "runtime_ms": None,
            "memory_kb": None,
            "error_summary": str(exc),
            "infra_error": True,
            "permanent_error": False,
        }

    outcome = res["outcome"]
    if outcome == "compile_error":
        return {
            "case_index": idx,
            "verdict": "compile_error",
            "runtime_ms": res.get("runtime_ms"),
            "memory_kb": res.get("memory_kb"),
            "error_summary": res.get("compile_output") or res.get("message") or "Compilation failed.",
            "infra_error": False,
            "permanent_error": False,
        }
    if outcome == "timeout":
        case_verdict = "timeout"
    elif outcome == "memory_limit":
        case_verdict = "memory_limit"
    elif outcome == "runtime_error":
        case_verdict = "runtime_error"
    elif outcome in {"ok", "completed"}:
        case_verdict = (
            "accepted"
            if compare_output(res.get("stdout", ""), case.get("expected_output", ""), checker_mode)
            else "wrong_answer"
        )
    else:
        return {
            "case_index": idx,
            "verdict": "infra_error",
            "runtime_ms": res.get("runtime_ms"),
            "memory_kb": res.get("memory_kb"),
            "error_summary": res.get("message") or "Execution service encountered an internal error.",
            "infra_error": True,
            "permanent_error": False,
        }

    return {
        "case_index": idx,
        "verdict": case_verdict,
        "runtime_ms": res.get("runtime_ms"),
        "memory_kb": res.get("memory_kb"),
        "error_summary": "",
        "infra_error": False,
        "permanent_error": False,
    }


def grade_against_cases(
    runner: RunnerAdapter,
    language: str,
    source_code: str,
    hidden_cases: list[dict[str, Any]],
    time_limit_ms: int,
    memory_limit_mb: int,
    checker_mode: str = "exact",
    on_progress: Callable[[int, int], None] | None = None,
    max_concurrency: int = 1,
) -> dict[str, Any]:
    """Execute code per hidden case via the isolated runner and compare in Python.

    Runs case 0 first to fail fast on compilation or runner errors; executes
    remaining cases in parallel when max_concurrency > 1 (using thread-local
    keep-alive HTTP pools). Case results store ONLY verdict/status/runtime/memory —
    NO private inputs, expected outputs, stdout, or echoed diagnostics.
    """
    total = len(hidden_cases)
    if total == 0:
        return {
            "verdict": "infra_error",
            "passed_count": 0,
            "total_count": 0,
            "case_outcomes": [],
            "error_summary": "No hidden test cases configured for this question version.",
            "infra_error": True,
            "permanent_error": True,
        }

    # Case 0 runs first so syntax/compile errors & auth/runner outages stop in 1 call.
    if on_progress is not None:
        on_progress(0, total)
    first = _eval_single_case(
        runner, language, source_code, 0, hidden_cases[0], time_limit_ms, memory_limit_mb, checker_mode
    )
    if first["verdict"] in {"compile_error", "infra_error"}:
        return {
            "verdict": first["verdict"],
            "passed_count": 0,
            "total_count": total,
            "case_outcomes": [
                {
                    "case_index": 0,
                    "verdict": first["verdict"],
                    "runtime_ms": first["runtime_ms"],
                    "memory_kb": first["memory_kb"],
                }
            ],
            "error_summary": first["error_summary"],
            "infra_error": first["infra_error"],
            "permanent_error": first["permanent_error"],
        }

    results_by_idx: dict[int, dict[str, Any]] = {0: first}
    remaining = list(enumerate(hidden_cases[1:], start=1))
    workers = max(1, min(int(max_concurrency or 1), len(remaining))) if remaining else 1

    if workers == 1:
        for idx, case in remaining:
            if on_progress is not None:
                on_progress(idx, total)
            res = _eval_single_case(
                runner, language, source_code, idx, case, time_limit_ms, memory_limit_mb, checker_mode
            )
            results_by_idx[idx] = res
            if res["verdict"] in {"compile_error", "infra_error"}:
                break
    elif remaining:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(
                    _eval_single_case,
                    runner,
                    language,
                    source_code,
                    idx,
                    case,
                    time_limit_ms,
                    memory_limit_mb,
                    checker_mode,
                ): idx
                for idx, case in remaining
            }
            for fut in as_completed(futures):
                res = fut.result()
                results_by_idx[res["case_index"]] = res
                if on_progress is not None:
                    on_progress(res["case_index"], total)

    outcomes: list[dict[str, Any]] = []
    passed = 0
    overall_verdict = "accepted"
    error_summary = ""
    infra_error = False
    permanent_error = False

    for idx in sorted(results_by_idx.keys()):
        r = results_by_idx[idx]
        v = r["verdict"]
        outcomes.append(
            {
                "case_index": idx,
                "verdict": v,
                "runtime_ms": r["runtime_ms"],
                "memory_kb": r["memory_kb"],
            }
        )
        if v == "accepted":
            passed += 1
        elif v == "compile_error":
            overall_verdict = "compile_error"
            error_summary = r["error_summary"]
            break
        elif v == "infra_error":
            overall_verdict = "infra_error"
            error_summary = r["error_summary"]
            infra_error = True
            permanent_error = bool(r["permanent_error"])
            break
        elif overall_verdict == "accepted":
            overall_verdict = v

    return {
        "verdict": overall_verdict,
        "passed_count": passed,
        "total_count": total,
        "case_outcomes": outcomes,
        "error_summary": error_summary,
        "infra_error": infra_error,
        "permanent_error": permanent_error,
    }
