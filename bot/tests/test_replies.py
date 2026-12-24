"""First replies, with the small-model call replaced by a fake (no model is ever started)."""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import replies  # noqa: E402

HELP = ("Send me a paper as `.pdf`, `.docx`, `.tex` or `.zip`, or paste a GitHub link "
        "(e.g. https://github.com/user/repo/tree/main/paper). To review something again, say `re-review`.")
ACCESS = "I can't see `alice/paper`. If it's private, invite `review-bot` as a collaborator, then tell me it's done."


@pytest.fixture
def model(monkeypatch):
    """Replace replies._ask; set model.answer to a string, an exception, or a coroutine function."""
    class Model:
        answer = ""
        calls = []

    m = Model()
    m.calls = []

    async def fake_ask(system, prompt):
        m.calls.append(prompt)
        if isinstance(m.answer, Exception):
            raise m.answer
        if callable(m.answer):
            return await m.answer()
        return m.answer

    monkeypatch.setattr(replies, "_ask", fake_ask)
    monkeypatch.delenv("ACK_STYLE", raising=False)
    monkeypatch.delenv("ACK_TIMEOUT_SECONDS", raising=False)
    return m


def natural(fixed, said=None):
    return asyncio.run(replies.natural(fixed, said))


def test_rewording_that_keeps_every_backticked_item_and_link_is_used(model):
    model.answer = ("I review papers! Send a `.pdf`, `.docx`, `.tex` or `.zip`, or a GitHub link like "
                    "https://github.com/user/repo/tree/main/paper and say `re-review` for another pass.")
    assert natural(HELP, "hi, what can you do?") == model.answer
    assert "hi, what can you do?" in model.calls[0] and HELP in model.calls[0]


def test_rewording_that_drops_a_file_type_falls_back_to_the_fixed_text(model):
    model.answer = ("Send a `.pdf`, `.docx` or `.zip`, or a link like "
                    "https://github.com/user/repo/tree/main/paper and say `re-review` for another pass.")
    assert natural(HELP, "hi") == HELP


def test_rewording_that_changes_the_example_link_falls_back(model):
    model.answer = ("Send a `.pdf`, `.docx`, `.tex` or `.zip`, or a link like "
                    "https://github.com/you/repo and say `re-review` for another pass.")
    assert natural(HELP, "hi") == HELP


def test_access_request_keeps_the_account_name_exactly(model):
    model.answer = "No problem! Invite `Review-Bot` to `alice/paper` and tell me when it's done."
    assert natural(ACCESS, "here's my repo") == ACCESS
    model.answer = "No problem! Invite `review-bot` to `alice/paper` and tell me when it's done."
    assert natural(ACCESS, "here's my repo") == model.answer


def test_link_that_ends_a_sentence_may_move_inside_one(model):
    fixed = "I can't open that link. Download the source and send the zip, or see https://example.org/help."
    model.answer = "That link is closed to me; https://example.org/help explains how to download the source zip."
    assert natural(fixed, "can you open it?") == model.answer


def test_rewording_that_runs_far_too_long_falls_back(model):
    model.answer = ACCESS + " And another thing." * 60
    assert natural(ACCESS, "hi") == ACCESS


def test_empty_rewording_falls_back(model):
    model.answer = ""
    assert natural(ACCESS, "hi") == ACCESS


def test_failing_model_call_falls_back(model):
    model.answer = RuntimeError("no login")
    assert natural(ACCESS, "hi") == ACCESS
    assert asyncio.run(replies.ack("p.pdf", 0)).count("`p.pdf`") == 1


def test_a_model_call_slower_than_the_cutoff_falls_back_to_the_fixed_text(model, monkeypatch):
    async def slow():
        await asyncio.sleep(30)
        return ACCESS

    model.answer = slow
    monkeypatch.setenv("ACK_TIMEOUT_SECONDS", "0.05")
    assert natural(ACCESS, "hi") == ACCESS
    assert "`p.pdf`" in asyncio.run(replies.ack("p.pdf", 2))


