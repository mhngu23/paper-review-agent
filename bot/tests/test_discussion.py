"""Discussion: which messages start a discussion reply (`decide`, fixed rules, no model), the
lock that lets one discussion reply run at a time, and what the front ends share: the conversation
as text, the paper's short stay in an inbox and a long reply in parts. The backend entry point is
a fake here."""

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
                                  "how do I fix the first one?"])
def test_a_message_without_a_paper_or_task_word_is_a_discussion_where_an_earlier_result_is(text):
    action = decide(text, [], earlier_result=True)
    assert (action.kind, action.note) == ("discuss", text)


@pytest.mark.parametrize("text", ["", "<@UBOT>", None])
def test_a_message_with_no_words_is_no_discussion_even_where_an_earlier_result_is(text):
    action = decide(text, [], earlier_result=True, bot_name="UBOT")
    assert (action.kind, action.note) == ("converse", None)


def test_without_an_earlier_result_the_same_message_gets_a_conversation_reply():
    action = decide("what did you mean by major issue 2?", [])
    assert (action.kind, action.note) == ("converse", "what did you mean by major issue 2?")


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
    assert teams_logic.decide("what did you mean by major issue 2?", []).kind == "converse"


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


# ---------- the conversation as text ----------

def test_the_conversation_is_who_said_what_in_order():
    turns = [discussion.Turn("alice", "please review p.pdf"), discussion.Turn("bot", "# Review\n1. No ablation", True),
             discussion.Turn("bob", "section 4 has that ablation")]
    assert discussion.transcript(turns) == ("alice: please review p.pdf\n\nbot: # Review\n1. No ablation\n\n"
                                            "bob: section 4 has that ablation")


def test_a_long_conversation_keeps_the_latest_result_and_the_most_recent_messages():
    turns = [discussion.Turn("alice", "first request"), discussion.Turn("bot", "# Old review " + "o" * 3000, True),
             discussion.Turn("bot", "# Latest review " + "r" * 3000, True)]
    turns += [discussion.Turn("alice", f"message {i} " + "x" * 500) for i in range(20)]
    turns.append(discussion.Turn("alice", "so does issue 2 still hold?"))
    text = discussion.transcript(turns, limit=6000)
    assert len(text) <= 6000
    assert "# Latest review " + "r" * 3000 in text and text.endswith("alice: so does issue 2 still hold?")
    assert "message 19" in text and "message 0 " not in text and "first request" not in text
    assert "# Old review" not in text
    assert text.index("# Latest review") < text.index("message 19")          # still in order
    assert text.startswith("(earlier messages are left out)")


def test_a_result_or_a_message_too_long_for_the_limit_is_cut_and_says_so():
    turns = [discussion.Turn("bot", "# Review " + "r" * 50_000, True), discussion.Turn("alice", "q " * 30_000)]
    text = discussion.transcript(turns, limit=10_000)
    assert len(text) <= 10_000 and "# Review rrr" in text and "\n\nalice: q q" in text
    assert text.count("(cut)") == 2


def test_a_discussion_reply_gets_its_share_of_the_conversation_within_the_cap_and_what_the_backend_keeps(monkeypatch):
    monkeypatch.delenv("CONTEXT_MAX_TOKENS", raising=False)
    monkeypatch.delenv("DISCUSSION_CONTEXT_TOKENS", raising=False)
    assert discussion.conversation_chars() == 96_000                         # 24000 tokens
    monkeypatch.setenv("DISCUSSION_CONTEXT_TOKENS", "2000")
    assert discussion.conversation_chars() == 8000
    turns = [discussion.Turn("alice", f"message {i} " + "x" * 500) for i in range(40)]
    text = discussion.transcript(turns)
    assert len(text) <= 8000 and text.endswith(discussion._entry(turns[-1], 8000)) and "message 0 " not in text
    monkeypatch.setenv("DISCUSSION_CONTEXT_TOKENS", "900000")
    assert discussion.conversation_chars() == discussion.MAX_CONVERSATION_CHARS == 400_000
    monkeypatch.setenv("CONTEXT_MAX_TOKENS", "2000")
    assert discussion.conversation_chars() == 8000


