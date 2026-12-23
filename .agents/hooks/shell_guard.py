"""Antigravity PreToolUse shell guard for glassbox-flow.

Pure Python 3.12 stdlib. Always exits 0 with camelCase JSON decision and fails closed
on malformed payloads, NUL bytes, or unexpected errors because Antigravity
user/workspace PreToolUse hooks fail open on non-zero exit codes.
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path
from typing import Any

PROTECTED_SIBLING_REPOS: tuple[str, ...] = (
    "databricks-hls-prior-auth-agent",
    "lakehouse-pyspark-migration-kit",
    "databricks-local-platform-mirror",
    "ClinicalPrism",
    "ClinicalFinanceAnalytics",
    "ClinicAtlas",
)

_SIBLING_READONLY_PROGS: frozenset[str] = frozenset(
    {"ls", "cat", "head", "tail", "rg", "grep", "wc"}
)
_SIBLING_GIT_READONLY_SUBCMDS: frozenset[str] = frozenset(
    {"status", "diff", "log", "rev-parse", "show"}
)
_SIBLING_GIT_BRANCH_SAFE_FLAGS: frozenset[str] = frozenset(
    {"--list", "-a", "--all", "-r", "--remotes", "-v", "--verbose"}
)
_SIBLING_DESTRUCTIVE_FLAGS: frozenset[str] = frozenset(
    {
        "-delete",
        "--delete",
        "-exec",
        "-execdir",
        "-ok",
        "-okdir",
        "-D",
        "-d",
        "-f",
        "-m",
        "--force",
        "-i",
        "--in-place",
        "-o",
        "--output",
        "--pre",
    }
)

_ENV_ASSIGN_RE: re.Pattern[str] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
_PIP_BIN_RE: re.Pattern[str] = re.compile(r"^pip(?:\d+(?:\.\d+)*)?$")
_PYTHON_BIN_RE: re.Pattern[str] = re.compile(r"^python(?:\d+(?:\.\d+)*)?$")
_SHELL_WRAPPER_PROGS: frozenset[str] = frozenset({"env", "command", "exec", "nohup", "time"})
_SUBSHELL_PROGS: frozenset[str] = frozenset({"sh", "bash", "zsh", "dash", "ksh"})

_FALLBACK_BANNED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "sudo is prohibited",
        re.compile(r"(?:^|[;&|(\s`'\"])(?:[^\s;&|()'\"`]*/)?sudo(?:\s|[;&|)'\"`]|$)"),
    ),
    (
        "sysctl is prohibited",
        re.compile(r"(?:^|[;&|(\s`'\"])(?:[^\s;&|()'\"`]*/)?sysctl(?:\s|[;&|)'\"`]|$)"),
    ),
    (
        "container runtime restart is prohibited",
        re.compile(
            r"(?:^|[;&|(\s`'\"])(?:[^\s;&|()'\"`]*/)?(?:docker(?:-compose|\s+compose)?|orb)"
            r"(?:\s+[^\n;&|]*?)?\s+restart(?:\s|[;&|)'\"`]|$)"
        ),
    ),
    (
        "system pip install is prohibited (use uv add/sync)",
        re.compile(
            r"(?:^|[;&|(\s`'\"])(?:[^\s;&|()'\"`]*/)?(?:"
            r"pip(?:\d+(?:\.\d+)*)?\s+install"
            r"|python(?:\d+(?:\.\d+)*)?\s+-m\s+pip(?:\s+[^\n;&|]*?)?\s+install"
            r"|uv\s+pip\s+install(?:\s+[^\n;&|]*?)?\s+--system"
            r"|uv\s+pip\s+install\s+--system"
            r")(?:\s|[;&|)'\"`]|$)"
        ),
    ),
)


def emit(decision: str, reason: str | None = None) -> None:
    payload: dict[str, str] = {"decision": decision}
    if reason is not None:
        payload["reason"] = reason
    sys.stdout.write(json.dumps(payload) + "\n")


def _extract_subshell_bodies(cmd: str) -> list[str]:
    """Extract command-substitution $(...) and backtick `...` inner bodies for inspection."""
    bodies: list[str] = []
    n = len(cmd)
    i = 0
    in_single = False
    while i < n:
        ch = cmd[i]
        if ch == "\\" and not in_single and i + 1 < n:
            i += 2
            continue
        if ch == "'":
            in_single = not in_single
            i += 1
            continue
        if not in_single and ch == "`":
            end = cmd.find("`", i + 1)
            if end == -1:
                bodies.append(cmd[i + 1 :])
                break
            bodies.append(cmd[i + 1 : end])
            i = end + 1
            continue
        if not in_single and ch == "$" and i + 1 < n and cmd[i + 1] == "(":
            depth = 1
            j = i + 2
            while j < n and depth > 0:
                if cmd[j] == "(":
                    depth += 1
                elif cmd[j] == ")":
                    depth -= 1
                j += 1
            bodies.append(cmd[i + 2 : j - 1 if depth == 0 else n])
            i = j
            continue
        i += 1
    return bodies


def _split_shell_segments(cmd: str) -> list[str]:
    """Split a shell command line into segments on unquoted separators."""
    segments: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    i = 0
    n = len(cmd)
    while i < n:
        ch = cmd[i]
        if escaped:
            buf.append(ch)
            escaped = False
            i += 1
            continue
        if in_single:
            buf.append(ch)
            if ch == "'":
                in_single = False
            i += 1
            continue
        if ch == "\\":
            buf.append(ch)
            escaped = True
            i += 1
            continue
        if in_double:
            buf.append(ch)
            if ch == '"':
                in_double = False
            i += 1
            continue
        if ch == "'":
            in_single = True
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            buf.append(ch)
            i += 1
            continue
        if ch in {";", "|", "&", "\n", "\r", "(", ")"}:
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        segments.append(tail)
    return segments


def _unwrap_segment_tokens(tokens: list[str]) -> list[str]:
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if _ENV_ASSIGN_RE.fullmatch(tok):
            idx += 1
            continue
        base = Path(tok).name
        if base in _SHELL_WRAPPER_PROGS:
            idx += 1
            while idx < len(tokens) and (
                tokens[idx].startswith("-") or _ENV_ASSIGN_RE.fullmatch(tokens[idx])
            ):
                idx += 1
            continue
        break
    return tokens[idx:]


def _check_banned_segment(segment: str, depth: int = 0) -> str | None:
    if depth > 4:
        return "excessively nested shell invocation"

    try:
        tokens = shlex.split(segment)
    except ValueError:
        for label, pattern in _FALLBACK_BANNED_PATTERNS:
            if pattern.search(segment):
                return label
        return None

    unwrapped = _unwrap_segment_tokens(tokens)
    if not unwrapped:
        return None

    exe = Path(unwrapped[0]).name
    rest = unwrapped[1:]

    if exe == "sudo":
        return "sudo is prohibited"
    if exe == "sysctl":
        return "sysctl is prohibited"

    if _PIP_BIN_RE.fullmatch(exe) and "install" in rest:
        return "system pip install is prohibited (use uv add/sync)"

    if _PYTHON_BIN_RE.fullmatch(exe):
        for idx, tok in enumerate(rest):
            is_mod_pip = tok == "-mpip" or (
                tok == "-m" and idx + 1 < len(rest) and rest[idx + 1] == "pip"
            )
            if is_mod_pip and "install" in rest[idx + 1 :]:
                return "system pip install is prohibited (use uv add/sync)"

    if exe == "uv":
        try:
            pip_idx = rest.index("pip")
            install_idx = rest.index("install", pip_idx + 1)
        except ValueError:
            pip_idx = -1
            install_idx = -1
        if pip_idx != -1 and install_idx != -1 and "--system" in rest[pip_idx:]:
            return "uv pip install --system is prohibited"

    if exe == "orb" and "restart" in rest:
        return "container runtime restart is prohibited"
    if exe == "docker-compose" and "restart" in rest:
        return "container runtime restart is prohibited"
    if exe == "docker":
        non_flags = [tok for tok in rest if not tok.startswith("-")]
        if non_flags and (
            non_flags[0] == "restart" or (non_flags[0] == "compose" and "restart" in non_flags[1:])
        ):
            return "container runtime restart is prohibited"

    if exe in _SUBSHELL_PROGS and "-c" in rest:
        c_idx = rest.index("-c")
        if c_idx + 1 < len(rest):
            nested = _check_banned_commands(rest[c_idx + 1], depth + 1)
            if nested is not None:
                return nested

    if exe == "eval" and rest:
        nested = _check_banned_commands(" ".join(rest), depth + 1)
        if nested is not None:
            return nested

    return None


def _check_banned_commands(cmd: str, depth: int = 0) -> str | None:
    for seg in _split_shell_segments(cmd):
        reason = _check_banned_segment(seg, depth)
        if reason is not None:
            return reason
    for body in _extract_subshell_bodies(cmd):
        reason = _check_banned_commands(body, depth + 1)
        if reason is not None:
            return reason
    return None


def _has_forbidden_sibling_syntax(cmd: str) -> str | None:
    """Reject chaining, pipes, redirects, newlines, backticks, $(), and bad quotes."""
    if "\x00" in cmd:
        return "NUL byte"
    if "\n" in cmd or "\r" in cmd:
        return "newline command separator"
    if "`" in cmd or "$(" in cmd or "<(" in cmd or ">(" in cmd:
        return "subshell or command substitution"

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


def _is_allowed_sibling_readonly_command(cmd: str) -> bool:
    """Strict allowlist for single unchained read-only commands referencing sibling repos."""
    if _has_forbidden_sibling_syntax(cmd) is not None:
        return False

    try:
        argv = shlex.split(cmd)
    except ValueError:
        return False

    if not argv:
        return False

    prog = argv[0]
    rest = argv[1:]

    if "/" in prog:
        return False

    for arg in rest:
        if arg in _SIBLING_DESTRUCTIVE_FLAGS or arg.startswith(
            ("--output=", "--pre=", "--in-place=", "-exec")
        ):
            return False

    if prog == "git":
        if len(rest) < 3 or rest[0] != "-C" or not rest[1] or rest[1].startswith("-"):
            return False
        subcmd = rest[2]
        subargs = rest[3:]
        if subcmd in _SIBLING_GIT_READONLY_SUBCMDS:
            return True
        if subcmd == "branch":
            if subargs == ["--show-current"]:
                return True
            if subargs and subargs[0] == "--list":
                return all(
                    (not tok.startswith("-")) or tok in _SIBLING_GIT_BRANCH_SAFE_FLAGS
                    for tok in subargs[1:]
                )
            return False
        return False

    return prog in _SIBLING_READONLY_PROGS


def _find_referenced_sibling_repo(cmd: str) -> str | None:
    lowered = cmd.lower()
    for repo in PROTECTED_SIBLING_REPOS:
        if repo.lower() in lowered:
            return repo
    return None


def evaluate(hook_input: dict[str, Any]) -> tuple[str, str | None]:
    tool_call = hook_input.get("toolCall")
    if not isinstance(tool_call, dict):
        return ("allow", None)

    if tool_call.get("name") != "run_command":
        return ("allow", None)

    args = tool_call.get("args")
    if not isinstance(args, dict):
        return ("allow", None)

    cmd = args.get("CommandLine")
    if not isinstance(cmd, str) or not cmd.strip():
        return ("allow", None)

    if "\x00" in cmd:
        return ("deny", "Shell guard rejected NUL byte in command.")

    banned_reason = _check_banned_commands(cmd)
    if banned_reason is not None:
        return ("deny", f"Shell guard blocked command: {banned_reason}.")

    sibling_repo = _find_referenced_sibling_repo(cmd)
    if sibling_repo is not None and not _is_allowed_sibling_readonly_command(cmd):
        return (
            "deny",
            f"Shell guard blocked potential mutation of sibling repo '{sibling_repo}'. "
            "Only single unchained read-only inspection commands are allowed.",
        )

    return ("allow", None)


def main() -> int:
    try:
        raw = sys.stdin.read()
        if "\x00" in raw:
            emit("deny", "Shell guard rejected NUL byte on stdin.")
            return 0
        try:
            data = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            emit("deny", "Shell guard received malformed JSON on stdin.")
            return 0

        if not isinstance(data, dict):
            emit("deny", "Shell guard expected a JSON object on stdin.")
            return 0

        decision, reason = evaluate(data)
        emit(decision, reason)
        return 0
    except Exception as exc:
        emit("deny", f"Shell guard failed closed on unexpected error: {type(exc).__name__}.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
