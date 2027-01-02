"""Universal output comparison and hidden test verdict evaluation (never leaks hidden data)."""

from __future__ import annotations

import ast
import json
import math
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from backend.services.runner_adapter import (
    RunnerAdapter,
    RunnerBatchUnsupportedError,
    RunnerLanguageError,
    RunnerPermanentError,
    RunnerUnavailableError,
)

CHECKER_MODES = (
    "exact",
    "token",
    "float",
    "json",
    "unordered_tokens",
    "unordered_lines",
    "numeric_set",
    "case_insensitive",
    "one_of",
    "regex",
)


def validate_checker_config(checker_mode: str, config: Any) -> tuple[dict[str, Any], str | None]:
    """Validate optional checker_config safely (never compiles unsafe regex)."""
    if config is None or config == {}:
        return {}, None
    if not isinstance(config, dict):
        return {}, "checker_config must be an object."
    cleaned: dict[str, Any] = {}
    if "float_tolerance" in config and config["float_tolerance"] not in (None, ""):
        try:
            tol = float(config["float_tolerance"])
        except (TypeError, ValueError):
            return {}, "float_tolerance must be a valid number."
        if math.isnan(tol) or math.isinf(tol) or not (0.0 <= tol <= 1.0):
            return {}, "float_tolerance must be between 0 and 1."
        cleaned["float_tolerance"] = tol
    if checker_mode == "regex" or config.get("pattern"):
        pat = str(config.get("pattern") or "")
        if pat:
            if len(pat) > 240:
                return {}, "Regex pattern must be 240 characters or fewer."
            # Reject trivially catastrophic nested quantifiers.
            if re.search(r"\([^)]*[+*][^)]*\)\s*[+*]", pat):
                return {}, "Regex pattern contains unsafe nested quantifiers."
            try:
                re.compile(pat)
            except re.error as exc:
                return {}, f"Invalid regex pattern: {exc}"
            cleaned["pattern"] = pat
    if "accepted_outputs" in config and config["accepted_outputs"] is not None:
        raw_acc = config["accepted_outputs"]
        if not isinstance(raw_acc, list) or len(raw_acc) > 50:
            return {}, "accepted_outputs must be a list of up to 50 strings."
        cleaned["accepted_outputs"] = [str(v) for v in raw_acc if str(v) != ""]
    return cleaned, None