def test_the_text_of_result_files_counts_against_the_share_and_past_it_older_results_are_only_named():
    def posted(n):
        named = f"Review ready.\n[result file review-v{n}.md, posted 2026-12-2{n}]"
        return discussion.Turn("bot", f"Review ready.\n\n# Review {n}\n" + "r" * 3000, True, short=named)

    turns = [discussion.Turn("alice", f"early message {i} " + "x" * 400) for i in range(10)]
    turns += [discussion.Turn("alice", "please review"), posted(1), discussion.Turn("alice", "and again"), posted(2),
              discussion.Turn("alice", "once more"), posted(3), discussion.Turn("alice", "does issue 2 still hold?")]
    whole = discussion.transcript(turns, limit=20_000)                       # all of it fits: every file is there
    assert all(f"# Review {n}" in whole for n in (1, 2, 3)) and "[result file" not in whole
    text = discussion.transcript(turns, limit=6000, summary="alice asked for three reviews")
    assert len(text) <= 6000 + len(discussion.context.SUMMARY_MARK) + 2
    assert text.startswith(discussion.context.SUMMARY_MARK + "\nalice asked for three reviews\n\n")   # first
    assert "# Review 3\n" + "r" * 3000 in text                               # the newest result, read
    assert "# Review 2" not in text and "# Review 1" not in text
    assert "[result file review-v2.md, posted 2026-12-22]" in text           # an older one, named only
    assert "[result file review-v1.md, posted 2026-12-21]" in text and "early message 0 " not in text
    assert text.index("review-v2.md") < text.index("# Review 3") < text.index("does issue 2 still hold?")
    kept_out = discussion.left_out(turns, 6000)
    assert turns[11] not in kept_out and turns[13] not in kept_out and turns[0] in kept_out   # named is not left out


# ---------- a long reply in several messages ----------

def test_a_short_reply_is_one_message_and_a_long_one_is_split_at_line_ends_within_the_limit():
    assert discussion.chunks("Section 4 has it.", 100) == ["Section 4 has it."]
    lines = [f"line {i} " + "w" * 30 for i in range(20)]
    parts = discussion.chunks("\n".join(lines), 200)
    assert all(len(p) <= 200 for p in parts) and len(parts) > 1
    assert "\n".join(parts).split("\n") == lines
    assert discussion.chunks("x" * 450, 200) == ["x" * 200, "x" * 200, "x" * 50]
    assert discussion.chunks("  \n", 200) == []


# ---------- the paper, fetched for one reply and deleted after it ----------

def answer(fake_discuss, get_paper=None):
    async def scenario():
        return await discussion.Discussions(fake_discuss).answer("alice: why?", get_paper)
    return asyncio.run(scenario())


def test_the_paper_is_put_in_a_fresh_inbox_and_deleted_after_the_reply():
    seen = []

    async def get_paper(inbox):
        (inbox / "p.pdf").write_bytes(b"%PDF")
        return inbox / "p.pdf"

    async def fake_discuss(conversation, paper=None):
        seen.append((conversation, paper, paper.read_bytes()))
        return discussion.DiscussionReply("Because of table 2.", 0.01, 2, False, "success")

    assert answer(fake_discuss, get_paper) == "Because of table 2."
    (conversation, paper, data), = seen
    assert conversation == "alice: why?" and data == b"%PDF" and paper.parent.name.startswith("inbox-")
    assert not paper.parent.exists()


def test_the_paper_is_deleted_when_the_reply_fails_and_the_requester_gets_the_apology(capsys):
    seen = []

    async def get_paper(inbox):
        seen.append(inbox)
        (inbox / "p.pdf").write_bytes(b"%PDF")
        return inbox / "p.pdf"

    async def fake_discuss(conversation, paper=None):
        raise RuntimeError("the agent broke")

    assert answer(fake_discuss, get_paper) == discussion.SORRY
    assert seen and not seen[0].exists()
    assert "discussion reply failed" in capsys.readouterr().out


def test_a_paper_that_cannot_be_fetched_leaves_the_reply_to_the_conversation_alone():
    seen = []

    async def get_paper(inbox):
        seen.append(inbox)
        raise discussion.core.SourceError("no access")

    async def fake_discuss(conversation, paper=None):
        seen.append(paper)
        return discussion.DiscussionReply("From the conversation only: yes.", None, 1, False, "success")

    assert answer(fake_discuss, get_paper) == "From the conversation only: yes."
    assert seen[1] is None and not seen[0].exists()


def test_a_reply_that_failed_is_posted_as_the_backend_worded_it_and_the_cause_is_logged(capsys):
    async def fake_discuss(conversation, paper=None):
        return discussion.DiscussionReply("The reply did not finish: it reached the limit set for one reply.", 0.5,
                                          12, True, "error_max_turns",
                                          detail="subtype error_max_turns; raise DISCUSSION_MAX_TURNS")

    assert answer(fake_discuss).startswith("The reply did not finish")
    logged = capsys.readouterr().out
    assert "discussion reply failed" in logged and "DISCUSSION_MAX_TURNS" in logged


