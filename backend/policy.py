"""Tool policy for a review run, and for a discussion reply (backend/discuss.py), which gets
the same rules and fewer tools.

The paper is untrusted input: text inside it may try to steer the agent (prompt injection). So
every argument of every tool call is treated as hostile. Each call passes through `decide()` via
a PreToolUse hook, and the rules hold whatever the model is told:

- A path is taken as the tool will take it, and nothing in it is expanded or repaired: a path
  with white space around it, a quote, `~`, `$`, `%`, a control or look-alike character, `..`, a
  drive-relative or UNC form, a Windows device name or a part that ends in a dot or a space is
  refused. What is left is resolved (links and junctions followed) and must lie inside the
  workspace; on Windows the comparison ignores case.
- Read, Glob and Grep only inside the workspace; a Glob pattern and a Grep file filter must be
  relative and without `..`.
- Write and Edit only under `scratch/`. Nothing under a `.claude` folder and no `CLAUDE.md`,
  `AGENTS.md`, `.mcp.json` or `settings*.json` can be written anywhere.
- Skill only for the skills the bot copied in for the task.
- Bash only to run a script the bot itself copied in: `python .claude/skills/<skill>/scripts/<x>.py`,
  one line, in the foreground, made of plain characters only (no quote, backslash, glob, `~`,
  `$`, `%`, `@` or shell operator). The script must be in the manifest taken when the workspace
  was built (`manifest`), and at each call every file under `.claude/skills/` must still have the
  content it had then, with no file added: a module planted next to a script cannot be imported,
  because it cannot be written and would be noticed if it were. The command is run with
  `-E -s -B` (no PYTHON* variables, no user site folder, no bytecode written).
- Every argument of a script is checked as a path inside the workspace; a file a script writes
  (`--fix`, `-o`, `--output`, `--json`) must be under `scratch/`; `--annotate` is never allowed.
- The online citation lookup only by the own skill's script, which has a deadline.
- WebSearch with a short query (citation checks); WebFetch and everything else denied, so the
  paper cannot be sent to an arbitrary URL.

`agent_env` gives the variables the agent's process is started with in place of the bot's own:
the chat and GitHub tokens are blanked there, so neither the agent nor a script sees them.
"""

from __future__ import annotations

import fnmatch
import hashlib
import os
import re
import unicodedata
from pathlib import Path
from typing import Collection, Mapping

# Tools the agent is given at all. Anything else is unavailable.
TOOLS = ["Read", "Glob", "Grep", "Write", "Edit", "Skill", "Bash", "WebSearch", "TodoWrite"]
# The permission mode every run asks for. With CLAUDE_CODE_SUBPROCESS_ENV_SCRUB set (agent_env),
# Claude Code starts in "default" whatever is asked and prints a warning when something else was
# asked ("dontAsk" before). Declaring allowed tools does not change that (tried with the bundled
# Claude Code 2.1.357). In this mode, with no can_use_tool callback, a call that needs permission
# and has none is refused at once: nobody is asked and nothing waits.
PERMISSION_MODE = "default"
# Tools approved before the hook is asked: none. The hook's "allow" is what lets a call run and
# its "deny" what stops one; with a tool listed here, a call the hook failed to answer would run.
# (The SDK adds Skill(<name>) for the skills given by name; the hook still decides each call.)
PRE_APPROVED: list[str] = []

READ_TOOLS = {"Read": "file_path", "Glob": "path", "Grep": "path"}
WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path"}
# The argument that selects files by a glob, which is checked like a path that may hold wildcards.
PATTERNS = {"Glob": "pattern", "Grep": "glob"}

# Skill scripts that install packages or otherwise change this machine.
BLOCKED_SCRIPTS = {"ensure_publication_tooling.py"}
# Skill scripts with no limit on how long they run, and the own skill's script that does the same
# work with a deadline (skills/own/citation-lookup). The agent is sent there: a lookup that hangs
# on the network must not hold a task. No task loads the skill of verify_citations.py any more;
# the rule stays for a local extra that brings a copy.
LOOKUP = "python .claude/skills/citation-lookup/scripts/lookup.py"
BOUNDED_BY = {"verify_citations.py": LOOKUP}

