"""Isolated HTTP code execution runner adapter (Judge0 CE compatible contract).

Strictly prohibits executing untrusted student source code inside Flask or its worker.
All language IDs are discovered dynamically from GET {RUNNER_URL}/languages.
"""

from __future__ import annotations

import base64
import logging
import re
import threading
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter

logger = logging.getLogger("synqora.runner")

MAX_OUTPUT_CHARS = 16384

# Thread-local keep-alive HTTP session pool reuses TCP+TLS sockets across runs and
# parallel test-case executions (eliminates ~200-500ms handshake per request).
_THREAD_LOCAL = threading.local()


def _get_pooled_session(pool_key: str) -> requests.Session:
    sessions: dict[str, requests.Session] | None = getattr(_THREAD_LOCAL, "sessions", None)
    if sessions is None:
        sessions = {}
        _THREAD_LOCAL.sessions = sessions
    sess = sessions.get(pool_key)
    if sess is None:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16, max_retries=0)
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        sessions[pool_key] = sess
    return sess


class RunnerUnavailableError(RuntimeError):
    """Raised when the isolated runner API is not configured or temporarily unreachable."""


class RunnerPermanentError(RunnerUnavailableError):
    """Raised for non-transient runner errors (auth/config/4xx) that should not be retried."""


class RunnerBatchUnsupportedError(RunnerPermanentError):
    """Raised when the configured runner endpoint does not support /api/run-tests/ (HTTP 404/405)."""


class RunnerLanguageError(RuntimeError):
    """Raised when a requested language is not verified/installed on the runner."""


_NON_RETRYABLE_HTTP = {400, 401, 402, 403, 404, 405, 422}

_GCC_ERROR_RE = re.compile(
    r"(?:\.(?:c|h|cc|cpp|cxx|hpp):\d+(?::\d+)?:\s*(?:fatal\s+)?error:"
    r"|undefined reference to"
    r"|collect2:\s*error:"
    r"|multiple definition of"
    r"|ld returned \d+ exit status)",
    re.IGNORECASE,
)
_JAVA_ERROR_RE = re.compile(
    r"(?:\.java:\d+:\s*error:|error:\s*compilation failed|^error:\s)",
    re.IGNORECASE | re.MULTILINE,
)
_PY_SYNTAX_RE = re.compile(
    r"(?:^|\n)(?:SyntaxError|IndentationError|TabError):",
)


def _redact_secret(text: str, secret: str) -> str:
    cleaned = str(text or "").replace("\r", " ").replace("\n", " ").strip()
    if secret and len(secret) >= 4:
        cleaned = cleaned.replace(secret, "[REDACTED]")
    return cleaned[:220]


def _extract_http_error_hint(resp, secret: str) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            raw = data.get("error") or data.get("message") or data.get("detail") or ""
            return _redact_secret(str(raw), secret)
    except Exception:
        pass
    return _redact_secret(getattr(resp, "text", ""), secret)


def _normalize_onlinecompiler_url(url: str) -> str:
    cleaned = (url or "").strip() or "https://api.onlinecompiler.io/api/run-code-sync/"
    parts = urlsplit(cleaned)
    path = parts.path or ""
    if not path or path == "/":
        path = "/api/run-code-sync/"
    elif not path.endswith("/"):
        path = path + "/"
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


def _derive_onlinecompiler_run_tests_url(api_url: str, explicit_url: str = "") -> str:
    if (explicit_url or "").strip():
        parts = urlsplit(explicit_url.strip())
        path = parts.path or "/api/run-tests/"
        if not path.endswith("/"):
            path = path + "/"
        return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))
    parts = urlsplit(_normalize_onlinecompiler_url(api_url))
    path = parts.path or ""
    if path.endswith("/api/run-code-sync/"):
        new_path = path[: -len("/api/run-code-sync/")] + "/api/run-tests/"
    elif path.endswith("/api/run-code/"):
        new_path = path[: -len("/api/run-code/")] + "/api/run-tests/"
    else:
        new_path = "/api/run-tests/"
    return urlunsplit((parts.scheme, parts.netloc, new_path, "", ""))


LANGUAGE_PATTERNS: dict[str, re.Pattern[str]] = {
    "python": re.compile(r"\bpython\s*\(?3\b", re.IGNORECASE),
    "c": re.compile(r"^c\s*\((gcc|clang)", re.IGNORECASE),
    "cpp": re.compile(r"^c\+\+\s*\((gcc|g\+\+|clang)", re.IGNORECASE),
    "java": re.compile(r"^java\s*\((openjdk|jdk)", re.IGNORECASE),
}


