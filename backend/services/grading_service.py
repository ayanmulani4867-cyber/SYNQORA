"""Output comparison and hidden test verdict evaluation (never leaks hidden data)."""

from __future__ import annotations

from typing import Any, Callable

from backend.services.runner_adapter import (
    RunnerAdapter,
    RunnerLanguageError,
    RunnerPermanentError,
    RunnerUnavailableError,
)


def normalize_output(text: str, checker_mode: str = "exact") -> str:
    """Normalize CRLF to LF and ignore only a single final trailing newline.

    Internal whitespace is preserved unless checker_mode == 'token'.
    """
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if normalized.endswith("\n"):
        normalized = normalized[:-1]
    if checker_mode == "token":
        return " ".join(normalized.split())
    return normalized


def compare_output(actual: str, expected: str, checker_mode: str = "exact") -> bool:
    return normalize_output(actual, checker_mode) == normalize_output(expected, checker_mode)


def grade_against_cases(
    runner: RunnerAdapter,
    language: str,
    source_code: str,
    hidden_cases: list[dict[str, Any]],
    time_limit_ms: int,
    memory_limit_mb: int,
    checker_mode: str = "exact",
    on_progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Execute code per hidden case via the isolated runner and compare in Python.

    The runner receives only the current input — NEVER the expected answer key.
    Case results store ONLY verdict/status/runtime/memory — NO private inputs,
    expected outputs, stdout, or echoed diagnostics.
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

    outcomes: list[dict[str, Any]] = []
    passed = 0
    overall_verdict = "accepted"
    error_summary = ""
    infra_error = False
    permanent_error = False

    for idx, case in enumerate(hidden_cases):
        if on_progress is not None:
            on_progress(idx, total)
        try:
            res = runner.execute(
                language=language,
                source_code=source_code,
                stdin=case.get("input", ""),
                time_limit_ms=time_limit_ms,
                memory_limit_mb=memory_limit_mb,
            )
        except (RunnerPermanentError, RunnerLanguageError) as exc:
            outcomes.append({"case_index": idx, "verdict": "infra_error", "runtime_ms": None, "memory_kb": None})
            infra_error = True
            permanent_error = True
            overall_verdict = "infra_error"
            error_summary = str(exc)
            break
        except RunnerUnavailableError as exc:
            outcomes.append({"case_index": idx, "verdict": "infra_error", "runtime_ms": None, "memory_kb": None})
            infra_error = True
            overall_verdict = "infra_error"
            error_summary = str(exc)
            break

        outcome = res["outcome"]
        if outcome == "compile_error":
            # Compile error applies uniformly; safe to show sanitized compiler text (no hidden I/O).
            outcomes.append({"case_index": idx, "verdict": "compile_error", "runtime_ms": res.get("runtime_ms"), "memory_kb": res.get("memory_kb")})
            overall_verdict = "compile_error"
            error_summary = res.get("compile_output") or res.get("message") or "Compilation failed."
            break
        elif outcome == "timeout":
            case_verdict = "timeout"
        elif outcome == "memory_limit":
            case_verdict = "memory_limit"
        elif outcome == "runtime_error":
            case_verdict = "runtime_error"
        elif outcome in {"ok", "completed"}:
            if compare_output(res.get("stdout", ""), case.get("expected_output", ""), checker_mode):
                case_verdict = "accepted"
                passed += 1
            else:
                case_verdict = "wrong_answer"
        else:
            case_verdict = "infra_error"
            infra_error = True

        outcomes.append(
            {
                "case_index": idx,
                "verdict": case_verdict,
                "runtime_ms": res.get("runtime_ms"),
                "memory_kb": res.get("memory_kb"),
            }
        )

        if case_verdict != "accepted" and overall_verdict == "accepted":
            overall_verdict = case_verdict
        if case_verdict == "infra_error":
            overall_verdict = "infra_error"
            error_summary = res.get("message") or "Execution service encountered an internal error."
            break

    return {
        "verdict": overall_verdict,
        "passed_count": passed,
        "total_count": total,
        "case_outcomes": outcomes,
        "error_summary": error_summary,
        "infra_error": infra_error,
        "permanent_error": permanent_error,
    }
