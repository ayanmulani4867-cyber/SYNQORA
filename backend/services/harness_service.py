"""Universal LeetCode-style & multi-mode execution harness wrapper.

Supports explicit `execution_mode` per problem (all untrusted code still executes
strictly inside the isolated remote runner sandbox — NEVER inside Flask or workers,
and never embeds hidden test cases):

  - "standalone": Execute complete standalone programs as-is (fixed-value beginner
                  code, variables, functions, classes, one-liners; no stdin required).
  - "stdin":      Competitive programming stdin/stdout execution (source passed verbatim).
  - "function":   LeetCode-style function / `class Solution` execution (auto-parses
                  arguments, invokes the user's callable, formats the return value).
  - "auto":       Accepts EITHER a LeetCode-style function/class submission OR a full
                  stdin/stdout program on problems that define `function_spec`.
"""

from __future__ import annotations

import re
from typing import Any

EXECUTION_MODES = ("auto", "standalone", "stdin", "function")
_ALLOWED_TYPES = {"int", "long", "float", "double", "bool", "string", "int_list"}
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_BLOCKED_NAMES = {
    "main", "Solution", "Main", "int", "long", "float", "double", "bool", "boolean",
    "string", "String", "void", "return", "if", "for", "while", "switch",
    "def", "class", "import", "from", "print", "input", "lambda",
}

_C_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_C_LINE_COMMENT_RE = re.compile(r"//[^\n]*")
_PY_LINE_COMMENT_RE = re.compile(r"#[^\n]*")

# Matches multi-line AND single-line class methods (e.g. `class Solution { public: int add(int a, int b) { ... } };`).
_C_FUNC_RE = re.compile(
    r"(?:^|[\n;{}:])\s*"
    r"(?:(?:static|inline|public|private|protected|virtual|constexpr)\s+)*"
    r"(std::vector\s*<\s*int\s*>|vector\s*<\s*int\s*>|std::string|string|String|"
    r"const\s+char\s*\*|char\s*\*|long\s+long|unsigned\s+long\s+long|unsigned\s+int|"
    r"int\s*\[\s*\]|long|double|float|boolean|bool|int)\s+"
    r"([A-Za-z_]\w*)\s*\(([^;{}]*)\)\s*(?:const\s*)?\{"
)
_CPP_CLASS_SOLUTION_RE = re.compile(r"\bclass\s+Solution\b")
_JAVA_CLASS_SOLUTION_RE = re.compile(r"\b(public\s+)?class\s+Solution\b")
_JAVA_CLASS_MAIN_RE = re.compile(r"\b(?:public\s+)?class\s+Main\b")


def validate_execution_mode(mode: Any, default: str = "auto") -> tuple[str | None, str | None]:
    raw = str(mode if mode not in (None, "") else default).strip().lower()
    if raw not in EXECUTION_MODES:
        return None, f"Execution mode must be one of: {', '.join(EXECUTION_MODES)}."
    return raw, None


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
    depth = 0
    parts = 1
    for ch in cleaned:
        if ch in "<([":
            depth += 1
        elif ch in ">)]":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            parts += 1
    return parts


def _normalize_c_ret(raw: str) -> str:
    s = re.sub(r"\s+", " ", raw.strip())
    return s


def _find_c_like_func(code: str, preferred_name: str, expected_arity: int) -> tuple[str, str, bool] | None:
    """Return (func_name, return_type, is_static) or None."""
    matches = []
    for m in _C_FUNC_RE.finditer(code):
        prefix = m.group(0)
        ret_type = _normalize_c_ret(m.group(1))
        fname = m.group(2)
        arity = _count_c_params(m.group(3))
        if fname in {"if", "for", "while", "switch", "main"}:
            continue
        is_static = bool(re.search(r"\bstatic\b", prefix.split(m.group(1))[0]))
        matches.append((fname, ret_type, arity, is_static))
    for fname, ret_type, arity, is_static in matches:
        if fname == preferred_name and arity == expected_arity:
            return fname, ret_type, is_static
    arity_matches = [(f, r, s) for f, r, a, s in matches if a == expected_arity]
    if len(arity_matches) == 1:
        return arity_matches[0]
    return None


