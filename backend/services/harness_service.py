"""LeetCode-style function harness wrapper for isolated remote execution.

When a problem defines an optional `function_spec` (never starter code in the editor),
users may either:
  1. Write a function / `class Solution` method that takes parameters and returns the answer
     (no `input()`, `scanf()`, `cin`, `Scanner`, or `main()` required), OR
  2. Write a complete stdin/stdout program as usual.

All generated driver code executes strictly inside the isolated remote runner sandbox
(OnlineCompiler.io / Judge0) — NEVER inside Flask or worker processes — and never embeds
hidden test case data.
"""

from __future__ import annotations

import re
from typing import Any

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ALLOWED_TYPES = {"int", "long"}
_BLOCKED_NAMES = {
    "main", "Solution", "Main", "int", "long", "void", "return", "if", "for", "while", "switch",
    "def", "class", "import", "from", "print", "input",
}

_C_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_C_LINE_COMMENT_RE = re.compile(r"//[^\n]*")
_PY_LINE_COMMENT_RE = re.compile(r"#[^\n]*")

_C_FUNC_RE = re.compile(
    r"(?m)^\s*(?:(?:static|inline|public|private|protected)\s+)*"
    r"(long\s+long|long|int)\s+([A-Za-z_]\w*)\s*\(([^;{}]*)\)\s*\{"
)
_CPP_CLASS_SOLUTION_RE = re.compile(r"\bclass\s+Solution\b")
_JAVA_CLASS_SOLUTION_RE = re.compile(r"\b(public\s+)?class\s+Solution\b")


def validate_function_spec(spec: Any) -> tuple[dict[str, Any] | None, str | None]:
    if spec is None:
        return None, None
    if not isinstance(spec, dict):
        return None, "function_spec must be an object."
    name = str(spec.get("name") or "").strip()
    if not _IDENT_RE.match(name) or len(name) > 48 or name in _BLOCKED_NAMES:
        return None, "Invalid function_spec.name."
    raw_params = spec.get("params")
    if not isinstance(raw_params, list) or not (1 <= len(raw_params) <= 8):
        return None, "function_spec.params must contain 1 to 8 parameters."
    params: list[dict[str, str]] = []
    for p in raw_params:
        if not isinstance(p, dict):
            return None, "Each parameter in function_spec.params must be an object."
        pname = str(p.get("name") or "").strip()
        ptype = str(p.get("type") or "int").strip().lower()
        if not _IDENT_RE.match(pname) or len(pname) > 32:
            return None, f"Invalid parameter name '{pname}'."
        if ptype not in _ALLOWED_TYPES:
            return None, f"Unsupported parameter type '{ptype}'."
        params.append({"name": pname, "type": ptype})
    ret_type = str(spec.get("return_type") or "int").strip().lower()
    if ret_type not in _ALLOWED_TYPES:
        return None, f"Unsupported return_type '{ret_type}'."
    return {"name": name, "params": params, "return_type": ret_type}, None


def _strip_c_comments(code: str) -> str:
    return _C_LINE_COMMENT_RE.sub("", _C_BLOCK_COMMENT_RE.sub("", code))


def _strip_py_comments(code: str) -> str:
    return _PY_LINE_COMMENT_RE.sub("", code)


def _count_c_params(param_str: str) -> int:
    cleaned = param_str.strip()
    if not cleaned or cleaned == "void":
        return 0
    return len([p for p in cleaned.split(",") if p.strip()])


def _find_c_like_func(code: str, preferred_name: str, expected_arity: int) -> tuple[str, str, bool] | None:
    """Return (func_name, return_type, is_static) or None."""
    matches = []
    for m in _C_FUNC_RE.finditer(code):
        ret_type = re.sub(r"\s+", " ", m.group(1).strip())
        fname = m.group(2)
        arity = _count_c_params(m.group(3))
        if fname in {"if", "for", "while", "switch", "main"}:
            continue
        is_static = "static" in m.group(0).split(ret_type)[0]
        matches.append((fname, ret_type, arity, is_static))
    for fname, ret_type, arity, is_static in matches:
        if fname == preferred_name and arity == expected_arity:
            return fname, ret_type, is_static
    arity_matches = [(f, r, s) for f, r, a, s in matches if a == expected_arity]
    if len(arity_matches) == 1:
        return arity_matches[0]
    return None


