"""Tool policy for a review run.

The paper is untrusted input: text inside it may try to steer the agent
(prompt injection). Every tool call passes through `decide()` via a PreToolUse
hook, so the rules hold whatever the model is told:

- file tools only inside the review workspace;
- Bash only to run a bundled skill script, `python .claude/skills/<skill>/scripts/<x>.py`,
  with no shell operators, no absolute paths and no `..`;
- WebSearch allowed (citation checks); WebFetch and everything else denied,
  so the paper cannot be sent to an arbitrary URL.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePath

# Tools the agent is given at all. Anything else is unavailable.
TOOLS = ["Read", "Glob", "Grep", "Write", "Edit", "Skill", "Bash", "WebSearch", "TodoWrite"]

FILE_TOOLS = {"Read": "file_path", "Write": "file_path", "Edit": "file_path",
              "Glob": "path", "Grep": "path"}
ALWAYS_ALLOWED = {"Skill", "WebSearch", "TodoWrite"}

# Skill scripts that install packages or otherwise change this machine.
BLOCKED_SCRIPTS = {"ensure_publication_tooling.py"}

_SCRIPT_CMD = re.compile(
    r"^(?:python3?|py)\s+\.claude/skills/(?P<skill>[\w.-]+)/scripts/(?P<script>[\w.-]+\.py)"
    r"(?P<args>(?:\s+[^\s;&|`$<>(){}\\\n\r]+)*)\s*$"
)


def _inside(path_str: str, root: Path) -> bool:
    p = Path(path_str)
    if not p.is_absolute():
        if re.match(r"^[A-Za-z]:", path_str):   # a Windows drive path, whatever system this runs on
            return False
        p = root / p
    try:
        p.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _bash_ok(command: str) -> tuple[bool, str]:
    m = _SCRIPT_CMD.match(command.strip())
    if not m:
        return False, ("Bash may only run a bundled skill script: "
                       "python .claude/skills/<skill>/scripts/<script>.py [args], no shell operators.")
    if m["script"] in BLOCKED_SCRIPTS:
        return False, f"{m['script']} installs software and is not allowed here."
    for arg in m["args"].split():
        value = arg.split("=", 1)[-1]
        if ".." in PurePath(value).parts or re.match(r"^([A-Za-z]:|/|~)", value):
            return False, "Script arguments must be relative paths inside the workspace."
    return True, ""


def decide(tool_name: str, tool_input: dict, workspace: Path) -> tuple[bool, str]:
    """Return (allowed, reason)."""
    if tool_name in ALWAYS_ALLOWED:
        return True, ""
    if tool_name in FILE_TOOLS:
        target = tool_input.get(FILE_TOOLS[tool_name]) or "."
        if _inside(target, workspace):
            return True, ""
        return False, "Only files inside the review workspace may be accessed."
    if tool_name == "Bash":
        return _bash_ok(tool_input.get("command", ""))
    return False, f"{tool_name} is not allowed in a review run."


WRAP_UP = ("Reading limit reached for this review. Don't call more tools: write the final review now "
           "from what you have read, and say in it which parts you did not get to.")


def make_hook(workspace: Path, max_tool_calls: int | None = None):
    calls = 0

    async def pre_tool_use(hook_input, tool_use_id, context):
        nonlocal calls
        calls += 1
        if max_tool_calls is not None and calls > max_tool_calls and hook_input["tool_name"] != "TodoWrite":
            allowed, reason = False, WRAP_UP
        else:
            allowed, reason = decide(hook_input["tool_name"], hook_input.get("tool_input") or {}, workspace)
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow" if allowed else "deny",
            "permissionDecisionReason": reason or "allowed by review policy",
        }}
    return pre_tool_use