def _wrap_python(source: str, spec: dict[str, Any], strict_function: bool = False) -> str:
    clean = _strip_py_comments(source)
    has_stdin_or_main = bool(re.search(r"\binput\s*\(|\bsys\.stdin\b|\bfileinput\b|\bif\s+__name__\s*==", clean))
    has_def = bool(re.search(r"(?m)^\s*def\s+[A-Za-z_]\w*\s*\(", clean))
    has_lambda = bool(re.search(r"(?m)^\s*[A-Za-z_]\w*\s*=\s*lambda\b", clean))
    if not strict_function:
        if has_stdin_or_main or (not has_def and not has_lambda):
            return source

    target = spec["name"]
    param_types = [p["type"] for p in spec["params"]]
    arity = len(param_types)
    # Append driver at the bottom so user line numbers in SyntaxError / Traceback remain exact.
    driver = (
        "\n\n# --- SYNQORA Function Harness ---\n"
        "def _synqora_run():\n"
        "    import inspect as _ins, json as _json, sys as _sys\n"
        "    _raw = _sys.stdin.read().strip()\n"
        f"    _ptypes = {param_types!r}\n"
        f"    _arity = {arity}\n"
        "    def _parse_val(_t, _s):\n"
        "        if _t in ('int', 'long'):\n"
        "            return int(_s)\n"
        "        if _t in ('float', 'double'):\n"
        "            return float(_s)\n"
        "        if _t == 'bool':\n"
        "            return str(_s).strip().lower() in ('true', '1', 'yes')\n"
        "        if _t == 'int_list':\n"
        "            _v = _json.loads(_s) if isinstance(_s, str) else _s\n"
        "            return [int(_x) for _x in _v]\n"
        "        return str(_s)\n"
        "    _args = []\n"
        "    if _arity == 1 and _ptypes[0] == 'string':\n"
        "        _args = [_raw]\n"
        "    elif _arity == 1 and _ptypes[0] == 'int_list':\n"
        "        if _raw.startswith('['):\n"
        "            _args = [_parse_val('int_list', _raw)]\n"
        "        else:\n"
        "            _args = [[int(_x) for _x in _raw.split()]]\n"
        "    else:\n"
        "        _lines = [_ln.strip() for _ln in _raw.splitlines() if _ln.strip()]\n"
        "        if len(_lines) >= _arity and any(_t in ('int_list', 'string') for _t in _ptypes):\n"
        "            _args = [_parse_val(_ptypes[_i], _lines[_i]) for _i in range(_arity)]\n"
        "        else:\n"
        "            _tokens = _raw.split()\n"
        "            if len(_tokens) < _arity:\n"
        "                raise ValueError(f'Expected {_arity} input value(s), got {len(_tokens)}.')\n"
        "            _args = [_parse_val(_ptypes[_i], _tokens[_i]) for _i in range(_arity)]\n"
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
        "        if isinstance(_res, bool):\n"
        "            print('true' if _res else 'false')\n"
        "        elif isinstance(_res, (list, dict)):\n"
        "            print(_json.dumps(_res))\n"
        "        else:\n"
        "            print(_res)\n"
        "_synqora_run()\n"
    )
    return source + driver


def _c_decl_type(ptype: str) -> str:
    return {
        "int": "int",
        "long": "long long",
        "float": "double",
        "double": "double",
        "bool": "bool",
        "string": "char",
    }.get(ptype, "int")