def _wrap_python(source: str, spec: dict[str, Any]) -> str:
    clean = _strip_py_comments(source)
    if re.search(r"\binput\s*\(|\bsys\.stdin\b|\bfileinput\b|\bif\s+__name__\s*==", clean):
        return source
    if not re.search(r"(?m)^\s*def\s+[A-Za-z_]\w*\s*\(", clean):
        return source

    target = spec["name"]
    arity = len(spec["params"])
    # Append driver at the bottom so user line numbers in SyntaxError / Traceback remain exact.
    driver = (
        "\n\n# --- SYNQORA Function Harness ---\n"
        "def _synqora_run():\n"
        "    import inspect as _ins, sys as _sys\n"
        "    _tokens = _sys.stdin.read().split()\n"
        f"    _arity = {arity}\n"
        "    if len(_tokens) < _arity:\n"
        "        raise ValueError(f'Expected {_arity} input value(s), got {len(_tokens)}.')\n"
        "    _args = [int(_tokens[_i]) for _i in range(_arity)]\n"
        f"    _target = {target!r}\n"
        "    _fn = None\n"
        "    _sol_cls = globals().get('Solution')\n"
        "    if isinstance(_sol_cls, type):\n"
        "        _inst = _sol_cls()\n"
        "        if callable(getattr(_inst, _target, None)):\n"
        "            _fn = getattr(_inst, _target)\n"
        "        else:\n"
        "            _methods = [\n"
        "                getattr(_inst, _k) for _k in _sol_cls.__dict__\n"
        "                if not _k.startswith('_') and callable(getattr(_inst, _k, None))\n"
        "            ]\n"
        "            _matched = [_m for _m in _methods if len(_ins.signature(_m).parameters) == _arity]\n"
        "            if len(_matched) == 1:\n"
        "                _fn = _matched[0]\n"
        "    if _fn is None and callable(globals().get(_target)):\n"
        "        _fn = globals()[_target]\n"
        "    if _fn is None:\n"
        "        _cands = [\n"
        "            _v for _k, _v in list(globals().items())\n"
        "            if not _k.startswith('_') and _k != '_synqora_run'\n"
        "            and callable(_v) and not isinstance(_v, type)\n"
        "            and getattr(_v, '__module__', None) == __name__\n"
        "        ]\n"
        "        _matched = [_f for _f in _cands if len(_ins.signature(_f).parameters) == _arity]\n"
        "        if len(_matched) == 1:\n"
        "            _fn = _matched[0]\n"
        "    if _fn is None:\n"
        "        raise NameError(f\"Define function '{_target}' with {_arity} parameter(s) (or class Solution).\")\n"
        "    _res = _fn(*_args)\n"
        "    if _res is not None:\n"
        "        print(_res)\n"
        "_synqora_run()\n"
    )
    return source + driver


def _wrap_c(source: str, spec: dict[str, Any]) -> str:
    clean = _strip_c_comments(source)
    if re.search(r"\bmain\s*\(|\bscanf\s*\(|\bfscanf\s*\(\s*stdin|\bgetchar\s*\(|\bfgets\s*\(|\bgetline\s*\(|\bgets\s*\(", clean):
        return source
    params = spec["params"]
    found = _find_c_like_func(clean, spec["name"], len(params))
    if not found:
        return source
    fname, ret_type, _ = found
    decls = "\n".join(
        f"    {'long long' if p['type'] == 'long' else 'int'} _a{i};" for i, p in enumerate(params)
    )
    fmt = " ".join("%lld" if p["type"] == "long" else "%d" for p in params)
    scan_args = ", ".join(f"&_a{i}" for i in range(len(params)))
    call_args = ", ".join(f"_a{i}" for i in range(len(params)))
    out_fmt = "%lld" if ret_type == "long long" else ("%ld" if ret_type == "long" else "%d")
    header = '#include <stdio.h>\n#line 1 "code.c"\n' if "<stdio.h>" not in clean else ""
    footer = (
        f"\n\n/* --- SYNQORA Function Harness --- */\n"
        f"int main(void) {{\n"
        f"{decls}\n"
        f'    if (scanf("{fmt}", {scan_args}) != {len(params)}) return 1;\n'
        f'    printf("{out_fmt}\\n", {fname}({call_args}));\n'
        f"    return 0;\n"
        f"}}\n"
    )
    return header + source + footer