def _b64encode(text: str) -> str:
    return base64.b64encode((text or "").encode("utf-8")).decode("ascii")


def _b64decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        raw = base64.b64decode(value.encode("ascii"), validate=False)
        text = raw.decode("utf-8", errors="replace")
    except Exception:
        return str(value)
    if len(text) > MAX_OUTPUT_CHARS:
        return text[:MAX_OUTPUT_CHARS] + "\n...[output truncated]"
    return text


def sanitize_diagnostic(text: str) -> str:
    """Strip overly long compiler output and redact control chars."""
    cleaned = (text or "").replace("\r\n", "\n").replace("\x00", "")
    if len(cleaned) > MAX_OUTPUT_CHARS:
        cleaned = cleaned[:MAX_OUTPUT_CHARS] + "\n...[output truncated]"
    return cleaned


class RunnerAdapter:
    """Adapter implementing discover_languages, submit, poll, and normalize_result."""

    def __init__(
        self,
        runner_url: str,
        runner_token: str = "",
        auth_header: str = "X-Auth-Token",
        rapidapi_host: str = "",
        timeout_seconds: float = 10.0,
        max_poll_attempts: int = 20,
        poll_interval_seconds: float = 0.5,
        session: requests.Session | None = None,
    ):
        self.runner_url = (runner_url or "").strip().rstrip("/")
        self.runner_token = (runner_token or "").strip()
        self.rapidapi_host = (rapidapi_host or "").strip()
        raw_header = (auth_header or "X-Auth-Token").strip()
        # Automatically switch default header when using Judge0 CE via RapidAPI.
        if self.rapidapi_host and raw_header.lower() == "x-auth-token":
            raw_header = "X-RapidAPI-Key"
        self.auth_header = raw_header
        self.timeout_seconds = float(timeout_seconds)
        self.max_poll_attempts = int(max_poll_attempts)
        self.poll_interval_seconds = float(poll_interval_seconds)
        self._owns_session = session is not None
        self._custom_session = session
        self._pool_key = f"judge0:{self.runner_url}"
        self._language_cache: dict[str, dict[str, Any]] | None = None
        self._cache_ts: float = 0.0

    @property
    def _session(self) -> requests.Session:
        if self._custom_session is not None:
            return self._custom_session
        return _get_pooled_session(self._pool_key)

    @_session.setter
    def _session(self, value: requests.Session) -> None:
        self._custom_session = value
        self._owns_session = True
        self._language_cache: dict[str, dict[str, Any]] | None = None
        self._cache_ts: float = 0.0

    @property
    def is_configured(self) -> bool:
        return bool(self.runner_url)

    def _ensure_configured(self) -> None:
        if not self.is_configured:
            raise RunnerUnavailableError(
                "Isolated code execution runner is not configured (RUNNER_URL missing)."
            )

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.runner_token:
            headers[self.auth_header] = self.runner_token
        if self.rapidapi_host:
            headers["X-RapidAPI-Host"] = self.rapidapi_host
        return headers

    def discover_languages(self, force_refresh: bool = False) -> dict[str, dict[str, Any]]:
        """Query GET /languages and resolve C, C++, Java, Python dynamically (no hardcoded IDs)."""
        self._ensure_configured()
        now = time.monotonic()
        if not force_refresh and self._language_cache is not None and (now - self._cache_ts) < 300:
            return self._language_cache

        try:
            resp = self._session.get(
                f"{self.runner_url}/languages",
                headers=self._headers(),
                timeout=self.timeout_seconds,
            )
            resp.raise_for_status()
            items = resp.json()
        except Exception as exc:
            raise RunnerUnavailableError(
                f"Failed to query runner languages ({exc.__class__.__name__})."
            ) from exc

        if not isinstance(items, list):
            raise RunnerUnavailableError("Runner /languages returned an invalid response format.")

        resolved: dict[str, dict[str, Any]] = {}
        for key, pattern in LANGUAGE_PATTERNS.items():
            candidates = [
                item
                for item in items
                if isinstance(item, dict)
                and "id" in item
                and pattern.search(str(item.get("name", "")).strip())
            ]
            if candidates:
                # Prefer highest numeric compiler version among matching installed toolchains.
                candidates.sort(
                    key=lambda x: tuple(int(n) for n in re.findall(r"\d+", str(x.get("name", "")))),
                    reverse=True,
                )
                chosen = candidates[0]
                resolved[key] = {
                    "id": chosen["id"],
                    "name": str(chosen.get("name", "")),
                    "key": key,
                }

        self._language_cache = resolved
        self._cache_ts = now
        return resolved

    def submit(
        self,
        language: str,
        source_code: str,
        stdin: str = "",
        time_limit_ms: int = 1000,
        memory_limit_mb: int = 128,
        max_processes: int = 60,
        max_file_size_kb: int = 1024,
    ) -> str:
        """Create an asynchronous execution token via POST /submissions?base64_encoded=true&wait=false."""
        self._ensure_configured()
        langs = self.discover_languages()
        lang_entry = langs.get(language.lower())
        if not lang_entry:
            raise RunnerLanguageError(
                f"Language '{language}' is not currently verified on the configured runner."
            )

        cpu_time_limit = max(0.1, min(15.0, float(time_limit_ms) / 1000.0))
        memory_limit_kb = max(16384, min(1048576, int(memory_limit_mb) * 1024))

        payload = {
            "language_id": lang_entry["id"],
            "source_code": _b64encode(source_code),
            "stdin": _b64encode(stdin),
            "cpu_time_limit": cpu_time_limit,
            "wall_time_limit": min(20.0, cpu_time_limit * 2.5 + 1.0),
            "memory_limit": memory_limit_kb,
            "max_processes_and_or_threads": max_processes,
            "max_file_size": max_file_size_kb,
            "enable_network": False,
        }

        try:
            resp = self._session.post(
                f"{self.runner_url}/submissions",
                params={"base64_encoded": "true", "wait": "false"},
                json=payload,
                headers=self._headers(),
                timeout=self.timeout_seconds,
            )
            status_code = getattr(resp, "status_code", None)
            if status_code in _NON_RETRYABLE_HTTP:
                hint = _extract_http_error_hint(resp, self.runner_token)
                logger.warning("Judge0 submit rejected HTTP %s for %s: %s", status_code, language, hint)
                raise RunnerPermanentError(
                    f"Runner rejected execution request (HTTP {status_code})."
                )
            resp.raise_for_status()
            body = resp.json()
        except RunnerPermanentError:
            raise
        except Exception as exc:
            logger.warning("Judge0 submit error for %s: %s", language, exc.__class__.__name__)
            raise RunnerUnavailableError(
                f"Failed to submit execution job ({exc.__class__.__name__})."
            ) from exc

        token = body.get("token") if isinstance(body, dict) else None
        if not token:
            raise RunnerUnavailableError("Runner did not return a submission token.")
        return str(token)

    def poll(self, token: str) -> dict[str, Any]:
        """Poll GET /submissions/{token}?base64_encoded=true until execution completes."""
        self._ensure_configured()
        url = f"{self.runner_url}/submissions/{token}"
        for _ in range(self.max_poll_attempts):
            try:
                resp = self._session.get(
                    url,
                    params={"base64_encoded": "true"},
                    headers=self._headers(),
                    timeout=self.timeout_seconds,
                )
                resp.raise_for_status()
                body = resp.json()
            except Exception as exc:
                raise RunnerUnavailableError(
                    f"Failed while polling runner token ({exc.__class__.__name__})."
                ) from exc

            status_id = int((body.get("status") or {}).get("id", 0))
            # Judge0 statuses: 1 = In Queue, 2 = Processing
            if status_id not in (1, 2):
                return body
            time.sleep(self.poll_interval_seconds)

        raise RunnerUnavailableError("Runner polling timed out before completion.")

    def normalize_result(self, raw: dict[str, Any]) -> dict[str, Any]:
        """Normalize a Judge0-style response into SYNQORA's internal execution schema."""
        status_obj = raw.get("status") or {}
        status_id = int(status_obj.get("id", 0))
        status_desc = str(status_obj.get("description") or "Unknown")

        stdout = _b64decode(raw.get("stdout"))
        stderr = sanitize_diagnostic(_b64decode(raw.get("stderr")))
        compile_output = sanitize_diagnostic(_b64decode(raw.get("compile_output")))
        message = sanitize_diagnostic(_b64decode(raw.get("message")))

        time_val = raw.get("time")
        runtime_ms: int | None = None
        if time_val is not None:
            try:
                runtime_ms = int(round(float(time_val) * 1000))
            except (TypeError, ValueError):
                runtime_ms = None

        mem_val = raw.get("memory")
        memory_kb: int | None = None
        if mem_val is not None:
            try:
                memory_kb = int(mem_val)
            except (TypeError, ValueError):
                memory_kb = None

        # Map Judge0 status IDs to normalized outcomes
        if status_id == 3:
            outcome = "completed"
        elif status_id == 5:
            outcome = "timeout"
        elif status_id == 6:
            outcome = "compile_error"
        elif status_id in {7, 8, 9, 10, 11, 12}:
            # Status 9/SIGKILL or message mentioning memory -> detect memory_limit heuristically
            if "memory" in status_desc.lower() or "out of memory" in message.lower():
                outcome = "memory_limit"
            else:
                outcome = "runtime_error"
        elif status_id in {13, 14}:
            outcome = "infra_error"
        else:
            outcome = "infra_error"

        return {
            "outcome": outcome,
            "runner_status_id": status_id,
            "runner_status": status_desc,
            "stdout": stdout,
            "stderr": stderr,
            "compile_output": compile_output,
            "message": message,
            "runtime_ms": runtime_ms,
            "memory_kb": memory_kb,
        }

    def close(self) -> None:
        # Shared thread-local keep-alive sessions stay warm across requests.
        if self._custom_session is not None and self._owns_session:
            return

    def execute(
        self,
        language: str,
        source_code: str,
        stdin: str = "",
        time_limit_ms: int = 1000,
        memory_limit_mb: int = 128,
    ) -> dict[str, Any]:
        token = self.submit(
            language=language,
            source_code=source_code,
            stdin=stdin,
            time_limit_ms=time_limit_ms,
            memory_limit_mb=memory_limit_mb,
        )
        raw = self.poll(token)
        return self.normalize_result(raw)