def piped_stdout(monkeypatch, encoding="cp1252"):
    """Stdout as it is on Windows with the output piped to a file: it cannot encode every character."""
    import io
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding=encoding, write_through=True))
    return raw


def test_a_log_line_the_console_cannot_encode_does_not_cost_the_reply(monkeypatch):
    raw = piped_stdout(monkeypatch)
    link = discussion.core.find_github_link(LINK)

    async def get_paper(inbox):
        raise discussion.core.AccessNeeded(link, "review-bot")       # its text has an arrow in it

    async def fake_discuss(conversation, paper=None):
        return discussion.DiscussionReply("From the conversation only: yes.", None, 1, False, "success")

    assert "\N{RIGHTWARDS ARROW}" in str(discussion.core.AccessNeeded(link, "review-bot"))
    assert answer(fake_discuss, get_paper) == "From the conversation only: yes."
    assert b"no paper for a discussion reply: AccessNeeded" in raw.getvalue()


def test_logging_never_raises_whatever_the_text_or_the_console(monkeypatch):
    raw = piped_stdout(monkeypatch, "ascii")
    discussion.core.log("could not post in \u2192 #caf\u00e9: " + "x" * 400)
    assert raw.getvalue().startswith(b"could not post in \\u2192 #caf\\xe9: xxx") and len(raw.getvalue()) < 330
    sys.stdout.close()
    discussion.core.log("nobody is listening")                       # a closed console: still no error


# ---------- the re-review words: one rule for every front end ----------

BOTH = pytest.mark.parametrize("decide_for", [slack_logic.decide, teams_logic.decide], ids=["slack", "teams"])
RE_REVIEW_WORDS = ["re-review", "re-check", "review this", "check it again", "look at this once more", "and again",
            "try again", "Check it again, please.", "please review this", "re-review please",
            "could you re-check the proof in section 3?"]
SENTENCES = ["In your review it says the baseline is missing, but it is in Table 2",
             "please explain issue 2 again", "Did you check this against section 3?",
             "can you explain the review again?", "can you explain issue 2 in the review again?",
             "review this?"]


@BOTH
@pytest.mark.parametrize("text", RE_REVIEW_WORDS)
def test_the_re_review_words_with_a_new_version_are_a_re_review(decide_for, text):
    action = decide_for(text, [PDF], remembered=True)
    assert (action.kind, action.task, action.rereview) == ("review", "review", True)


@BOTH
@pytest.mark.parametrize("text", SENTENCES)
def test_a_sentence_that_only_talks_about_the_review_or_asks_a_question_is_no_re_review(decide_for, text):
    action = decide_for(text, [PDF], remembered=True)
    assert (action.kind, action.rereview, action.no_previous) == ("review", False, False)


@pytest.mark.parametrize("text", RE_REVIEW_WORDS)
def test_the_re_review_words_with_nothing_attached_are_a_re_review_of_the_earlier_paper(text):
    action = decide(text, [], earlier_result=True, remembered=True, earlier_link=slack_logic.core.find_github_link(LINK))
    assert (action.kind, action.task, action.rereview) == ("fetch", "review", True)


@pytest.mark.parametrize("text", SENTENCES)
def test_a_sentence_about_the_review_is_a_discussion_where_an_earlier_result_is(text):
    link = slack_logic.core.find_github_link(LINK)
    assert decide(text, [], earlier_result=True, remembered=True, earlier_link=link).kind == "discuss"


@BOTH
@pytest.mark.parametrize("text", [c for c in RE_REVIEW_WORDS if c != "try again"])
def test_the_re_review_words_with_no_paper_to_be_found_ask_for_the_new_version(decide_for, text):
    module = slack_logic if decide_for is slack_logic.decide else teams_logic
    action = decide_for(text, [], remembered=True)
    assert (action.kind, action.text) == ("say", module.PLATFORM.rereview_needs_paper)


@BOTH
def test_re_check_with_another_task_is_that_task_and_is_not_compared_with_an_earlier_review(decide_for):
    for remembered in (True, False):
        action = decide_for("re-check the references", [PDF], remembered=remembered)
        assert (action.kind, action.task, action.rereview, action.no_previous) == ("review", "references", False, False)


