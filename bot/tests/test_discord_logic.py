"""What a Discord message asks for, decided by the shared rules from plain values: no Discord
message, no history, no model. Each test is one rule the Discord handler has today
(bot/discord_bot.py `Handler.handle`, which asks these rules); the facts are what the adapter can
report about a message."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import chat_logic  # noqa: E402
import core  # noqa: E402
import discord_logic  # noqa: E402
import slack_logic  # noqa: E402
import teams_logic  # noqa: E402
from chat_logic import ACCESS_REQUEST, EARLIER_PAPER, EARLIER_RESULT, MESSAGE, REVIEW, UNREADABLE, WAITING_LINK  # noqa: E402
from discord_logic import PLATFORM, decide  # noqa: E402

LINK = "https://github.com/alice/paper"
REPO = core.find_github_link(LINK)
PDF = ("p.pdf", 1000)
ME = "999"                                  # the bot's own Discord user ID
OTHERS = pytest.mark.parametrize("decide_for", [slack_logic.decide, teams_logic.decide], ids=["slack", "teams"])


def needs(action):
    """What a "look up" action asks the front end to find, None for any other action."""
    return action.needs if action.kind == "look up" else None


# ---------- the wording is Discord's ----------

def test_discord_has_no_text_for_a_file_it_could_not_download():
    assert PLATFORM.cant_download is None     # it never reports one; Slack and Teams keep theirs
    assert slack_logic.PLATFORM.cant_download and teams_logic.PLATFORM.cant_download


def test_the_note_is_the_text_without_the_bots_own_mention():
    assert discord_logic.note_of(f"<@{ME}> focus on the method", ME) == "focus on the method"
    assert discord_logic.note_of(f"<@!{ME}>", ME) is None
    assert discord_logic.note_of("<@123> wrote section 2", ME) == "<@123> wrote section 2"


# ---------- a message that brings its own paper: decided with nothing looked up ----------

def test_a_paper_attached_starts_the_task_the_note_names():
    review = decide(f"<@{ME}> focus on the method", [PDF], bot_name=ME)
    assert (review.kind, review.file, review.note, review.task) == ("review", 0, "focus on the method", "review")
    assert decide("summarize this", [PDF]).task == "summarize"


def test_a_repository_link_is_the_paper_and_not_part_of_the_note():
    action = decide(f"{LINK} check the references", [])
    assert (action.kind, action.link, action.note, action.task) == ("fetch", REPO, "check the references",
                                                                   "references")


def test_a_paper_wins_over_everything_that_is_known_about_the_conversation():
    known = dict(pending=True, earlier_result=True, watching=True, reply_to=ACCESS_REQUEST)
    assert decide("done", [PDF], **known).kind == "review"
    assert decide(f"deadline 5 May {LINK}", [], **known).kind == "fetch"


def test_a_bad_attachment_is_answered_with_the_reason_whatever_else_the_message_holds():
    bad = decide(f"deadline 5 May {LINK}", [("notes.txt", 10)], watching=True, pending=True, reply_to=ACCESS_REQUEST)
    assert (bad.kind, bad.text) == ("say", core.check_file("notes.txt", 10))
    two = decide("", [PDF, ("q.pdf", 10)])
    assert (two.kind, two.text) == ("say", "Please send one paper per message. If these files are one paper, zip them "
                                   "together; if they are separate papers, send them one at a time.")


def test_an_overleaf_link_gets_the_overleaf_text_before_a_retry_a_control_word_or_a_discussion():
    text = "done https://www.overleaf.com/project/abc123"
    for known in ({}, {"pending": True}, {"reply_to": ACCESS_REQUEST, "pending": True}, {"earlier_result": True},
                  {"watching": True}):
        action = decide(text, [], **known)
        assert (action.kind, action.text) == ("say", core.OVERLEAF_HELP)
    assert decide("deadline https://www.overleaf.com/project/abc123", [], watching=True).kind == "say"


def test_a_bare_mention_asks_for_no_lookup_and_is_left_to_the_handler():
    """The handler sends the help text, or where the requester's task stands."""
    for text in ("", None, f"<@{ME}>"):
        action = decide(text, [], bot_name=ME)
        assert (action.kind, action.note) == ("converse", None)


# ---------- which earlier review a task is compared with ----------

