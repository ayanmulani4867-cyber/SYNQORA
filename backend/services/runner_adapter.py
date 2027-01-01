"""Isolated HTTP code execution runner adapter (Judge0 CE compatible contract).

Strictly prohibits executing untrusted student source code inside Flask or its worker.
All language IDs are discovered dynamically from GET {RUNNER_URL}/languages.
"""

from __future__ import annotations

import base64
import re
import time
from typing import Any

import requests

MAX_OUTPUT_CHARS = 16384


class RunnerUnavailableError(RuntimeError):
    """Raised when the isolated runner API is not configured or temporarily unreachable."""


class RunnerLanguageError(RuntimeError):
    """Raised when a requested language is not verified/installed on the runner."""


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
        self._session = session or requests.Session()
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
            resp.raise_for_status()
            body = resp.json()
        except Exception as exc:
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
    """Adapter for OnlineCompiler.io synchronous API (POST /api/run-code-sync/).

    Sends raw API key in Authorization header (no 'Bearer' prefix) and enforces
    a 512 MB floor for OpenJDK 25 so JVM programs do not fail with exit code 137.
    """

    def __init__(
        self,
        api_key: str,
        api_url: str = "https://api.onlinecompiler.io/api/run-code-sync/",
        compiler_map: dict[str, str] | None = None,
        timeout_seconds: float = 15.0,
        session: requests.Session | None = None,
    ):
        self.api_key = (api_key or "").strip()
        self.api_url = (api_url or "https://api.onlinecompiler.io/api/run-code-sync/").strip()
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
        self._session = session or requests.Session()

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_url)

    def _ensure_configured(self) -> None:
        if not self.is_configured:
            raise RunnerUnavailableError(
                "OnlineCompiler.io runner is not configured (ONLINECOMPILER_API_KEY missing)."
            )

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
            return (
                ("SyntaxError:" in err or "IndentationError:" in err or "TabError:" in err)
                and "Traceback (most recent call last):" not in err
            )
        if language in {"c", "cpp"}:
            return (runtime_s is None or runtime_s == 0.0) and (
                "error:" in err or "fatal error:" in err or "undefined reference" in err
            )
        if language == "java":
            return "error: compilation failed" in err.lower() or "Main.java:" in err and "error:" in err
        return False

    def normalize_result(self, raw: dict[str, Any], language: str = "") -> dict[str, Any]:
        status_str = str(raw.get("status") or "").lower()
        exit_code = raw.get("exit_code")
        try:
            exit_code_int = int(exit_code) if exit_code is not None else (0 if status_str == "success" else 1)
        except (TypeError, ValueError):
            exit_code_int = 1
        signal_val = raw.get("signal")
        stdout = sanitize_diagnostic(str(raw.get("output") or ""))
        raw_err = sanitize_diagnostic(str(raw.get("error") or ""))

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

        if exit_code_int == 0 and status_str == "success":
            outcome = "ok"
            stderr = raw_err
        elif exit_code_int == 124:
            outcome = "timeout"
            stderr = raw_err
            message = "Time limit exceeded."
        elif exit_code_int == 137 or signal_val == 9 or "memory limit" in raw_err.lower():
            outcome = "memory_limit"
            stderr = raw_err
            message = "Memory limit exceeded."
        elif exit_code_int == 153 or signal_val == 25:
            outcome = "runtime_error"
            stderr = raw_err
            message = "Output limit exceeded."
        elif self._is_compile_error(language, raw_err, runtime_s):
            outcome = "compile_error"
            compile_output = raw_err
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
        }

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

        time_limit_s = round(min(30.0, max(0.5, float(time_limit_ms) / 1000.0)), 2)
        mem_mb = int(memory_limit_mb or 128)
        # OpenJDK 25 uses ~230 MB peak RSS; Free/Starter cap is 512 MB.
        if language == "java":
            mem_mb = max(mem_mb, 512)
        mem_mb = min(512, max(16, mem_mb))

        payload = {
            "compiler": compiler,
            "code": source_code or "",
            "input": stdin or "",
            "time_limit": time_limit_s,
            "memory_limit": mem_mb,
        }
        headers = {
            "Authorization": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                resp = self._session.post(
                    self.api_url,
                    headers=headers,
                    json=payload,
                    timeout=max(self.timeout_seconds, time_limit_s + 12.0),
                )
            except Exception as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise RunnerUnavailableError(
                    f"Failed to contact OnlineCompiler.io ({exc.__class__.__name__})."
                ) from exc

            if resp.status_code == 429 and attempt < 2:
                time.sleep(0.8 * (attempt + 1))
                continue
            if resp.status_code >= 500 and attempt < 2:
                time.sleep(0.5 * (attempt + 1))
                continue
            if resp.status_code != 200:
                raise RunnerUnavailableError(
                    f"OnlineCompiler.io returned HTTP {resp.status_code}."
                )
            try:
                raw = resp.json()
            except Exception as exc:
                raise RunnerUnavailableError("OnlineCompiler.io returned invalid JSON.") from exc
            if not isinstance(raw, dict):
                raise RunnerUnavailableError("OnlineCompiler.io returned unexpected payload.")
            return self.normalize_result(raw, language=language)

        raise RunnerUnavailableError(
            f"OnlineCompiler.io execution failed ({last_exc.__class__.__name__ if last_exc else 'retry_exhausted'})."
        )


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
        api_key = str(config.get("ONLINECOMPILER_API_KEY") or config.get("RUNNER_TOKEN") or "").strip()
        api_url = str(
            config.get("ONLINECOMPILER_URL")
            or config.get("RUNNER_URL")
            or "https://api.onlinecompiler.io/api/run-code-sync/"
        ).strip()
        return OnlineCompilerAdapter(
            api_key=api_key,
            api_url=api_url,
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
