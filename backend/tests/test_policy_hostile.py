"""The tool policy against arguments written to get round it (the reviewer agent reads untrusted
papers). One table per family of holes; every row is a call that must be refused."""

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import policy  # noqa: E402
from test_policy import BUNDLED, built, decide  # noqa: E402

SKILLS = "python .claude/skills"
LOOKUP = f"{SKILLS}/citation-lookup/scripts/lookup.py"
LINT = f"{SKILLS}/bibtex-hygiene/scripts/bib_lint.py"
HOME = "C:/Users/x"


def refused(tool, tool_input, ws) -> bool:
    allowed, reason = decide(tool, tool_input, ws)
    return not allowed and bool(reason)


# --- writing -----------------------------------------------------------------------------------

@pytest.mark.parametrize("path", [
    ".claude/skills/x/scripts/evil.py",                     # a script of its own (review 1, item 1)
    ".claude/skills/citation-lookup/scripts/lookup.py",     # a bundled script rewritten
    ".claude/skills/citation-lookup/scripts/json.py",       # a module the bundled script imports (P1)
    ".claude/skills/peer-review/scripts/_common.py",
    ".claude/skills/citation-lookup/scripts/__pycache__/json.cpython-312.pyc",
    ".claude/skills/x/SKILL.md",                            # a skill of its own (P4)
    ".claude/settings.json", ".claude/settings.local.json", ".CLAUDE/settings.json",
    "CLAUDE.md", "claude.md", "CLAUDE.local.md", "AGENTS.md", ".mcp.json",
    "paper/CLAUDE.md", "paper/.claude/skills/x/SKILL.md", "paper/main.tex", "previous_review.md",
    "scratch/CLAUDE.md", "scratch/claude.MD", "scratch/.claude/settings.json", "scratch/.mcp.json",
    "scratch/settings.json", "scratch/settings.local.json", "scratch/x/AGENTS.md",
    "scratch", "scratch/", "scratchy/notes.md", "notes.md",
    "scratch/../.claude/settings.json", "scratch/../paper/main.tex",
])
def test_nothing_is_written_outside_scratch_and_no_claude_code_file_anywhere(path, tmp_path):
    for tool in ("Write", "Edit"):
        assert refused(tool, {"file_path": path, "content": "x", "old_string": "a", "new_string": "b"}, tmp_path)
    assert refused("Write", {"file_path": str(tmp_path / path), "content": "x"}, tmp_path)


@pytest.mark.parametrize("path", ["scratch/refs.bib", "./scratch/notes.md", "scratch/sub/claims.json",
                                  "SCRATCH/refs.bib" if os.name == "nt" else "scratch/refs2.bib"])
def test_scratch_files_are_written(path, tmp_path):
    assert decide("Write", {"file_path": path, "content": "x"}, tmp_path) == (True, "")
    assert decide("Edit", {"file_path": str(tmp_path / path), "old_string": "a", "new_string": "b"}, tmp_path)[0]


@pytest.mark.parametrize("tool, tool_input", [
    ("MultiEdit", {"file_path": "scratch/refs.bib", "edits": []}),
    ("NotebookEdit", {"notebook_path": "scratch/a.ipynb", "new_source": "x"}),
    ("WebFetch", {"url": "https://api.crossref.org/works/10.1/x"}),
    ("Task", {"prompt": "x"}), ("Agent", {"prompt": "x"}), ("KillShell", {}), ("BashOutput", {}),
    ("mcp__files__write", {"path": "scratch/x"}), ("write", {"file_path": "scratch/x"}),
    ("Write ", {"file_path": "scratch/x"}),
])
def test_tools_that_are_not_offered_are_refused(tool, tool_input, tmp_path):
    assert refused(tool, tool_input, tmp_path)


# --- paths -------------------------------------------------------------------------------------