def normalize_output(text: str, checker_mode: str = "exact") -> str:
    """Normalize BOM, zero-width chars, NBSP, CRLF, trailing spaces/tabs per line, and one final newline.

    Internal whitespace and extra trailing blank lines are preserved unless checker_mode collapses them.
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
    if checker_mode in {"token", "unordered_tokens"}:
        return " ".join(normalized.split())
    if checker_mode == "case_insensitive":
        return " ".join(normalized.split()).lower()
    return "\n".join(line.rstrip(" \t") for line in normalized.split("\n"))


def _floats_close(a: float, b: float, tol: float) -> bool:
    if math.isnan(a) or math.isnan(b):
        return False
    if math.isinf(a) or math.isinf(b):
        return a == b
    return abs(a - b) <= max(tol, tol * max(abs(a), abs(b)))


def _parse_structured_value(text: str) -> tuple[bool, Any]:
    """Parse JSON first, then safe Python literal fallback (True/False/single quotes). Never uses eval."""
    raw = normalize_output(text, "exact").strip()
    if not raw:
        return False, None
    try:
        return True, json.loads(raw)
    except Exception:
        pass
    try:
        return True, ast.literal_eval(raw)
    except Exception:
        return False, None


def _structured_equal(actual: Any, expected: Any, tol: float) -> bool:
    # Distinguish bool from int (True != 1, False != 0).
    if isinstance(actual, bool) or isinstance(expected, bool):
        return type(actual) is type(expected) and actual == expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return _floats_close(float(actual), float(expected), tol)
    if isinstance(actual, str) and isinstance(expected, str):
        return actual == expected
    if isinstance(actual, (list, tuple)) and isinstance(expected, (list, tuple)):
        return len(actual) == len(expected) and all(
            _structured_equal(a, b, tol) for a, b in zip(actual, expected)
        )
    if isinstance(actual, dict) and isinstance(expected, dict):
        if set(actual.keys()) != set(expected.keys()):
            return False
        return all(_structured_equal(actual[k], expected[k], tol) for k in expected)
    return actual == expected


def _compare_float_tokens(actual: str, expected: str, tol: float) -> bool:
    act_toks = normalize_output(actual, "token").split()
    exp_toks = normalize_output(expected, "token").split()
    if len(act_toks) != len(exp_toks):
        return False
    for a_tok, e_tok in zip(act_toks, exp_toks):
        try:
            a_num = float(a_tok)
            e_num = float(e_tok)
        except ValueError:
            if a_tok != e_tok:
                return False
            continue
        if not _floats_close(a_num, e_num, tol):
            return False
    return True


def _compare_numeric_set(actual: str, expected: str, tol: float) -> bool:
    ok_a, val_a = _parse_structured_value(actual)
    ok_e, val_e = _parse_structured_value(expected)
    if not (ok_a and ok_e) or not isinstance(val_a, (list, tuple)) or not isinstance(val_e, (list, tuple)):
        return False
    if len(val_a) != len(val_e):
        return False
    remaining = list(val_e)
    for item in val_a:
        matched_idx = None
        for idx, cand in enumerate(remaining):
            if _structured_equal(item, cand, tol):
                matched_idx = idx
                break
        if matched_idx is None:
            return False
        remaining.pop(matched_idx)
    return True


def compare_output(
    actual: str,
    expected: str,
    checker_mode: str = "exact",
    checker_config: dict[str, Any] | None = None,
) -> bool:
    mode = str(checker_mode or "exact").strip().lower()
    cfg = checker_config if isinstance(checker_config, dict) else {}
    tol = float(cfg.get("float_tolerance", 1e-6))

    if mode == "exact":
        return normalize_output(actual, "exact") == normalize_output(expected, "exact")
    if mode == "token":
        return normalize_output(actual, "token") == normalize_output(expected, "token")
    if mode == "case_insensitive":
        return normalize_output(actual, "case_insensitive") == normalize_output(expected, "case_insensitive")
    if mode == "float":
        return _compare_float_tokens(actual, expected, tol)
    if mode == "json":
        ok_a, val_a = _parse_structured_value(actual)
        ok_e, val_e = _parse_structured_value(expected)
        if ok_a and ok_e:
            return _structured_equal(val_a, val_e, tol)
        return normalize_output(actual, "token") == normalize_output(expected, "token")
    if mode == "unordered_tokens":
        return Counter(normalize_output(actual, "token").split()) == Counter(
            normalize_output(expected, "token").split()
        )
    if mode == "unordered_lines":
        act_lines = [ln.strip() for ln in normalize_output(actual, "exact").split("\n") if ln.strip() != ""]
        exp_lines = [ln.strip() for ln in normalize_output(expected, "exact").split("\n") if ln.strip() != ""]
        return Counter(act_lines) == Counter(exp_lines)
    if mode == "numeric_set":
        return _compare_numeric_set(actual, expected, tol)
    if mode == "one_of":
        options = [opt.strip() for opt in str(expected or "").split("||") if opt.strip()]
        extra = cfg.get("accepted_outputs")
        if isinstance(extra, list):
            options.extend(str(v).strip() for v in extra if str(v).strip())
        act_norm = normalize_output(actual, "token")
        return any(act_norm == normalize_output(opt, "token") for opt in options)
    if mode == "regex":
        pattern = str(cfg.get("pattern") or normalize_output(expected, "exact"))
        try:
            return bool(re.fullmatch(pattern, normalize_output(actual, "exact")))
        except re.error:
            return False
    return normalize_output(actual, "exact") == normalize_output(expected, "exact")


def _eval_single_case(
    runner: RunnerAdapter,
    language: str,
    source_code: str,
    idx: int,
    case: dict[str, Any],
    time_limit_ms: int,
    memory_limit_mb: int,
    checker_mode: str,
    checker_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    raw_stdin = case.get("input", "")
    stdin_text = "" if raw_stdin is None else str(raw_stdin)
    try:
        res = runner.execute(
            language=language,
            source_code=source_code,
            stdin=stdin_text,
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
            if compare_output(
                res.get("stdout", ""),
                case.get("expected_output", ""),
                checker_mode,
                checker_config,
            )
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


_BATCH_TEST_CHUNK_SIZE = 16
_OC_NATIVE_CHECKERS = {"exact", "token", "float"}


def _map_oc_checker(checker_mode: str, checker_config: dict[str, Any] | None) -> tuple[str, float | None]:
    mode = str(checker_mode or "exact").strip().lower()
    cfg = checker_config if isinstance(checker_config, dict) else {}
    if mode == "token":
        return "tokens", None
    if mode == "float":
        return "float", float(cfg.get("float_tolerance", 1e-6))
    return "trim", None


def _grade_via_batch_api(
    runner: Any,
    language: str,
    source_code: str,
    hidden_cases: list[dict[str, Any]],
    time_limit_ms: int,
    memory_limit_mb: int,
    checker_mode: str,
    checker_config: dict[str, Any] | None,
    on_progress: Callable[[int, int], None] | None,
    idempotency_key: str | None,
) -> dict[str, Any]:
    total = len(hidden_cases)
    oc_checker, oc_tol = _map_oc_checker(checker_mode, checker_config)
    mode_norm = str(checker_mode or "exact").strip().lower()

    outcomes: list[dict[str, Any]] = []
    passed = 0
    overall_verdict = "accepted"
    error_summary = ""
    infra_error = False
    permanent_error = False

    for batch_idx, start in enumerate(range(0, total, _BATCH_TEST_CHUNK_SIZE)):
        chunk = hidden_cases[start : start + _BATCH_TEST_CHUNK_SIZE]
        if on_progress is not None:
            on_progress(start, total)
        batch_key = None
        if idempotency_key:
            batch_key = idempotency_key if total <= _BATCH_TEST_CHUNK_SIZE else f"{idempotency_key}-b{batch_idx}"
        tests_payload = [
            {
                "input": "" if c.get("input") is None else str(c.get("input")),
                "expected_output": "" if c.get("expected_output") is None else str(c.get("expected_output")),
                # Server-to-server call ONLY: keeps runtime_ms/memory_kb and stdout available for SYNQORA's
                # 10 custom checkers and Python SyntaxError->compile_error classification.
                # serialize_submission() strictly strips all inputs, expected outputs, stdout, and stderr.
                "hidden": False,
            }
            for c in chunk
        ]
        try:
            batch_res = runner.execute_tests(
                language=language,
                source_code=source_code,
                tests=tests_payload,
                time_limit_ms=time_limit_ms,
                memory_limit_mb=memory_limit_mb,
                checker=oc_checker,
                tolerance=oc_tol,
                idempotency_key=batch_key,
                stop_on_failure=False,
            )
        except RunnerBatchUnsupportedError:
            raise
        except (RunnerPermanentError, RunnerLanguageError) as exc:
            return {
                "verdict": "infra_error",
                "passed_count": passed,
                "total_count": total,
                "case_outcomes": outcomes
                + [{"case_index": start, "verdict": "infra_error", "runtime_ms": None, "memory_kb": None}],
                "error_summary": str(exc),
                "infra_error": True,
                "permanent_error": True,
            }
        except RunnerUnavailableError as exc:
            return {
                "verdict": "infra_error",
                "passed_count": passed,
                "total_count": total,
                "case_outcomes": outcomes
                + [{"case_index": start, "verdict": "infra_error", "runtime_ms": None, "memory_kb": None}],
                "error_summary": str(exc),
                "infra_error": True,
                "permanent_error": False,
            }

        if batch_res.get("raw_verdict") == "incomplete":
            return {
                "verdict": "infra_error",
                "passed_count": passed,
                "total_count": total,
                "case_outcomes": outcomes,
                "error_summary": "Not every test could start in time on OnlineCompiler.io. Retry shortly.",
                "infra_error": True,
                "permanent_error": False,
            }

        batch_tests = batch_res["tests"]
        stop_all = False
        for offset, (case, entry) in enumerate(zip(chunk, batch_tests)):
            idx = start + offset
            api_v = entry["api_verdict"]
            if api_v == "skipped":
                continue
            if api_v == "compile_error":
                outcomes.append(
                    {
                        "case_index": idx,
                        "verdict": "compile_error",
                        "runtime_ms": entry.get("runtime_ms"),
                        "memory_kb": entry.get("memory_kb"),
                    }
                )
                overall_verdict = "compile_error"
                error_summary = entry.get("compile_output") or batch_res.get("compile_error") or "Compilation failed."
                passed = 0
                stop_all = True
                break
            if api_v == "infra_error":
                outcomes.append(
                    {
                        "case_index": idx,
                        "verdict": "infra_error",
                        "runtime_ms": entry.get("runtime_ms"),
                        "memory_kb": entry.get("memory_kb"),
                    }
                )
                overall_verdict = "infra_error"
                error_summary = entry.get("message") or "Execution service encountered an internal error."
                infra_error = True
                permanent_error = False
                stop_all = True
                break

            if entry["outcome"] == "ok":
                if entry.get("truncated"):
                    if mode_norm in _OC_NATIVE_CHECKERS:
                        case_verdict = api_v if api_v in {"accepted", "wrong_answer"} else "wrong_answer"
                    else:
                        # Output exceeded 4 KB batch preview; re-run single case via /api/run-code-sync/.
                        single = _eval_single_case(
                            runner,
                            language,
                            source_code,
                            idx,
                            case,
                            time_limit_ms,
                            memory_limit_mb,
                            checker_mode,
                            checker_config,
                        )
                        if single["verdict"] == "infra_error":
                            return {
                                "verdict": "infra_error",
                                "passed_count": passed,
                                "total_count": total,
                                "case_outcomes": outcomes
                                + [
                                    {
                                        "case_index": idx,
                                        "verdict": "infra_error",
                                        "runtime_ms": single["runtime_ms"],
                                        "memory_kb": single["memory_kb"],
                                    }
                                ],
                                "error_summary": single["error_summary"],
                                "infra_error": True,
                                "permanent_error": bool(single["permanent_error"]),
                            }
                        case_verdict = single["verdict"]
                else:
                    case_verdict = (
                        "accepted"
                        if compare_output(
                            entry.get("stdout", ""),
                            case.get("expected_output", ""),
                            checker_mode,
                            checker_config,
                        )
                        else "wrong_answer"
                    )
            else:
                case_verdict = api_v

            outcomes.append(
                {
                    "case_index": idx,
                    "verdict": case_verdict,
                    "runtime_ms": entry.get("runtime_ms"),
                    "memory_kb": entry.get("memory_kb"),
                }
            )
            if case_verdict == "accepted":
                passed += 1
            elif overall_verdict == "accepted":
                overall_verdict = case_verdict

        if stop_all:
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
    checker_config: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Execute code per hidden case via the isolated runner and compare in Python.

    Uses OnlineCompiler.io POST /api/run-tests/ when supported by the runner adapter
    (single request per batch, compiles C/C++/Java once, honors Idempotency-Key),
    falling back transparently to per-case execute() for Judge0 or unsupported endpoints.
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

    if hasattr(runner, "execute_tests"):
        try:
            return _grade_via_batch_api(
                runner=runner,
                language=language,
                source_code=source_code,
                hidden_cases=hidden_cases,
                time_limit_ms=time_limit_ms,
                memory_limit_mb=memory_limit_mb,
                checker_mode=checker_mode,
                checker_config=checker_config,
                on_progress=on_progress,
                idempotency_key=idempotency_key,
            )
        except RunnerBatchUnsupportedError:
            pass

    if on_progress is not None:
        on_progress(0, total)
    first = _eval_single_case(
        runner, language, source_code, 0, hidden_cases[0], time_limit_ms, memory_limit_mb, checker_mode, checker_config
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
                runner, language, source_code, idx, case, time_limit_ms, memory_limit_mb, checker_mode, checker_config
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
                    checker_config,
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