def test_a_new_paper_sent_as_a_reply_to_a_review_is_compared_with_that_review_without_the_re_review_words():
    action = decide("new version", [PDF], reply_to=REVIEW)
    assert (action.kind, action.rereview, action.no_previous) == ("review", True, False)
    assert decide(f"here {LINK}", [], reply_to=REVIEW).rereview is True


def test_another_task_on_a_new_paper_sent_as_a_reply_to_a_review_is_not_compared_with_it():
    action = decide("summarize this", [PDF], reply_to=REVIEW)
    assert (action.task, action.rereview) == ("summarize", False)


def test_re_review_with_a_new_paper_and_no_review_pointed_at_is_a_plain_review_and_says_nothing_about_it():
    for known in ({}, {"reply_to": MESSAGE}):
        # The latest review of the place is looked up first (round 3, item 1); there is none.
        assert needs(decide("re-review", [PDF], **known)) == chat_logic.EARLIER_REVIEW
        assert needs(decide(f"re-review {LINK}", [], **known)) == chat_logic.EARLIER_REVIEW
        action = decide("re-review", [PDF], looked_up=[chat_logic.EARLIER_REVIEW], **known)
        assert (action.kind, action.task, action.rereview, action.no_previous) == ("review", "review", False, False)
        found = decide("re-review", [PDF], looked_up=[chat_logic.EARLIER_REVIEW], remembered=True, **known)
        assert (found.kind, found.rereview) == ("review", True)
    # Words that do not say "again", or another task, look nothing up.
    assert decide("review this", [PDF]).kind == "review" and decide("re-check the references", [PDF]).kind == "review"
    assert decide("summarize", [PDF]).kind == "review"


@OTHERS
def test_slack_and_teams_still_say_that_no_earlier_review_is_remembered(decide_for):
    action = decide_for("re-review", [PDF])
    assert (action.rereview, action.no_previous) == (False, True)


# ---------- a link that is waiting on an invitation ----------

@pytest.mark.parametrize("text", ["done", "invited", "added you", "try again", "done, summarize it",
                                  "done, I fixed the caption. Does issue 3 still hold?", "deadline 5 May, done"])
def test_done_retries_the_waiting_link_before_a_task_word_a_control_word_or_a_discussion(text):
    known = dict(pending=True, earlier_result=True, watching=True, remembered=True)
    assert decide(text, [], **known).kind == "retry"
    assert decide(text, [], earlier_link=REPO, **known).kind == "retry"
    assert decide(text, [PDF], earlier_file=True, **known).kind == "retry"


@pytest.mark.parametrize("text", ["", "thanks, sent the invitation", "summarize it", "re-review", "deadline 5 May",
                                  "what did you mean by issue 2?"])
def test_a_reply_to_the_access_request_retries_the_waiting_link_whatever_the_note_says(text):
    action = decide(text, [], pending=True, reply_to=ACCESS_REQUEST, earlier_result=True, watching=True)
    assert action.kind == "retry"


def test_done_as_a_reply_to_another_message_is_about_that_message_and_leaves_the_link_waiting():
    assert needs(decide("done", [], pending=True, reply_to=MESSAGE, looked_up=[EARLIER_RESULT])) == EARLIER_PAPER
    assert decide("done", [], pending=True, reply_to=MESSAGE, earlier_link=REPO,
                  looked_up=[EARLIER_RESULT]).kind == "fetch"


def test_a_message_that_is_not_done_leaves_the_link_waiting():
    assert decide("hello there", [], pending=True, looked_up=[EARLIER_RESULT]).kind == "converse"
    assert decide("stop watching", [], pending=True, watching=True).kind == "control"


@OTHERS
def test_on_slack_and_teams_a_task_word_still_comes_before_a_waiting_link_where_an_earlier_paper_is(decide_for):
    summary = decide_for("done, summarize it", [], pending=True, earlier_link=REPO)
    assert (summary.kind, summary.task, summary.link) == ("fetch", "summarize", REPO)
    assert decide_for("deadline 5 May, done", [], pending=True, watching=True).kind == "control"


def test_slack_re_reviews_a_threads_file_on_try_again_where_discord_retries_the_waiting_link():
    # Slack hands a thread's file over as the message's own, so `decide` cannot tell the two apart.
    assert slack_logic.decide("try again", [PDF], pending=True, remembered=True).kind == "review"
    assert decide("try again", [PDF], pending=True, remembered=True, earlier_file=True).kind == "retry"


# ---------- control words ----------