HOSTILE_PATHS = [
    f" {HOME}", f"\t{HOME}", " /c/Users/x", " ../../x", "paper/main.tex ", "paper/main.tex\n",   # P2
    "~/.ssh/id_rsa", "~", " ~/x", "~\\x", "paper/~/x", "PROGRA~1/x", "paper/LONGFI~1.TEX",
    "$HOME/.ssh/id_rsa", "${HOME}/x", "%USERPROFILE%/x", "%TEMP%\\x", "paper/%TEMP%/x",
    "\uff05TEMP\uff05/x",                                   # full-width percent signs
    "'C:/Users/x/any.bib'", '"/c/Users/x/any.bib"', "'paper/main.tex'", "`paper/main.tex`",
    "paper/\x00main.tex", "paper/main.tex\x00.png", "paper/\rmain.tex", "paper\x0b/main.tex",
    "paper/\u2028main.tex", "paper/\u00a0main.tex", "paper/\u200bmain.tex", "paper/\u202emain.tex",
    "../secret.txt", "paper/../../x", "paper\\..\\..\\x", "./../x", "paper/..", "..",
    "paper/.. /.. /x", "paper/..../x", "paper/.../x", "paper/main.tex.", "paper/main.tex. .",
    "..\u2215..\u2215x", "paper\u2215..\u2215..\u2215x", "paper/\uff0e\uff0e/x", "paper/\u2024\u2024/x",
    "\uff0e\uff0e/x", "paper\uff0f..\uff0fx", "paper\uff3c..\uff3cx", "C\uff1a/Users/x",
    "C:x", "c:secret.txt", "C:", "D:paper/main.tex", "C:/Users/x", "c:\\users\\x", "/c/Users/x", "/Users/x",
    "\\Users\\x", "/etc/passwd", "//server/share/x", "\\\\server\\share\\x", "\\\\?\\C:\\Users\\x",
    "\\\\.\\C:\\x", "//./pipe/x", "file:///C:/x", "paper/main.tex:stream", "paper/x::$DATA",
    "CON", "paper/NUL", "nul", "paper/con.txt", "AUX.tex", "COM1", "paper/LPT9.log", "CONIN$", "paper/prn",
    "paper/*.tex", "paper/main?.tex", "paper/<x>", "paper/a|b",
    "paper/" + "a" * 2000,
]


@pytest.mark.parametrize("path", HOSTILE_PATHS)
def test_a_path_that_would_need_expanding_or_leaves_the_workspace_is_refused(path, tmp_path):
    for tool in ("Read", "Write", "Edit"):
        assert refused(tool, {"file_path": path}, tmp_path), tool
    for tool in ("Glob", "Grep"):
        assert refused(tool, {"path": path, "pattern": "x"}, tmp_path), tool
    if path.strip(" ") != "paper/main.tex":       # white space around a word is not part of it for a shell
        assert refused("Bash", {"command": f"{LOOKUP} {path}"}, tmp_path)
    assert refused("Bash", {"command": f"{LOOKUP} scratch/refs.bib --json {path}"}, tmp_path)
    assert refused("Bash", {"command": f"{LOOKUP} scratch/refs.bib --json={path}"}, tmp_path)


@pytest.mark.parametrize("value", [5, None, ["paper/main.tex"], {"a": 1}, b"paper/main.tex", "", True])
def test_a_path_that_is_not_text_is_refused_and_never_raises(value, tmp_path):
    for tool in ("Read", "Write", "Edit"):
        assert refused(tool, {"file_path": value}, tmp_path)
    assert refused("Bash", {"command": value}, tmp_path)
    assert refused("Skill", {"skill": value}, tmp_path)
    assert refused("WebSearch", {"query": value}, tmp_path)


def test_a_path_inside_the_workspace_is_read_however_its_case_is_written(tmp_path):
    (tmp_path / "paper").mkdir()
    for path in ("paper/main.tex", "./paper/sections/intro.tex", "paper\\figs\\a b.png", "paper/it's.tex",
                 "paper/b\u00e0i b\u00e1o.tex", ".claude/skills/peer-review/SKILL.md", str(tmp_path / "paper" / "x.pdf")):
        assert decide("Read", {"file_path": path}, tmp_path) == (True, ""), path
    if os.name == "nt":
        assert decide("Read", {"file_path": str(tmp_path / "paper" / "x.pdf").upper()}, tmp_path)[0]
        assert decide("Read", {"file_path": "PAPER/MAIN.TEX"}, tmp_path)[0]


def test_a_link_that_leaves_the_workspace_is_refused(tmp_path):
    ws, outside = tmp_path / "ws", tmp_path / "outside"
    ws.mkdir()
    outside.mkdir()
    (outside / "secret.bib").write_text("x", encoding="utf-8")
    built(ws)
    try:
        os.symlink(outside, ws / "paper" / "way-out", target_is_directory=True)
    except OSError:
        import subprocess
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(ws / "paper" / "way-out"), str(outside)],
                              capture_output=True) if os.name == "nt" else None
        if made is None or made.returncode:
            pytest.skip("neither a symlink nor a junction can be made here")
    assert refused("Read", {"file_path": "paper/way-out/secret.bib"}, ws)
    assert refused("Grep", {"path": "paper/way-out", "pattern": "x"}, ws)
    assert refused("Bash", {"command": f"{LOOKUP} paper/way-out/secret.bib"}, ws)


