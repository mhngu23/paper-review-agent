"""Stopping a task: "stop", "cancel", "cancel that", "never mind" or "forget it" from the requester
of a task (or the bot's owner) really stops it, and the reply is written from what the review queue
did, never by a model. "stop, <new note>" starts it again on the same paper. Shared code, so the
same on Discord, Slack, Teams and Zalo. No model, platform or network: the reviewer is a stand-in that
runs until it is released or ended.
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import chat_logic  # noqa: E402
import core  # noqa: E402
import discord_logic  # noqa: E402
import replies  # noqa: E402
import slack_logic  # noqa: E402
import teams_logic  # noqa: E402
import zalo_logic  # noqa: E402

PLATFORMS = pytest.mark.parametrize("platform", [discord_logic.PLATFORM, slack_logic.PLATFORM, teams_logic.PLATFORM,
                                                 zalo_logic.PLATFORM], ids=["discord", "slack", "teams", "zalo"])


# ---------- the rule: fixed words, like a control word ----------

@pytest.mark.parametrize("said", [
    "stop", "Stop.", "cancel", "cancel that", "Cancel that please", "please stop", "stop it", "stop the review",
    "abort", "cancel my request", "ok, cancel it", "stop now",
    # with words that go with a stop and say nothing more (review 2, S1)
    "cancel the review, thanks", "stop the review now, thanks", "please cancel the review for today",
    "stop the review right now", "abort the review immediately", "ok stop the review asap", "cancel the check, sorry",
    "stop. thanks", "Stop, please.", "cancel it for now"])
def test_stop_or_cancel_as_the_whole_message_stops_wherever_it_is_said(said):
    assert chat_logic.stop_word(said) == ("stop", "")


@pytest.mark.parametrize("said, more", [
    ("never mind", ""), ("nevermind", ""), ("forget it", ""), ("Never mind!", ""), ("forget about it", ""),
    # a stop word and other words that ask for nothing: a stop, never a restart (review 1, item 11; review 2, S1)
    ("never mind, just kidding", "just kidding"),
    ("never mind, just ignore my last message", "just ignore my last message"),
    ("cancel that, do not worry about it", "do not worry about it"),
    ("cancel that, do not worry", "do not worry"),
    ("stop the review, I uploaded the wrong file", "I uploaded the wrong file"),
    ("stop the run, wrong paper", "wrong paper"), ("cancel, wrong file", "wrong file"),
    ("forget it, try to finish quickly", "try to finish quickly"),
    ("stop, I found a mistake in my draft", "I found a mistake in my draft"),
    ("forget it, the reviewers will not care about that", "the reviewers will not care about that"),
    ("stop, check your DMs", "check your DMs"), ("stop and do it again", "and do it again"),
    ("cancel it - we changed the title", "we changed the title")])
def test_a_soft_word_or_a_stop_with_other_words_stops_only_and_only_ones_own_task(said, more):
    assert chat_logic.stop_word(said) == ("mine", more)


@pytest.mark.parametrize("said", ["stop all", "cancel everything", "stop all tasks"])
def test_stop_all(said):
    assert chat_logic.stop_word(said) == ("all", "")


@pytest.mark.parametrize("said, note", [
    ("stop, review only the introduction instead", "review only the introduction instead"),
    ("cancel that and summarize it instead", "summarize it instead"),
    ("Stop. Focus on the experiments.", "Focus on the experiments."),
    ("actually focus on the experiments", "focus on the experiments"),
    ("Actually, only review the introduction", "only review the introduction"),
    ("never mind, just check the references", "just check the references"),
    ("wait, review only section 3", "review only section 3"),
    ("cancel that and just summarize it", "just summarize it"),
    ("stop, only the introduction please", "only the introduction please"),
    ("never mind - a summary is enough", "a summary is enough"),
    ("stop the review. Check the references instead", "Check the references instead"),
    ("on second thought, skip the related work", "skip the related work"),
    ("actually, just the abstract", "just the abstract")])
def test_stop_with_a_new_note_is_a_restart(said, note):
    assert chat_logic.stop_word(said) == ("restart", note)


@pytest.mark.parametrize("said", [
    "can you stop a task?", "stop?", "don't stop", "stop watching", "I can't stop thinking about section 3",
    "never mind the typos, what about the method?", "cancel culture is a topic",
    "actually I think the result is fine", "thanks", "", None, "is it possible to cancel that?",
    # ordinary words that used to restart a running task (review 1, item 11)
    "stop with the jokes", "oh, only the authors can see it, right", "sorry, just the one file",
    "wait, skip the meeting today", "stop reviewing", "actually, look at this", "wait, do it tomorrow",
    "sorry, try the other file", "hmm, with the appendix it is long", "stop, review only the introduction?"])
def test_anything_else_is_not_a_stop(said):
    assert chat_logic.stop_word(said) is None


@PLATFORMS
def test_the_rules_take_a_stop_before_a_discussion_or_a_conversation_and_a_restart_only_with_a_task(platform):
    for known in ({}, {"earlier_result": True, "looked_up": ("earlier result",)}, {"own_task": True}):
        action = chat_logic.decide(platform, "cancel that", [], **known)
        assert (action.kind, action.word) == ("stop", ("stop", ""))
    restart = chat_logic.decide(platform, "stop, review only the introduction instead", [], own_task=True)
    assert (restart.kind, restart.word) == ("stop", ("restart", "review only the introduction instead"))
    looked = ("earlier result", "earlier paper", "waiting link")
    without = chat_logic.decide(platform, "actually focus on the experiments", [], looked_up=looked)
    assert without.kind == "converse"                          # nothing of theirs to start again
    # The soft words and a stop with more words need a task of one's own, asked for in this place.
    for said in ("never mind", "forget it, the reviewers will not care about that", "never mind, just kidding",
                 "stop, review only the introduction instead"):
        assert chat_logic.decide(platform, said, [], looked_up=looked).kind == "converse", said
        assert chat_logic.decide(platform, said, [], looked_up=looked, own_task=True, task_here=False).kind == "converse"
        assert chat_logic.decide(platform, said, [], looked_up=looked, own_task=True).kind == "stop", said
        talk = chat_logic.decide(platform, said, [], looked_up=looked, earlier_result=True, own_task=True, task_here=False)
        assert talk.kind == "discuss", said                    # in the thread of an older result it is discussion
    assert chat_logic.decide(platform, "cancel", [], own_task=True, task_here=False).kind == "stop"
    assert chat_logic.decide(platform, "stop", [("p.pdf", 10)]).kind == "review"     # a paper is a request


def test_stop_watching_stays_a_control_word():
    action = chat_logic.decide(slack_logic.PLATFORM, "stop watching", [], watching=True, own_task=True)
    assert action.kind == "control"
    assert chat_logic.decide(slack_logic.PLATFORM, "stop watching", [], own_task=True,
                             looked_up=("earlier result",)).kind == "converse"


# ---------- carried out by the shared handler ----------

class Paper:
    def __init__(self, filename):
        self.filename, self.content = filename, b"%PDF-1.4 test"


class Link:
    label = "alice/paper"


class World:
    """A shared handler whose reviewer runs until released or ended, whose fetch waits until told,
    and what was said, delivered and reported as states."""

    def __init__(self, platform):
        self.said, self.delivered, self.states = [], [], []
        self.release, self.running, self.fetching, self.fetched = (asyncio.Event(), asyncio.Event(),
                                                                   asyncio.Event(), asyncio.Event())
        self.notes, self.ended_runs, self.loop = [], 0, asyncio.get_running_loop()

        async def review(paper, *, note=None, **given):
            self.notes.append(note)
            self.running.set()
            try:
                await self.release.wait()
            except asyncio.CancelledError:
                self.ended_runs += 1
                raise
            return core.ReviewResult(f"# Review\n({note})", 0.1, 3, False, "success")

        def fetch(link, inbox, **given):            # in a thread, as the real one
            self.loop.call_soon_threadsafe(self.fetching.set)
            asyncio.run_coroutine_threadsafe(self.fetched.wait(), self.loop).result(10)
            if self.fetch_fails:
                raise core.SourceError("I couldn't download it.")
            (inbox / "paper").mkdir()
            (inbox / "paper" / "main.tex").write_text("\\documentclass{article}", encoding="utf-8")
            return inbox / "paper"

        self.platform, self.fetch_fails = platform, False
        self.handler = chat_logic.Handler(platform, core.ReviewQueue(review_fn=review), fetch=fetch)

    async def send(self, uid, text, files=(), link=None, place=None):
        """One message: decided by the shared rules and carried out by the shared handler. place:
        the channel or direct message it is in, when the scene has more than one."""
        async def say(reply):
            self.said.append(reply)

        async def deliver(label, result):
            self.delivered.append((uid, label, result.text))

        before, looked = len(self.said), []
        sizes = [(f.filename, len(f.content)) for f in files]
        while True:
            action = chat_logic.decide(self.platform, text, sizes, looked_up=looked,
                                       own_task=self.handler.has_task(uid),
                                       task_here=self.handler.task_here(uid, place))
            if action.kind != "look up":
                break
            looked.append(action.needs)
        if link is not None:
            action = chat_logic.Action("fetch", action.note, link=link)
        await self.handler.carry_out(uid, action, list(files), say, deliver, said=action.note, place=place,
                                     on_state=lambda state: self.states.append((uid, state)))
        return self.said[before:]


@pytest.fixture
def play(monkeypatch, tmp_path):
    """play(platform, scene): run the scene with a worker; afterwards no copy of any paper is left."""
    async def no_model(system, prompt):
        raise AssertionError("a stop is answered from what the queue did, never by a model")

    def go(platform, scene, model=no_model, style="template"):
        monkeypatch.setenv(platform.allowed_env, "alice,bob,olga")
        monkeypatch.setenv(platform.owners_env, "olga")
        monkeypatch.setenv("ACK_STYLE", style)
        monkeypatch.setattr(replies, "_ask", model)
        monkeypatch.setattr(core, "WORK_ROOT", tmp_path / "work")

        async def run():
            world = World(platform)
            worker = asyncio.create_task(world.handler.queue.worker())
            try:
                await scene(world)
            finally:
                world.release.set()
                world.fetched.set()
                await asyncio.wait_for(world.handler.queue._queue.join(), 5)
                worker.cancel()
        asyncio.run(run())
        left = list((tmp_path / "work").iterdir()) if (tmp_path / "work").exists() else []
        assert left == [], "a copy of a paper was left behind"
    return go


@PLATFORMS
def test_stop_while_the_task_runs_ends_it_and_says_so_from_what_the_queue_did(platform, play):
    async def scene(world):
        await world.send("alice", "", [Paper("OPERA.pdf")])
        await world.running.wait()
        assert await world.send("alice", "cancel that") == [
            "Stopped the review of `OPERA.pdf`. No result will be posted, and I'm deleting my copy of the paper."]
        assert world.ended_runs == 1 and world.handler.queue.standing("alice") is None
        assert ("alice", core.STOPPED) in world.states and ("alice", core.FAILED) not in world.states
        # twice: nothing is claimed the second time
        assert await world.send("alice", "stop") == [
            "Nothing of yours is running or waiting, so there's nothing to stop. The review of `OPERA.pdf` was "
            "stopped a moment ago."]
        world.release.set()
        await world.handler.queue._queue.join()
        assert world.delivered == []                               # nothing partial, nothing late
    play(platform, scene)


@PLATFORMS
def test_stop_while_the_task_waits_takes_it_out_of_the_queue(platform, play):
    async def scene(world):
        await world.send("bob", "", [Paper("first.pdf")])
        await world.send("alice", "summarize this", [Paper("OPERA.pdf")])
        await world.running.wait()
        assert await world.send("alice", "never mind") == [
            "Took the summary of `OPERA.pdf` out of the queue before it started. I'm deleting my copy of the paper."]
        world.release.set()
        await world.handler.queue._queue.join()
        assert [(who, label) for who, label, _ in world.delivered] == [("bob", "first.pdf")]
        assert world.notes == [None]                               # alice's task never ran
    play(platform, scene)


@PLATFORMS
def test_stop_during_the_fetch_means_the_task_never_starts(platform, play):
    async def scene(world):
        asking = asyncio.create_task(world.send("alice", "review this", link=Link()))
        await world.fetching.wait()
        assert await world.send("alice", "stop") == [
            "Stopped. The review of `alice/paper` will not start, and the copy I was fetching is deleted as soon "
            "as the download ends."]
        world.fetched.set()
        await asking
        assert len(world.said) == 1                                # no first reply for a request that was stopped
        assert world.handler.queue.standing("alice") is None and world.notes == []
        assert world.states[-1] == ("alice", core.DROPPED)
    play(platform, scene)


@PLATFORMS
@pytest.mark.parametrize("said", ["never mind", "stop, I uploaded the wrong file"])
def test_the_softer_stop_words_count_during_the_fetch_too(platform, said, play):
    async def scene(world):
        asking = asyncio.create_task(world.send("alice", "", link=Link()))
        await world.fetching.wait()
        assert (await world.send("alice", said))[0].startswith("Stopped. The review of `alice/paper` will not start")
        world.fetched.set()
        await asking
        assert len(world.said) == 1 and world.notes == []
    play(platform, scene)


@PLATFORMS
def test_a_fetch_that_fails_after_a_stop_is_not_mentioned(platform, play):
    async def scene(world):
        world.fetch_fails = True
        asking = asyncio.create_task(world.send("alice", "", link=Link()))
        await world.fetching.wait()
        await world.send("alice", "stop")
        world.fetched.set()
        await asking
        assert len(world.said) == 1
    play(platform, scene)


@PLATFORMS
def test_a_new_note_and_a_question_during_the_fetch_are_about_the_request_being_prepared(platform, play):
    async def scene(world):
        asking = asyncio.create_task(world.send("alice", "", link=Link()))
        await world.fetching.wait()
        assert await world.send("alice", "how is it going so far?") == [
            "The review of `alice/paper` hasn't started yet. I'm still getting the paper ready for it."]
        assert await world.send("alice", "actually focus on the proofs") == [
            "The review of `alice/paper` hasn't started yet. It will run with your new note: \"focus on the proofs\"."]
        world.fetched.set()
        await asking
        await world.running.wait()
        assert world.notes == ["focus on the proofs"]
        world.release.set()
    play(platform, scene)


@PLATFORMS
def test_stop_after_the_result_says_that_it_had_finished(platform, play):
    async def scene(world):
        await world.send("alice", "", [Paper("OPERA.pdf")])
        world.release.set()
        await world.handler.queue._queue.join()
        assert await world.send("alice", "cancel") == [
            "The review of `OPERA.pdf` had already finished: its result is posted. Nothing else of yours is running "
            "or waiting."]
        assert len(world.delivered) == 1
    play(platform, scene)


@PLATFORMS
def test_another_member_cannot_stop_a_task_and_the_owner_can(platform, play):
    async def scene(world):
        await world.send("alice", "", [Paper("OPERA.pdf")])
        await world.running.wait()
        assert await world.send("bob", "stop") == [
            "Nothing of yours is running. Only the person who asked for a task, or the bot's owner, can stop it."]
        assert world.handler.queue.standing("alice").running and world.ended_runs == 0
        assert await world.send("olga", "never mind") != []         # a soft word of the owner's ends nothing
        assert world.handler.queue.standing("alice").running and world.ended_runs == 0
        assert await world.send("olga", "stop") == [
            "Stopped the review of `OPERA.pdf`, which someone else had asked for. I've told them."]
        assert world.ended_runs == 1
        assert world.delivered == [("alice", "OPERA.pdf", "The bot's owner stopped this review before it finished, "
                                    "so there is no result.")]
    play(platform, scene)


@PLATFORMS
def test_with_nothing_running_stop_costs_no_model_call_and_says_so(platform, play):
    async def scene(world):
        assert await world.send("alice", "stop") == ["Nothing of yours is running or waiting, so there's nothing to stop."]
        assert await world.send("alice", "cancel that") == ["Nothing of yours is running or waiting, so there's "
                                                            "nothing to stop."]
    play(platform, scene)


@PLATFORMS
def test_stop_with_a_new_note_starts_the_task_again_on_the_same_paper(platform, play):
    async def scene(world):
        await world.send("alice", "", [Paper("OPERA.pdf")])
        await world.running.wait()
        world.running.clear()
        assert await world.send("alice", "stop, review only the introduction instead") == [
            "Stopped the review of `OPERA.pdf` and started it again with your new note: \"review only the "
            "introduction instead\". Nothing of the first run will be posted."]
        await world.running.wait()
        assert world.notes == [None, "review only the introduction instead"] and world.ended_runs == 1
        world.release.set()
        await world.handler.queue._queue.join()
        assert world.delivered == [("alice", "OPERA.pdf", "# Review\n(review only the introduction instead)")]
    play(platform, scene)


@PLATFORMS
def test_a_new_note_for_a_task_that_still_waits_changes_it_without_stopping_anything(platform, play):
    async def scene(world):
        await world.send("bob", "", [Paper("first.pdf")])
        await world.send("alice", "", [Paper("OPERA.pdf")])
        await world.running.wait()
        assert await world.send("alice", "actually focus on the experiments") == [
            "The review of `OPERA.pdf` hasn't started yet. It will run with your new note: \"focus on the "
            "experiments\"."]
        assert await world.send("alice", "cancel that and summarize it instead") == [
            "The summary of `OPERA.pdf` hasn't started yet. It will run with your new note: \"summarize it "
            "instead\"."]
        world.release.set()
        await world.handler.queue._queue.join()
        assert world.notes == [None, "summarize it instead"] and world.ended_runs == 0
    play(platform, scene)


@PLATFORMS
def test_a_second_request_while_one_runs_is_still_refused_and_told_how_to_stop_the_first(platform, play):
    async def scene(world):
        await world.send("alice", "", [Paper("OPERA.pdf")])
        await world.running.wait()
        assert await world.send("alice", "", [Paper("second.pdf")]) == [
            "I haven't finished the review of `OPERA.pdf` yet, so I can't start another task for you now. Ask me "
            "again once it's posted, or say \"stop\" to end it first."]
    play(platform, scene)


@PLATFORMS
def test_a_question_about_stopping_is_a_conversation_reply_that_cannot_claim_a_stop(platform, play):
    async def model(system, prompt):
        return "Sure, I've cancelled it."

    async def scene(world):
        await world.send("alice", "", [Paper("OPERA.pdf")])
        await world.running.wait()
        said = await world.send("alice", "can you cancel it?")           # the model's claim is not sent
        assert said == ['Say "stop" on its own and I\'ll end it. I\'ve just started the review of `OPERA.pdf`.']
        assert world.handler.queue.standing("alice").running
    play(platform, scene, model, style="model")


# ---------- what the bot says about itself ----------

@PLATFORMS
def test_the_fact_sheet_the_help_text_and_the_prompt_say_what_stop_really_does(platform):
    facts = chat_logic.fact_sheet(platform)
    assert 'Stop a task: its requester sends "stop" or "cancel" as the whole message, anywhere I can read them' in facts
    assert "only in the place the task was asked in" in facts                 # the soft words and a new note
    assert "Other words after a stop word only stop" in facts
    assert ('The bot\'s owner can stop other people\'s tasks: "stop" as the whole message stops the tasks asked for '
            'in the place where the owner says it, and "stop all" stops every task') in facts
    assert "I post progress updates and then the result" not in facts          # untrue on Teams: the platforms say it
    assert ("progress updates" in facts) == (platform is not teams_logic.PLATFORM or "no progress updates" in facts)
    assert "Cancel, stop or pause a task once it has been taken" not in facts
    assert "I cannot pause a task" in facts
    assert '- Stop a task: say "stop" or "cancel".' in " ".join(chat_logic.help_text(platform).split())
    system = " ".join(replies.CONVERSATION_SYSTEM.split())
    assert "A task cannot be cancelled, stopped or paused" not in system
    assert 'the words "stop" or "cancel" sent on their own do that, and that message never reaches you' in system
    assert "Never say that something was done, started, stopped, cancelled" in system


# ---------- review of 2026-12-25 ----------

@PLATFORMS
@pytest.mark.parametrize("said, hint", [
    ("stop the review, I uploaded the wrong file", ""), ("never mind, just kidding", ""),
    ("cancel that, do not worry", ""), ("cancel the review, thanks", ""),
    ("forget it, try to finish quickly", chat_logic.HOW_TO_RESTART)])
def test_a_stop_with_other_words_stops_and_starts_nothing_again(platform, said, hint, play):
    async def scene(world):
        await world.send("alice", "focus on the method", [Paper("OPERA.pdf")])
        await world.running.wait()
        assert await world.send("alice", said) == [
            "Stopped the review of `OPERA.pdf`. No result will be posted, and I'm deleting my copy of the paper." + hint]
        world.release.set()
        await world.handler.queue._queue.join()
        assert world.notes == ["focus on the method"] and world.ended_runs == 1 and world.delivered == []
    play(platform, scene)


def test_the_hint_says_how_to_ask_for_another_focus():
    assert chat_logic.HOW_TO_RESTART == (' I only stopped it. For another focus, send the paper again with a note '
                                         'such as "review only the introduction".')


@PLATFORMS
def test_a_paper_is_named_only_in_the_place_its_task_was_asked_in(platform, play):
    """Alice sends a paper in a direct message. In a channel nothing the bot says names it."""
    async def scene(world):
        await world.send("alice", "", [Paper("secret-draft.pdf")], place="dm-alice")
        await world.running.wait()
        assert await world.send("alice", "are you still there?", place="dm-alice") == [
            "I've just started the review of `secret-draft.pdf`."]
        assert await world.send("alice", "are you still there?", place="channel") == ["I've just started your review."]
        assert await world.send("alice", "", [Paper("other.pdf")], place="channel") == [
            "I haven't finished your review yet, so I can't start another task for you now. Ask me again once "
            "it's posted, or say \"stop\" to end it first."]
        # A soft word or a new note said elsewhere is not about this task: it goes on.
        for said in ("never mind", "actually focus on section 3", "forget it, the proof is fine"):
            reply = await world.send("alice", said, place="channel")
            assert "secret-draft" not in " ".join(reply) and "topped" not in " ".join(reply), said
        assert world.handler.queue.standing("alice").running and world.ended_runs == 0
        assert world.notes == [None]
        # "stop" as the whole message works anywhere, and still names nothing there.
        assert await world.send("alice", "stop", place="channel") == [
            "Stopped your review. No result will be posted, and I'm deleting my copy of the paper."]
        assert await world.send("alice", "stop", place="channel") == [
            "Nothing of yours is running or waiting, so there's nothing to stop. Your review was stopped a moment ago."]
        assert await world.send("alice", "stop", place="dm-alice") == [
            "Nothing of yours is running or waiting, so there's nothing to stop. The review of `secret-draft.pdf` "
            "was stopped a moment ago."]
        assert not any("secret-draft" in line for line in world.said[1:] if "your review" in line.lower())
    play(platform, scene)


@PLATFORMS
def test_the_owners_stop_ends_the_tasks_of_the_place_it_is_said_in_and_stop_all_every_task(platform, play):
    async def scene(world):
        await world.send("alice", "", [Paper("a.pdf")], place="dm-alice")
        await world.running.wait()
        await world.send("bob", "summarize this", [Paper("b.pdf")], place="channel")
        assert await world.send("olga", "stop", place="elsewhere") == [
            'No task was asked for here, so I stopped nothing. To stop every task, say "stop all".']
        assert world.ended_runs == 0 and world.handler.queue.standing("bob") is not None
        assert await world.send("olga", "stop", place="channel") == [
            "Stopped the summary of `b.pdf`, which someone else had asked for. I've told them."]
        assert world.handler.queue.standing("bob") is None and world.handler.queue.standing("alice").running
        # "stop all" from a channel: the task of a direct message is stopped, and its paper is not named.
        assert await world.send("olga", "stop all", place="channel") == [
            "Stopped a review, which someone else had asked for. I've told them."]
        assert world.ended_runs == 1 and not world.handler.queue.has_jobs()
        assert sorted((who, label) for who, label, _ in world.delivered) == [("alice", "a.pdf"), ("bob", "b.pdf")]
    play(platform, scene)


@PLATFORMS
def test_an_owner_who_is_not_on_the_allowlist_can_stop_tasks_and_nothing_else(platform, play, monkeypatch):
    async def scene(world):
        handler = world.handler
        handler.allowed_users = {"alice", "bob"}                    # olga owns the bot and is not on the list
        said = []

        async def say(text):
            said.append(text)

        async def deliver(label, result):
            world.delivered.append(("olga", label, result.text))

        await world.send("alice", "", [Paper("a.pdf")], place="channel")
        await world.running.wait()
        refusal = handler.refusal("olga")
        for text in ("never mind", "stop, review only the introduction instead", "hello", "can you stop it?"):
            await handler.handle("olga", text, [], [], say, deliver, place="channel")
            assert said[-1] == refusal, text
        await handler.handle("olga", "stop", [Paper("x.pdf")], [], say, deliver, place="channel")
        assert said[-1] == refusal and handler.queue.standing("alice").running
        assert await handler.owner_only("mallory", "stop", place="channel") is None      # not an owner
        await handler.handle("olga", "stop", [], [], say, deliver, place="channel")
        assert said[-1] == "Stopped the review of `a.pdf`, which someone else had asked for. I've told them."
        assert world.ended_runs == 1
    play(platform, scene)


@PLATFORMS
def test_a_requester_behind_another_task_is_told_how_many_are_ahead_never_starting_now(platform, play):
    async def scene(world):
        await world.send("bob", "", [Paper("first.pdf")])
        await world.running.wait()
        (first_reply,) = await world.send("alice", "", [Paper("OPERA.pdf")])
        assert "1 request ahead of yours" in first_reply and "tarting now" not in first_reply
        (third,) = await world.send("olga", "summarize", [Paper("third.pdf")])
        assert "2 requests ahead of yours" in third and "tarting now" not in third
    play(platform, scene)


# ---------- "cancel" for a link that waits on an invitation ----------

@PLATFORMS
@pytest.mark.parametrize("said", ["cancel", "never mind", "stop", "forget it", "cancel that, thanks"])
def test_cancel_as_a_reply_to_the_access_request_forgets_the_link_and_never_retries_it(platform, said):
    action = chat_logic.decide(platform, said, [], pending=True, reply_to=chat_logic.ACCESS_REQUEST)
    assert action.kind == "forget"
    assert chat_logic.decide(platform, said, [], pending=True).kind == "forget"          # said on its own, no task
    # With a task of one's own, "stop" said on its own is about the task.
    assert chat_logic.decide(platform, said, [], pending=True, own_task=True).kind == "stop"
    assert chat_logic.decide(platform, said, [], pending=True, own_task=True,
                             reply_to=chat_logic.ACCESS_REQUEST).kind == "forget"
    assert chat_logic.decide(platform, "done", [], pending=True, reply_to=None).kind == "retry"


@pytest.mark.parametrize("platform", [slack_logic.PLATFORM, teams_logic.PLATFORM], ids=["slack", "teams"])
def test_cancel_drops_the_waiting_link_and_a_later_done_starts_nothing(platform, monkeypatch):
    monkeypatch.setenv(platform.allowed_env, "alice")
    monkeypatch.setenv("ACK_STYLE", "template")
    fetched, said = [], []

    def fetch(link, inbox, **given):
        fetched.append(link)
        raise core.AccessNeeded(link, "review-bot")

    async def say(text):
        said.append(text)

    async def deliver(label, result):
        raise AssertionError("nothing is reviewed")

    async def go():
        handler = chat_logic.Handler(platform, core.ReviewQueue(), fetch=fetch)
        await handler.handle("alice", "https://github.com/alice/private-paper", [], [], say, deliver, place="c1")
        assert "alice" in handler.pending and len(fetched) == 1
        await handler.handle("alice", "cancel", [], [], say, deliver, place="c1")
        assert said[-1] == chat_logic.LINK_FORGOTTEN and handler.pending == {}
        await handler.handle("alice", "done", [], [], say, deliver, place="c1")
        assert len(fetched) == 1 and said[-1] == platform.nothing_waiting
    asyncio.run(go())


# ---------- several requests being prepared (review of the zalo branch, findings 1 and 13, "stop all") ----------

class SlowPaper(Paper):
    """A paper whose download ends when `gate` is set, with an error when `fails`."""

    def __init__(self, filename, fails=False):
        super().__init__(filename)
        self.gate, self.fails = asyncio.Event(), fails

    async def save(self, path):
        await self.gate.wait()
        if self.fails:
            raise RuntimeError("gone")
        path.write_bytes(self.content)


async def begin(world, uid, text, paper, place=None):
    """Send a request and let it get to its download."""
    asking = asyncio.ensure_future(world.send(uid, text, [paper], place=place))
    await asyncio.sleep(0.01)
    return asking


async def ended(*asking):
    for paper, request in asking:
        paper.gate.set()
        await asyncio.gather(request, return_exceptions=True)


@PLATFORMS
def test_a_stopped_request_stays_stopped_when_a_later_one_fails(platform, play):
    async def scene(world):
        a, b = SlowPaper("a.pdf"), SlowPaper("b.pdf", fails=True)
        first = await begin(world, "alice", "review this", a)
        assert (await world.send("alice", "stop"))[0].startswith("Stopped. The review of `a.pdf` will not start")
        second = await begin(world, "alice", "summarize this", b)
        await ended((b, second), (a, first))
        assert world.notes == [] and not world.handler.queue.has_jobs()
    play(platform, scene)


@PLATFORMS
def test_a_new_request_after_a_stopped_one_can_be_stopped_too(platform, play):
    async def scene(world):
        a, b = SlowPaper("a.pdf"), SlowPaper("b.pdf")
        first = await begin(world, "alice", "review this", a)
        await world.send("alice", "stop")
        second = await begin(world, "alice", "summarize this", b)
        said = await world.send("alice", "stop")
        assert len(said) == 1 and said[0].startswith("Stopped. The summary of `b.pdf` will not start")
        await ended((a, first), (b, second))
        assert world.notes == [] and not world.handler.queue.has_jobs()
    play(platform, scene)


@PLATFORMS
def test_a_request_can_still_be_stopped_after_another_one_failed(platform, play):
    async def scene(world):
        a, b = SlowPaper("a.pdf"), SlowPaper("b.pdf", fails=True)
        first = await begin(world, "alice", "review this", a)
        second = await begin(world, "alice", "summarize this", b)
        await ended((b, second))
        assert (await world.send("alice", "stop"))[0].startswith("Stopped. The review of `a.pdf` will not start")
        await ended((a, first))
        assert world.notes == [] and not world.handler.queue.has_jobs()
    play(platform, scene)


@PLATFORMS
def test_stop_ends_every_request_and_the_running_task_and_names_each(platform, play):
    async def scene(world):
        await world.send("alice", "", [Paper("run.pdf")])
        await world.running.wait()
        a, b = SlowPaper("a.pdf"), SlowPaper("b.pdf")
        first, second = await begin(world, "alice", "review it", a), await begin(world, "alice", "summarize it", b)
        said, = await world.send("alice", "stop")
        assert all(name in said for name in ("`run.pdf`", "`a.pdf`", "`b.pdf`"))
        await ended((a, first), (b, second))
        assert world.ended_runs == 1 and world.notes == [None] and world.delivered == []
    play(platform, scene)


@PLATFORMS
def test_the_softer_words_stop_only_what_was_asked_for_in_that_place(platform, play):
    async def scene(world):
        await world.send("alice", "", [Paper("run.pdf")], place="dm")
        await world.running.wait()
        a = SlowPaper("a.pdf")
        first = await begin(world, "alice", "review it", a, place="channel")
        said, = await world.send("alice", "never mind", place="channel")
        assert "`a.pdf`" in said and "your review" not in said
        await ended((a, first))
        assert world.ended_runs == 0 and world.handler.queue.standing("alice").running
    play(platform, scene)


@PLATFORMS
def test_the_owners_stop_reaches_requests_that_are_still_being_fetched(platform, play):
    async def scene(world):
        a, b, c = SlowPaper("a.pdf"), SlowPaper("b.pdf"), SlowPaper("c.pdf")
        first = await begin(world, "alice", "review it", a, place="dm-alice")
        second = await begin(world, "bob", "summarize it", b, place="channel")
        assert await world.send("olga", "stop", place="elsewhere") == [chat_logic.NOT_HERE]
        assert await world.send("mallory", "stop all", place="channel") == [chat_logic.NOT_YOURS]
        said = await world.send("olga", "stop", place="channel")
        assert said == ["The bot's owner stopped this summary before it finished, so there is no result.",
                        "Stopped the summary of `b.pdf`, which someone else had asked for. I've told them."]
        mine = await begin(world, "olga", "review it", c, place="channel")
        told, answer = await world.send("olga", "stop all", place="channel")
        assert "The bot's owner stopped this review" in told
        assert "The review of `c.pdf` will not start" in answer and "Stopped a review, which someone else" in answer
        assert "a.pdf" not in answer and "b.pdf" not in answer
        await ended((a, first), (b, second), (c, mine))
        assert world.notes == [] and not world.handler.queue.has_jobs()
    play(platform, scene)


@PLATFORMS
def test_a_task_that_never_ran_is_not_said_to_have_finished(platform, play):
    async def scene(world):
        async def say(text):
            world.said.append(text)
        # the task was there when the message was decided on, and its fetch has failed since
        action = chat_logic.Action("converse", "is it done?", own_task=True)
        await world.handler.carry_out("alice", action, [], say, None, said="is it done?")
        assert world.said == [platform.how]
    play(platform, scene)