class OnlineCompilerAdapter:
    """Adapter for OnlineCompiler.io API (POST /api/run-code-sync/ and POST /api/run-tests/).

    Sends raw API key in Authorization header (no 'Bearer' prefix) and enforces
    a 512 MB floor for OpenJDK 25 and a 128 MB floor for Python/C/C++ so runtime
    errors and tracebacks do not fail with false exit code 137 memory kills.
    """

    def __init__(
        self,
        api_key: str,
        api_url: str = "https://api.onlinecompiler.io/api/run-code-sync/",
        run_tests_url: str = "",
        compiler_map: dict[str, str] | None = None,
        timeout_seconds: float = 15.0,
        session: requests.Session | None = None,
    ):
        raw_key = (api_key or "").strip()
        if raw_key.lower().startswith("bearer ") and len(raw_key) > 7:
            raw_key = raw_key[7:].strip()
        self.api_key = raw_key
        self.api_url = _normalize_onlinecompiler_url(api_url)
        self.run_tests_url = _derive_onlinecompiler_run_tests_url(self.api_url, run_tests_url)
        self.compiler_map = dict(
            compiler_map
            or {
                "python": "python-3.14",
                "c": "gcc-15",
                "cpp": "g++-15",
                "java": "openjdk-25",
            }
        )
        self.timeout_seconds = max(10.0, float(timeout_seconds))
        self._custom_session = session
        self._pool_key = f"onlinecompiler:{self.api_url}"

    @property
    def _session(self) -> requests.Session:
        if self._custom_session is not None:
            return self._custom_session
        return _get_pooled_session(self._pool_key)

    @_session.setter
    def _session(self, value: requests.Session) -> None:
        self._custom_session = value

    def close(self) -> None:
        # Shared thread-local keep-alive sessions stay warm across requests.
        pass

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_url)

    def _ensure_configured(self) -> None:
        if not self.is_configured:
            raise RunnerUnavailableError(
                "OnlineCompiler.io runner is not configured (ONLINECOMPILER_API_KEY missing)."
            )

    def _resolve_limits(self, language: str, time_limit_ms: int, memory_limit_mb: int) -> tuple[float, int]:
        time_limit_s = round(min(30.0, max(0.5, float(time_limit_ms) / 1000.0)), 2)
        mem_mb = int(memory_limit_mb or 128)
        # OpenJDK 25 uses ~230 MB peak RSS; Python 3.14 needs >16 MB even to format tracebacks/SyntaxError.
        # Raising Python/C/C++ to a 128 MB floor prevents false exit-137 OOM kills; Free/Starter cap is 512 MB.
        if language == "java":
            mem_mb = max(mem_mb, 512)
        elif language in {"python", "c", "cpp"}:
            mem_mb = max(mem_mb, 128)
        mem_mb = min(512, max(16, mem_mb))
        return time_limit_s, mem_mb

    def discover_languages(self, force_refresh: bool = False) -> dict[str, dict[str, Any]]:
        self._ensure_configured()
        return {
            key: {"id": compiler_id, "name": f"{key.upper()} ({compiler_id})", "key": key}
            for key, compiler_id in self.compiler_map.items()
            if compiler_id
        }

    def _is_compile_error(self, language: str, err: str, runtime_s: float | None) -> bool:
        if not err:
            return False
        if language == "python":
            return bool(_PY_SYNTAX_RE.search(err)) and "Traceback (most recent call last):" not in err
        if language in {"c", "cpp"}:
            if _GCC_ERROR_RE.search(err):
                return True
            err_lower = err.lower()
            return (runtime_s is None or runtime_s == 0.0) and (
                "error:" in err_lower or "fatal error:" in err_lower or "undefined reference" in err_lower
            )
        if language == "java":
            return bool(_JAVA_ERROR_RE.search(err))
        return False

    def normalize_result(self, raw: dict[str, Any], language: str = "") -> dict[str, Any]:
        status_str = str(raw.get("status") or "").strip().lower()
        exit_code = raw.get("exit_code")
        if exit_code is None:
            exit_code_int = 0 if status_str in {"success", "ok", "completed"} else 1
        else:
            try:
                exit_code_int = int(exit_code)
            except (TypeError, ValueError):
                exit_code_int = 1
        signal_val = raw.get("signal")
        signal_str = str(signal_val).strip().upper() if signal_val is not None else ""
        stdout = sanitize_diagnostic("" if raw.get("output") is None else str(raw.get("output")))
        raw_err = sanitize_diagnostic("" if raw.get("error") is None else str(raw.get("error")))
        truncated = bool(raw.get("truncated", False))

        runtime_s: float | None = None
        runtime_ms: float | None = None
        if raw.get("time") not in (None, ""):
            try:
                runtime_s = float(raw["time"])
                runtime_ms = round(runtime_s * 1000.0, 2)
            except (TypeError, ValueError):
                runtime_s = None
                runtime_ms = None

        memory_kb: int | None = None
        if raw.get("memory") not in (None, ""):
            try:
                memory_kb = int(float(raw["memory"]))
            except (TypeError, ValueError):
                memory_kb = None

        compile_output = ""
        stderr = ""
        message = ""
        err_lower = raw_err.lower()

        is_api_infra_err = (
            exit_code is None
            and status_str not in {"success", "ok", "completed"}
            and runtime_s is None
            and memory_kb is None
            and any(
                marker in err_lower
                for marker in (
                    "invalid compiler",
                    "unsupported compiler",
                    "unknown compiler",
                    "unauthorized",
                    "invalid api key",
                    "api key",
                    "quota",
                    "rate limit",
                    "internal server error",
                )
            )
        )

        if is_api_infra_err or status_str in {"internal_error", "infra_error", "service_unavailable"}:
            outcome = "infra_error"
            message = "Execution service returned an internal or configuration error."
        elif exit_code_int == 0 and status_str in {"", "success", "ok", "completed"}:
            outcome = "ok"
            stderr = raw_err
        elif exit_code_int == 124 or status_str in {"timeout", "tle", "time_limit_exceeded"}:
            outcome = "timeout"
            stderr = raw_err
            message = "Time limit exceeded."
        elif (
            exit_code_int == 137
            or signal_val == 9
            or signal_str in {"SIGKILL", "9"}
            or status_str in {"memory_limit", "mle", "memory_limit_exceeded"}
            or "memory limit" in err_lower
        ):
            outcome = "memory_limit"
            stderr = raw_err
            message = "Memory limit exceeded."
        elif exit_code_int == 153 or signal_val == 25 or signal_str in {"SIGXFSZ", "25"}:
            outcome = "runtime_error"
            stderr = raw_err
            message = "Output limit exceeded."
        elif status_str in {"compile_error", "compilation_error", "ce"} or self._is_compile_error(
            language, raw_err, runtime_s
        ):
            outcome = "compile_error"
            compile_output = raw_err or "Compilation failed."
        else:
            outcome = "runtime_error"
            stderr = raw_err

        return {
            "outcome": outcome,
            "runner_status_id": exit_code_int,
            "runner_status": status_str or ("ok" if outcome == "ok" else "error"),
            "stdout": stdout,
            "stderr": stderr,
            "compile_output": compile_output,
            "message": message,
            "runtime_ms": runtime_ms,
            "memory_kb": memory_kb,
            "truncated": truncated,
        }

    def _post_json_with_retries(
        self,
        url: str,
        payload: dict[str, Any],
        language: str,
        compiler: str,
        req_timeout: float,
        extra_headers: dict[str, str] | None = None,
        batch_endpoint: bool = False,
    ) -> dict[str, Any]:
        headers = {
            "Authorization": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if extra_headers:
            headers.update(extra_headers)

        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                resp = self._session.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=req_timeout,
                )
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "OnlineCompiler.io request failed (attempt %d/3, lang=%s, compiler=%s): %s",
                    attempt + 1,
                    language,
                    compiler,
                    exc.__class__.__name__,
                )
                if attempt < 2:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise RunnerUnavailableError(
                    f"Failed to contact OnlineCompiler.io ({exc.__class__.__name__})."
                ) from exc

            if resp.status_code == 429 and attempt < 2:
                retry_after = 0.8 * (attempt + 1)
                hdrs = getattr(resp, "headers", None) or {}
                ra_raw = hdrs.get("Retry-After") if hasattr(hdrs, "get") else None
                if ra_raw:
                    try:
                        retry_after = min(5.0, max(0.5, float(ra_raw)))
                    except (TypeError, ValueError):
                        pass
                logger.warning(
                    "OnlineCompiler.io rate limited (HTTP 429, attempt %d/3); sleeping %.1fs",
                    attempt + 1,
                    retry_after,
                )
                time.sleep(retry_after)
                continue
            if resp.status_code == 429:
                raise RunnerUnavailableError(
                    "OnlineCompiler.io rate limit reached (HTTP 429). Please retry shortly."
                )
            if resp.status_code in {502, 503, 504} or resp.status_code >= 500:
                if attempt < 2:
                    retry_wait = 0.5 * (attempt + 1)
                    hdrs = getattr(resp, "headers", None) or {}
                    ra_raw = hdrs.get("Retry-After") if hasattr(hdrs, "get") else None
                    if ra_raw:
                        try:
                            retry_wait = min(5.0, max(0.5, float(ra_raw)))
                        except (TypeError, ValueError):
                            pass
                    logger.warning(
                        "OnlineCompiler.io server error HTTP %s (attempt %d/3, compiler=%s)",
                        resp.status_code,
                        attempt + 1,
                        compiler,
                    )
                    time.sleep(retry_wait)
                    continue
                raise RunnerUnavailableError(
                    f"OnlineCompiler.io temporarily unavailable (HTTP {resp.status_code})."
                )
            if resp.status_code in _NON_RETRYABLE_HTTP:
                hint = _extract_http_error_hint(resp, self.api_key)
                logger.warning(
                    "OnlineCompiler.io rejected request HTTP %s (compiler=%s, batch=%s): %s",
                    resp.status_code,
                    compiler,
                    batch_endpoint,
                    hint,
                )
                hint_low = hint.lower()
                if "api key" in hint_low or "unauthorized" in hint_low or resp.status_code in {401, 403}:
                    raise RunnerPermanentError(
                        f"OnlineCompiler.io authentication failed (HTTP {resp.status_code}). Check ONLINECOMPILER_API_KEY."
                    )
                if batch_endpoint and resp.status_code in {404, 405}:
                    raise RunnerBatchUnsupportedError(
                        f"OnlineCompiler.io /api/run-tests/ unavailable (HTTP {resp.status_code})."
                    )
                if resp.status_code == 402:
                    raise RunnerPermanentError(
                        "OnlineCompiler.io quota/plan limit reached (HTTP 402)."
                    )
                raise RunnerPermanentError(
                    f"OnlineCompiler.io returned HTTP {resp.status_code}."
                )
            if resp.status_code != 200:
                logger.warning(
                    "OnlineCompiler.io unexpected HTTP %s (compiler=%s)",
                    resp.status_code,
                    compiler,
                )
                raise RunnerUnavailableError(
                    f"OnlineCompiler.io returned HTTP {resp.status_code}."
                )
            try:
                raw = resp.json()
            except Exception as exc:
                raise RunnerUnavailableError("OnlineCompiler.io returned invalid JSON.") from exc
            if not isinstance(raw, dict):
                raise RunnerUnavailableError("OnlineCompiler.io returned unexpected payload.")
            return raw

        raise RunnerUnavailableError(
            f"OnlineCompiler.io execution failed ({last_exc.__class__.__name__ if last_exc else 'retry_exhausted'})."
        )

    def execute(
        self,
        language: str,
        source_code: str,
        stdin: str = "",
        time_limit_ms: int = 1000,
        memory_limit_mb: int = 128,
    ) -> dict[str, Any]:
        self._ensure_configured()
        compiler = self.compiler_map.get(language)
        if not compiler:
            raise RunnerLanguageError(
                f"Language '{language}' is not configured on OnlineCompiler.io runner."
            )

        time_limit_s, mem_mb = self._resolve_limits(language, time_limit_ms, memory_limit_mb)
        payload = {
            "compiler": compiler,
            "code": "" if source_code is None else str(source_code),
            "input": "" if stdin is None else str(stdin),
            "time_limit": time_limit_s,
            "memory_limit": mem_mb,
        }
        raw = self._post_json_with_retries(
            url=self.api_url,
            payload=payload,
            language=language,
            compiler=compiler,
            req_timeout=max(self.timeout_seconds, time_limit_s + 15.0),
        )
        return self.normalize_result(raw, language=language)

    def execute_tests(
        self,
        language: str,
        source_code: str,
        tests: list[dict[str, Any]],
        time_limit_ms: int = 1000,
        memory_limit_mb: int = 128,
        checker: str = "trim",
        tolerance: float | None = None,
        idempotency_key: str | None = None,
        stop_on_failure: bool = False,
    ) -> dict[str, Any]:
        """Judge one program against multiple test cases via POST /api/run-tests/."""
        self._ensure_configured()
        compiler = self.compiler_map.get(language)
        if not compiler:
            raise RunnerLanguageError(
                f"Language '{language}' is not configured on OnlineCompiler.io runner."
            )
        if not tests:
            raise ValueError("tests must contain at least one test case.")

        time_limit_s, mem_mb = self._resolve_limits(language, time_limit_ms, memory_limit_mb)
        payload: dict[str, Any] = {
            "compiler": compiler,
            "code": "" if source_code is None else str(source_code),
            "tests": [
                {
                    "input": "" if t.get("input") is None else str(t.get("input")),
                    "expected_output": "" if t.get("expected_output") is None else str(t.get("expected_output")),
                    "hidden": bool(t.get("hidden", False)),
                }
                for t in tests
            ],
            "time_limit": time_limit_s,
            "memory_limit": mem_mb,
            "checker": checker,
            "scoring": "percent",
            "stop_on_failure": bool(stop_on_failure),
        }
        if tolerance is not None and checker in {"float", "rows", "table", "table_ordered"}:
            payload["tolerance"] = float(tolerance)

        extra_headers: dict[str, str] = {}
        if idempotency_key:
            cleaned_key = re.sub(r"[^\x21-\x7e]", "", str(idempotency_key))[:100]
            if cleaned_key:
                extra_headers["Idempotency-Key"] = cleaned_key

        # /api/run-tests/ has a 60-second server budget; wait slightly beyond that.
        raw = self._post_json_with_retries(
            url=self.run_tests_url,
            payload=payload,
            language=language,
            compiler=compiler,
            req_timeout=max(self.timeout_seconds, 65.0),
            extra_headers=extra_headers,
            batch_endpoint=True,
        )
        raw_tests = raw.get("tests")
        if not isinstance(raw_tests, list) or len(raw_tests) != len(tests):
            raise RunnerUnavailableError("OnlineCompiler.io /api/run-tests/ returned unexpected tests payload.")

        top_compile_err = sanitize_diagnostic("" if raw.get("compile_error") is None else str(raw.get("compile_error")))
        normalized_tests: list[dict[str, Any]] = []
        for entry in raw_tests:
            if not isinstance(entry, dict):
                raise RunnerUnavailableError("OnlineCompiler.io /api/run-tests/ returned invalid test entry.")
            tv = str(entry.get("verdict") or "").strip().lower()
            raw_out = sanitize_diagnostic("" if entry.get("output") is None else str(entry.get("output")))
            raw_err = sanitize_diagnostic("" if entry.get("error") is None else str(entry.get("error")))
            truncated = bool(entry.get("truncated", False))

            runtime_s: float | None = None
            runtime_ms: float | None = None
            if entry.get("time") not in (None, ""):
                try:
                    runtime_s = float(entry["time"])
                    runtime_ms = round(runtime_s * 1000.0, 2)
                except (TypeError, ValueError):
                    runtime_s = None
                    runtime_ms = None

            memory_kb: int | None = None
            if entry.get("memory") not in (None, ""):
                try:
                    memory_kb = int(float(entry["memory"]))
                except (TypeError, ValueError):
                    memory_kb = None

            compile_out = ""
            message = ""
            if tv == "accepted":
                outcome = "ok"
                api_verdict = "accepted"
            elif tv == "wrong_answer":
                outcome = "ok"
                api_verdict = "wrong_answer"
            elif tv == "compilation_error":
                outcome = "compile_error"
                api_verdict = "compile_error"
                compile_out = top_compile_err or raw_err or "Compilation failed."
            elif tv == "time_limit_exceeded":
                outcome = "timeout"
                api_verdict = "timeout"
                message = "Time limit exceeded."
            elif tv == "memory_limit_exceeded":
                outcome = "memory_limit"
                api_verdict = "memory_limit"
                message = "Memory limit exceeded."
            elif tv == "output_limit_exceeded":
                outcome = "runtime_error"
                api_verdict = "runtime_error"
                message = "Output limit exceeded."
            elif tv == "runtime_error":
                if self._is_compile_error(language, raw_err, runtime_s):
                    outcome = "compile_error"
                    api_verdict = "compile_error"
                    compile_out = raw_err or "Compilation failed."
                else:
                    outcome = "runtime_error"
                    api_verdict = "runtime_error"
            elif tv == "skipped":
                outcome = "skipped"
                api_verdict = "skipped"
            else:
                outcome = "infra_error"
                api_verdict = "infra_error"
                message = "Execution service returned an internal error."

            normalized_tests.append(
                {
                    "api_verdict": api_verdict,
                    "outcome": outcome,
                    "stdout": raw_out,
                    "stderr": raw_err,
                    "compile_output": compile_out,
                    "message": message,
                    "runtime_ms": runtime_ms,
                    "memory_kb": memory_kb,
                    "truncated": truncated,
                }
            )

        return {
            "raw_verdict": str(raw.get("verdict") or "").strip().lower(),
            "compile_error": top_compile_err,
            "submission_id": raw.get("submission"),
            "tests": normalized_tests,
        }


