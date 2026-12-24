"""The citation lookup has a time limit of its own: skills/own/citation-lookup/scripts/lookup.py
runs the pinned lookup script on one entry at a time, a few side by side, stops at a deadline and
prints one report in the list's order. Driven as the agent runs it, a command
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

# A stand-in for the pinned script: the same arguments, the same lines, no network. What it does
# for an entry is told by the entry's key: "slow2" takes 2 seconds, "fake..." is not found,
# "add..." is found with a DOI to add, "crash..." ends the script with a traceback, "silent..."
# ends it without a line, anything else is verified. What it starts and ends is noted under ran/.
FAKE = r"""
import argparse, json, os, pathlib, re, sys, time
def note(what):          # one file per note: several scripts run at once
    os.makedirs("ran", exist_ok=True)
    with open(os.path.join("ran", f"{time.time():.6f} {os.getpid()} {what.replace('/', '_')}"), "w"):
        pass
ap = argparse.ArgumentParser()
ap.add_argument("bib", nargs="?")
ap.add_argument("--doi", nargs="+", default=[])
ap.add_argument("--keys")
ap.add_argument("--json")
ap.add_argument("--delay", type=float, default=0.2)
a = ap.parse_args()
if not a.bib and not a.doi:
    ap.error("give a .bib file or --doi")
keys = list(a.doi)
if a.bib:
    listed = re.findall(r"@\w+\{([^,\s]+),", pathlib.Path(a.bib).read_text(encoding="utf-8"))
    wanted = set(a.keys.split(",")) if a.keys else None
    keys += [k for k in listed if wanted is None or k in wanted]
report = []
for k in keys:
    note(k)
    name = k.rsplit("/", 1)[-1]
    if name.startswith("slow"):
        time.sleep(float(name[4:].rstrip("abcd")))
        note(k + " ended")
    if name.startswith("crash"):
        raise RuntimeError("the service sent nonsense")
    if name.startswith("silent"):
        sys.exit(0)
    if name.startswith("fake"):
        status, problems = "not-found", ["no matching record in Crossref, OpenAlex or arXiv"]
        print(f"FAIL {k}: not-found")
    elif name.startswith("add"):
        status, problems = "found-add-doi", []
        print(f"DOI+ {k}: found-add-doi")
    else:
        status, problems = "verified", []
        print(f"OK   {k}: verified")
    for p in problems:
        print(f"       - {p}")
    if status == "found-add-doi":
        print("       + add doi = {10.1/x}")
    report.append({"key": k, "status": status, "problems": problems, "suggestion": None})
if a.json:
    json.dump(report, open(a.json, "w", encoding="utf-8"))