# How Python is started for a script: no PYTHON* variables (-E), no user site folder (-s), no
# bytecode written next to the script (-B). The script's own folder stays on the import path,
# since scripts import their neighbours (peer-review's _common.py); it is covered by the manifest.
ISOLATION = "-E -s -B"
_NAME = r"[A-Za-z0-9_.-]+"
_ARG = r"[A-Za-z0-9_./,=+-]+"
# One line only, plain characters only: a line break ends a command for the shell just as ";"
# does, and a quote or a backslash is removed by the shell after this check has looked at it.
_SCRIPT_CMD = re.compile(
    rf"^(?:python3?|py)(?:[ \t]+-E[ \t]+-s[ \t]+-B)?[ \t]+(?P<path>\.claude/skills/(?P<skill>{_NAME})/scripts/"
    rf"(?P<script>{_NAME}\.py))(?P<args>(?:[ \t]+{_ARG})*)\Z")
MAX_COMMAND_CHARS = 2000
MAX_PATH_CHARS = 1000
MAX_QUERY_CHARS = 400       # of a web search: room for a title and its authors, not for a page of the paper

ONLY_SCRIPTS = ("Bash may only run a bundled skill script, on one line: "
                "python .claude/skills/<skill>/scripts/<script>.py [args]. The command may hold letters, digits "
                "and . _ - / , = + only: no quotes, backslashes, wildcards, ~, $, %, @ or shell operators. "
                "A file whose name has other characters: write a copy under scratch/ with a plain name first.")
# Flags that make a skill script rewrite the file it was given: never allowed.
REWRITE_FLAGS = ("--annotate",)
# Flags whose value is a file the script writes: allowed only under scratch/.
OUTPUT_FLAGS = ("--fix", "--output", "--json")
WRITES = ("A skill script may write only under scratch/ (--fix, -o, --output, --json <path>). "
          "Put a switch such as --json after the file the script reads.")
INSIDE = "Only files inside the review workspace may be accessed"
SCRATCH_ONLY = ("Files may be written only under ./scratch/, and never a .claude folder, CLAUDE.md, AGENTS.md, "
                ".mcp.json or a settings file.")
FOREGROUND = ("Run the script in the foreground: the same command without run_in_background, and wait for "
              "it to end. If it stops early, report what it could not check; do not run it again.")

# Never written by the agent, wherever they are: Claude Code reads them as instructions or settings.
PROTECTED_FOLDERS = {".claude"}
PROTECTED_FILES = ("claude.md", "claude.local.md", "agents.md", ".mcp.json", "settings*.json", ".claude.json")

# Characters that look like a path separator, a dot, a colon, "~", "%" or "$" and are none.
_LOOKALIKES = frozenset("\u2215\u2044\uff0f\u29f8\u2571\u2afd\u3033\uff3c\u2216\ufe68\u29f5\u29f9"
                        "\u2024\u2025\u2026\uff0e\u3002\uff61\ufe52\u00b7\u0589\u06d4\u2e33\u0701\u0702\ua4f8"
                        "\uff1a\ua789\u02d0\u2236\ufe55\uff5e\u02dc\u223c\u2053\uff05\ufe6a\u066a\uff04\ufe69\uff20")
_NEVER_IN_A_PATH = frozenset("~$%`\"*?<>|")
_NEVER_IN_A_PATTERN = frozenset("~$%`\"<>|\\'")
_DEVICE = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[0-9\u00b9\u00b2\u00b3]|LPT[0-9\u00b9\u00b2\u00b3]|CONIN\$|CONOUT\$)$",
                     re.IGNORECASE)


def manifest(workspace: Path) -> dict[str, str]:
    """Every file under the workspace's .claude/skills/, as path -> sha256 of its content. Taken
    once, when the workspace has been built, and handed to `make_hook`: it is what "a script the
    bot itself copied in" means. Kept in memory, where the agent cannot reach it."""
    root = workspace / ".claude" / "skills"
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()} if root.is_dir() else {}


def _odd_character(text: str) -> bool:
    """True if text holds a character no path, pattern or query needs and a check could misread:
    a control or format character, a line or paragraph separator, a space other than " ", or a
    look-alike of a path's own punctuation."""
    for c in text:
        if c in _LOOKALIKES:
            return True
        category = unicodedata.category(c)
        if category in ("Cc", "Cf", "Cs", "Co", "Zl", "Zp") or (category == "Zs" and c != " "):
            return True
    return False