def _wrap_c(source: str, spec: dict[str, Any], strict_function: bool = False) -> str:
    clean = _strip_c_comments(source)
    has_io = bool(re.search(r"\bmain\s*\(|\bscanf\s*\(|\bfscanf\s*\(\s*stdin|\bgetchar\s*\(|\bfgets\s*\(|\bgetline\s*\(|\bgets\s*\(", clean))
    if not strict_function and has_io:
        return source
    params = spec["params"]
    if any(p["type"] == "int_list" for p in params) or spec.get("return_type") == "int_list":
        return source
    found = _find_c_like_func(clean, spec["name"], len(params))
    if not found:
        if strict_function and not has_io:
            return (
                '#include <stdio.h>\n#line 1 "code.c"\n'
                + source
                + f'\nint main(void) {{ fprintf(stderr, "Define function {spec["name"]} with {len(params)} parameter(s).\\n"); return 1; }}\n'
            )
        return source
    fname, ret_type, _ = found
    decls_lines = []
    scan_lines = []
    call_args = []
    for i, p in enumerate(params):
        pt = p["type"]
        if pt == "string":
            decls_lines.append(f"    char _a{i}[4096];")
            scan_lines.append(f'    if (!fgets(_a{i}, sizeof(_a{i}), stdin)) return 1;')
            scan_lines.append(f'    {{ size_t _l = strlen(_a{i}); while (_l > 0 && (_a{i}[_l-1]==\'\\n\' || _a{i}[_l-1]==\'\\r\')) _a{i}[--_l] = \'\\0\'; }}')
            call_args.append(f"_a{i}")
        elif pt == "bool":
            decls_lines.append(f"    int _a{i}_raw = 0; char _a{i}_tok[16];")
            scan_lines.append(f'    if (scanf("%15s", _a{i}_tok) != 1) return 1;')
            scan_lines.append(f'    _a{i}_raw = (_a{i}_tok[0]==\'t\' || _a{i}_tok[0]==\'T\' || _a{i}_tok[0]==\'1\');')
            call_args.append(f"(_a{i}_raw ? true : false)")
        elif pt in {"float", "double"}:
            decls_lines.append(f"    double _a{i};")
            scan_lines.append(f'    if (scanf("%lf", &_a{i}) != 1) return 1;')
            call_args.append(f"_a{i}")
        elif pt == "long":
            decls_lines.append(f"    long long _a{i};")
            scan_lines.append(f'    if (scanf("%lld", &_a{i}) != 1) return 1;')
            call_args.append(f"_a{i}")
        else:
            decls_lines.append(f"    int _a{i};")
            scan_lines.append(f'    if (scanf("%d", &_a{i}) != 1) return 1;')
            call_args.append(f"_a{i}")

    ret_low = ret_type.replace(" ", "").lower()
    if "char*" in ret_low:
        print_stmt = f'    printf("%s\\n", {fname}({", ".join(call_args)}));'
    elif ret_low == "bool":
        print_stmt = f'    printf("%s\\n", ({fname}({", ".join(call_args)})) ? "true" : "false");'
    elif ret_low in {"double", "float"}:
        print_stmt = f'    printf("%.10g\\n", (double)({fname}({", ".join(call_args)})));'
    elif "longlong" in ret_low:
        print_stmt = f'    printf("%lld\\n", {fname}({", ".join(call_args)}));'
    elif ret_low == "long":
        print_stmt = f'    printf("%ld\\n", {fname}({", ".join(call_args)}));'
    else:
        print_stmt = f'    printf("%d\\n", {fname}({", ".join(call_args)}));'

    headers = []
    if "<stdio.h>" not in clean:
        headers.append("#include <stdio.h>")
    if any(p["type"] == "bool" for p in params) or ret_low == "bool":
        if "<stdbool.h>" not in clean:
            headers.append("#include <stdbool.h>")
    if any(p["type"] == "string" for p in params) and "<string.h>" not in clean:
        headers.append("#include <string.h>")
    prefix = ("\n".join(headers) + '\n#line 1 "code.c"\n') if headers else ""
    footer = (
        "\n\n/* --- SYNQORA Function Harness --- */\n"
        "int main(void) {\n"
        + "\n".join(decls_lines) + "\n"
        + "\n".join(scan_lines) + "\n"
        + print_stmt + "\n"
        "    return 0;\n"
        "}\n"
    )
    return prefix + source + footer


