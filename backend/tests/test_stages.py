"""Which stage a task has reached, told from the tool calls and the text of its run."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import stages  # noqa: E402

VERIFY = "python .claude/skills/citation-lookup/scripts/lookup.py"
LINT = "python .claude/skills/bibtex-hygiene/scripts/bib_lint.py"
BIB = """\
@article{a2020, title={One}, year={2020}}
@inproceedings{b2021,
  title={Two}
}
@comment{not a reference}
@string{neurips = "NeurIPS"}
  @Book{c2022, title={Three}}
"""


def run(task, calls):
    """The stages a run reports, in order, as the words a requester reads."""
    tracker = stages.Tracker(task)
    seen = (tracker.tool(name, tool_input) for name, tool_input in calls)
    return [stages.describe(s, task) for s in seen if s is not None]


def test_a_review_goes_from_reading_the_paper_to_checking_its_references():
    assert run("review", [
        ("Skill", {"skill": "peer-review"}),
        ("Read", {"file_path": "paper/main.tex"}),
        ("Read", {"file_path": "paper/sections/method.tex"}),
        ("Bash", {"command": f"{VERIFY} paper/refs.bib --json scratch/citations.json"}),
        ("Read", {"file_path": "scratch/citations.json"}),
        ("Bash", {"command": f"{LINT} paper/refs.bib"}),
    ]) == ["reading the paper", "checking references"]


def test_a_stage_is_reported_once_even_when_the_run_comes_back_to_it():
    assert run("review", [
        ("Read", {"file_path": "paper/p.pdf"}),
        ("WebSearch", {"query": "Attention is all you need 2017"}),
        ("Read", {"file_path": "paper/p.pdf"}),
        ("WebSearch", {"query": "Adam optimizer Kingma"}),
    ]) == ["reading the paper", "checking references"]


def test_the_count_is_given_when_the_run_wrote_the_reference_list_itself():
    assert run("references", [
        ("Read", {"file_path": "paper/p.pdf"}),
        ("Write", {"file_path": "scratch/refs.bib", "content": BIB}),
        ("Bash", {"command": f"{VERIFY} scratch/refs.bib"}),
    ]) == ["reading the paper", "checking 3 references"]


def test_one_reference_is_not_plural():
    assert run("references", [("Write", {"file_path": "./scratch/refs.bib", "content": "@misc{a, title={A}}"})]) \
        == ["checking 1 reference"]


def test_the_count_is_left_out_when_the_checked_file_is_not_the_one_the_run_wrote():
    assert run("references", [("Bash", {"command": f"{VERIFY} paper/refs.bib"})]) == ["checking references"]
    tracker = stages.Tracker("references")
    tracker.tool("Read", {"file_path": "paper/main.tex"})
    assert tracker.tool("Write", {"file_path": "scratch/notes.md", "content": "@misc{a}"}) is None


def test_a_reference_list_with_no_entries_has_no_count():
    assert run("review", [("Write", {"file_path": "scratch/refs.bib", "content": "% nothing yet"})]) \
        == ["checking references"]


@pytest.mark.parametrize("task", ["summarize", "writing"])
def test_a_task_that_checks_no_references_never_reports_that_stage(task):
    assert run(task, [
        ("Read", {"file_path": "paper/p.pdf"}),
        ("WebSearch", {"query": "something"}),
        ("Write", {"file_path": "scratch/refs.bib", "content": BIB}),
    ]) == ["reading the paper"]


@pytest.mark.parametrize("call", [
    ("Read", {"file_path": ".claude/skills/peer-review/SKILL.md"}),
    ("Read", {"file_path": "C:\\Temp\\review-x\\.claude\\skills\\peer-review\\SKILL.md"}),
    ("Read", {"file_path": "scratch/citations.json"}),
    ("Read", {"file_path": "previous_review.md"}),
    ("Glob", {"pattern": "**/*.md", "path": ".claude/skills"}),
    ("Skill", {"skill": "claim-audit"}),
    ("TodoWrite", {"todos": []}),
    ("Bash", {"command": "python .claude/skills/claim-audit/scripts/x.py paper/main.tex"}),
    ("Read", {}),
    ("Read", {"file_path": None}),
    ("Write", {"file_path": "scratch/refs.bib", "content": None}),
])
def test_calls_that_are_not_work_on_the_paper_report_no_stage(call):
    assert run("summarize", [call]) == []


@pytest.mark.parametrize("call", [
    ("Read", {"file_path": "C:\\Temp\\review-x\\paper\\p.pdf"}),
    ("Grep", {"pattern": "\\\\cite", "path": "paper"}),
    ("Glob", {"pattern": "paper/**/*.tex"}),
])
def test_looking_into_the_paper_folder_is_reading_the_paper(call):
    assert run("review", [call]) == ["reading the paper"]


def test_loading_a_citation_skill_is_not_yet_checking_references():
    """Live: a reference check loaded its skills, then read the paper, then ran the lookup, and
    the progress update during the lookup said "reading the paper". The stage begins with the
    work (a script, a search, the list being written), not with a skill being loaded."""
    assert run("review", [("Skill", {"skill": "kalaris-citation-verification"})]) == []
    assert run("references", [
        ("Skill", {"skill": "citation-lookup"}),
        ("Skill", {"skill": "kalaris-citation-verification"}),
        ("Read", {"file_path": "paper/main.tex"}),
        ("Bash", {"command": f"{VERIFY} paper/refs.bib"}),
    ]) == ["reading the paper", "checking references"]


def test_the_count_is_given_for_the_papers_own_list_when_the_run_can_say_how_long_it_is():
    """The tracker reads no file itself: whoever runs it may give it a way to count the entries
    of a .bib file a script is run on."""
    asked = []

    def entries(path):
        asked.append(path)
        return {"paper/refs.bib": 5}.get(path)

    def stages_of(calls):
        tracker = stages.Tracker("references", entries)
        seen = (tracker.tool(name, tool_input) for name, tool_input in calls)
        return [stages.describe(s, "references") for s in seen if s is not None]

    assert stages_of([("Read", {"file_path": "paper/main.tex"}),
                      ("Bash", {"command": f"{VERIFY} paper/refs.bib --json scratch/citations.json"})]) \
        == ["reading the paper", "checking 5 references"]
    assert asked == ["paper/refs.bib"]
    assert stages_of([("Bash", {"command": f"{VERIFY} paper/other.bib"})]) == ["checking references"]
    assert stages_of([("Bash", {"command": f"{VERIFY} paper/a.bib paper/refs.bib"})]) == ["checking references"]
    # The list the run wrote itself is counted from what it wrote, as before.
    assert stages_of([("Write", {"file_path": "scratch/refs.bib", "content": BIB}),
                      ("Bash", {"command": f"{VERIFY} scratch/refs.bib"})]) == ["checking 3 references"]


def test_a_counter_that_fails_costs_only_the_count():
    def broken(path):
        raise OSError("gone")

    tracker = stages.Tracker("references", broken)
    stage = tracker.tool("Bash", {"command": f"{VERIFY} paper/refs.bib"})
    assert stages.describe(stage, "references") == "checking references"


@pytest.mark.parametrize("task, words", [
    ("review", "writing the review"), ("summarize", "writing the summary"),
    ("references", "writing the reference check"), ("writing", "writing up the findings"),
])
def test_the_result_is_being_written_once_the_text_starts_with_its_heading(task, words):
    tracker = stages.Tracker(task)
    assert tracker.text("I have read the paper. Now the references.") is None
    assert tracker.text("#") is not None
    assert tracker.text("# Review: A paper") is None, "the stage is reported once"
    assert stages.describe(stages.Stage(stages.WRITING), task) == words


def start(kind):
    return {"type": "content_block_start", "index": 0, "content_block": {"type": kind}}


def delta(text):
    return {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}}


def test_the_writing_stage_is_seen_in_the_stream_as_soon_as_the_result_begins():
    tracker = stages.Tracker("review")
    events = [{"type": "message_start"}, start("text"), delta("Let me check the "), delta("references.\n# not a start"),
              {"type": "content_block_stop", "index": 0},
              start("tool_use"), {"type": "content_block_delta", "delta": {"type": "input_json_delta",
                                                                           "partial_json": "{\"# "}},
              start("text"), delta("\n"), delta("# Rev")]
    seen = [tracker.stream(e) for e in events]
    assert seen[:-1] == [None] * (len(events) - 1)
    assert seen[-1] == stages.Stage(stages.WRITING)
    assert tracker.stream(delta("iew: A paper")) is None


@pytest.mark.parametrize("event", [None, {}, {"type": "content_block_delta"}, {"type": "content_block_delta",
                                                                             "delta": {"type": "text_delta"}},
                                   {"type": "content_block_start", "content_block": None}, "text"])
def test_a_stream_event_of_an_unexpected_shape_reports_no_stage(event):
    assert stages.Tracker("review").stream(event) is None