bad = [r for r in report if r["status"] not in ("verified", "found-add-doi")]
print(f"\n{len(report)} checked: {len(report) - len(bad)} verified, {len(bad)} need attention")
sys.exit(1 if bad else 0)
"""
SETTINGS = ("REVIEW_CITATION_SECONDS", "REVIEW_CITATION_PARALLEL")


def bib(*keys):
    return "@string{icml = {ICML}}\n\n" + "\n".join(
        f"@article{{{key},\n  title = {{About {key}}},\n  note = {{write to a@b.org}},\n  year = 2020\n}}\n"
        for key in keys)


@pytest.fixture
def workspace(tmp_path):
    """run(keys, *args, seconds=, parallel=) -> the finished command, run as the agent runs it in
    a workspace laid out like a review's: the lookup and the pinned script are two skills side by
    side, and scratch/refs.bib lists the keys. run.root is the workspace."""
    skills = tmp_path / ".claude" / "skills"
    (skills / "citation-lookup" / "scripts").mkdir(parents=True)
    (skills / "citation-lookup" / "scripts" / "lookup.py").write_bytes(LOOKUP.read_bytes())
    pinned = skills / "kalaris-citation-verification" / "scripts"
    pinned.mkdir(parents=True)
    (tmp_path / "scratch").mkdir()

    def run(keys, *args, seconds=None, parallel=None, fake=FAKE):
        if fake is not None:
            (pinned / "verify_citations.py").write_text(fake, encoding="utf-8")
        if keys is not None:
            (tmp_path / "scratch" / "refs.bib").write_text(bib(*keys), encoding="utf-8")
            args = ("scratch/refs.bib", *args)
        env = {k: v for k, v in os.environ.items() if k not in SETTINGS}
        for name, value in zip(SETTINGS, (seconds, parallel)):
            if value is not None:
                env[name] = str(value)
        return subprocess.run([sys.executable, ".claude/skills/citation-lookup/scripts/lookup.py", *args],
                              cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    run.root = tmp_path
    return run


def ran(workspace):
    """What the stand-in script started and ended, in that order."""
    return [note.name.split(" ", 2)[2] for note in sorted((workspace.root / "ran").glob("*"))]


def test_every_entry_is_looked_up_and_the_report_is_one_list_in_the_order_of_the_file(workspace):
    done = workspace(["vaswani2017", "fake2021", "kingma2015", "add2016", "devlin2019"])
    assert done.stdout.splitlines() == [
        "OK   vaswani2017: verified",
        "FAIL fake2021: not-found",
        "       - no matching record in Crossref, OpenAlex or arXiv",
        "OK   kingma2015: verified",
        "DOI+ add2016: found-add-doi",
        "       + add doi = {10.1/x}",
        "OK   devlin2019: verified",
        "",
        "5 checked: 4 verified, 1 need attention"]
    assert done.returncode == 1                                          # as the pinned script: some need attention
    assert sorted(ran(workspace)) == ["add2016", "devlin2019", "fake2021", "kingma2015", "vaswani2017"]
    assert workspace(["a", "b"]).returncode == 0                         # all verified


def test_entries_are_looked_up_side_by_side(workspace):
    """Four entries that take two seconds each end well inside a deadline that one after the
    other they would miss."""
    began = time.monotonic()
    done = workspace(["slow2a", "slow2b", "slow2c", "slow2d"], seconds=6)
    assert done.returncode == 0 and time.monotonic() - began < 7.5
    assert done.stdout.splitlines()[-1] == "4 checked: 4 verified, 0 need attention"


def test_no_more_entries_are_looked_up_at_once_than_the_setting_allows(workspace):
    done = workspace(["slow1a", "slow1b", "slow1c"], parallel=1, seconds=20)
    assert done.returncode == 0
    assert ran(workspace) == ["slow1a", "slow1a ended", "slow1b", "slow1b ended", "slow1c", "slow1c ended"]


def test_an_entry_that_hangs_does_not_keep_the_others_from_being_checked(workspace):
    """The serial script stopped at the first slow entry. Here the others are reached, the
    report keeps the list's order, and the one that was not reached is named."""
    began = time.monotonic()
    done = workspace(["a", "slow60", "b", "fake1", "c", "d"], parallel=2, seconds=4)
    assert time.monotonic() - began < 12 and done.returncode == STOPPED_CODE
    assert done.stdout.splitlines() == [
        "OK   a: verified",
        "N/C  slow60: could not be checked (the lookup ran out of time)",
        "OK   b: verified",
        "FAIL fake1: not-found",
        "       - no matching record in Crossref, OpenAlex or arXiv",
        "OK   c: verified",
        "OK   d: verified",
        "",
        "5 checked: 4 verified, 1 need attention",
        "1 of 6 could not be checked: slow60",
        "stopped after 4 s",
        'Report each of them as "could not be checked": that is no sign that a reference is wrong or '
        "missing. Do not run the lookup again."]


def test_a_lookup_that_is_stopped_leaves_nothing_running(workspace):
    began = time.monotonic()
    done = workspace(["slow4", "b"], seconds=1.5)
    assert done.returncode == STOPPED_CODE and time.monotonic() - began < 4
    assert "N/C  slow4: could not be checked" in done.stdout and "OK   b: verified" in done.stdout
    time.sleep(max(0.0, 5.5 - (time.monotonic() - began)))        # past the moment it would have ended
    assert "slow4 ended" not in ran(workspace)                    # it was stopped, not left behind


def test_an_entry_whose_lookup_breaks_could_not_be_checked_and_the_rest_stands(workspace):
    done = workspace(["a", "crash1", "silent1", "b"])
    lines = done.stdout.splitlines()
    assert lines[:4] == ["OK   a: verified",
                         "N/C  crash1: could not be checked (the lookup failed for this entry)",
                         "N/C  silent1: could not be checked (the lookup failed for this entry)",
                         "OK   b: verified"]
    assert lines[5:7] == ["2 checked: 2 verified, 0 need attention", "2 of 4 could not be checked: crash1, silent1"]
    assert "no sign that a reference is wrong" in lines[-1] and "stopped after" not in done.stdout
    assert done.returncode == STOPPED_CODE        # not 0: the list was not checked in full