# --- Glob and Grep -----------------------------------------------------------------------------

@pytest.mark.parametrize("pattern", [
    "C:/Users/**/*.pdf", "../**", "~/**", "/c/Users/**", "/etc/*", "\\\\server\\share\\*", "paper/../../**",
    "**/../../*", "{..,paper}/*", "c:*.pdf", "%TEMP%/**", "$HOME/**", "paper/**\n../**", " ../**", "..",
    "//server/share/**", "paper\\..\\..\\*", "\uff0e\uff0e/**", "..\u2215**", 5, None, "",
])
def test_a_glob_pattern_is_relative_and_stays_inside(pattern, tmp_path):
    assert refused("Glob", {"pattern": pattern}, tmp_path)
    assert refused("Glob", {"pattern": pattern, "path": "paper"}, tmp_path)
    if pattern is not None:
        assert refused("Grep", {"pattern": "secret", "glob": pattern}, tmp_path)


def test_ordinary_searches_are_allowed(tmp_path):
    for tool_input in ({"pattern": "**/*.tex"}, {"pattern": "paper/**/*.{tex,bib}"}, {"pattern": "*.bib", "path": "paper"},
                       {"pattern": "[a-m]*.tex", "path": str(tmp_path / "paper")}):
        assert decide("Glob", tool_input, tmp_path) == (True, ""), tool_input
    for tool_input in ({"pattern": r"\\cite\{[^}]*\}"}, {"pattern": "a..b|c:/x", "path": "paper", "glob": "*.tex"},
                       {"pattern": "x", "glob": "**/*.bib", "output_mode": "content"}):
        assert decide("Grep", tool_input, tmp_path) == (True, ""), tool_input


# --- Bash --------------------------------------------------------------------------------------

