"""The result of a task is the task's result, never a note the agent wrote after it. The agent
is replaced by a recorded run: no model, no network, and the repo's .env is not read."""

import asyncio
import sys
from pathlib import Path

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, ToolUseBlock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import review  # noqa: E402

REVIEW = "# Review: OPERA\n## Summary\nThe paper proposes ...\n## References\n[54] and [55] confirmed by web search."
NOTE = ("The last background citation lookup has now ended with exit code 1. I can't read its output file, "
        "so I don't know what it reported for [54] and [55].\n\nThe review above doesn't change.")


def said(*texts):
    return AssistantMessage(content=[TextBlock(t) for t in texts], model="m")


def ended(text, **more):
    given = dict(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=4,
                 session_id="s", total_cost_usd=0.1, result=text)
    return ResultMessage(**{**given, **more})


@pytest.fixture
def run(monkeypatch, tmp_path):
    """run(messages, **given): the result of run_review when the agent's run is these messages."""
    def fake_workspace(paper, workspace, task="review"):
        (workspace / ".claude" / "skills").mkdir(parents=True)
        return f"PDF at ./paper/{paper.name}"

    monkeypatch.setattr(review, "prepare_workspace", fake_workspace)
    monkeypatch.setattr(review, "load_dotenv", lambda *a, **kw: None)
    monkeypatch.setattr(review, "WORK_ROOT", tmp_path / "work")
    paper = tmp_path / "p.pdf"
    paper.write_bytes(b"%PDF-1.4 test")

    def go(messages, **given):
        async def fake_query(*, prompt, options):
            for message in messages:
                yield message

        monkeypatch.setattr(review, "query", fake_query)
        return asyncio.run(review.run_review(paper, **given))
    return go


def test_a_note_written_after_the_review_is_not_the_result(run, capsys):
    result = run([said("I'll read the paper first."), said(REVIEW), said(NOTE), ended(NOTE)])
    assert result.text == REVIEW and not result.is_error
    logged = capsys.readouterr().err
    assert "left out" in logged and "exit code" not in logged     # that it happened, never what was written


def test_a_result_written_again_in_full_replaces_the_earlier_one(run):
    revised = REVIEW.replace("confirmed by web search", "confirmed by the script")
    assert run([said(REVIEW), said("One lookup has ended; I'll correct the References section."),
                said(revised), ended(revised)]).text == revised


def test_a_run_that_wrote_no_result_still_says_what_it_said_last(run):
    failure = "I couldn't read the paper: the PDF has no text layer."
    assert run([said("I'll read the paper first."), said(failure), ended(failure)]).text == failure


def test_what_was_said_before_the_heading_does_not_hide_the_result(run):
    whole = "Here is the review.\n\n" + REVIEW
    assert run([said(whole), said(NOTE), ended(NOTE)]).text == whole


@pytest.mark.parametrize("task, result", [
    ("summarize", "# Summary: OPERA\n## Problem\n..."),
    ("writing", "# Writing check: OPERA\n## Overall\n..."),
    ("references", "# Reference check: OPERA\n## Result\n74 entries ..."),
])
def test_every_task_keeps_its_own_result(run, task, result):
    assert run([said(result), said(NOTE), ended(NOTE)], task=task).text == result


def test_the_result_of_another_task_is_not_taken_for_this_one(run):
    """Only the heading of the task that ran marks its result."""
    assert run([said("# Summary: notes to self"), said(NOTE), ended(NOTE)]).text == NOTE


def test_a_re_review_that_starts_with_what_changed_is_kept_too(run):
    rereview = "## Changes since the previous review\n1. Fixed (Section 3).\n\n# Review: OPERA\n## Summary"
    assert run([said(rereview), said(NOTE), ended(NOTE)], previous_review="# Review: OPERA").text == rereview


def test_a_run_stopped_at_a_cap_shows_the_result_it_had_written_not_the_note(run):
    result = run([said(REVIEW), said(NOTE), ended(None, subtype="error_max_turns", is_error=True)])
    assert result.is_error and result.text.endswith(REVIEW) and "stopped before it was finished" in result.text


def test_the_text_of_a_tool_call_message_is_only_talk(run):
    """A result is a whole message; the words next to a tool call are not one."""
    talk = AssistantMessage(content=[TextBlock("Now the references."),
                                     ToolUseBlock("t1", "Read", {"file_path": "paper/p.pdf"})], model="m")
    assert run([talk, said(REVIEW), ended(REVIEW)]).text == REVIEW