@pytest.mark.parametrize("value, seconds", [(None, 5), ("", 5), ("0.5", 0.5), ("4", 4), ("soon", 5), ("0", 5),
                                            ("-1", 5), ("nan", 5), ("inf", 5)])
def test_the_cutoff_is_five_seconds_unless_the_setting_gives_a_usable_number(monkeypatch, value, seconds):
    monkeypatch.delenv("ACK_TIMEOUT_SECONDS", raising=False)
    if value is not None:
        monkeypatch.setenv("ACK_TIMEOUT_SECONDS", value)
    assert replies.ack_timeout() == seconds


def test_message_with_no_text_still_gets_a_reworded_reply(model):
    model.answer = "Invite `review-bot` to `alice/paper`, then tell me it's done."
    assert natural(ACCESS, None) == model.answer


def test_template_style_skips_the_model_call(model, monkeypatch):
    monkeypatch.setenv("ACK_STYLE", "template")
    model.answer = "Invite `review-bot` to `alice/paper`."
    assert natural(ACCESS, "hi") == ACCESS
    text = asyncio.run(replies.ack("p.pdf", 1, followup=True, note="focus on section 3"))
    assert "`p.pdf`" in text and "1 request ahead" in text and "what changed" in text and "note" in text
    assert model.calls == []


def test_got_your_paper_reply_is_written_from_the_facts(model):
    model.answer = "Got p.pdf, two ahead of you. I'll look at section 3 as you asked."
    assert asyncio.run(replies.ack("p.pdf", 2, note="focus on section 3")) == model.answer
    facts = model.calls[0]
    assert "p.pdf" in facts and "2 requests ahead" in facts and "focus on section 3" in facts


# ---------- the first reply names the task ----------

@pytest.mark.parametrize("task, noun", [("review", "review"), ("summarize", "summary"),
                                        ("writing", "writing check"), ("references", "reference check")])
def test_every_fixed_got_your_paper_reply_names_the_task(model, monkeypatch, task, noun):
    monkeypatch.setenv("ACK_STYLE", "template")
    for _ in range(40):                                   # the wording is picked at random
        text = asyncio.run(replies.ack("p.pdf", 0, task=task))
        assert noun in text and "`p.pdf`" in text
        if task != "review":
            assert "review" not in text


def test_the_model_is_told_the_task_and_its_reply_is_used_when_it_names_it(model):
    model.answer = "Got p.pdf, I'll have a summary for you in a few minutes."
    assert asyncio.run(replies.ack("p.pdf", 0, task="summarize")) == model.answer
    assert "Task: summary" in model.calls[0]


def test_a_model_reply_that_does_not_name_the_task_falls_back_to_the_fixed_text(model):
    model.answer = "Got p.pdf, starting now. Back in a few minutes!"
    text = asyncio.run(replies.ack("p.pdf", 0, task="references"))
    assert text != model.answer and "reference check" in text
    assert asyncio.run(replies.ack("p.pdf", 0)) == model.answer        # a review needs no naming


# ---------- how long a first reply took ----------

class Clock:
    """A clock that only moves when told to."""

    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def timed(model, capsys, write, *, model_takes=1.5, rest_takes=0.25):
    """Write one first reply under a timing whose clock the fake model moves; return the log line."""
    clock = Clock()
    answer = model.answer

    async def answering():
        clock.now += model_takes
        if isinstance(answer, Exception):
            raise answer
        return await answer() if callable(answer) else answer

    model.answer = answering

    async def go():
        timing = replies.start_timing("discord", clock=clock)
        await write()
        clock.now += rest_takes
        timing.sent()

    asyncio.run(go())
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("first reply")]
    assert len(lines) == 1
    return lines[0]