def plain_name(name: str) -> str:
    """name (of one file or folder) as `real_path` accepts it: unchanged when it already does, else
    with every character it refuses replaced by "_". For what the bot itself copies into a
    workspace: a requester's file may have any name, and the agent must be able to open it."""
    plain = "".join("_" if c in _NEVER_IN_A_PATH or c in ":/\\" or _odd_character(c) else c for c in name)
    if plain.endswith((".", " ", "'")):
        plain = plain.rstrip(". '") + "_"
    return f"_{plain}" if _DEVICE.match(plain.split(".")[0].strip()) else plain


def real_path(value: object, root: Path) -> tuple[Path | None, str]:
    """The real path a tool would open for this argument, or None and why it is refused. Nothing
    is expanded or repaired: what would need it is refused (see the module's first rule). The
    path returned has links and junctions resolved and lies inside root."""
    if not isinstance(value, str) or not value:
        return None, "a path must be text"
    if len(value) > MAX_PATH_CHARS:
        return None, "the path is too long"
    if value != value.strip() or value[0] == "'" or value[-1] == "'":
        return None, "the path has white space or a quote around it"
    if _odd_character(value) or _NEVER_IN_A_PATH & set(value):
        return None, "the path holds a character that is not allowed (~ $ % ` \" * ? < > |, a control or look-alike character)"
    v = value.replace("\\", "/")
    if v.startswith("//"):
        return None, "network and device paths are not allowed"
    drive = bool(re.match(r"^[A-Za-z]:", v))
    if drive and v[2:3] != "/":
        return None, "a drive-relative path is not allowed"
    if ":" in v[2 if drive else 0:]:
        return None, "a colon is not allowed in a path"
    if v.startswith("/") and os.name == "nt":
        return None, "give the path relative to the workspace"
    for part in v.split("/")[1 if drive else 0:]:
        if part in ("", "."):
            continue
        if part == "..":
            return None, "'..' is not allowed in a path"
        if part.endswith((".", " ")):
            return None, "a part of the path ends in a dot or a space"
        if _DEVICE.match(part.split(".")[0].strip()):
            return None, "a device name is not a file"
    try:
        base = root.resolve()
        real = (Path(v) if drive or v.startswith("/") else base / v).resolve()
    except (OSError, ValueError, RuntimeError):
        return None, "the path cannot be resolved"
    if not Path(os.path.normcase(real)).is_relative_to(os.path.normcase(base)):
        return None, "it is outside the workspace"
    return real, ""


def _may_write(real: Path, root: Path) -> bool:
    """True for a file strictly below scratch/ that is none of the files Claude Code reads as
    instructions or settings."""
    parts = [part.lower() for part in Path(os.path.normcase(real)).relative_to(os.path.normcase(root.resolve())).parts]
    if len(parts) < 2 or parts[0] != "scratch":
        return False
    if PROTECTED_FOLDERS & set(parts):
        return False
    return not any(fnmatch.fnmatchcase(parts[-1], name) for name in PROTECTED_FILES)


def _pattern_problem(value: object) -> str:
    """Why a glob pattern is refused, "" when it may be used: it has to be relative to the
    folder that is searched, which `real_path` has confined."""
    if not isinstance(value, str) or not value or len(value) > MAX_PATH_CHARS:
        return "a pattern must be text of a sensible length"
    if value != value.strip() or _odd_character(value) or _NEVER_IN_A_PATTERN & set(value):
        return "the pattern holds a character that is not allowed"
    if value.startswith("/") or ":" in value or ".." in value:
        return "a pattern must be relative to the workspace, without '..'"
    return ""


def _is(flag: str, names: tuple[str, ...]) -> bool:
    """True if flag is one of names or a shortened form that argparse would accept for it."""
    return len(flag) > 2 and any(name.startswith(flag) for name in names)