@pytest.mark.parametrize("text, word", [("deadline 5 May", ("deadline", "5 May")), ("stop watching", ("stop", ""))])
def test_a_control_word_is_answered_with_nothing_looked_up_also_as_a_reply(text, word):
    for known in ({}, {"reply_to": MESSAGE}, {"reply_to": REVIEW}, {"earlier_result": True}):
        action = decide(text, [], watching=True, **known)
        assert (action.kind, action.word) == ("control", word)


def test_a_control_word_with_a_task_word_is_the_task():
    assert needs(decide("stop watching and re-review", [], watching=True)) == EARLIER_PAPER
    assert needs(decide("deadline: summarize it", [], watching=True)) == EARLIER_PAPER


def test_without_watched_papers_a_control_word_is_a_message_like_any_other():
    assert needs(decide("deadline 5 May", [])) == EARLIER_RESULT
    assert decide("stop watching", [], earlier_result=True).kind == "discuss"


# ---------- "done" after a restart ----------

def test_done_with_nothing_remembered_is_first_looked_up_as_a_link_from_before_a_restart():
    assert needs(decide("done", [])) == WAITING_LINK
    assert needs(decide("done, I fixed the caption. Does issue 3 still hold?", [], earlier_result=True)) == WAITING_LINK


def test_done_after_a_restart_retries_the_link_that_was_found():
    assert decide("done", [], pending=True, looked_up=[WAITING_LINK]).kind == "retry"


def test_done_with_no_link_to_be_found_is_a_discussion_where_an_earlier_result_is():
    text = "done, I fixed the caption. Does issue 3 still hold?"
    assert needs(decide(text, [], looked_up=[WAITING_LINK])) == EARLIER_RESULT
    assert decide(text, [], looked_up=[WAITING_LINK], earlier_result=True).kind == "discuss"


def test_done_with_no_link_and_no_earlier_result_says_that_nothing_is_waiting_here():
    action = decide("done", [], looked_up=[WAITING_LINK, EARLIER_RESULT])
    assert (action.kind, action.text) == ("say", discord_logic.NOTHING_WAITING)


# ---------- discussion ----------

@pytest.mark.parametrize("text", ["what did you mean by major issue 2?", "focus on the proofs",
                                  "In your review it says the baseline is missing, but it is in Table 2"])
def test_a_message_that_says_something_and_names_no_task_asks_whether_an_earlier_result_is_there(text):
    for known in ({}, {"reply_to": MESSAGE}, {"reply_to": REVIEW}, {"pending": True}):
        assert needs(decide(text, [], **known)) == EARLIER_RESULT


def test_where_an_earlier_result_is_it_is_a_discussion_also_as_a_reply_to_a_paper_or_a_review():
    for known in ({}, {"reply_to": MESSAGE}, {"reply_to": REVIEW}, {"pending": True}):
        assert decide("why is that major?", [], earlier_result=True, **known).kind == "discuss"


def test_without_an_earlier_result_the_same_message_gets_a_conversation_reply():
    action = decide("what did issue 1 mean?", [], looked_up=[EARLIER_RESULT])
    assert (action.kind, action.note) == ("converse", "what did issue 1 mean?")


def test_a_bare_mention_where_an_earlier_result_is_is_no_discussion():
    assert decide(f"<@{ME}>", [], bot_name=ME, earlier_result=True).kind == "converse"


def test_the_re_review_words_or_a_task_word_are_never_a_discussion():
    for text in ("re-review", "summarize it", "check it again"):
        assert needs(decide(text, [], earlier_result=True)) == EARLIER_PAPER


# ---------- a reply to an earlier message ----------

def test_a_reply_that_is_no_discussion_needs_the_paper_of_the_message_it_points_at():
    assert needs(decide("focus on the proofs", [], reply_to=MESSAGE, looked_up=[EARLIER_RESULT])) == EARLIER_PAPER
    for text in ("", "re-review", "summarize it"):          # nothing to discuss: no result is looked for
        assert needs(decide(text, [], reply_to=MESSAGE)) == EARLIER_PAPER
        assert needs(decide(text, [], reply_to=REVIEW)) == EARLIER_PAPER