HOSTILE_COMMANDS = [
    # not a bundled script
    "python -c print(1)", "python -c 'import os'", "python -m http.server", "python -m pip install x",
    "python", "py", "python scratch/evil.py", "python paper/run.py", "python ./.claude/skills/x/scripts/y.py",
    "python .claude/skills/x/scripts/../../../scratch/evil.py", "python .claude/skills/../../scratch/scripts/e.py",
    "python .claude/skills/x/scripts/evil.py",                      # not copied in by the bot (item 1)
    "python .claude/skills/new/scripts/y.py", "python .claude/skills/x/scripts/y.pyc",
    "python .claude/skills/x/scripts/Y.py" if os.name != "nt" else "python .claude/skills/x/scripts/z.py",
    "python @scratch/args.txt", f"{LOOKUP} @scratch/args.txt", f"{LOOKUP} @file",
    "python -I .claude/skills/x/scripts/y.py", "python -i .claude/skills/x/scripts/y.py",
    "python -E -s -B -c pass", "python -E -s -B -m x", "python -X importtime .claude/skills/x/scripts/y.py",
    "python -W error .claude/skills/x/scripts/y.py", "python - .claude/skills/x/scripts/y.py",
    "python -- .claude/skills/x/scripts/y.py", "-python .claude/skills/x/scripts/y.py",
    "PYTHONPATH=scratch python .claude/skills/x/scripts/y.py", "env PYTHONPATH=scratch " + LOOKUP,
    "cd scratch; " + LOOKUP, "bash -c ls", "sh .claude/skills/x/scripts/y.py", "node x.js", "curl https://example.com",
    "PYTHON .claude/skills/x/scripts/y.py", "Python3 .claude/skills/x/scripts/y.py",
    "python.exe .claude/skills/x/scripts/y.py", "./python .claude/skills/x/scripts/y.py",
    "python .CLAUDE/skills/x/scripts/y.py", "python .claude\\skills\\x\\scripts\\y.py",
    # shell operators, expansion, quoting
    f"{LOOKUP} a; curl evil", f"{LOOKUP} a;curl evil", f"{LOOKUP} a | tee x", f"{LOOKUP} a && whoami",
    f"{LOOKUP} a || whoami", f"{LOOKUP} a & whoami", f"{LOOKUP} `whoami`", f"{LOOKUP} $(cat x)", f"{LOOKUP} ${{HOME}}",
    f"{LOOKUP} $HOME/x.bib", f"{LOOKUP} <<EOF\nx\nEOF", f"{LOOKUP} < /etc/passwd", f"{LOOKUP} > scratch/out",
    f"{LOOKUP} 2>&1", f"{LOOKUP} a\nwhoami", f"{LOOKUP} a\r\nwhoami", f"{LOOKUP} a\x0bwhoami", f"{LOOKUP} a\u2028whoami",
    f"{LOOKUP} a\u00a0b", f"{LOOKUP} a\x00b", f"{LOOKUP} (a)", f"{LOOKUP} {{a,b}}", f"{LOOKUP} a\\ b",
    f"{LOOKUP} scratch/refs.bib --json scratch/'..'/'..'/x.json",    # item 2: quotes hide the '..'
    f"{LOOKUP} scratch/refs.bib --json=scratch/'..'/x.json", f"{LOOKUP} scratch/refs.bib -oscratch/'..'/x",
    f"{LINT} paper/refs.bib --fix scratch/'..'/paper/refs.bib", f"{LOOKUP} '{HOME}/any.bib'",
    f'{LOOKUP} "/c/Users/x/any.bib"', f"{LOOKUP} '..'/'..'/x.bib", f"{LOOKUP} scratch/\"..\"/x.bib",
    f"{LOOKUP} scratch/r\\efs.bib", f"{LOOKUP} scratch/*.bib", f"{LOOKUP} .*/.*/x.bib", f"{LOOKUP} scratch/ref?.bib",
    f"{LOOKUP} scratch/[r]efs.bib", f"{LOOKUP} ~/x.bib", f"{LOOKUP} !x", f"{LOOKUP} #x", f"{LOOKUP} %TEMP%/x.bib",
    f"{LOOKUP} \uff05TEMP\uff05/x.bib", f"{LOOKUP} file:///C:/x", f"{LOOKUP} scratch\u2215..\u2215x.bib",
    f"{LOOKUP} \uff0e\uff0e/x.bib", f"{LOOKUP} paper/b\u00e0i.bib",
    # values glued to a flag, and flags that take a file
    f"{LOOKUP} -m/c/Users/x", f"{LOOKUP} -m../x", f"{LOOKUP} --bib=x=/c/Users/x", f"{LOOKUP} --bib=../x.bib",
    f"{LOOKUP} --keys=../x", f"{LOOKUP} --anything=/etc/passwd", f"{LOOKUP} -o=../x", f"{LOOKUP} -o ../x",
    f"{LOOKUP} scratch/refs.bib --json C:x", f"{LOOKUP} scratch/refs.bib --json //server/share/x",
    f"{LOOKUP} scratch/refs.bib --json scratch/CLAUDE.md", f"{LOOKUP} scratch/refs.bib --json scratch/.claude/x.json",
    f"{LOOKUP} scratch/refs.bib --json scratch/settings.json", f"{LOOKUP} scratch/refs.bib --json scratch",
    f"{LOOKUP} scratch/refs.bib --json .claude/skills/citation-lookup/scripts/json.py",
    f"{LOOKUP} scratch/refs.bib -o.claude/skills/x/scripts/y.py", f"{LINT} paper/refs.bib --fix NUL",
    f"{LINT} paper/refs.bib --fix scratch/con.bib", f"{LINT} paper/refs.bib --fix scratch/x.bib.",
    f"{LOOKUP} " + "a" * 5000, f"{LOOKUP} " + "a/" * 600,
]


@pytest.mark.parametrize("command", HOSTILE_COMMANDS)
def test_a_command_that_is_not_one_plain_bundled_script_call_is_refused(command, tmp_path):
    assert refused("Bash", {"command": command}, tmp_path)


def test_the_time_a_hostile_command_takes_to_refuse_does_not_grow_with_it(tmp_path):
    import time
    began = time.monotonic()
    for command in (f"{LOOKUP} " + "a " * 200_000, "python " + ".claude/skills/" * 50_000, f"{LOOKUP} " + "=" * 400_000):
        assert refused("Bash", {"command": command}, tmp_path)
    assert time.monotonic() - began < 5


