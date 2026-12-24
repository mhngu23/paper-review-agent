"""Tool policy for a review run, and for a discussion reply (backend/discuss.py), which gets
the same rules and fewer tools.

The paper is untrusted input: text inside it may try to steer the agent
(prompt injection). Every tool call passes through `decide()` via a PreToolUse
hook, so the rules hold whatever the model is told:

- file tools only inside the review workspace;
- Bash only to run a bundled skill script, `python .claude/skills/<skill>/scripts/<x>.py`,
  with no shell operators, no absolute paths and no `..`, and only in the foreground: a command
  left running in the background ends after the result is written, and what the agent says
  about it then is not the result;
- the online citation lookup only by the own skill's script, which has a deadline;
- a skill script may not rewrite its input (`--annotate`), and a file it writes
  (`--fix`, `-o`, `--output`, `--json`) must be under `scratch/`;
- WebSearch allowed (citation checks); WebFetch and everything else denied,
  so the paper cannot be sent to an arbitrary URL.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePath, PurePosixPath
from typing import Collection

# Tools the agent is given at all. Anything else is unavailable.
TOOLS = ["Read", "Glob", "Grep", "Write", "Edit", "Skill", "Bash", "WebSearch", "TodoWrite"]

FILE_TOOLS = {"Read": "file_path", "Write": "file_path", "Edit": "file_path",
              "Glob": "path", "Grep": "path"}
ALWAYS_ALLOWED = {"Skill", "WebSearch", "TodoWrite"}

# Skill scripts that install packages or otherwise change this machine.
BLOCKED_SCRIPTS = {"ensure_publication_tooling.py"}
# Skill scripts with no limit on how long they run, and the own skill's script that does the same
# work with a deadline (skills/own/citation-lookup). The agent is sent there: a lookup that hangs
# on the network must not hold a task. No task loads the skill of verify_citations.py any more;
# the rule stays for a local extra that brings a copy.
LOOKUP = "python .claude/skills/citation-lookup/scripts/lookup.py"
BOUNDED_BY = {"verify_citations.py": LOOKUP}

_SCRIPT_CMD = re.compile(
    r"^(?:python3?|py)[ \t]+\.claude/skills/(?P<skill>[\w.-]+)/scripts/(?P<script>[\w.-]+\.py)"
    r"(?P<args>(?:[ \t]+[^\s;&|`$<>(){}\\]+)*)\Z"
)
# One line only: a line break ends a command for the shell just as ";" does, so the arguments are
# separated by spaces and tabs and nothing may follow them.


# Flags that make a skill script rewrite the file it was given: never allowed.
REWRITE_FLAGS = ("--annotate",)
# Flags whose value is a file the script writes: allowed only under scratch/.
OUTPUT_FLAGS = ("--fix", "--output", "--json")
WRITES = ("A skill script may write only under scratch/ (--fix, -o, --output, --json <path>). "
          "Put a switch such as --json after the file the script reads.")


def _is(flag: str, names: tuple[str, ...]) -> bool:
    """True if flag is one of names or a shortened form that argparse would accept for it."""
    return len(flag) > 2 and any(name.startswith(flag) for name in names)


def _under_scratch(value: str) -> bool:
    parts = PurePosixPath(value.replace("\\", "/")).parts
    return len(parts) > 1 and parts[0] == "scratch" and ".." not in parts


def _writes_ok(args: list[str]) -> tuple[bool, str]:
    """Refuse arguments that make a script rewrite its input or write outside scratch/."""
    for i, arg in enumerate(args):
        flag, eq, value = arg.partition("=")
        if flag.startswith("--"):
            if _is(flag, REWRITE_FLAGS):
                return False, "--annotate rewrites the file it is given and is not allowed here."
            if not _is(flag, OUTPUT_FLAGS):
                continue
        elif arg.startswith("-o"):
            value = arg[2:].lstrip("=")
            eq = eq or value
        else:
            continue
        if not eq:                # the value, if any, is the next argument; a bare switch has none
            value = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else ""
            if not value:
                continue
        if not _under_scratch(value):
            return False, WRITES
    return True, ""


FOREGROUND = ("Run the script in the foreground: the same command without run_in_background, and wait for "
              "it to end. If it stops early, report what it could not check; do not run it again.")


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
    if m["script"] in BOUNDED_BY:
        return False, (f"{m['script']} has no time limit of its own. Run the lookup that has one, "
                       f"with the same arguments: {BOUNDED_BY[m['script']]} <args>. Run that once.")
    for arg in m["args"].split():
        value = arg.split("=", 1)[-1]
        if ".." in PurePath(value).parts or re.match(r"^([A-Za-z]:|/|~)", value):
            return False, "Script arguments must be relative paths inside the workspace."
    return _writes_ok(m["args"].split())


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
        if tool_input.get("run_in_background"):
            return False, FOREGROUND
        return _bash_ok(tool_input.get("command", ""))
    return False, f"{tool_name} is not allowed in a review run."


WRAP_UP = ("Reading limit reached for this run. Don't call more tools: write your final message now "
           "from what you have read, and say in it which parts you did not get to.")


def make_hook(workspace: Path, max_tool_calls: int | None = None, tools: Collection[str] | None = None):
    """The PreToolUse hook of a run in this workspace. tools: the only tools this run may use,
    for a run that gets fewer than a review (a discussion reply: no web, no skills, no writing)."""
    calls = 0

    async def pre_tool_use(hook_input, tool_use_id, context):
        nonlocal calls
        calls += 1
        if tools is not None and hook_input["tool_name"] not in tools:
            allowed, reason = False, f"{hook_input['tool_name']} is not allowed in this run."
        elif max_tool_calls is not None and calls > max_tool_calls and hook_input["tool_name"] != "TodoWrite":
            allowed, reason = False, WRAP_UP
        else:
            allowed, reason = decide(hook_input["tool_name"], hook_input.get("tool_input") or {}, workspace)
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow" if allowed else "deny",
            "permissionDecisionReason": reason or "allowed by review policy",
        }}
    return pre_tool_use