def resolve_runner_provider(config: dict[str, Any]) -> str:
    provider = str(config.get("RUNNER_PROVIDER") or "auto").strip().lower()
    if provider in {"onlinecompiler", "judge0"}:
        return provider
    oc_key = str(config.get("ONLINECOMPILER_API_KEY") or "").strip()
    runner_url = str(config.get("RUNNER_URL") or "").strip().lower()
    if oc_key or ("onlinecompiler.io" in runner_url and "/judge0" not in runner_url):
        return "onlinecompiler"
    return "judge0"


def build_runner_from_config(config: dict[str, Any]) -> RunnerAdapter | OnlineCompilerAdapter:
    provider = resolve_runner_provider(config)
    if provider == "onlinecompiler":
        runner_url_raw = str(config.get("RUNNER_URL") or "").strip()
        is_oc_runner_url = "onlinecompiler.io" in runner_url_raw.lower()
        api_key = str(
            config.get("ONLINECOMPILER_API_KEY")
            or (config.get("RUNNER_TOKEN") if is_oc_runner_url else "")
            or ""
        ).strip()
        api_url = str(
            config.get("ONLINECOMPILER_URL")
            or (runner_url_raw if is_oc_runner_url else "")
            or "https://api.onlinecompiler.io/api/run-code-sync/"
        ).strip()
        return OnlineCompilerAdapter(
            api_key=api_key,
            api_url=api_url,
            run_tests_url=str(config.get("ONLINECOMPILER_RUN_TESTS_URL") or "").strip(),
            compiler_map={
                "python": str(config.get("ONLINECOMPILER_PYTHON") or "python-3.14").strip(),
                "c": str(config.get("ONLINECOMPILER_C") or "gcc-15").strip(),
                "cpp": str(config.get("ONLINECOMPILER_CPP") or "g++-15").strip(),
                "java": str(config.get("ONLINECOMPILER_JAVA") or "openjdk-25").strip(),
            },
            timeout_seconds=config.get("RUNNER_TIMEOUT_SECONDS", 15.0),
        )
    return RunnerAdapter(
        runner_url=config.get("RUNNER_URL", ""),
        runner_token=config.get("RUNNER_TOKEN", ""),
        auth_header=config.get("RUNNER_AUTH_HEADER", "X-Auth-Token"),
        rapidapi_host=config.get("RUNNER_RAPIDAPI_HOST", ""),
        timeout_seconds=config.get("RUNNER_TIMEOUT_SECONDS", 10.0),
        max_poll_attempts=config.get("RUNNER_MAX_POLL_ATTEMPTS", 20),
        poll_interval_seconds=config.get("RUNNER_POLL_INTERVAL_SECONDS", 0.5),
    )