@BOTH
def test_try_again_retries_a_waiting_link_even_where_an_earlier_paper_is(decide_for):
    link = slack_logic.core.find_github_link(LINK)
    assert decide_for("try again", [], pending=True, remembered=True, earlier_link=link).kind == "retry"
    assert decide_for("ok try again", [], pending=True, earlier_result=True).kind == "retry"


@BOTH
def test_try_again_with_no_link_waiting_is_a_re_review_of_the_earlier_paper_or_says_nothing_is_waiting(decide_for):
    link = slack_logic.core.find_github_link(LINK)
    again = decide_for("try again", [], remembered=True, earlier_link=link)
    assert (again.kind, again.task, again.rereview) == ("fetch", "review", True)
    assert decide_for("try again", [PDF], remembered=True).rereview is True
    nothing = decide_for("try again", [], remembered=True)
    assert (nothing.kind, nothing.text) == ("say", slack_logic.NOTHING_WAITING)


# ---------- a reply as chat shows it: no tables ----------

TABLE = """\
LoRA has the higher mean on AG News (Table 1, main.tex:85):

| Dataset | LoRA | SparseAdapt |
|---|---:|:---:|
| AG News | 93.9 | 93.7 |
| SST-2 | 95.1 | **96.9** |

So contribution (iii) overclaims."""


def test_a_table_in_a_reply_becomes_one_plain_line_per_row():
    """Neither Discord nor Slack draws a Markdown table: the requester saw rows of pipes."""
    assert discussion.chat_text(TABLE) == """\
LoRA has the higher mean on AG News (Table 1, main.tex:85):

AG News: LoRA 93.9, SparseAdapt 93.7
SST-2: LoRA 95.1, SparseAdapt **96.9**

So contribution (iii) overclaims."""


def test_a_table_without_row_names_and_text_that_only_looks_like_one_are_handled():
    assert discussion.chat_text("| Seeds | Epochs |\n|---|---|\n| 5 | 20 |") == "Seeds 5, Epochs 20"
    assert discussion.chat_text("| | LoRA | Ours |\n|-|-|-|\n| Avg | 91.9 | 91.5 |") == "Avg: LoRA 91.9, Ours 91.5"
    for plain in ("The norm |x| is small.", "a | b\nc | d", "```\n| a | b |\n|---|---|\n| 1 | 2 |\n```",
                  "No table here.\n- one\n- two"):
        assert discussion.chat_text(plain) == plain


def test_the_text_to_post_has_no_table():
    async def fake_discuss(conversation, paper=None):
        return discussion.DiscussionReply(TABLE, 0.1, 2, False, "success")

    posted = answer(fake_discuss)
    assert "|" not in posted and "AG News: LoRA 93.9, SparseAdapt 93.7" in posted


# ---------- a discussion longer than its budget: the summary of what was left out ----------

def test_a_discussion_past_its_budget_gets_the_summary_in_place_of_the_left_out_line(monkeypatch):
    import context
    monkeypatch.setenv("CONTEXT_MAX_TOKENS", "1500")                   # 6000 characters
    asked = []

    async def ask(system, prompt):
        asked.append(prompt)
        return "alice asked for a review of p.pdf and disputed issue 1."

    turns = [discussion.Turn("alice", "first request", at=1.0),
             discussion.Turn("bot", "# Latest review " + "r" * 3000, True, at=2.0)]
    turns += [discussion.Turn("alice", f"message {i} " + "x" * 500, at=3.0 + i) for i in range(20)]
    turns.append(discussion.Turn("alice", "so does issue 2 still hold?", at=30.0))

    async def scene():
        summaries = context.Summaries(ask, log=lambda line: None)
        text = await discussion.told(turns, summaries, "C1:300.1")
        assert text.startswith(f"{context.SUMMARY_MARK}\nalice asked for a review of p.pdf and disputed issue 1.\n\n")
        assert "(earlier messages are left out)" not in text
        assert "# Latest review " + "r" * 3000 in text and text.endswith("alice: so does issue 2 still hold?")
        assert "first request" in "".join(asked) and "so does issue 2" not in "".join(asked)
        assert "# Latest review" not in "".join(asked), "what the reply is given word for word is not summarized"
        return await discussion.told(turns[-3:], summaries, "C1:300.1"), await discussion.told(turns, None, None)

    short, unsummarized = asyncio.run(scene())
    assert context.SUMMARY_MARK not in short                           # it fits: nothing left out
    assert unsummarized.startswith("(earlier messages are left out)")  # no summary to give: as before