def test_a_first_reply_logs_the_time_to_the_reply_and_the_part_spent_in_the_model_call(model, capsys):
    model.answer = "Got p.pdf, starting now."
    line = timed(model, capsys, lambda: replies.ack("p.pdf", 0))
    assert line == "first reply on discord: 1.75s from message to reply, 1.50s in the model call (model-written)"


def test_the_log_line_says_when_the_fixed_text_was_sent_because_the_model_call_timed_out(model, capsys, monkeypatch):
    async def slow():
        await asyncio.sleep(30)

    model.answer = slow
    monkeypatch.setenv("ACK_TIMEOUT_SECONDS", "0.05")
    line = timed(model, capsys, lambda: replies.natural(ACCESS, "hi"), model_takes=2.0)
    assert line == ("first reply on discord: 2.25s from message to reply, 2.00s in the model call "
                    "(fixed text: the model call timed out)")


def test_the_log_line_says_when_the_fixed_text_was_sent_because_the_model_reply_was_unusable(model, capsys):
    model.answer = "Invite the bot."                    # drops the account name
    line = timed(model, capsys, lambda: replies.natural(ACCESS, "hi"))
    assert line.endswith("1.50s in the model call (fixed text: the model call failed or its reply was unusable)")


def test_the_log_line_of_a_first_reply_without_a_model_call_says_so(model, capsys, monkeypatch):
    monkeypatch.setenv("ACK_STYLE", "template")
    line = timed(model, capsys, lambda: replies.natural(ACCESS, "hi"))
    assert line == ("first reply on discord: 0.25s from message to reply, 0.00s in the model call "
                    "(fixed text: no model call)")


def test_a_first_reply_written_without_a_timing_logs_nothing(model, capsys):
    model.answer = "Got p.pdf, starting now."
    assert asyncio.run(replies.ack("p.pdf", 0)) == model.answer
    assert capsys.readouterr().out == ""


# ---------- a first reply whose model call failed: the fixed text, and the cause in the log ----------

def test_a_failed_model_call_gives_the_fixed_text_and_logs_why(model, capsys):
    model.answer = RuntimeError("API Error: 429 rate limited")
    assert natural(ACCESS, "review it") == ACCESS
    assert "first reply: the model call failed: RuntimeError: API Error: 429 rate limited" in capsys.readouterr().out
    assert "`paper.pdf`" in asyncio.run(replies.ack("paper.pdf", 0))
    assert "the model call failed: RuntimeError" in capsys.readouterr().out


def test_a_slow_model_call_is_not_logged_as_a_failure(model, monkeypatch, capsys):
    async def slow():
        await asyncio.sleep(5)
    model.answer = slow
    monkeypatch.setenv("ACK_TIMEOUT_SECONDS", "0.05")
    assert natural(ACCESS, "review it") == ACCESS and "failed" not in capsys.readouterr().out


def asked(monkeypatch, *messages, raises=None):
    """What replies._ask returns, or raises, when the small model's run is these messages."""
    async def fake_query(*, prompt, options):
        for message in messages:
            yield message
        if raises is not None:
            raise raises

    monkeypatch.setattr(replies, "query", fake_query)
    return asyncio.run(replies._ask("system", "prompt"))


def test_the_text_of_a_failed_model_call_is_never_taken_for_the_reply(monkeypatch):
    """With a usage limit the stream ends with a message that carries the limit's text and an
    error mark. That text is the API's, not a reply to post."""
    from claude_agent_sdk import AssistantMessage, TextBlock
    limit = AssistantMessage(content=[TextBlock("You've hit your limit \u00b7 resets 3am")], model="m",
                             error="rate_limit")
    with pytest.raises(replies.ModelFailed, match="rate_limit: You've hit your limit"):
        asked(monkeypatch, limit)
    fine = AssistantMessage(content=[TextBlock("Got it, starting now.")], model="m")
    assert asked(monkeypatch, fine) == "Got it, starting now."