def _args_ok(args: list[str], root: Path) -> tuple[bool, str]:
    """Check every argument of a script: each value is confined like a path, whether or not it
    names a file; a script may not rewrite its input, and a file it writes goes under scratch/."""
    for i, arg in enumerate(args):
        output = False
        if arg.startswith("--"):
            flag, eq, value = arg.partition("=")
            if _is(flag, REWRITE_FLAGS):
                return False, "--annotate rewrites the file it is given and is not allowed here."
            output = _is(flag, OUTPUT_FLAGS)
            if output and not eq:         # the value, if any, is the next argument; a bare switch has none
                value = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else ""
        elif arg.startswith("-"):
            value = arg[2:].lstrip("=")   # glued to a short flag: -oscratch/x, -m/abs/path
            output = arg.startswith("-o")
            if output and not value:
                value = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else ""
        else:
            value = arg
        if not value:
            continue
        real, why = real_path(value, root)
        for piece in re.split(r"[=,]", value):       # a list, or a second "=": each piece on its own too
            if real is not None and piece and piece != value:
                why = real_path(piece, root)[1]
                real = real if not why else None
        if real is None:
            return False, f"Script arguments must be relative paths inside the workspace ({why})."
        if output and not _may_write(real, root):
            return False, WRITES
    return True, ""


def _bash_ok(command: object, root: Path, scripts: Mapping[str, str] | None) -> tuple[bool, str]:
    if not isinstance(command, str) or len(command) > MAX_COMMAND_CHARS:
        return False, ONLY_SCRIPTS
    m = _SCRIPT_CMD.match(command.strip(" \t"))
    if not m:
        return False, ONLY_SCRIPTS
    if m["script"] in BLOCKED_SCRIPTS:
        return False, f"{m['script']} installs software and is not allowed here."
    if m["script"] in BOUNDED_BY:
        return False, (f"{m['script']} has no time limit of its own. Run the lookup that has one, "
                       f"with the same arguments: {BOUNDED_BY[m['script']]} <args>. Run that once.")
    if not scripts or f"{m['skill']}/scripts/{m['script']}" not in scripts:
        return False, "That is not a script of a skill loaded for this task. " + ONLY_SCRIPTS
    if manifest(root) != dict(scripts):
        return False, ("A file under .claude/skills/ was added or changed since this run began, so no script "
                       "is run. Say in the result that the check could not run.")
    return _args_ok(m["args"].split(), root)


def isolated(command: str) -> str:
    """An allowed script command as it is run: with the isolation flags, once."""
    m = _SCRIPT_CMD.match(command.strip(" \t"))
    if not m:
        return command
    start = command.strip(" \t").split()[0]
    return f"{start} {ISOLATION} {m['path']}{m['args']}"


def decide(tool_name: str, tool_input: dict, workspace: Path, scripts: Mapping[str, str] | None = None,
           skills: Collection[str] = ()) -> tuple[bool, str]:
    """Return (allowed, reason). scripts: the `manifest` taken when the workspace was built; with
    none, no command runs. skills: the names of the skills loaded for the task; `Skill` may name
    no other."""
    if not isinstance(tool_input, dict):
        return False, "The tool's input is not understood."
    if tool_name == "TodoWrite":
        return True, ""
    if tool_name == "WebSearch":
        query = tool_input.get("query")
        if not isinstance(query, str) or not query.strip() or len(query) > MAX_QUERY_CHARS or _odd_character(query):
            return False, (f"A web search takes one line of at most {MAX_QUERY_CHARS} characters: the title, "
                           "authors or DOI of a cited work, never text of the paper.")
        return True, ""
    if tool_name == "Skill":
        if isinstance(tool_input.get("skill"), str) and tool_input["skill"] in skills:
            return True, ""
        return False, "Only the skills loaded for this task may be used: " + (", ".join(sorted(skills)) or "none") + "."
    if tool_name in READ_TOOLS or tool_name in WRITE_TOOLS:
        key = READ_TOOLS.get(tool_name) or WRITE_TOOLS[tool_name]
        target = tool_input.get(key)
        if target is None and tool_name in PATTERNS:
            target = "."                    # a search with no folder named searches the workspace
        real, why = real_path(target, workspace)
        if real is None:
            return False, f"{INSIDE}: {why}."
        if tool_name in WRITE_TOOLS and not _may_write(real, workspace):
            return False, SCRATCH_ONLY
        if tool_name in PATTERNS and (tool_name == "Glob" or tool_input.get(PATTERNS[tool_name]) is not None):
            why = _pattern_problem(tool_input.get(PATTERNS[tool_name]))
            if why:
                return False, f"{INSIDE}: {why}."
        return True, ""
    if tool_name == "Bash":
        if tool_input.get("run_in_background"):
            return False, FOREGROUND
        return _bash_ok(tool_input.get("command", ""), workspace, scripts)
    return False, f"{tool_name} is not allowed in a review run."