def test_the_report_file_holds_every_entry_also_one_that_was_not_reached(workspace):
    import json
    done = workspace(["a", "slow60", "fake1"], "--json", "scratch/citations.json", seconds=3)
    assert done.returncode == STOPPED_CODE
    report = json.loads((workspace.root / "scratch" / "citations.json").read_text(encoding="utf-8"))
    assert [(r["key"], r["status"]) for r in report] == [("a", "verified"), ("slow60", "could-not-be-checked"),
                                                          ("fake1", "not-found")]
    assert "ran out of time" in report[1]["problems"][0]
    assert not list(workspace.root.glob("scratch/*.part*"))       # nothing else is left in the workspace


def test_dois_are_looked_up_the_same_way_and_a_subset_of_keys_is_kept(workspace):
    done = workspace(None, "--doi", "10.1/ok", "10.1/fake2")
    assert done.stdout.splitlines()[:2] == ["OK   10.1/ok: verified", "FAIL 10.1/fake2: not-found"]
    assert done.stdout.splitlines()[-1] == "2 checked: 1 verified, 1 need attention" and done.returncode == 1
    done = workspace(["a", "b", "c"], "--keys", "c,a")
    assert done.stdout.splitlines() == ["OK   a: verified", "OK   c: verified", "", "2 checked: 2 verified, 0 need attention"]


def test_a_list_with_no_entries_or_a_file_that_is_not_there_is_said_plainly(workspace):
    assert workspace([]).stdout.splitlines()[-1] == "0 checked: 0 verified, 0 need attention"
    missing = workspace(None, "scratch/nothing.bib")
    assert missing.returncode == 2 and "cannot read scratch/nothing.bib" in missing.stderr


def test_what_the_file_holds_besides_entries_is_not_taken_for_one(workspace):
    """@string and @comment are no entries, and an @ inside a field starts none."""
    done = workspace(["a"])
    assert done.stdout.splitlines() == ["OK   a: verified", "", "1 checked: 1 verified, 0 need attention"]


def test_a_key_listed_twice_is_looked_up_once_and_both_lines_are_shown(workspace):
    done = workspace(["a", "dup", "dup"])
    assert done.stdout.splitlines()[:3] == ["OK   a: verified", "OK   dup: verified", "OK   dup: verified"]
    assert done.stdout.splitlines()[-1] == "3 checked: 3 verified, 0 need attention"
    assert sorted(ran(workspace)) == ["a", "dup", "dup"]


def load_lookup():
    sys.path.insert(0, str(LOOKUP.parent))
    try:
        import lookup
    finally:
        sys.path.remove(str(LOOKUP.parent))
    return lookup


@pytest.mark.parametrize("setting, places", [(None, 4), ("", 4), ("many", 4), ("0", 4), ("-2", 4), ("1", 1),
                                             ("3", 3), ("8", 8), ("50", 8), ("2.9", 4)])
def test_the_number_of_lookups_at_once_is_a_setting_kept_to_a_handful(setting, places, monkeypatch):
    lookup = load_lookup()
    if setting is None:
        monkeypatch.delenv("REVIEW_CITATION_PARALLEL", raising=False)
    else:
        monkeypatch.setenv("REVIEW_CITATION_PARALLEL", setting)
    assert lookup.parallel() == places


@pytest.mark.parametrize("setting, limit", [(None, 90), ("", 90), ("soon", 90), ("0", 90), ("-5", 90), ("nan", 90),
                                            ("45", 45), ("2.5", 2.5), ("600", 110), ("inf", 110)])
def test_the_deadline_is_the_setting_within_what_a_foreground_command_is_given(setting, limit, monkeypatch):
    """90 seconds without the setting; never more than 110, since Claude Code stops a foreground
    command at two minutes and that must not be the guard."""
    lookup = load_lookup()
    if setting is None:
        monkeypatch.delenv("REVIEW_CITATION_SECONDS", raising=False)
    else:
        monkeypatch.setenv("REVIEW_CITATION_SECONDS", setting)
    assert lookup.deadline() == limit


def test_without_the_pinned_script_the_lookup_says_so(workspace):
    done = workspace(["a"], fake=None)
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
