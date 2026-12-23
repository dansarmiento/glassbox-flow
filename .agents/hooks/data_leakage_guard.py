"""Antigravity PreToolUse data leakage guard for glassbox-flow.

Blocks writes and file-mutating shell commands containing macOS workstation home
paths (<macOS-home>/<user>), Databricks PATs (dapi...), RFC 6750 Bearer tokens,
JWT strings, or basic-auth URL credentials (scheme://user:pass@host).

Pure Python 3.12 stdlib; always exits 0 with camelCase JSON decision and fails closed
on malformed payloads, NUL bytes, or unexpected errors.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

_HOST_HOME_PREFIX: str = "/" + "Users" + "/"

LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "macOS host user path",
        re.compile(r"(?<![A-Za-z0-9])" + re.escape(_HOST_HOME_PREFIX) + r"[A-Za-z0-9._-]+"),
    ),
    ("Databricks PAT (dapi...)", re.compile(r"\bdapi[A-Fa-f0-9]{16,}\b")),
    (
        "Bearer authorization token",
        re.compile(r"\bbearer\s+[A-Za-z0-9._~+/=-]{16,}", re.IGNORECASE),
    ),
    (
        "JWT credential",
        re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
    ),
    (
        "basic-auth URL credential",
        re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]*://[^\s/@:'\"`]*:[^\s/@'\"`]+@[^\s/'\"`]+"),
    ),
)

SHELL_FILE_WRITE_RE: re.Pattern[str] = re.compile(
    r"(?:>>?"
    r"|(?:^|[;&|(\s])(?:tee|cp|mv|dd|install|rsync|patch|truncate)\s"
    r"|(?:^|[;&|(\s])cat\s+<<"
    r"|(?:^|[;&|(\s])sed\s+(?:-[A-Za-z]*i|--in-place)\b"
    r"|(?:^|[;&|(\s])perl\s+-[A-Za-z]*i"
    r"|\bwrite_text\s*\(|\bwrite_bytes\s*\(|\bopen\s*\()"
)


def emit(decision: str, reason: str | None = None) -> None:
    payload: dict[str, str] = {"decision": decision}
    if reason is not None:
        payload["reason"] = reason
    sys.stdout.write(json.dumps(payload) + "\n")


def _extract_written_texts(tool_name: str, args: dict[str, Any]) -> list[str]:
    texts: list[str] = []
    if tool_name == "write_file":
        content = args.get("Content")
        if isinstance(content, str):
            texts.append(content)
    elif tool_name == "edit_file":
        replacement = args.get("Replacement")
        if isinstance(replacement, str):
            texts.append(replacement)
        edits = args.get("Edits")
        if isinstance(edits, list):
            for item in edits:
                if isinstance(item, dict) and isinstance(item.get("Replacement"), str):
                    texts.append(item["Replacement"])
    return texts


def _find_leak(text: str) -> str | None:
    for label, pattern in LEAK_PATTERNS:
        if pattern.search(text):
            return label
    return None


def evaluate(hook_input: dict[str, Any]) -> tuple[str, str | None]:
    tool_call = hook_input.get("toolCall")
    if not isinstance(tool_call, dict):
        return ("allow", None)

    tool_name = tool_call.get("name")
    args = tool_call.get("args")
    if not isinstance(args, dict):
        return ("allow", None)

    if tool_name in {"write_file", "edit_file"}:
        for text in _extract_written_texts(tool_name, args):
            if "\x00" in text:
                return ("deny", "Data leakage guard rejected NUL byte in file content.")
            leak_label = _find_leak(text)
            if leak_label is not None:
                return (
                    "deny",
                    f"Data leakage guard blocked write containing {leak_label}.",
                )
        return ("allow", None)

    if tool_name == "run_command":
        cmd = args.get("CommandLine")
        if isinstance(cmd, str) and cmd.strip():
            if "\x00" in cmd:
                return ("deny", "Data leakage guard rejected NUL byte in command.")
            if SHELL_FILE_WRITE_RE.search(cmd):
                leak_label = _find_leak(cmd)
                if leak_label is not None:
                    return (
                        "deny",
                        "Data leakage guard blocked file-mutating shell command containing "
                        f"{leak_label}.",
                    )

    return ("allow", None)


def main() -> int:
    try:
        raw = sys.stdin.read()
        if "\x00" in raw:
            emit("deny", "Data leakage guard rejected NUL byte on stdin.")
            return 0
        try:
            data = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            emit("deny", "Data leakage guard received malformed JSON on stdin.")
            return 0

        if not isinstance(data, dict):
            emit("deny", "Data leakage guard expected a JSON object on stdin.")
            return 0

        decision, reason = evaluate(data)
        emit(decision, reason)
        return 0
    except Exception as exc:
        emit(
            "deny",
            f"Data leakage guard failed closed on unexpected error: {type(exc).__name__}.",
        )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
