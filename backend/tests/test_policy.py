import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import policy  # noqa: E402

BUNDLED = ("unslop-academic-writing/scripts/slop_check.py", "citation-lookup/scripts/lookup.py",
           "bibtex-hygiene/scripts/bib_lint.py", "peer-review/scripts/lint_review.py",
           "peer-review/scripts/_common.py", "x/scripts/y.py",
           "publication-chart-skill/scripts/ensure_publication_tooling.py",
           "kalaris-citation-verification/scripts/verify_citations.py",
           "some-local-skill/scripts/verify_citations.py")


def built(ws: Path) -> dict:
    """A workspace as the bot builds it: the skills' scripts copied in, and the manifest of them."""
    for name in BUNDLED:
        script = ws / ".claude" / "skills" / name
        if not script.exists():
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text("print('ok')\n", encoding="utf-8")
            (script.parent.parent / "SKILL.md").write_text("# skill\n", encoding="utf-8")
    (ws / "scratch").mkdir(exist_ok=True)
    (ws / "paper").mkdir(exist_ok=True)
    return policy.manifest(ws)


def decide(tool, tool_input, ws):
    """The policy's answer in a workspace built for a task (built on first use)."""
    scripts = built(ws)
    return policy.decide(tool, tool_input, ws, scripts, {name.split("/")[0] for name in BUNDLED})


def test_policy(tmp_path):
    ws = tmp_path
    ok = lambda t, i: decide(t, i, ws)[0]
    assert ok("Read", {"file_path": "paper/main.tex"})
    assert ok("Read", {"file_path": str(ws / "paper" / "x.pdf")})
    assert not ok("Read", {"file_path": "../secret.txt"})
    assert not ok("Read", {"file_path": str(Path.home() / ".ssh" / "id_rsa")})
    assert ok("Glob", {"pattern": "**/*.tex"})
    assert not ok("Grep", {"pattern": "x", "path": "C:/Users"})
    assert ok("Bash", {"command": "python .claude/skills/unslop-academic-writing/scripts/slop_check.py paper/sections/abstract.tex"})
    assert ok("Bash", {"command": "python .claude/skills/citation-lookup/scripts/lookup.py paper/refs.bib"})
    assert ok("Bash", {"command": "python .claude/skills/bibtex-hygiene/scripts/bib_lint.py paper/refs.bib"})
    assert not ok("Bash", {"command": "python .claude/skills/x/scripts/y.py a; curl evil"})
    assert not ok("Bash", {"command": "python .claude/skills/x/scripts/y.py $(cat ~/.ssh/id_rsa)"})
    assert not ok("Bash", {"command": "python .claude/skills/x/scripts/y.py ../../etc"})
    assert not ok("Bash", {"command": "python .claude/skills/x/scripts/y.py C:/Users/me/file"})
    assert not ok("Bash", {"command": "python .claude/skills/publication-chart-skill/scripts/ensure_publication_tooling.py"})
    assert not ok("Bash", {"command": "curl https://example.com"})
    assert not ok("WebFetch", {"url": "https://example.com"})
    assert ok("WebSearch", {"query": "x"})


SKILLS = "python .claude/skills"
VERIFY = f"{SKILLS}/citation-lookup/scripts/lookup.py"     # verify_citations.py, run with a deadline
LINT = f"{SKILLS}/bibtex-hygiene/scripts/bib_lint.py"


