"""Antigravity PreToolUse contract immutability guard for glassbox-flow.

Enforces by default against agent modifications to frozen governance boundaries:
- src/contracts/
- .importlinter
- .agents/hooks.json
- .agents/hooks/

Pure Python 3.12 stdlib; always exits 0 with camelCase JSON decision and fails closed
on any malformed payload, NUL byte, or unexpected exception.
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]

PROTECTED_EXACT: frozenset[str] = frozenset({".importlinter", ".agents/hooks.json"})
PROTECTED_PREFIXES: tuple[str, ...] = ("src/contracts/", ".agents/hooks/")

# Match protected paths even without leading whitespace (e.g., >>src/contracts/...,
# >.importlinter, >>.agents/hooks.json, of=src/contracts/schemas.py).
PROTECTED_SHELL_TARGETS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:^|[^A-Za-z0-9_-])src/contracts(?:/|$|[^A-Za-z0-9_-])"),
    re.compile(r"(?:^|[^A-Za-z0-9_-])\.importlinter(?:$|[^A-Za-z0-9_-])"),
    re.compile(r"(?:^|[^A-Za-z0-9_-])\.agents/hooks(?:\.json|/|$|[^A-Za-z0-9_-])"),
)

_SAFE_UV_RUN_FLAGS: frozenset[str] = frozenset(
    {"--no-project", "--frozen", "--offline", "-q", "--quiet"}
)
_READONLY_INSPECT_PROGS: frozenset[str] = frozenset({"cat", "head", "tail", "ls", "wc"})
_READONLY_SEARCH_PROGS: frozenset[str] = frozenset({"rg", "grep"})
_READONLY_GIT_SUBCMDS: frozenset[str] = frozenset({"status", "diff", "log"})
_EXPORT_CHECK_SCRIPTS: frozenset[str] = frozenset(
    {"scripts/export_ts_contracts.py", "./scripts/export_ts_contracts.py"}
)
_PYTHON_BIN_RE: re.Pattern[str] = re.compile(r"^python(?:\d+(?:\.\d+)*)?$")
_RUFF_FORBIDDEN_CHECK_FLAGS: frozenset[str] = frozenset(
    {"--fix", "--fix-only", "--unsafe-fixes", "--add-noqa", "-o", "--output-file"}
)
_PYTEST_MUTATION_TOKENS: tuple[str, ...] = (
    "write_text",
    "write_bytes",
    "open(",
    "os.remove",
    ".unlink",
    "shutil",
)


def emit(decision: str, reason: str | None = None) -> None:
    payload: dict[str, str] = {"decision": decision}
    if reason is not None:
        payload["reason"] = reason
    sys.stdout.write(json.dumps(payload) + "\n")


def _strip_leading_dot_slash(path_str: str) -> str:
    cleaned = path_str
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lstrip("/")


def _normalize_rel_path(raw_path: str, cwd: str | None) -> str:
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        base = Path(cwd) if cwd else REPO_ROOT
        candidate = base / candidate
    resolved = candidate.resolve(strict=False)

    roots: list[Path] = [REPO_ROOT.resolve(strict=False)]
    if cwd:
        roots.append(Path(cwd).resolve(strict=False))

    for root in roots:
        try:
            return resolved.relative_to(root).as_posix()
        except ValueError:
            continue

    return _strip_leading_dot_slash(candidate.as_posix())


def _is_protected_path(rel_path: str) -> bool:
    normalized = _strip_leading_dot_slash(rel_path)
    if normalized in PROTECTED_EXACT or normalized in {"src/contracts", ".agents/hooks"}:
        return True
    return any(normalized.startswith(prefix) for prefix in PROTECTED_PREFIXES)


def _references_protected_path(cmd: str) -> bool:
    return any(pat.search(cmd) for pat in PROTECTED_SHELL_TARGETS)


def _has_forbidden_shell_syntax(cmd: str) -> str | None:
    """Reject chaining, pipes, redirects, newlines, NUL bytes, subshells, and bad quotes."""
    if "\x00" in cmd:
        return "NUL byte"
    if "\n" in cmd or "\r" in cmd:
        return "newline command separator"
    if "`" in cmd or "$(" in cmd or "<(" in cmd or ">(" in cmd:
        return "subshell or process substitution"

    in_single = False
    in_double = False
    escaped = False
    for ch in cmd:
        if escaped:
            escaped = False
            continue
        if in_single:
            if ch == "'":
                in_single = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if in_double:
            if ch == '"':
                in_double = False
            continue
        if ch == "'":
            in_single = True
            continue
        if ch == '"':
            in_double = True
            continue
        if ch in {";", "&", "|", ">", "<", "(", ")"}:
            return f"shell operator '{ch}'"

    if in_single or in_double or escaped:
        return "unterminated quote or escape"
    return None


def _strip_uv_run_prefix(argv: list[str]) -> list[str] | None:
    if not argv or argv[0] != "uv":
        return argv
    if len(argv) < 3 or argv[1] != "run":
        return None

    idx = 2
    while idx < len(argv):
        tok = argv[idx]
        if tok in _SAFE_UV_RUN_FLAGS:
            idx += 1
        elif tok == "--python":
            if idx + 1 >= len(argv):
                return None
            idx += 2
        elif tok.startswith("--python="):
            idx += 1
        elif tok.startswith("-"):
            return None
        else:
            break

    return argv[idx:] if idx < len(argv) else None


def _is_allowed_readonly_command(cmd: str) -> bool:
    """Strict read-only allowlist for single unchained commands touching protected paths."""
    if _has_forbidden_shell_syntax(cmd) is not None:
        return False

    try:
        argv = shlex.split(cmd)
    except ValueError:
        return False

    if not argv:
        return False

    unwrapped = _strip_uv_run_prefix(argv)
    if not unwrapped:
        return False

    prog = unwrapped[0]
    rest = unwrapped[1:]

    # Require bare executable names (reject path-qualified binaries when targeting frozen paths).
    if "/" in prog:
        return False

    if _PYTHON_BIN_RE.fullmatch(prog):
        return (
            len(rest) == 2
            and "--check" in rest
            and any(arg in _EXPORT_CHECK_SCRIPTS for arg in rest)
        )

    if prog == "pytest":
        lowered_args = " ".join(rest)
        return not any(tok in lowered_args for tok in _PYTEST_MUTATION_TOKENS)

    if prog == "ruff":
        if not rest:
            return False
        subcmd = rest[0]
        subargs = rest[1:]
        if subcmd == "check":
            for arg in subargs:
                if arg in _RUFF_FORBIDDEN_CHECK_FLAGS or arg.startswith(
                    ("--output-file=", "--fix")
                ):
                    return False
            return True
        if subcmd == "format":
            has_readonly_flag = "--check" in subargs or "--diff" in subargs
            if not has_readonly_flag:
                return False
            for arg in subargs:
                if arg in {"-o", "--output-file"} or arg.startswith("--output-file="):
                    return False
            return True
        return False

    if prog == "basedpyright":
        return not any(
            arg in {"--createstub", "--outputjson"} or arg.startswith("--createstub=")
            for arg in rest
        )

    if prog == "lint-imports":
        return True

    if prog == "git":
        idx = 0
        if len(rest) >= 2 and rest[0] == "-C" and not rest[1].startswith("-"):
            idx = 2
        if idx >= len(rest):
            return False
        subcmd = rest[idx]
        if subcmd not in _READONLY_GIT_SUBCMDS:
            return False
        for arg in rest[idx + 1 :]:
            if arg in {"-o", "--output"} or arg.startswith("--output="):
                return False
        return True

    if prog in _READONLY_INSPECT_PROGS:
        return True

    if prog in _READONLY_SEARCH_PROGS:
        return not any(arg == "--pre" or arg.startswith("--pre=") for arg in rest)

    return False


def evaluate(hook_input: dict[str, Any]) -> tuple[str, str | None]:
    tool_call = hook_input.get("toolCall")
    if not isinstance(tool_call, dict):
        return ("allow", None)

    tool_name = tool_call.get("name")
    args = tool_call.get("args")
    if not isinstance(args, dict):
        return ("allow", None)

    cwd = hook_input.get("cwd") if isinstance(hook_input.get("cwd"), str) else None
    if cwd is not None and "\x00" in cwd:
        return ("deny", "Contract immutability guard rejected NUL byte in cwd.")

    if tool_name in {"write_file", "edit_file"}:
        raw_path = args.get("Path")
        if isinstance(raw_path, str) and raw_path.strip():
            if "\x00" in raw_path:
                return ("deny", "Contract immutability guard rejected NUL byte in target path.")
            rel_path = _normalize_rel_path(raw_path, cwd)
            if _is_protected_path(rel_path) or _references_protected_path(raw_path):
                return (
                    "deny",
                    f"Contract immutability guard blocked {tool_name} on frozen path '{rel_path}'.",
                )
        return ("allow", None)

    if tool_name == "run_command":
        cmd = args.get("CommandLine")
        if isinstance(cmd, str) and cmd.strip():
            if "\x00" in cmd:
                return ("deny", "Contract immutability guard rejected NUL byte in command.")
            if _references_protected_path(cmd) and not _is_allowed_readonly_command(cmd):
                return (
                    "deny",
                    "Contract immutability guard blocked non-allowlisted shell command "
                    "referencing frozen contract/governance files.",
                )

    return ("allow", None)


def main() -> int:
    try:
        raw = sys.stdin.read()
        if "\x00" in raw:
            emit("deny", "Contract immutability guard rejected NUL byte on stdin.")
            return 0
        try:
            data = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            emit("deny", "Contract immutability guard received malformed JSON on stdin.")
            return 0

        if not isinstance(data, dict):
            emit("deny", "Contract immutability guard expected a JSON object on stdin.")
            return 0

        decision, reason = evaluate(data)
        emit(decision, reason)
        return 0
    except Exception as exc:
        emit(
            "deny",
            f"Contract immutability guard failed closed on unexpected error: {type(exc).__name__}.",
        )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
