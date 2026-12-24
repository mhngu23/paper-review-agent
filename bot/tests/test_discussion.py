"""Discussion: which messages start a discussion reply (`decide`, fixed rules, no model), and the
lock that lets one discussion reply run at a time. The backend entry point is a fake here."""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import slack_logic  # noqa: E402
import teams_logic  # noqa: E402
from slack_logic import decide  # noqa: E402

LINK = "https://github.com/alice/paper"
PDF = ("p.pdf", 1000)


# ---------- decide: a discussion, a task or the help text ----------

@pytest.mark.parametrize("text", ["what did you mean by major issue 2?", "I disagree, section 4 has that ablation",
                                  "how do I fix the first one?", ""])
def test_a_message_without_a_paper_or_task_word_is_a_discussion_where_an_earlier_result_is(text):
    action = decide(text, [], earlier_result=True)
    assert (action.kind, action.note) == ("discuss", text or None)


def test_without_an_earlier_result_the_same_message_gets_the_help_text():
    action = decide("what did you mean by major issue 2?", [])
    assert (action.kind, action.text) == ("say", slack_logic.HELP)


def test_a_paper_a_link_or_a_task_word_starts_a_task_not_a_discussion():
    assert decide("and this one?", [PDF], earlier_result=True).kind == "review"
    assert decide(f"what about <{LINK}>", [], earlier_result=True).kind == "fetch"
    summary = decide("summarize it", [], earlier_result=True, earlier_link=slack_logic.core.find_github_link(LINK))
    assert (summary.kind, summary.task) == ("fetch", "summarize")
    again = decide("re-review", [], earlier_result=True, earlier_link=slack_logic.core.find_github_link(LINK))
    assert (again.kind, again.task) == ("fetch", "review")


def test_done_for_a_waiting_link_is_still_the_retry():
    assert decide("done", [], pending=True, earlier_result=True).kind == "retry"


def test_done_with_no_link_waiting_is_part_of_the_discussion():
    assert decide("done, I fixed the caption. Does issue 3 still hold?", [], earlier_result=True).kind == "discuss"


def test_the_fixed_replies_about_a_paper_that_cannot_be_used_stay():
    kinds = [decide("two", [("a.pdf", 10), ("b.pdf", 10)], earlier_result=True),
             decide("here https://www.overleaf.com/project/abc123", [], earlier_result=True),
             decide("this", [], attachments=["draft.pdf"], earlier_result=True),
             decide("re-review", [], earlier_result=True)]
    assert [a.kind for a in kinds] == ["say"] * 4
    assert kinds[3].text == slack_logic.PLATFORM.rereview_needs_paper


def test_teams_which_never_reports_an_earlier_result_has_no_discussion():
    assert teams_logic.decide("what did you mean by major issue 2?", []).kind == "say"