def _wrap_cpp(source: str, spec: dict[str, Any]) -> str:
    clean = _strip_c_comments(source)
    if re.search(r"\bmain\s*\(|\bcin\b|\bscanf\s*\(|\bgetline\s*\(", clean):
        return source
    params = spec["params"]
    found = _find_c_like_func(clean, spec["name"], len(params))
    if not found:
        return source
    fname, _, _ = found
    has_solution = bool(_CPP_CLASS_SOLUTION_RE.search(clean))
    decls = "\n".join(
        f"    {'long long' if p['type'] == 'long' else 'int'} _a{i};" for i, p in enumerate(params)
    )
    reads = " >> ".join(f"_a{i}" for i in range(len(params)))
    call_args = ", ".join(f"_a{i}" for i in range(len(params)))
    invoke = f"Solution().{fname}({call_args})" if has_solution else f"{fname}({call_args})"
    header = '#include <iostream>\n#line 1 "code.cc"\n' if "<iostream>" not in clean else ""
    footer = (
        f"\n\n/* --- SYNQORA Function Harness --- */\n"
        f"int main() {{\n"
        f"{decls}\n"
        f"    if (!(std::cin >> {reads})) return 1;\n"
        f'    std::cout << {invoke} << "\\n";\n'
        f"    return 0;\n"
        f"}}\n"
    )
    return header + source + footer


def _wrap_java(source: str, spec: dict[str, Any]) -> str:
    clean = _strip_c_comments(source)
    if re.search(r"\bstatic\s+void\s+main\s*\(|\bScanner\b|\bSystem\.in\b|\bBufferedReader\b", clean):
        return source
    if not _JAVA_CLASS_SOLUTION_RE.search(clean):
        return source
    params = spec["params"]
    found = _find_c_like_func(clean, spec["name"], len(params))
    if not found:
        return source
    fname, _, is_static = found
    # OpenJDK 25 requires at most one public class matching Main.java; normalize `public class Solution`.
    user_code = _JAVA_CLASS_SOLUTION_RE.sub("class Solution", source, count=1)
    reads = "\n".join(
        f"        {'long' if p['type'] == 'long' else 'int'} _a{i} = _sc.{'nextLong()' if p['type'] == 'long' else 'nextInt()'};"
        for i, p in enumerate(params)
    )
    call_args = ", ".join(f"_a{i}" for i in range(len(params)))
    invoke = f"Solution.{fname}({call_args})" if is_static else f"new Solution().{fname}({call_args})"
    footer = (
        "\n\n/* --- SYNQORA Function Harness --- */\n"
        "public class Main {\n"
        "    public static void main(String[] args) {\n"
        "        java.util.Scanner _sc = new java.util.Scanner(System.in);\n"
        f"{reads}\n"
        f"        System.out.println({invoke});\n"
        "    }\n"
        "}\n"
    )
    return user_code + footer


def wrap_source_for_execution(language: str, source_code: str, function_spec: dict[str, Any] | None) -> str:
    """Wrap LeetCode-style function submissions with an isolated stdin->return driver.

    Returns `source_code` untouched if no valid `function_spec` exists or if the user
    already wrote a full stdin/stdout program.
    """
    if not source_code or not function_spec:
        return source_code
    valid_spec, err = validate_function_spec(function_spec)
    if err or not valid_spec:
        return source_code
    lang = (language or "").strip().lower()
    if lang == "python":
        return _wrap_python(source_code, valid_spec)
    if lang == "c":
        return _wrap_c(source_code, valid_spec)
    if lang == "cpp":
        return _wrap_cpp(source_code, valid_spec)
    if lang == "java":
        return _wrap_java(source_code, valid_spec)
    return source_code