def test_a_question_as_a_reply_to_a_paper_is_a_discussion_when_that_paper_has_a_result():
    # The front end reports the result of the paper pointed at as earlier_result (EARLIER_RESULT).
    said = "why did you say the baseline is missing?"
    assert needs(decide(said, [], reply_to=MESSAGE)) == EARLIER_RESULT
    action = decide(said, [], reply_to=MESSAGE, earlier_result=True, looked_up=[EARLIER_RESULT])
    assert (action.kind, action.note) == ("discuss", said)
    # No paper is looked up for it, and a link that waits elsewhere in the channel changes nothing.
    assert decide(said, [], reply_to=MESSAGE, earlier_result=True, pending=True).kind == "discuss"


def test_the_same_reply_to_a_paper_that_has_no_result_yet_starts_the_task_with_the_words_as_the_note():
    said, looked = "why did you say the baseline is missing?", [EARLIER_RESULT]
    assert needs(decide(said, [], reply_to=MESSAGE, looked_up=looked)) == EARLIER_PAPER
    action = decide(said, [PDF], earlier_file=True, reply_to=MESSAGE, looked_up=looked + [EARLIER_PAPER])
    assert (action.kind, action.file, action.note, action.task) == ("review", 0, said, "review")


@pytest.mark.parametrize("text", ["", "summarize it", "check the references", "re-review", "check it again",
                                  "look at this once more", "re-review, the baseline is in Table 2 now"])
def test_a_reply_to_a_paper_with_no_words_a_task_word_or_the_re_review_words_is_the_task_whatever_result_it_has(text):
    # Nothing to discuss, so the front end is not even asked whether the paper has a result.
    assert needs(decide(text, [], reply_to=MESSAGE)) == EARLIER_PAPER
    action = decide(text, [PDF], earlier_file=True, reply_to=MESSAGE, earlier_result=True, looked_up=[EARLIER_PAPER])
    assert action.kind == "review"


def test_a_reply_to_a_paper_starts_the_task_on_it_with_the_words_as_the_note():
    looked = [EARLIER_RESULT, EARLIER_PAPER]
    link = decide("focus on the method section", [], reply_to=MESSAGE, earlier_link=REPO, looked_up=looked)
    assert (link.kind, link.link, link.note, link.task) == ("fetch", REPO, "focus on the method section", "review")
    file = decide("summarize it", [PDF], earlier_file=True, reply_to=MESSAGE, looked_up=looked)
    assert (file.kind, file.file, file.task, file.rereview) == ("review", 0, "summarize", False)


def test_a_bare_reply_to_a_paper_reviews_it():
    action = decide("", [PDF], earlier_file=True, reply_to=MESSAGE, looked_up=[EARLIER_PAPER])
    assert (action.kind, action.file, action.note, action.task) == ("review", 0, None, "review")


def test_a_reply_to_a_paper_is_compared_with_the_earlier_review_of_it_without_the_re_review_words():
    looked = [EARLIER_RESULT, EARLIER_PAPER]
    again = decide("focus on the proofs", [PDF], earlier_file=True, reply_to=MESSAGE, remembered=True, looked_up=looked)
    assert (again.kind, again.rereview, again.no_previous) == ("review", True, False)
    first = decide("focus on the proofs", [PDF], earlier_file=True, reply_to=MESSAGE, looked_up=looked)
    assert (first.kind, first.rereview, first.no_previous) == ("review", False, False)
    link = decide("focus on the proofs", [], earlier_link=REPO, reply_to=MESSAGE, remembered=True, looked_up=looked)
    assert (link.kind, link.rereview) == ("fetch", True)
    summary = decide("summarize it", [], earlier_link=REPO, reply_to=MESSAGE, remembered=True, looked_up=looked)
    assert (summary.task, summary.rereview) == ("summarize", False)


def test_a_reply_to_a_review_is_a_re_review_of_its_paper_compared_with_that_review():
    for text in ("", "re-review", "look at this once more"):
        action = decide(text, [], earlier_link=REPO, reply_to=REVIEW, looked_up=[EARLIER_PAPER])
        assert (action.kind, action.link, action.task, action.rereview) == ("fetch", REPO, "review", True)


def test_a_reply_to_a_review_that_names_another_task_runs_it_without_the_review():
    action = decide("summarize it", [PDF], earlier_file=True, reply_to=REVIEW, looked_up=[EARLIER_PAPER])
    assert (action.kind, action.task, action.rereview) == ("review", "summarize", False)