def _wrap_cpp(source: str, spec: dict[str, Any], strict_function: bool = False) -> str:
    clean = _strip_c_comments(source)
    has_io = bool(re.search(r"\bmain\s*\(|\bcin\b|\bscanf\s*\(|\bgetline\s*\(", clean))
    if not strict_function and has_io:
        return source
    params = spec["params"]
    found = _find_c_like_func(clean, spec["name"], len(params))
    if not found:
        if strict_function and not has_io:
            return (
                '#include <iostream>\n#line 1 "code.cc"\n'
                + source
                + f'\nint main() {{ std::cerr << "Define function {spec["name"]} with {len(params)} parameter(s).\\n"; return 1; }}\n'
            )
        return source
    fname, ret_type, _ = found
    has_solution = bool(_CPP_CLASS_SOLUTION_RE.search(clean))
    decls_lines = []
    read_lines = []
    call_args = []
    needs_string = False
    needs_vector = False
    for i, p in enumerate(params):
        pt = p["type"]
        if pt == "string":
            needs_string = True
            decls_lines.append(f"    std::string _a{i};")
            read_lines.append(f"    if (!std::getline(std::cin, _a{i})) return 1;")
        elif pt == "int_list":
            needs_vector = True
            needs_string = True
            decls_lines.append(f"    std::vector<int> _a{i};")
            read_lines.append(
                f"    {{ std::string _ln{i}; if (!std::getline(std::cin >> std::ws, _ln{i})) return 1; "
                f"for (size_t _k = 0; _k < _ln{i}.size(); ) {{ "
                f"if (_ln{i}[_k]=='-' || (_ln{i}[_k]>='0' && _ln{i}[_k]<='9')) {{ "
                f"char* _end=nullptr; long _v = std::strtol(_ln{i}.c_str()+_k, &_end, 10); "
                f"_a{i}.push_back((int)_v); _k = (size_t)(_end - _ln{i}.c_str()); }} else {{ ++_k; }} }} }}"
            )
        elif pt == "bool":
            needs_string = True
            decls_lines.append(f"    bool _a{i} = false;")
            read_lines.append(
                f"    {{ std::string _bt{i}; if (!(std::cin >> _bt{i})) return 1; "
                f"_a{i} = (_bt{i} == \"true\" || _bt{i} == \"True\" || _bt{i} == \"1\"); }}"
            )
        elif pt in {"float", "double"}:
            decls_lines.append(f"    double _a{i};")
            read_lines.append(f"    if (!(std::cin >> _a{i})) return 1;")
        elif pt == "long":
            decls_lines.append(f"    long long _a{i};")
            read_lines.append(f"    if (!(std::cin >> _a{i})) return 1;")
        else:
            decls_lines.append(f"    int _a{i};")
            read_lines.append(f"    if (!(std::cin >> _a{i})) return 1;")
        call_args.append(f"_a{i}")

    invoke = f"Solution().{fname}({', '.join(call_args)})" if has_solution else f"{fname}({', '.join(call_args)})"
    ret_low = ret_type.replace(" ", "").lower()
    if "vector<int>" in ret_low:
        out_block = (
            f"    auto _res = {invoke};\n"
            f'    std::cout << "[";\n'
            f'    for (size_t _j = 0; _j < _res.size(); ++_j) {{ if (_j) std::cout << ", "; std::cout << _res[_j]; }}\n'
            f'    std::cout << "]\\n";'
        )
    elif ret_low == "bool":
        out_block = f'    std::cout << (({invoke}) ? "true" : "false") << "\\n";'
    else:
        out_block = f'    std::cout << {invoke} << "\\n";'

    headers = []
    if "<iostream>" not in clean:
        headers.append("#include <iostream>")
    if needs_string and "<string>" not in clean:
        headers.append("#include <string>")
    if needs_vector and "<vector>" not in clean:
        headers.append("#include <vector>")
    if needs_vector and "<cstdlib>" not in clean:
        headers.append("#include <cstdlib>")
    prefix = ("\n".join(headers) + '\n#line 1 "code.cc"\n') if headers else ""
    footer = (
        "\n\n/* --- SYNQORA Function Harness --- */\n"
        "int main() {\n"
        + "\n".join(decls_lines) + "\n"
        + "\n".join(read_lines) + "\n"
        + out_block + "\n"
        "    return 0;\n"
        "}\n"
    )
    return prefix + source + footer