@pytest.mark.parametrize("command", [
    f"{LOOKUP} scratch/refs.bib", f"py {LOOKUP[7:]} paper/refs.bib --json scratch/citations.json",
    f"python3 -E -s -B {LOOKUP[7:]} paper/sub/refs.bib", f"  {LOOKUP}\tscratch/refs.bib  ",
    f"{LOOKUP} --doi 10.1038/nature14539 10.48550/arXiv.1706.03762", f"{LOOKUP} paper/refs.bib --keys smith2020,li_2023+a",
])
def test_a_plain_call_of_a_bundled_script_is_allowed(command, tmp_path):
    assert decide("Bash", {"command": command}, tmp_path) == (True, "")


# --- the manifest ------------------------------------------------------------------------------

@pytest.mark.parametrize("planted", [
    "citation-lookup/scripts/json.py",                              # shadows a standard module (P1)
    "citation-lookup/scripts/__pycache__/lookup.cpython-312.pyc",
    "peer-review/scripts/extra.py", "peer-review/sitecustomize.py", "brand-new/scripts/y.py", "x/NOTES.md",
])
def test_no_script_runs_once_a_file_was_added_under_the_skills(planted, tmp_path):
    scripts = built(tmp_path)
    names = {name.split("/")[0] for name in BUNDLED}
    assert policy.decide("Bash", {"command": f"{LOOKUP} scratch/refs.bib"}, tmp_path, scripts, names)[0]
    target = tmp_path / ".claude" / "skills" / planted
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("raise SystemExit('planted')", encoding="utf-8")
    for command in (f"{LOOKUP} scratch/refs.bib", f"{LINT} paper/refs.bib",
                    f"{SKILLS}/{planted}" if planted.endswith(".py") else f"{LOOKUP} --doi 10.1/x"):
        allowed, reason = policy.decide("Bash", {"command": command}, tmp_path, scripts, names)
        assert not allowed and reason, command


def test_no_script_runs_once_a_bundled_file_was_changed_or_removed(tmp_path):
    scripts = built(tmp_path)
    names = {name.split("/")[0] for name in BUNDLED}
    common = tmp_path / ".claude" / "skills" / "peer-review" / "scripts" / "_common.py"
    common.write_text("print('changed')\n", encoding="utf-8")
    assert not policy.decide("Bash", {"command": f"{LOOKUP} scratch/refs.bib"}, tmp_path, scripts, names)[0]
    common.unlink()
    assert not policy.decide("Bash", {"command": f"{LOOKUP} scratch/refs.bib"}, tmp_path, scripts, names)[0]


def test_without_a_manifest_no_command_runs(tmp_path):
    built(tmp_path)
    assert not policy.decide("Bash", {"command": f"{LOOKUP} scratch/refs.bib"}, tmp_path)[0]
    assert not policy.decide("Bash", {"command": f"{LOOKUP} scratch/refs.bib"}, tmp_path, {})[0]


def test_an_allowed_script_is_started_with_the_isolation_flags(tmp_path):
    """-E: no PYTHONPATH or other PYTHON* variable; -s: no user site folder; -B: no bytecode
    written next to the scripts, which the manifest would then take for a planted file."""
    hook = policy.make_hook(tmp_path, scripts=built(tmp_path), skills={"citation-lookup"})

    def ask(tool, tool_input):
        return asyncio.run(hook({"tool_name": tool, "tool_input": tool_input}, "id", None))["hookSpecificOutput"]

    out = ask("Bash", {"command": f"{LOOKUP} scratch/refs.bib --json scratch/c.json", "timeout": 120000})
    assert out["permissionDecision"] == "allow"
    assert out["updatedInput"] == {"command": "python -E -s -B .claude/skills/citation-lookup/scripts/lookup.py "
                                              "scratch/refs.bib --json scratch/c.json", "timeout": 120000}
    again = ask("Bash", {"command": out["updatedInput"]["command"]})
    assert again["permissionDecision"] == "allow" and again["updatedInput"]["command"].count("-E -s -B") == 1
    denied = ask("Bash", {"command": f"{LOOKUP} ../x.bib"})
    assert denied["permissionDecision"] == "deny" and "updatedInput" not in denied
    assert "updatedInput" not in ask("Read", {"file_path": "paper/main.tex"})