def test_a_reply_with_no_paper_to_be_found_says_so_in_discords_words():
    for known in ({"reply_to": MESSAGE}, {"reply_to": REVIEW}, {"reply_to": ACCESS_REQUEST}):
        for text in ("", "re-review", "summarize it", "try again"):
            action = decide(text, [], looked_up=[EARLIER_PAPER], **known)
            assert action.kind == "say" and action.text.startswith("I couldn't find a paper in the message you replied to.")


@pytest.mark.parametrize("text", ["", "review this", "focus on the proofs", "re-review", "summarize it", "done"])
def test_a_reply_to_a_message_discord_hides_is_told_why_and_no_other_paper_is_looked_for(text):
    action = decide(text, [], reply_to=UNREADABLE, looked_up=[EARLIER_RESULT])
    assert action.kind == "say"
    assert action.text.startswith("I can't see the message you replied to: Discord only shows me messages that mention me")
    assert "with an @mention" in action.text and len(action.text) < 220      # two sentences, no menu


def test_a_reply_to_a_hidden_message_is_still_a_request_or_a_discussion_when_it_can_be():
    assert decide("review this", [PDF], reply_to=UNREADABLE).kind == "review"      # it brings its own paper
    assert decide(LINK, [], reply_to=UNREADABLE).kind == "fetch"
    assert needs(decide("why is issue 1 major?", [], reply_to=UNREADABLE)) == EARLIER_RESULT
    assert decide("why is issue 1 major?", [], reply_to=UNREADABLE, earlier_result=True).kind == "discuss"
    assert decide("help", [], reply_to=UNREADABLE).kind == "help"
    thanks = decide("thanks!", [], reply_to=UNREADABLE, looked_up=[EARLIER_RESULT])
    assert (thanks.kind, thanks.text) == ("tell", chat_logic.THANKS_REPLY)


def test_a_reply_to_a_hidden_message_is_told_how_to_ask_about_an_earlier_paper():
    text = decide("re-review", [], reply_to=UNREADABLE).text
    assert "ask again without replying to that message" in text


def test_a_reply_to_an_access_request_with_no_link_waiting_is_a_reply_like_any_other():
    assert needs(decide("", [], reply_to=ACCESS_REQUEST)) == EARLIER_PAPER


# ---------- a task word with nothing attached ----------

@pytest.mark.parametrize("text", ["re-review", "check it again", "try again", "summarize it", "check the references"])
def test_a_task_word_with_nothing_attached_needs_the_requesters_earlier_paper(text):
    assert needs(decide(text, [])) == EARLIER_PAPER
    assert needs(decide(text, [], earlier_result=True, watching=True)) == EARLIER_PAPER


def test_re_review_with_nothing_attached_is_compared_with_the_earlier_review_when_there_is_one():
    again = decide("re-review please", [PDF], earlier_file=True, remembered=True, looked_up=[EARLIER_PAPER])
    assert (again.kind, again.file, again.rereview) == ("review", 0, True)
    first = decide("re-review please", [], earlier_link=REPO, looked_up=[EARLIER_PAPER])
    assert (first.kind, first.rereview, first.no_previous) == ("fetch", False, False)


def test_another_task_with_nothing_attached_runs_on_the_earlier_paper_and_is_not_compared():
    action = decide("summarize it", [], earlier_link=REPO, remembered=True, looked_up=[EARLIER_PAPER])
    assert (action.kind, action.task, action.rereview) == ("fetch", "summarize", False)


@pytest.mark.parametrize("text", ["re-review", "summarize it", "try again"])
def test_a_task_word_with_no_paper_to_be_found_says_so_in_discords_words(text):
    action = decide(text, [], looked_up=[EARLIER_PAPER])
    assert (action.kind, action.text) == ("say", "I couldn't find a paper from you in the last 50 messages here. "
                                                 "Send it again, or reply to the message that has it.")


@OTHERS
def test_on_slack_and_teams_the_same_messages_keep_their_own_fixed_texts(decide_for):
    module = slack_logic if decide_for is slack_logic.decide else teams_logic
    assert decide_for("try again", []).text == chat_logic.NOTHING_WAITING
    assert decide_for("summarize it", []).kind == "converse"       # no paper to summarize: told how to send one
    assert decide_for("re-review", []).text == module.PLATFORM.rereview_needs_paper
    assert decide_for("done", []).text == chat_logic.NOTHING_WAITING


# ---------- a front end that does not look up is never asked to ----------

