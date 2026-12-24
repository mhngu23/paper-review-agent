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
                if callable(message):          # something the SDK raises at that point of the run
                    await message()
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
    assert result.is_error and result.text.endswith(REVIEW) and "did not finish" in result.text


def test_the_text_of_a_tool_call_message_is_only_talk(run):
    """A result is a whole message; the words next to a tool call are not one."""
    talk = AssistantMessage(content=[TextBlock("Now the references."),
                                     ToolUseBlock("t1", "Read", {"file_path": "paper/p.pdf"})], model="m")
    assert run([talk, said(REVIEW), ended(REVIEW)]).text == REVIEW


# ---------- a task that failed: plain words for the requester, the cause for the owner ----------

from claude_agent_sdk import ProcessError, RateLimitEvent, RateLimitInfo, ResultError  # noqa: E402

LIMIT = "You've hit your limit \u00b7 resets 3am"
OWNER_ONLY = ("success", ".env", "REVIEW_MAX", "error_", "429", "API Error", "rate_limit", "subtype")


def model_said(text, error):
    return AssistantMessage(content=[TextBlock(text)], model="m", error=error)


def for_the_requester(result):
    """The text is something a person can use: nothing in it is meant for the owner."""
    assert result.is_error and "did not finish" in result.text
    assert not [word for word in OWNER_ONLY if word in result.text]
    return result.text


def test_a_model_that_stopped_answering_is_said_in_plain_words_and_the_cause_is_kept_for_the_log(run):
    """What a usage limit looks like in the stream: the last message carries an error and the
    limit's text, and the run ends "success" with is_error and the HTTP status."""
    result = run([said("Reading."), model_said(LIMIT, "rate_limit"),
                  ended(LIMIT, is_error=True, api_error_status=429)])
    text = for_the_requester(result)
    assert "model" in text and "Try again" in text and "owner" in text and "hit your limit" not in text
    assert "not written anything" in text
    for cause in ("rate_limit", "429", "hit your limit", "subtype success"):
        assert cause in result.detail


@pytest.mark.parametrize("error", ["authentication_failed", "billing_error", "server_error", "unknown"])
def test_a_failed_model_call_of_any_kind_is_the_model_not_answering(run, error):
    result = run([model_said("API Error: 401 Invalid bearer token", error),
                  ended("API Error: 401 Invalid bearer token", is_error=True)])
    assert "model" in for_the_requester(result) and error in result.detail and "401" in result.detail


def test_a_rejected_rate_limit_is_in_the_log_with_when_it_resets(run):
    event = RateLimitEvent(RateLimitInfo(status="rejected", resets_at=1798164000, rate_limit_type="five_hour"),
                           uuid="u", session_id="s")
    result = run([event, ended("", is_error=True)])
    assert "model" in for_the_requester(result)
    assert "five_hour" in result.detail and "rejected" in result.detail and "2026-12-2" in result.detail


def test_a_run_that_ended_as_an_api_error_raised_by_the_sdk_is_the_model_too(run):
    async def raises():
        raise ResultError("Claude Code returned an error result", {
            "subtype": "success", "result": "API Error: 529 Overloaded", "api_error_status": 529,
            "terminal_reason": "api_error"}, exit_code=1)
    result = run([said("Reading."), raises])
    assert "model" in for_the_requester(result) and "529" in result.detail and "Overloaded" in result.detail


@pytest.mark.parametrize("subtype, setting", [("error_max_turns", "REVIEW_MAX_TURNS"),
                                              ("error_max_budget_usd", "REVIEW_MAX_BUDGET_USD")])
def test_a_cap_is_named_as_a_limit_and_the_setting_goes_to_the_log(run, subtype, setting):
    result = run([said("Reading."), ended(None, subtype=subtype, is_error=True)])
    text = for_the_requester(result)
    assert "limit" in text and "model" not in text and "owner" in text
    assert setting in result.detail and subtype in result.detail


def test_anything_else_is_something_wrong_on_the_bots_side(run):
    result = run([said("Reading the introduction, which says GateMix wins."),
                  ended("Reading the introduction, which says GateMix wins.",
                        subtype="error_during_execution", is_error=True)])
    text = for_the_requester(result)
    assert "went wrong" in text and "Try again" in text
    assert "error_during_execution" in result.detail
    assert "GateMix" not in result.detail          # what the agent said may quote the paper: never logged


def test_a_crash_of_the_agent_process_is_reported_the_same_way(run):
    async def raises():
        raise ProcessError("Command failed", exit_code=1, stderr="boom")
    result = run([said("Reading."), raises])
    assert "went wrong" in for_the_requester(result) and "ProcessError" in result.detail


def test_a_run_with_no_result_at_all_is_reported_the_same_way(run):
    result = run([said("Reading.")])
    assert "went wrong" in for_the_requester(result) and "no result" in result.detail


def test_a_failed_run_says_that_what_it_had_written_follows(run):
    result = run([said(REVIEW), model_said(LIMIT, "rate_limit"), ended(LIMIT, is_error=True)])
    text = for_the_requester(result)
    assert "What it had written" in text and text.endswith(REVIEW) and "not written anything" not in text


def test_a_run_that_ended_well_has_nothing_for_the_log(run):
    assert run([said(REVIEW), ended(REVIEW)]).detail == ""


# ---------- a run that is ended from outside (the requester said "stop") ----------