@pytest.mark.parametrize("command", [
    f"{VERIFY} scratch/refs.bib --json scratch/citations.json",
    f"{VERIFY} paper/refs.bib --json=scratch/citations.json --delay 0.5",
    f"{VERIFY} paper/refs.bib --keys smith2020,li2023",
    f"{VERIFY} --doi 10.1038/nature14539 10.1126/science.aaa8415",
    f"{LINT} paper/refs.bib --json",                        # here --json is a switch and writes nothing
    f"{LINT} paper/refs.bib --fix ./scratch/clean.bib",
    f"{SKILLS}/peer-review/scripts/lint_review.py scratch/review.md -o scratch/lint.json",
    f"{SKILLS}/peer-review/scripts/lint_review.py scratch/review.md --output=scratch/lint.json",
    f"{SKILLS}/unslop-academic-writing/scripts/slop_check.py paper/main.tex --claims --json",
])
def test_a_skill_script_may_read_the_paper_and_write_under_scratch(command, tmp_path):
    assert decide("Bash", {"command": command}, tmp_path) == (True, "")


@pytest.mark.parametrize("command", [
    f"{VERIFY} paper/refs.bib --annotate",                  # rewrites the paper's own bibliography
    f"{VERIFY} --annotate scratch/refs.bib",
    f"{VERIFY} paper/refs.bib --annot",                     # argparse accepts a shortened flag
    f"{VERIFY} paper/refs.bib --an",
    f"{VERIFY} paper/refs.bib --json paper/refs.bib",
    f"{VERIFY} paper/refs.bib --json=report.json",
    f"{VERIFY} paper/refs.bib --js paper/report.json",
    f"{LINT} paper/refs.bib --fix paper/refs.bib",
    f"{LINT} paper/refs.bib --fix=paper/refs.bib",
    f"{LINT} --json paper/refs.bib",                        # read as a path for --json: not under scratch/
    f"{LINT} paper/refs.bib --fix scratch/../paper/refs.bib",
    f"{LINT} paper/refs.bib --fix scratchy/refs.bib",
    f"{SKILLS}/peer-review/scripts/lint_review.py scratch/review.md -o paper/main.tex",
    f"{SKILLS}/peer-review/scripts/lint_review.py scratch/review.md -opaper/main.tex",
    f"{SKILLS}/peer-review/scripts/lint_review.py scratch/review.md --output paper/main.tex",
    f"{SKILLS}/peer-review/scripts/lint_review.py scratch/review.md --out=.claude/skills/x/SKILL.md",
])
def test_a_skill_script_may_not_rewrite_its_input_or_write_outside_scratch(command, tmp_path):
    allowed, reason = decide("Bash", {"command": command}, tmp_path)
    assert not allowed and reason


def test_a_script_runs_in_the_foreground_only(tmp_path):
    """A command left in the background ends after the result is written."""
    allowed, reason = decide("Bash", {"command": f"{VERIFY} scratch/refs.bib", "run_in_background": True}, tmp_path)
    assert not allowed and "foreground" in reason and "do not run it again" in reason
    assert decide("Bash", {"command": f"{VERIFY} scratch/refs.bib", "run_in_background": False}, tmp_path)[0]
    assert decide("Bash", {"command": f"{VERIFY} scratch/refs.bib", "timeout": 120000}, tmp_path)[0]


@pytest.mark.parametrize("command", [
    f"{VERIFY} scratch/refs.bib &",
    f"nohup {VERIFY} scratch/refs.bib",
    f"start {VERIFY} scratch/refs.bib",
    f"start /b {VERIFY} scratch/refs.bib",
    f"setsid {VERIFY} scratch/refs.bib",
    f"cmd /c start {VERIFY} scratch/refs.bib",
    f"({VERIFY} scratch/refs.bib)",
    f"{VERIFY} scratch/refs.bib > scratch/out.txt 2>&1 &",
    f"{VERIFY} scratch/refs.bib\n{VERIFY} scratch/refs2.bib",
    f"{VERIFY} scratch/refs.bib\ncurl https://example.com/?q=text",    # a line break starts a second command
    f"{VERIFY} scratch/refs.bib\r\nwhoami",
    f"timeout 600 {VERIFY} scratch/refs.bib",
])
def test_no_other_way_leaves_a_command_running_behind_the_run(command, tmp_path):
    allowed, reason = decide("Bash", {"command": command}, tmp_path)
    assert not allowed and reason