@OTHERS
@pytest.mark.parametrize("text", ["", "done", "re-review", "summarize it", "what did you mean?", "deadline 5 May"])
def test_slack_and_teams_are_never_asked_to_look_something_up(decide_for, text):
    for known in ({}, {"pending": True}, {"earlier_result": True}, {"watching": True}):
        assert decide_for(text, [], **known).kind != "look up"


def test_every_lookup_is_asked_for_at_most_once():
    for text in ("", "done", "try again", "re-review", "summarize it", "what did you mean?", "deadline 5 May"):
        for reply_to in (None, MESSAGE, REVIEW, ACCESS_REQUEST):
            looked = []
            for _ in range(4):
                action = decide(text, [], reply_to=reply_to, looked_up=looked)
                if action.kind != "look up":
                    break
                assert action.needs not in looked
                looked.append(action.needs)
            assert action.kind in ("say", "converse")


# ---------- the owner who is not on the allowlist ----------

EVERY = pytest.mark.parametrize("platform, text_of", [
    (PLATFORM, lambda said: f"<@{ME}> {said}"), (slack_logic.PLATFORM, lambda said: f"<@{ME}> {said}"),
    (teams_logic.PLATFORM, lambda said: f"<at>{ME}</at> {said}")], ids=["discord", "slack", "teams"])


@EVERY
def test_an_owner_who_is_not_on_the_allowlist_may_say_the_two_control_words(platform, text_of):
    assert chat_logic.owner_word(platform, text_of("deadline 15 Jan"), bot_name=ME) == ("deadline", "15 Jan")
    assert chat_logic.owner_word(platform, text_of("stop watching"), bot_name=ME) == ("stop", "")


@EVERY
@pytest.mark.parametrize("said", ["", "re-review", "stop watching and re-review", "deadline: summarize it", "done",
                                  f"stop watching {LINK}", "stop watching https://www.overleaf.com/project/abc123",
                                  "what did you mean by issue 2?", "when is the deadline?"])
def test_and_nothing_else(platform, text_of, said):
    assert chat_logic.owner_word(platform, text_of(said), bot_name=ME) is None


@EVERY
def test_a_control_word_with_anything_attached_is_not_one(platform, text_of):
    assert chat_logic.owner_word(platform, text_of("deadline 15 Jan"), attached=True, bot_name=ME) is None


# ---------- a requester who asks about their task while it runs or waits ----------

def decided(platform, text, **known):
    """What `decide` ends on, with every look-up it asks for answered by "there is none"."""
    looked = []
    while True:
        action = chat_logic.decide(platform, text, [], bot_name=ME, looked_up=looked, **known)
        if action.kind != "look up":
            return action
        looked.append(action.needs)


@EVERY
@pytest.mark.parametrize("said", ["are you still there?", "where is my intro review?", "how long will it take?",
                                  "hello", "is it done yet?", "done?", ""])
def test_a_requester_with_a_task_under_way_gets_a_conversation_reply_about_it(platform, text_of, said):
    """The conversation reply is written from where the task stands. "done?" with no task under
    way is still about an invitation."""
    asked = decided(platform, text_of(said), own_task=True)
    assert (asked.kind, asked.own_task) == ("converse", True)
    without = decided(platform, text_of(said))
    assert (without.kind, without.own_task) == ("converse", False) or without.text == platform.nothing_waiting


@EVERY
def test_where_a_discussion_is_possible_a_question_stays_a_discussion(platform, text_of):
    """The conversation holds an earlier complete result: words are about that result."""
    assert decided(platform, text_of("where is my intro review?"), own_task=True, earlier_result=True).kind == "discuss"
    assert decided(platform, text_of(""), own_task=True, earlier_result=True).kind == "converse"    # no words


@EVERY
def test_a_task_under_way_changes_nothing_for_a_message_that_asks_for_something(platform, text_of):
    def known(text, **more):
        return decided(platform, text_of(text), own_task=True, **more)

    assert chat_logic.decide(platform, text_of(""), [("new.pdf", 1000)], bot_name=ME, own_task=True).kind == "review"
    assert known(LINK).kind == "fetch"
    assert known("re-review").text == platform.rereview_needs_paper
    assert known("summarize").kind == decided(platform, text_of("summarize")).kind   # a task word with no paper
    assert known("deadline 15 Jan", watching=True).kind == "control"
    assert known("done", pending=True).kind == "retry"
    assert known("https://www.overleaf.com/project/abc123").text == core.OVERLEAF_HELP