def _wrap_java(source: str, spec: dict[str, Any], strict_function: bool = False) -> str:
    clean = _strip_c_comments(source)
    has_main = bool(re.search(r"\bstatic\s+void\s+main\s*\(|\bScanner\b|\bSystem\.in\b|\bBufferedReader\b", clean))
    if not strict_function and has_main:
        return source
    has_sol = bool(_JAVA_CLASS_SOLUTION_RE.search(clean))
    has_main_cls = bool(_JAVA_CLASS_MAIN_RE.search(clean))
    if not has_sol and not (has_main_cls and not has_main):
        if strict_function and not has_main:
            return (
                "public class Main {\n"
                "    public static void main(String[] args) {\n"
                f'        System.err.println("Define class Solution with method {spec["name"]}.");\n'
                "        System.exit(1);\n"
                "    }\n"
                "}\n"
            )
        return source
    params = spec["params"]
    found = _find_c_like_func(clean, spec["name"], len(params))
    if not found:
        if strict_function and not has_main:
            return (
                "public class Main {\n"
                "    public static void main(String[] args) {\n"
                f'        System.err.println("Define method {spec["name"]} with {len(params)} parameter(s) in class Solution.");\n'
                "        System.exit(1);\n"
                "    }\n"
                "}\n"
            )
        return source
    fname, ret_type, is_static = found
    cls_name = "Solution" if has_sol else "Main"
    # OpenJDK 25 requires at most one public class matching Main.java; normalize `public class Solution`.
    user_code = _JAVA_CLASS_SOLUTION_RE.sub("class Solution", source, count=1) if has_sol else source
    reads = []
    call_args = []
    prev_was_token = False
    for i, p in enumerate(params):
        pt = p["type"]
        if pt == "long":
            reads.append(f"        long _a{i} = _sc.nextLong();")
            prev_was_token = True
        elif pt in {"float", "double"}:
            reads.append(f"        double _a{i} = _sc.nextDouble();")
            prev_was_token = True
        elif pt == "bool":
            reads.append(f"        String _bt{i} = _sc.next().trim().toLowerCase(); boolean _a{i} = _bt{i}.equals(\"true\") || _bt{i}.equals(\"1\");")
            prev_was_token = True
        elif pt == "string":
            if prev_was_token:
                reads.append("        if (_sc.hasNextLine()) _sc.nextLine();")
            reads.append(f"        String _a{i} = _sc.hasNextLine() ? _sc.nextLine() : \"\";")
            prev_was_token = False
        elif pt == "int_list":
            if prev_was_token:
                reads.append("        if (_sc.hasNextLine()) _sc.nextLine();")
            reads.append(
                f"        String _ln{i} = \"\";\n"
                f"        while (_sc.hasNextLine()) {{ _ln{i} = _sc.nextLine().replaceAll(\"[\\\\[\\\\],]\", \" \").trim(); if (!_ln{i}.isEmpty()) break; }}\n"
                f"        String[] _ps{i} = _ln{i}.isEmpty() ? new String[0] : _ln{i}.split(\"\\\\s+\");\n"
                f"        int[] _a{i} = new int[_ps{i}.length];\n"
                f"        for (int _k = 0; _k < _ps{i}.length; _k++) _a{i}[_k] = Integer.parseInt(_ps{i}[_k]);"
            )
            prev_was_token = False
        else:
            reads.append(f"        int _a{i} = _sc.nextInt();")
            prev_was_token = True
        call_args.append(f"_a{i}")

    invoke = f"{cls_name}.{fname}({', '.join(call_args)})" if is_static else f"new {cls_name}().{fname}({', '.join(call_args)})"
    ret_clean = ret_type.replace(" ", "")
    if ret_clean == "int[]":
        out_line = f"        System.out.println(java.util.Arrays.toString({invoke}));"
    else:
        out_line = f"        System.out.println({invoke});"

    if not has_sol and has_main_cls:
        if strict_function and not has_main:
            return (
                "public class Main {\n"
                "    public static void main(String[] args) {\n"
                f'        System.err.println("Define class Solution with method {spec["name"]}.");\n'
                "        System.exit(1);\n"
                "    }\n"
                "}\n"
            )
        return source
    footer = (
        "\n\n/* --- SYNQORA Function Harness --- */\n"
        "public class Main {\n"
        "    public static void main(String[] args) {\n"
        "        java.util.Scanner _sc = new java.util.Scanner(System.in);\n"
        + "\n".join(reads) + "\n"
        + out_line + "\n"
        "    }\n"
        "}\n"
    )
    return user_code + footer


def wrap_source_for_execution(
    language: str,
    source_code: str,
    function_spec: dict[str, Any] | None,
    execution_mode: str = "auto",
) -> str:
    """Apply the configured execution mode without mutating stored user source.

    - "standalone" or "stdin": never wraps user code.
    - "function": wraps function/class submissions strictly (clear error if missing).
    - "auto": wraps when `function_spec` exists and user didn't write a full stdin/stdout program.
    """
    mode = str(execution_mode or "auto").strip().lower()
    if mode in {"standalone", "stdin"}:
        return source_code
    if not source_code or not function_spec:
        return source_code
    valid_spec, err = validate_function_spec(function_spec)
    if err or not valid_spec:
        return source_code
    strict_fn = mode == "function"
    lang = (language or "").strip().lower()
    if lang == "python":
        return _wrap_python(source_code, valid_spec, strict_function=strict_fn)
    if lang == "c":
        return _wrap_c(source_code, valid_spec, strict_function=strict_fn)
    if lang == "cpp":
        return _wrap_cpp(source_code, valid_spec, strict_function=strict_fn)
    if lang == "java":
        return _wrap_java(source_code, valid_spec, strict_function=strict_fn)
    return source_code
