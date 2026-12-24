"""The citation lookup has a time limit of its own: skills/own/citation-lookup/scripts/lookup.py
runs the pinned lookup script and stops it at a deadline. Driven as the agent runs it, a command
in a workspace, with a fake script in place of the pinned one: no network."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import policy  # noqa: E402
import skillset  # noqa: E402

LOOKUP = skillset.OWN_DIR / "citation-lookup" / "scripts" / "lookup.py"
COMMAND = "python .claude/skills/citation-lookup/scripts/lookup.py"
STOPPED_CODE = 3

# What the pinned script does that matters here: one line per entry as it goes, a summary at the end.
QUICK = """\
import sys
print("OK   smith2020: verified")
print("args:", *sys.argv[1:])
print("\\n1 checked: 1 verified, 0 need attention")
sys.exit(1 if "--fail" in sys.argv else 0)
"""
HANGS = """\
import pathlib, sys, time
print("OK   smith2020: verified")
print("FAIL li2023: not-found")
time.sleep(float(sys.argv[2]))            # a lookup that never comes back
pathlib.Path(sys.argv[1]).with_suffix(".survived").write_text("still running")
print("OK   late2024: verified")
"""


@pytest.fixture
def workspace(tmp_path):
    """run(fake script, *args, seconds=...) -> the finished command, run in a workspace laid out
    like a review's: the lookup and the pinned script are two skills side by side."""
    skills = tmp_path / ".claude" / "skills"
    (skills / "citation-lookup" / "scripts").mkdir(parents=True)
    (skills / "citation-lookup" / "scripts" / "lookup.py").write_bytes(LOOKUP.read_bytes())
    pinned = skills / "kalaris-citation-verification" / "scripts"
    pinned.mkdir(parents=True)
    (tmp_path / "scratch").mkdir()
    (tmp_path / "scratch" / "refs.bib").write_text("@misc{smith2020}\n", encoding="utf-8")

    def run(fake, *args, seconds=None):
        if fake is not None:
            (pinned / "verify_citations.py").write_text(fake, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "REVIEW_CITATION_SECONDS"}
        if seconds is not None:
            env["REVIEW_CITATION_SECONDS"] = str(seconds)
        return subprocess.run([sys.executable, ".claude/skills/citation-lookup/scripts/lookup.py", *args],
                              cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    run.root = tmp_path
    return run


def test_a_lookup_that_ends_in_time_is_passed_through_as_it_is(workspace):
    done = workspace(QUICK, "scratch/refs.bib", "--json", "scratch/citations.json")
    assert done.returncode == 0
    assert done.stdout.splitlines() == ["OK   smith2020: verified",
                                        "args: scratch/refs.bib --json scratch/citations.json",
                                        "", "1 checked: 1 verified, 0 need attention"]
    assert workspace(QUICK, "scratch/refs.bib", "--fail").returncode == 1      # entries that need attention


def test_a_lookup_that_hangs_is_stopped_at_the_deadline_with_what_it_had(workspace):
    began = time.monotonic()
    done = workspace(HANGS, "scratch/refs.bib", "4", seconds=1.5)
    took = time.monotonic() - began
    assert done.returncode == STOPPED_CODE and took < 4
    lines = done.stdout.splitlines()
    assert lines[:2] == ["OK   smith2020: verified", "FAIL li2023: not-found"]
    assert lines[2] == "stopped after 1.5 s: the entries not listed above could not be checked"
    assert "do not run the lookup again" in lines[3] and "late2024" not in done.stdout
    time.sleep(max(0.0, 4.5 - (time.monotonic() - began)))       # past the moment it would have gone on
    assert not (workspace.root / "scratch" / "refs.survived").exists()     # it was stopped, not left behind


def test_a_stopped_lookup_says_that_no_report_file_was_written(workspace):
    done = workspace(HANGS, "scratch/refs.bib", "30", "--json", "scratch/citations.json", seconds=1)
    assert done.returncode == STOPPED_CODE and "scratch/citations.json was not written" in done.stdout


@pytest.mark.parametrize("setting, limit", [(None, 90), ("", 90), ("soon", 90), ("0", 90), ("-5", 90), ("nan", 90),
                                            ("45", 45), ("2.5", 2.5), ("600", 110), ("inf", 110)])
def test_the_deadline_is_the_setting_within_what_a_foreground_command_is_given(setting, limit, monkeypatch):
    """90 seconds without the setting; never more than 110, since Claude Code stops a foreground
    command at two minutes and that must not be the guard."""
    sys.path.insert(0, str(LOOKUP.parent))
    try:
        import lookup
    finally:
        sys.path.remove(str(LOOKUP.parent))
    if setting is None:
        monkeypatch.delenv("REVIEW_CITATION_SECONDS", raising=False)
    else:
        monkeypatch.setenv("REVIEW_CITATION_SECONDS", setting)
    assert lookup.deadline() == limit


def test_without_the_pinned_script_the_lookup_says_so(workspace):
    done = workspace(None, "scratch/refs.bib")
    assert done.returncode == 2 and "verify_citations.py" in done.stderr


def test_the_policy_sends_the_lookup_through_the_deadline(tmp_path):
    """The pinned script has no limit of its own, so it is run only by the lookup that has one."""
    assert policy.decide("Bash", {"command": f"{COMMAND} scratch/refs.bib --json scratch/citations.json"},
                         tmp_path) == (True, "")
    for direct in ("python .claude/skills/kalaris-citation-verification/scripts/verify_citations.py scratch/refs.bib",
                   "py .claude/skills/some-local-skill/scripts/verify_citations.py --doi 10.1/x"):
        allowed, reason = policy.decide("Bash", {"command": direct}, tmp_path)
        assert not allowed and COMMAND in reason
    assert not policy.decide("Bash", {"command": f"{COMMAND} scratch/refs.bib --annotate"}, tmp_path)[0]
    assert not policy.decide("Bash", {"command": f"{COMMAND} scratch/refs.bib", "run_in_background": True},
                             tmp_path)[0]


@pytest.mark.parametrize("task", ["review", "references"])
def test_in_a_real_workspace_the_lookup_finds_the_pinned_script(task, tmp_path):
    """The workspace of a task that checks citations holds both skills side by side. Run with
    no arguments, the pinned script only says what it needs: nothing is looked up."""
    import review
    paper = tmp_path / "p.tex"
    paper.write_text("\\documentclass{article}", encoding="utf-8")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    review.prepare_workspace(paper, workspace, task)
    done = subprocess.run([sys.executable, ".claude/skills/citation-lookup/scripts/lookup.py"],
                          cwd=workspace, capture_output=True, text=True, timeout=60)
    assert done.returncode == 2 and "give a .bib file or --doi" in done.stderr
