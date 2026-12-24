"""Discussion: which messages start a discussion reply (`decide`, fixed rules, no model), and the
lock that lets one discussion reply run at a time. The backend entry point is a fake here."""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import discussion  # noqa: E402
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


# ---------- one discussion reply at a time ----------

def test_a_second_discussion_reply_waits_for_the_first():
    async def scenario():
        events, release = [], asyncio.Event()

        async def fake_discuss(conversation, paper=None):
            events.append(f"start {conversation}")
            await release.wait()
            events.append(f"end {conversation}")
            return discussion.DiscussionReply(f"reply to {conversation}", 0.01, 1, False, "success")

        one_at_a_time = discussion.Discussions(fake_discuss)
        first = asyncio.create_task(one_at_a_time.reply("a"))
        second = asyncio.create_task(one_at_a_time.reply("b", Path("paper")))
        await asyncio.sleep(0.01)
        running_together = list(events)
        release.set()
        replies = [await first, await second]
        return running_together, events, [r.text for r in replies]

    running_together, events, texts = asyncio.run(scenario())
    assert running_together == ["start a"]
    assert events == ["start a", "end a", "start b", "end b"]
    assert texts == ["reply to a", "reply to b"]


def test_a_reply_that_fails_does_not_hold_up_the_next():
    async def scenario():
        async def fake_discuss(conversation, paper=None):
            if conversation == "a":
                raise RuntimeError("the agent broke")
            return discussion.DiscussionReply("fine", None, 1, False, "success")

        one_at_a_time = discussion.Discussions(fake_discuss)
        with pytest.raises(RuntimeError):
            await one_at_a_time.reply("a")
        return await asyncio.wait_for(one_at_a_time.reply("b"), 1)

    assert asyncio.run(scenario()).text == "fine"


def test_the_paper_is_passed_on_to_the_entry_point():
    async def scenario():
        got = []

        async def fake_discuss(conversation, paper=None):
            got.append((conversation, paper))
            return discussion.DiscussionReply("ok", None, 1, False, "success")

        await discussion.Discussions(fake_discuss).reply("a", Path("fetched"))
        await discussion.Discussions(fake_discuss).reply("b")
        return got

    assert asyncio.run(scenario()) == [("a", Path("fetched")), ("b", None)]