# Variables of the bot that the agent's process and the scripts it starts have no use for.
_SECRET = re.compile(r"TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|PRIVATE|WEBHOOK|COOKIE|API_?KEY|_KEY$|_PAT$"
                     r"|^(?:DISCORD|SLACK|TEAMS|MICROSOFT_APP|BOT|GITHUB|GH|ZALO)_", re.IGNORECASE)
# What the agent signs in with. An API key or a cloud provider's credentials, when the owner uses
# them; with Claude Code's own login nothing is in the environment at all.
_SIGN_IN = re.compile(r"^(?:ANTHROPIC|CLAUDE)_", re.IGNORECASE)
_CLOUD = {"CLAUDE_CODE_USE_BEDROCK": re.compile(r"^AWS_", re.IGNORECASE),
          "CLAUDE_CODE_USE_VERTEX": re.compile(r"^(?:GOOGLE|GCLOUD|CLOUDSDK|VERTEX)_", re.IGNORECASE)}
# Set for every run: a script takes no module from PYTHONPATH or the user site folder and leaves
# no bytecode behind, also if the isolation flags were not applied; and Claude Code is asked to
# keep its own sign-in out of the commands it starts.
_FIXED_ENV = {"PYTHONPATH": "", "PYTHONSTARTUP": "", "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
              "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "1"}


def agent_env(environ: Mapping[str, str]) -> dict[str, str]:
    """The variables to start the agent's process with on top of the bot's own environment (the
    SDK merges them over it and cannot leave one out, so a secret is set to nothing). Blanked:
    every variable whose name looks like a secret or belongs to a chat platform or GitHub, except
    the ones the agent signs in with (ANTHROPIC_*, CLAUDE_*, and the cloud provider's when
    CLAUDE_CODE_USE_BEDROCK or CLAUDE_CODE_USE_VERTEX is set)."""
    keep = [_SIGN_IN] + [names for switch, names in _CLOUD.items() if environ.get(switch)]
    blank = {name: "" for name in environ
             if _SECRET.search(name) and not any(k.search(name) for k in keep)}
    return {**blank, **_FIXED_ENV}


WRAP_UP = ("Reading limit reached for this run. Don't call more tools: write your final message now "
           "from what you have read, and say in it which parts you did not get to.")


def make_hook(workspace: Path, max_tool_calls: int | None = None, tools: Collection[str] | None = None,
              scripts: Mapping[str, str] | None = None, skills: Collection[str] = ()):
    """The PreToolUse hook of a run in this workspace. tools: the only tools this run may use,
    for a run that gets fewer than a review (a discussion reply: no web, no skills, no writing).
    scripts, skills: as for `decide`. A call the policy cannot read is denied, never let through."""
    calls = 0

    async def pre_tool_use(hook_input, tool_use_id, context):
        nonlocal calls
        calls += 1
        updated = None
        try:
            name, tool_input = hook_input["tool_name"], hook_input.get("tool_input") or {}
            if tools is not None and name not in tools:
                allowed, reason = False, f"{name} is not allowed in this run."
            elif max_tool_calls is not None and calls > max_tool_calls and name != "TodoWrite":
                allowed, reason = False, WRAP_UP
            else:
                allowed, reason = decide(name, tool_input, workspace, scripts, skills)
            if allowed and name == "Bash":
                updated = {**tool_input, "command": isolated(tool_input["command"])}
        except Exception as e:      # the policy itself failed on this input: that is a refusal
            allowed, reason, updated = False, f"The call could not be checked ({type(e).__name__}).", None
        output = {"hookEventName": "PreToolUse",
                  "permissionDecision": "allow" if allowed else "deny",
                  "permissionDecisionReason": reason or "allowed by review policy"}
        if updated is not None:
            output["updatedInput"] = updated
        return {"hookSpecificOutput": output}
    return pre_tool_use
