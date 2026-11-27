"""PreToolUse safety guard for ArthNex AI.

Reads Antigravity PreToolUse JSON payload from stdin and writes a
single JSON decision object to stdout: {"decision": "allow"|"ask"|"deny", ...}.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SENSITIVE_FILE_PATTERNS = (
    r"(^|[\\/])\.env($|\.(?!example$))",
    r"\.(pem|key|p12|pfx|jks)$",
    r"(^|[\\/])(id_rsa|id_ed25519|credentials\.json|secrets\..*)$",
)

LIVE_TRADING_PATTERNS = (
    r"TRADING_MODE\s*=\s*['\"]?LIVE\b",
    r"['\"]trading_mode['\"]\s*:\s*['\"]LIVE['\"]",
)

DESTRUCTIVE_DENY_PATTERNS = (
    r"\bDROP\s+(DATABASE|SCHEMA|TABLE)\b",
    r"\bTRUNCATE\s+TABLE\b",
    r"rm\s+-rf\s+(/|~|\$HOME|%USERPROFILE%)\b",
    r"Remove-Item\b.*-Recurse.*\s+([A-Za-z]:\\|/|~)\s*$",
)

APPROVAL_REQUIRED_COMMAND_PATTERNS = (
    r"\balembic\b",
    r"\bgit\s+(push|reset\s+--hard|clean\s+-[fdx]+)\b",
    r"\bdocker(-compose|\s+compose)\b.*\b(down|rm|prune)\b",
    r"\b(rm\s+-r|Remove-Item\b.*-Recurse|del\s+/s)\b",
    r"\bpip\s+install\b",
    r"\bnpm\s+install\b",
)


def emit(decision: str, reason: str = "") -> None:
    payload: dict[str, str] = {"decision": decision}
    if reason:
        payload["reason"] = reason
    sys.stdout.write(json.dumps(payload))
    sys.exit(0)


def check_command(command: str) -> None:
    if not command:
        emit("allow")

    for pat in LIVE_TRADING_PATTERNS:
        if re.search(pat, command, re.IGNORECASE):
            emit("deny", "Blocked: LIVE trading mode is prohibited in ArthNex AI MVP.")

    for pat in DESTRUCTIVE_DENY_PATTERNS:
        if re.search(pat, command, re.IGNORECASE):
            emit("deny", f"Blocked catastrophic command matching pattern: {pat}")

    for pat in APPROVAL_REQUIRED_COMMAND_PATTERNS:
        if re.search(pat, command, re.IGNORECASE):
            emit("ask", "Manual approval required for migration, package, or destructive/remote command.")

    emit("allow")


def check_file_mutation(args: dict) -> None:
    path_str = str(args.get("Path", "") or "")
    normalized = path_str.replace("\\", "/")

    for pat in SENSITIVE_FILE_PATTERNS:
        if re.search(pat, path_str, re.IGNORECASE):
            emit("ask", f"Manual approval required before editing sensitive file: {Path(normalized).name}")

    content = str(args.get("Content", "") or args.get("Replacement", "") or "")
    for pat in LIVE_TRADING_PATTERNS:
        if re.search(pat, content):
            emit("deny", "Blocked: cannot enable LIVE trading mode in workspace configuration.")

    emit("allow")


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except Exception:
        emit("ask", "Could not parse PreToolUse payload; requesting user confirmation.")

    tool_call = data.get("toolCall") or {}
    tool_name = str(tool_call.get("name", ""))
    args = tool_call.get("args") or {}

    if tool_name == "run_command":
        check_command(str(args.get("CommandLine", "")))
    elif tool_name in {"write_file", "edit_file"}:
        check_file_mutation(args)
    else:
        emit("allow")


if __name__ == "__main__":
    main()