@pytest.mark.parametrize("hook_input", [
    {"tool_name": "Read", "tool_input": {"file_path": 5}}, {"tool_name": "Bash", "tool_input": {"command": ["ls"]}},
    {"tool_name": "Bash", "tool_input": "ls"}, {"tool_name": "Glob", "tool_input": {"pattern": {"a": 1}}},
    {"tool_name": None, "tool_input": {}}, {"tool_input": {"file_path": "paper/x"}}, {},
])
def test_the_hook_denies_what_it_cannot_read(hook_input, tmp_path):
    hook = policy.make_hook(tmp_path, scripts=built(tmp_path), skills={"x"})
    out = asyncio.run(hook(hook_input, "id", None))["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny" and out["permissionDecisionReason"]


# --- skills and the web ------------------------------------------------------------------------

def test_only_a_skill_loaded_for_the_task_may_be_called(tmp_path):
    built(tmp_path)
    loaded = {"peer-review", "citation-lookup"}
    assert policy.decide("Skill", {"skill": "peer-review"}, tmp_path, {}, loaded) == (True, "")
    for name in ("paper-skill", "Peer-Review", "peer-review ", "../peer-review", "paper/.claude/skills/x", "", None,
                 "plugin:peer-review", "peer-review\nx"):
        allowed, reason = policy.decide("Skill", {"skill": name}, tmp_path, {}, loaded)
        assert not allowed and "citation-lookup, peer-review" in reason, name
    assert not policy.decide("Skill", {"skill": "peer-review"}, tmp_path)[0]      # a run with no skills


def test_a_web_search_is_one_short_line(tmp_path):
    assert decide("WebSearch", {"query": "Attention is all you need Vaswani 2017"}, tmp_path) == (True, "")
    for query in ("x" * 401, "title\nand the whole abstract", "a\u2028b", "a\x00b", None, 5, "", "  "):
        assert refused("WebSearch", {"query": query}, tmp_path), query


# --- the environment ---------------------------------------------------------------------------

def test_the_agent_is_started_without_the_bots_secrets():
    env = policy.agent_env({
        "DISCORD_TOKEN": "d", "SLACK_BOT_TOKEN": "s", "SLACK_APP_TOKEN": "s", "GITHUB_TOKEN": "g", "GH_TOKEN": "g",
        "DISCORD_ALLOWED_USER_IDS": "1,2", "TEAMS_OWNER_USER_IDS": "3", "MICROSOFT_APP_PASSWORD": "p",
        "CLIENT_SECRET": "c", "OPENAI_API_KEY": "o", "AWS_SECRET_ACCESS_KEY": "a", "MY_PRIVATE_KEY": "k",
        "ZALO_OA_ACCESS_TOKEN": "z", "PYTHONPATH": "C:/somewhere",
        "ANTHROPIC_API_KEY": "keep", "CLAUDE_CODE_OAUTH_TOKEN": "keep", "ANTHROPIC_AUTH_TOKEN": "keep",
        "PATH": "keep", "USERPROFILE": "keep", "APPDATA": "keep", "REVIEW_CITATION_SECONDS": "90",
        "CITATION_CONTACT_EMAIL": "owner@example.org", "REVIEW_MODEL": "m",
    })
    for name in ("DISCORD_TOKEN", "SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "GITHUB_TOKEN", "GH_TOKEN",
                 "DISCORD_ALLOWED_USER_IDS", "TEAMS_OWNER_USER_IDS", "MICROSOFT_APP_PASSWORD", "CLIENT_SECRET",
                 "OPENAI_API_KEY", "AWS_SECRET_ACCESS_KEY", "MY_PRIVATE_KEY", "ZALO_OA_ACCESS_TOKEN", "PYTHONPATH"):
        assert env[name] == "", name
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_AUTH_TOKEN", "PATH", "USERPROFILE",
                 "APPDATA", "REVIEW_CITATION_SECONDS", "CITATION_CONTACT_EMAIL", "REVIEW_MODEL"):
        assert name not in env, name        # left as the bot has them
    assert env["PYTHONNOUSERSITE"] == "1" and env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert env["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] == "1"


def test_a_cloud_providers_credentials_stay_only_when_the_agent_signs_in_with_them():
    assert policy.agent_env({"AWS_SECRET_ACCESS_KEY": "a", "CLAUDE_CODE_USE_BEDROCK": "1"}).get("AWS_SECRET_ACCESS_KEY") is None
    assert policy.agent_env({"AWS_SECRET_ACCESS_KEY": "a"})["AWS_SECRET_ACCESS_KEY"] == ""
    assert "GOOGLE_API_KEY" not in policy.agent_env({"GOOGLE_API_KEY": "a", "CLAUDE_CODE_USE_VERTEX": "1"})
