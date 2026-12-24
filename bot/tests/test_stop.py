"""Stopping a task: "stop", "cancel", "cancel that", "never mind" or "forget it" from the requester
of a task (or the bot's owner) really stops it, and the reply is written from what the review queue
did, never by a model. "stop, <new note>" starts it again on the same paper. Shared code, so the
same on Discord, Slack and Teams. No model, platform or network: the reviewer is a stand-in that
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

PLATFORMS = pytest.mark.parametrize("platform", [discord_logic.PLATFORM, slack_logic.PLATFORM, teams_logic.PLATFORM],
                                    ids=["discord", "slack", "teams"])


# ---------- the rule: fixed words, like a control word ----------

@pytest.mark.parametrize("said", ["stop", "Stop.", "cancel", "cancel that", "Cancel that please", "never mind",
                                  "nevermind", "forget it", "please stop", "stop it", "stop the review", "abort",
                                  "cancel my request", "ok, cancel it", "stop now", "Never mind!", "forget about it"])
def test_the_stop_words_as_a_whole_message(said):
    assert chat_logic.stop_word(said) == ("stop", "")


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
    ("wait, review only section 3", "review only section 3")])
def test_stop_with_a_new_note_is_a_restart(said, note):
    assert chat_logic.stop_word(said) == ("restart", note)


@pytest.mark.parametrize("said", [
    "can you stop a task?", "stop?", "don't stop", "stop watching", "I can't stop thinking about section 3",
    "never mind the typos, what about the method?", "stop, I found a mistake in my draft", "cancel culture is a topic",
    "actually I think the result is fine", "thanks", "", None, "is it possible to cancel that?",
    "forget it, the reviewers will not care about that"])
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
            (inbox / "paper").mkdir()
            (inbox / "paper" / "main.tex").write_text("\\documentclass{article}", encoding="utf-8")
            return inbox / "paper"

        self.platform = platform
        self.handler = chat_logic.Handler(platform, core.ReviewQueue(review_fn=review), fetch=fetch)

    async def send(self, uid, text, files=(), link=None):
        """One message: decided by the shared rules and carried out by the shared handler."""
        async def say(reply):
            self.said.append(reply)

        async def deliver(label, result):
            self.delivered.append((uid, label, result.text))

        before, looked = len(self.said), []
        sizes = [(f.filename, len(f.content)) for f in files]
        while True:
            action = chat_logic.decide(self.platform, text, sizes, looked_up=looked,
                                       own_task=self.handler.queue.standing(uid) is not None)
            if action.kind != "look up":
                break
            looked.append(action.needs)
        if link is not None:
            action = chat_logic.Action("fetch", action.note, link=link)
        await self.handler.carry_out(uid, action, list(files), say, deliver, said=action.note,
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
            "Stopped the review of `OPERA.pdf`. No result will be posted, and my copy of the paper is deleted."]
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
            "Took the summary of `OPERA.pdf` out of the queue before it started. My copy of the paper is deleted."]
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
            "You have no task running or waiting. A task can be stopped by the person who asked for it or by the "
            "bot's owner."]
        assert world.handler.queue.standing("alice").running and world.ended_runs == 0
        assert await world.send("olga", "stop") == [
            "Stopped the review of `OPERA.pdf` that another member asked for. No result will be posted; they are "
            "told that it was stopped."]
        assert world.ended_runs == 1
        assert world.delivered == [("alice", "OPERA.pdf", "The bot's owner stopped this review before it finished. "
                                    "Nothing was written.")]
    play(platform, scene)


@PLATFORMS
def test_with_nothing_running_stop_costs_no_model_call_and_says_so(platform, play):
    async def scene(world):
        assert await world.send("alice", "stop") == ["Nothing of yours is running or waiting, so there's nothing to stop."]
        assert await world.send("alice", "never mind") == ["Nothing of yours is running or waiting, so there's "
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
    assert 'Stop a task: its requester, or the bot\'s owner, sends "stop" or "cancel" as the whole message' in facts
    assert "Cancel, stop or pause a task once it has been taken" not in facts
    assert "I cannot pause a task" in facts
    assert '- Stop a task: say "stop" or "cancel".' in " ".join(chat_logic.help_text(platform).split())
    system = " ".join(replies.CONVERSATION_SYSTEM.split())
    assert "A task cannot be cancelled, stopped or paused" not in system
    assert 'the words "stop" or "cancel" sent on their own do that, and that message never reaches you' in system
    assert "Never say that something was done, started, stopped, cancelled" in system