def test_a_run_that_is_ended_from_outside_closes_the_agent_and_deletes_the_papers_copy(monkeypatch, tmp_path):
    """The review queue stops a task by cancelling the asyncio task that runs it. The agent's run
    is closed on the way out (the SDK then stops its process) and the workspace is deleted."""
    closed = []

    def workspace_with_paper(paper, workspace, task="review"):
        (workspace / ".claude" / "skills").mkdir(parents=True)
        (workspace / "paper").mkdir()
        (workspace / "paper" / paper.name).write_bytes(paper.read_bytes())
        return f"PDF at ./paper/{paper.name}"

    async def endless_query(*, prompt, options):
        try:
            yield said("I'll read the paper first.")
            await asyncio.Event().wait()
        finally:
            closed.append(True)

    monkeypatch.setattr(review, "prepare_workspace", workspace_with_paper)
    monkeypatch.setattr(review, "load_dotenv", lambda *a, **kw: None)
    monkeypatch.setattr(review, "WORK_ROOT", tmp_path / "work")
    monkeypatch.setattr(review, "query", endless_query)
    paper = tmp_path / "p.pdf"
    paper.write_bytes(b"%PDF-1.4 test")

    async def go():
        task = asyncio.create_task(review.run_review(paper))
        while not list((tmp_path / "work").glob("review-*/paper/p.pdf")):
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(go())
    assert closed == [True] and list((tmp_path / "work").iterdir()) == []


def test_a_workspace_that_cannot_be_removed_at_once_still_loses_the_paper_and_is_removed_later(monkeypatch, tmp_path, capsys):
    """On Windows a command the agent started can outlive it for a moment (the citation lookup,
    110 seconds at most) and holds the workspace folder open. The files in it are deleted at
    once all the same, and the folder as soon as it can be."""
    workspace = tmp_path / "review-x"
    (workspace / "paper").mkdir(parents=True)
    (workspace / "paper" / "p.pdf").write_bytes(b"%PDF-1.4 test")
    (workspace / "scratch").mkdir()
    import threading
    real, held, waits, looked = review._rmtree, [True], [], threading.Event()

    def rmtree(path):
        if held[0] and path == workspace:
            raise PermissionError("the folder is in use")
        real(path)

    def wait(seconds):
        waits.append(seconds)
        looked.wait(5)                       # not before the test has seen the folder still there
        held[0] = False                      # the command has ended by now

    monkeypatch.setattr(review, "_rmtree", rmtree)
    retry = review.remove_workspace(workspace, wait=wait)
    assert not list(workspace.rglob("*.pdf")), "the paper's copy is gone at once"
    assert workspace.exists()
    looked.set()
    retry.join(5)
    assert not workspace.exists() and waits == [review.REMOVE_RETRY_SECONDS]
    assert "p.pdf" not in capsys.readouterr().out


# ---------- review of 2026-12-25, item 14: a heading that is slightly off ----------

FULL = ("{heading}\n## Summary\nThe paper proposes a gate.\n## Overall assessment\nSound idea, weak evaluation.\n"
        "## Major issues\n1. Section 3: only one baseline.\n## References\nAll five entries were found.")
PLAN = "I'll structure it as\n# Review: <paper title>\nfollowed by the sections."


@pytest.mark.parametrize("heading", ["# Review of GateMix", "## Review: GateMix", "# Peer Review: GateMix",
                                     "**Review: GateMix**", "#Review: GateMix", "# Review — GateMix", "# REVIEW: GateMix",
                                     "### Review of “GateMix”", "# Review"])
def test_a_final_message_whose_heading_is_slightly_off_is_still_the_result(run, heading):
    draft, final = FULL.format(heading="# Review: GateMix (draft)"), FULL.format(heading=heading) + "\n## Questions\nNone."
    result = run([said(draft), said("Now the lookup has ended."), said(final), ended(final)])
    assert result.text == final and not result.is_error


@pytest.mark.parametrize("heading", ["## Review: GateMix", "# Review of GateMix", "# Assessment of GateMix", "# GateMix"])
def test_a_plan_that_quotes_the_heading_never_replaces_the_review_that_follows(run, heading):
    final = FULL.format(heading=heading)
    result = run([said(PLAN), said(final), ended(final)])
    assert result.text == final


def test_an_earlier_draft_never_replaces_a_later_full_result_and_a_note_never_replaces_either(run):
    draft, final = FULL.format(heading="# Review: GateMix"), FULL.format(heading="# Review: GateMix") + "\n## Questions\n1. Why?"
    assert run([said(draft), said(final), ended(final)]).text == final
    assert run([said(draft), said(final), said(NOTE), ended(NOTE)]).text == final
    assert run([said(PLAN), said(final), said("The review above stands."), ended("The review above stands.")]).text == final


@pytest.mark.parametrize("task, heading", [("summarize", "## Summary of GateMix"), ("writing", "#Writing check: GateMix"),
                                           ("references", "# Reference Check — GateMix"), ("summarize", "**Summary: GateMix**")])
def test_the_other_tasks_headings_may_be_off_too(run, task, heading):
    import tasks
    body = heading + "\n## Problem\nx\n## Approach\ny"
    assert tasks.is_result(task, body)
    assert run([said(body), said(NOTE), ended(NOTE)], task=task).text == body


def test_text_that_only_mentions_a_heading_is_no_result():
    import tasks
    for talk in ("The review above doesn't change. See `# Review:` earlier.", "I will now write the review: first the summary.",
                 "Review of the references is next.", "## Summary\nThis section of the review is short.",
                 "# Reviewing the bibliography", "## Reviewer notes"):
        assert not tasks.is_result("review", talk), talk
