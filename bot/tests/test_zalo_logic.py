"""What the Zalo front end does with an update, as a requester sees it.

`Front.on_update` is driven with updates shaped as Zalo's documentation gives them, a fake Zalo
API that collects what was sent, a fake repository fetch and a fake reviewer. No network, no
Zalo, no model.
"""

import asyncio
import itertools
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import chat_logic  # noqa: E402
import core  # noqa: E402
import replies  # noqa: E402
import zalo_logic  # noqa: E402

LINK = "https://github.com/alice/paper"
PDF = b"%PDF-1.4 test"
IDS = itertools.count(1)


def update(event, uid="alice", chat=None, group=False, message_id=None, is_bot=False, **fields):
    """An update as getUpdates gives it in `result` (bot.zaloplatforms.com/docs/webhook)."""
    return {"event_name": f"message.{event}.received",
            "message": {"message_id": message_id or f"m{next(IDS)}", "date": 1750316131602,
                        "from": {"id": uid, "display_name": uid.title(), "is_bot": is_bot},
                        "chat": {"id": chat or uid, "chat_type": "GROUP" if group else "PRIVATE"}, **fields}}


class FakeZalo:
    """Stands in for bot/zalo_bot.Zalo. `stored` maps a file address to its bytes."""

    def __init__(self):
        self.sent, self.files, self.typed, self.stored, self.downloads = [], [], [], {}, []
        self.refuse_message = self.refuse_file = None      # an error code, or None

    async def send_message(self, chat, text):
        if self.refuse_message and text != self.allow:
            raise zalo_logic.ZaloError(self.refuse_message, "refused")
        self.sent.append((chat, text))

    allow = None

    async def send_file(self, chat, name, data, caption):
        if self.refuse_file:
            raise zalo_logic.ZaloError(self.refuse_file, "refused")
        self.files.append((chat, name, data, caption))

    async def typing(self, chat):
        self.typed.append(chat)

    async def download(self, url):
        self.downloads.append(url)
        return self.stored.get(url)


class GitHub:
    def __init__(self):
        self.visible = {"alice/paper"}

    def __call__(self, link, dest, *, requester_is_owner=False):
        if f"{link.owner}/{link.repo}" not in self.visible:
            raise core.AccessNeeded(link, "review-bot")
        path = Path(dest) / "repo.zip"
        path.write_bytes(b"PK")
        return path


class World:
    def __init__(self):
        self.zalo, self.github, self.runs = FakeZalo(), GitHub(), []
        self.answer, self.error, self.gate, self.stage = "# Review: X", False, None, None
        self.front = zalo_logic.Front(
            zalo_logic.Handler(core.ReviewQueue(review_fn=self._review), fetch=self.github), self.zalo,
            bot_name="Bot Research")
        self.tasks = []

    async def _review(self, paper, *, task="review", note=None, previous_review=None, on_stage=None):
        self.runs.append({"task": task, "paper": paper.name, "note": note, "previous": previous_review,
                          "bytes": paper.read_bytes()})
        if self.gate:
            await self.gate.wait()
        return core.ReviewResult(self.answer, 0.1, 3, self.error, "error" if self.error else "success")

    async def give(self, what):
        """Hand an update to the bot, as the polling loop does, and let it get as far as it can at once."""
        self.tasks.append(asyncio.ensure_future(self.front.on_update(what)))
        await asyncio.sleep(0.02)

    async def text(self, text, uid="alice", **more):
        await self.give(update("text", uid, text=text, **more))

    async def file(self, name="p.pdf", uid="alice", content=PDF, size=None, **more):
        url = f"https://files.example/{next(IDS)}/{name}"
        if content is not None:
            self.zalo.stored[url] = content
        await self.give(update("file", uid, file_url=url, file_name=name,
                               file_size=len(content or b"x") if size is None else size, **more))
        return url

    async def settle(self):
        await asyncio.gather(*self.tasks)
        await self.front.handler.queue._queue.join()
        await asyncio.sleep(0)

    def said(self, chat="alice"):
        return [text for where, text in self.zalo.sent if where == chat]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("ZALO_ALLOWED_USER_IDS", "alice,bob")
    monkeypatch.setenv("ZALO_OWNER_USER_IDS", "owner")
    monkeypatch.setenv("ACK_STYLE", "template")
    monkeypatch.setattr(zalo_logic, "NOTE_SECONDS", 0.05)
    return monkeypatch


@pytest.fixture
def patient(env):
    """The bot waits so long for a note that only the note starts the task."""
    env.setattr(zalo_logic, "NOTE_SECONDS", 60)
    return env


def play(scene):
    async def go():
        world = World()
        worker = asyncio.create_task(world.front.handler.queue.worker())
        try:
            await asyncio.wait_for(scene(world), 20)
        finally:
            worker.cancel()
        assert not list(core.WORK_ROOT.glob("inbox-*"))          # no copy of a paper is left
    asyncio.run(go())


def only(world):
    assert len(world.runs) == 1
    return world.runs[0]


# ---------- a file, and the note that Zalo cannot send with it ----------

def test_a_file_alone_is_acknowledged_at_once_and_then_reviewed(env):
    async def scene(world):
        await world.file("p.pdf")
        assert len(world.said()) == 1 and "`p.pdf`" in world.said()[0] and not world.runs
        await world.settle()
        run = only(world)
        assert (run["task"], run["paper"], run["note"], run["bytes"]) == ("review", "p.pdf", None, PDF)
        result, = [text for text in world.said() if text.startswith("Review ready for `p.pdf`")]
        assert "# Review: X" in result
    play(scene)


def test_words_sent_right_after_the_file_are_its_note_and_start_the_task(patient):
    async def scene(world):
        await world.file()
        await world.text("check the references, mostly section 2")
        await world.settle()
        assert only(world)["task"] == "references"
        assert only(world)["note"] == "check the references, mostly section 2"
    play(scene)


@pytest.mark.parametrize("words", ["summarize this", "can you summarize my paper?"])
def test_words_sent_before_the_file_are_its_note(patient, words):
    async def scene(world):
        await world.text(words)
        assert world.said() == [zalo_logic.NEEDS_PAPER]
        await world.file()
        await world.settle()
        assert (only(world)["task"], only(world)["note"]) == ("summarize", words)
    play(scene)


def test_a_vietnamese_question_before_the_file_picks_the_task_through_the_small_model(patient):
    async def ask(system, prompt):
        return "summarize" if system == replies.TASK_SYSTEM and "tóm tắt" in prompt else ""
    patient.setattr(replies, "_ask", ask)
    patient.delenv("ACK_STYLE")

    async def scene(world):
        await world.text("bạn tóm tắt bài này được không?")
        await world.file("bài báo.pdf")
        await world.settle()
        assert (only(world)["task"], only(world)["paper"]) == ("summarize", "bài báo.pdf")
    play(scene)


def test_a_question_that_asks_for_no_task_is_answered_and_is_not_the_note(env):
    env.setattr(zalo_logic, "NOTE_SECONDS", 0.3)

    async def scene(world):
        await world.text("is my paper safe with you?")
        await world.file()
        await world.text("how long does it take?")
        await world.settle()
        assert only(world)["note"] is None
        assert world.said()[0] == zalo_logic.HOW
        assert "The review of `p.pdf` hasn't started yet. I'm waiting a moment for your note." in world.said()
    play(scene)


def test_old_words_are_not_taken_for_the_note_of_a_new_file(env):
    async def scene(world):
        await world.text("summarize this")
        world.front.clock = lambda now=world.front.clock(): now + 3600
        await world.file()
        await world.settle()
        assert only(world)["task"] == "review"
    play(scene)


def test_a_caption_is_used_if_zalo_ever_gives_one(patient):
    async def scene(world):
        await world.file(caption="summarize this")
        await world.settle()
        assert only(world)["task"] == "summarize"
    play(scene)


def test_somebody_elses_words_in_a_group_are_not_the_note(env):
    async def scene(world):
        await world.file(chat="g", group=True)
        await world.text("@Bot Research summarize this", uid="bob", chat="g", group=True)
        await world.settle()
        assert only(world)["task"] == "review"
    play(scene)


def test_stop_before_the_task_starts_really_keeps_it_from_starting(patient):
    async def scene(world):
        await world.file()
        await world.text("stop")
        await world.settle()
        assert world.runs == [] and world.said()[-1].startswith("Stopped. The review of `p.pdf` will not start")
    play(scene)


def test_two_files_are_refused_as_two_papers(env):
    async def scene(world):
        await world.file("a.pdf")
        await world.file("b.pdf")
        await world.settle()
        assert world.runs == [] and world.said()[-1] == chat_logic.ONE_PAPER
    play(scene)


# ---------- files that cannot be used ----------

def test_a_wrong_type_is_refused_by_name_and_not_downloaded(env):
    async def scene(world):
        await world.file("talk.pptx")
        await world.settle()
        assert "`talk.pptx`" in world.said()[0] and not world.zalo.downloads and not world.runs
    play(scene)


def test_a_file_that_is_too_big_is_refused_also_when_zalo_gave_no_size(env):
    env.setattr(core, "MAX_FILE_BYTES", 1024 * 1024)

    async def scene(world):
        await world.file("big.pdf", size=2 * 1024 * 1024)
        assert world.said() == ["`big.pdf` is over 1 MB."] and not world.zalo.downloads
        await world.file("sly.pdf", content=b"x" * (1024 * 1024 + 1), size=0)
        await world.settle()
        assert world.said()[-1] == "`sly.pdf` is over 1 MB." and not world.runs
    play(scene)


def test_a_file_zalo_no_longer_serves_is_asked_for_again(env):
    async def scene(world):
        await world.file("p.pdf", content=None)
        await world.settle()
        assert world.said()[-1] == zalo_logic.CANT_DOWNLOAD.format(name="p.pdf") and not world.runs
    play(scene)


@pytest.mark.parametrize("event", ["unsupported", "image", "voice"])
def test_a_message_the_bot_cannot_read_is_answered(env, event):
    async def scene(world):
        await world.give(update(event))
        assert world.said() == [zalo_logic.NOT_READ]
    play(scene)


def test_a_sticker_gets_no_answer_and_an_odd_update_does_no_harm(env):
    async def scene(world):
        for what in (update("sticker", sticker="x"), {}, {"event_name": "x"}, {"message": {"from": None}}, None,
                     update("text", text="hi", is_bot=True)):
            await world.give(what)
        await world.settle()
        assert world.zalo.sent == []
    play(scene)


# ---------- the paper sent last, and re-reviews ----------

def test_another_task_works_on_the_file_sent_last(env):
    async def scene(world):
        url = await world.file()
        await world.settle()
        await world.text("now check the references")
        await world.settle()
        assert [r["task"] for r in world.runs] == ["review", "references"]
        assert world.runs[1]["bytes"] == PDF and world.zalo.downloads == [url, url]
    play(scene)


def test_the_file_sent_last_is_asked_for_again_when_its_link_has_expired(env):
    async def scene(world):
        url = await world.file()
        await world.settle()
        del world.zalo.stored[url]
        await world.text("summarize it")
        await world.settle()
        assert len(world.runs) == 1 and world.said()[-1] == zalo_logic.CANT_DOWNLOAD.format(name="p.pdf")
    play(scene)


def test_re_review_then_the_new_file_is_compared_with_the_last_review(patient):
    async def scene(world):
        await world.file()
        await world.text("review it")
        await world.settle()
        await world.text("re-review")
        assert world.said()[-1] == zalo_logic.NEEDS_PAPER
        await world.file("p2.pdf")
        await world.settle()
        assert (world.runs[1]["paper"], world.runs[1]["previous"]) == ("p2.pdf", "# Review: X")
    play(scene)


def test_re_review_alone_fetches_the_repository_again(env):
    async def scene(world):
        await world.text(LINK)
        await world.settle()
        await world.text("re-review")
        await world.settle()
        assert [r["previous"] for r in world.runs] == [None, "# Review: X"]
    play(scene)


def test_a_repository_that_was_only_summarized_is_not_compared_with_another_papers_review(env):
    async def scene(world):
        await world.file("other.pdf")
        await world.settle()
        await world.text(f"summarize {LINK}")
        await world.settle()
        await world.text("re-review")
        await world.settle()
        assert len(world.runs) == 2 and world.said()[-1] == zalo_logic.NEEDS_PAPER
    play(scene)


# ---------- links ----------

def test_a_link_with_a_preview_is_the_paper_and_its_caption_the_note(env):
    async def scene(world):
        await world.give(update("link", link_url=LINK, caption="summarize this", title="alice/paper"))
        await world.settle()
        assert (only(world)["task"], only(world)["paper"]) == ("summarize", "repo.zip")
    play(scene)


def test_a_link_that_is_also_in_the_caption_counts_once(env):
    async def scene(world):
        await world.give(update("link", link_url=LINK, caption=f"{LINK} focus on the method"))
        await world.settle()
        assert only(world)["note"] == "focus on the method"
    play(scene)


def test_words_sent_before_a_bare_link_are_its_note(env):
    async def scene(world):
        await world.text("check the writing")
        await world.give(update("link", link_url=LINK, caption=""))
        await world.settle()
        assert only(world)["task"] == "writing"
    play(scene)


def test_a_private_repository_is_retried_after_done_only_in_the_chat_it_was_sent_in(env):
    async def scene(world):
        world.github.visible.clear()
        await world.text(LINK)
        await world.settle()
        assert "`review-bot`" in world.said()[-1]
        world.github.visible.add("alice/paper")
        await world.text("@Bot Research done", chat="g", group=True)
        await world.settle()
        assert not world.runs
        await world.text("done")
        await world.settle()
        assert len(world.runs) == 1
    play(scene)


# ---------- who is answered ----------

def test_a_stranger_is_told_their_id_once_and_nothing_is_downloaded(env):
    async def scene(world):
        await world.file(uid="eve")
        await world.text("hello?", uid="eve")
        await world.settle()
        assert len(world.said("eve")) == 1 and "`eve`" in world.said("eve")[0]
        assert not world.zalo.downloads and not world.zalo.typed
    play(scene)


def test_an_empty_allowlist_allows_nobody(env):
    env.setenv("ZALO_ALLOWED_USER_IDS", "")

    async def scene(world):
        await world.file()
        await world.settle()
        assert not world.runs and "`alice`" in world.said()[0]
    play(scene)


def test_a_message_that_arrives_twice_is_handled_once(env):
    async def scene(world):
        await world.text(LINK, message_id="same")
        await world.text(LINK, message_id="same")
        await world.settle()
        assert len(world.runs) == 1
    play(scene)


def test_the_bots_name_is_taken_out_of_a_group_message(env):
    async def scene(world):
        await world.text(f"@Bot  Research {LINK} focus on the proofs", chat="g", group=True)
        await world.settle()
        assert only(world)["note"] == "focus on the proofs"
        assert "Alice" in world.said("g")[-1]                     # says whose result it is
    play(scene)


# ---------- while a task runs ----------

def test_stop_ends_a_running_task(env):
    async def scene(world):
        world.gate = asyncio.Event()
        await world.text(LINK)
        await world.text("stop")
        await world.settle()
        assert world.said()[-1] == chat_logic.STOPPED_RUNNING.format(what="the review of `alice/paper`")
    play(scene)


def test_a_second_paper_while_a_task_runs_is_refused_without_a_wait(patient):
    async def scene(world):
        world.gate = asyncio.Event()
        await world.text(LINK)
        await world.file("p.pdf")
        assert world.said()[-1] == chat_logic.STILL_BUSY.format(what="the review of `alice/paper`")
        world.gate.set()
        await world.settle()
    play(scene)


def test_the_reply_is_given_the_conversation_kept_in_memory(env):
    prompts = []

    async def ask(system, prompt):
        prompts.append(prompt)
        return "Noted."
    env.setattr(replies, "_ask", ask)
    env.delenv("ACK_STYLE")

    async def scene(world):
        await world.text("Lan is handling the experiments")
        await world.text("who has the experiments?")
        await world.settle()
        assert "Alice: Lan is handling the experiments" in prompts[-1] and "bot: Noted." in prompts[-1]
    play(scene)


# ---------- stopping: a file that waits for its note, a download, a running task ----------

@pytest.mark.parametrize("words", ["cancel that please", "never mind", "stop, I sent the wrong file"])
def test_any_stop_word_drops_a_file_that_waits_for_its_note(patient, words):
    async def scene(world):
        await world.file()
        await world.text(words)
        await world.settle()
        assert world.runs == [] and "will not start" in world.said()[-1]
        await world.text("summarize it")                     # the dropped file is not the paper sent last
        await world.settle()
        assert world.runs == [] and world.said()[-1] == zalo_logic.NEEDS_PAPER
    play(scene)


def test_a_stop_with_a_new_request_starts_the_waiting_file_with_that_request(patient):
    async def scene(world):
        await world.file()
        await world.text("stop, just summarize it")
        await world.settle()
        assert (only(world)["task"], only(world)["note"]) == ("summarize", "just summarize it")
    play(scene)


def test_stop_in_another_chat_drops_the_waiting_file_and_does_not_name_it_there(patient):
    async def scene(world):
        await world.file("secret.pdf")
        await world.text("@Bot Research never mind", chat="g", group=True)     # ordinary words there
        assert world.front.held
        await world.text("@Bot Research stop", chat="g", group=True)
        await world.settle()
        assert world.runs == [] and "will not start" in world.said("g")[-1]
        assert "secret" not in " ".join(world.said("g"))
    play(scene)


def test_stop_ends_a_running_task_and_the_file_that_waits_beside_it(patient):
    async def scene(world):
        world.gate = asyncio.Event()
        await world.file("p.pdf")
        await world.text(f"@Bot Research {LINK}", chat="g", group=True)
        await world.text("stop")
        await world.settle()
        assert len(world.runs) == 1 and not any("ready for" in text for text in world.said("g"))
        assert "The review of `p.pdf` will not start" in world.said()[-1]
        assert "Stopped your review." in world.said()[-1]
    play(scene)


def slow_download(world):
    """Zalo serves a file only once the event this returns is set."""
    gate, served = asyncio.Event(), world.zalo.download

    async def download(url):
        await gate.wait()
        return await served(url)
    world.zalo.download = download
    return gate


@pytest.mark.parametrize("words", ["stop", "never mind", "stop, I sent the wrong file"])
def test_a_task_stopped_while_its_file_is_downloaded_never_starts(env, words):
    async def scene(world):
        gate = slow_download(world)
        await world.file()
        await world.text("review it")
        await world.text(words)
        assert world.said()[-1].startswith("Stopped. The review of `p.pdf` will not start")
        gate.set()
        await world.settle()
        assert world.runs == [] and world.said()[-1].startswith("Stopped.")
    play(scene)


def test_a_download_that_fails_after_stop_is_not_mentioned(env):
    async def scene(world):
        gate = slow_download(world)
        await world.file(content=None)
        await world.text("review it")
        await world.text("stop")
        gate.set()
        await world.settle()
        assert world.said()[-1].startswith("Stopped.")
    play(scene)


def test_a_new_note_while_the_file_is_downloaded_is_the_one_the_task_runs_with(env):
    async def scene(world):
        gate = slow_download(world)
        await world.file()
        await world.text("review it")
        await world.text("actually focus on the experiments")
        assert "hasn't started yet" in world.said()[-1]
        gate.set()
        await world.settle()
        assert only(world)["note"] == "focus on the experiments"
    play(scene)


def test_a_running_task_starts_again_with_a_new_note_and_only_that_result_is_posted(env):
    async def scene(world):
        world.gate = asyncio.Event()
        await world.file()
        await world.text("review it")
        await world.text("stop, just summarize it")
        assert world.said()[-1].startswith("Stopped the summary of `p.pdf` and started it again")
        world.gate.set()
        await world.settle()
        assert [(r["task"], r["note"]) for r in world.runs] == [("review", "review it"), ("summarize", "just summarize it")]
        assert [t.split("\n")[0] for t in world.said() if "ready for" in t] == [
            "Summary ready for `p.pdf`. Written by an AI model."]
    play(scene)


def test_a_request_that_was_taken_back_is_not_the_note_of_the_next_file(env):
    async def scene(world):
        await world.text("check the writing")
        await world.text("never mind")
        await world.file()
        await world.settle()
        assert only(world)["task"] == "review"
    play(scene)


def test_a_new_note_for_a_running_task_is_not_kept_for_the_next_paper(env):
    async def scene(world):
        world.gate = asyncio.Event()
        await world.text(LINK)
        world.front.papers.clear()                           # its address is no longer remembered
        await world.text("stop, just summarize it")
        world.gate.set()
        await world.settle()
        await world.file()
        await world.settle()
        assert world.runs[-1]["task"] == "review"
    play(scene)


def test_an_owner_who_is_not_on_the_allowlist_can_stop_tasks_and_nothing_else(env):
    async def scene(world):
        world.gate = asyncio.Event()
        await world.text(LINK)
        await world.text("stop", uid="owner")
        assert world.said("owner") == [chat_logic.NOT_HERE]
        await world.text("stop all", uid="owner")
        await world.settle()
        assert "someone else had asked for" in world.said("owner")[-1] and "alice/paper" not in world.said("owner")[-1]
        assert "The bot's owner stopped this review" in world.said()[-1]
        await world.text("summarize this", uid="owner")
        assert "`owner`" in world.said("owner")[-1]
    play(scene)


# ---------- which task a note means: the small model, asked beside the download ----------

def small_model(env, answers):
    """The small model answers each call from `answers` (what to do with the prompt), by system prompt."""
    env.delenv("ACK_STYLE")
    seen = []

    async def ask(system, prompt):
        kind = {replies.TASK_SYSTEM: "task", replies.CONVERSATION_SYSTEM: "talk"}.get(system, "first")
        seen.append((kind, prompt))
        answer = answers.get(kind, "")
        return await answer(prompt) if callable(answer) else answer
    env.setattr(replies, "_ask", ask)
    return seen


async def never(prompt):
    await asyncio.Event().wait()


@pytest.mark.parametrize("words", ["tóm tắt bài này giúp mình", "bạn tóm tắt bài này được không?"])
@pytest.mark.parametrize("first", ["file", "words"])
def test_a_lost_task_choice_is_said_in_the_first_reply(patient, words, first):
    patient.setenv("TASK_CHOICE_TIMEOUT_SECONDS", "0.05")
    small_model(patient, {"task": never})

    async def scene(world):
        if first == "file":
            await world.file()
            await world.text(words)
        else:
            await world.text(words)
            await world.file()
        await asyncio.sleep(0.2)
        await world.settle()
        assert (only(world)["task"], only(world)["note"]) == ("review", words)
        assert any(chat_logic.TASK_UNSURE in text for text in world.said())
    play(scene)


def test_the_task_choice_runs_while_the_file_is_downloaded(patient):
    seen = small_model(patient, {"task": "summarize"})

    async def scene(world):
        gate = slow_download(world)
        await world.file()
        await world.text("tóm tắt bài này giúp mình")
        assert "task" in [kind for kind, _ in seen] and not world.runs
        gate.set()
        await world.settle()
        assert only(world)["task"] == "summarize"
    play(scene)


def test_words_that_came_in_time_are_the_note_also_when_the_model_is_slow_to_say_so(env):
    env.setattr(zalo_logic, "NOTE_SECONDS", 0.1)

    async def slow(prompt):
        await asyncio.sleep(0.2)
        return "summarize"
    small_model(env, {"task": slow})

    async def scene(world):
        await world.file()
        await world.text("bạn tóm tắt bài này được không?")
        await world.settle()
        assert only(world)["task"] == "summarize"
    play(scene)


def test_stop_does_not_wait_for_the_model_that_reads_earlier_words(patient):
    small_model(patient, {"task": never})

    async def scene(world):
        await world.file()
        await world.text("bạn tóm tắt bài này được không?")
        await world.text("stop")
        assert world.said()[-1].startswith("Stopped. The review of `p.pdf` will not start")
        await asyncio.wait_for(world.tasks[0], 1)
        assert not world.runs
        world.tasks[1].cancel()
        world.tasks.pop(1)
    play(scene)


def test_a_question_about_an_ability_starts_nothing_on_the_paper_sent_last_or_on_a_waiting_file(env):
    async def scene(world):
        await world.file()
        await world.text("can you check references in a PDF?")
        await world.settle()
        assert only(world)["note"] is None
        await world.text("can you summarize papers?")
        await world.settle()
        assert len(world.runs) == 1 and world.said()[-1] == zalo_logic.HOW
    play(scene)


# ---------- what a conversation reply is written from ----------

def test_a_reply_while_a_file_waits_knows_of_the_file_and_who_is_asking(patient):
    seen = small_model(patient, {"talk": "It hasn't started yet.", "task": "review"})

    async def scene(world):
        await world.file()
        await world.text("how long does it take?")
        kind, prompt = seen[-1]
        assert kind == "talk" and "bot: Got `p.pdf`." in prompt and '<requester_message from="Alice">' in prompt
        await world.text("stop")
        await world.text("so what happens now?")
        assert "bot: Stopped. The review of `p.pdf` will not start" in seen[-1][1]
    play(scene)


def test_the_fact_sheet_is_true_of_zalo():
    facts = chat_logic.fact_sheet(zalo_logic.PLATFORM)
    for true in ("There are no threads", "no discussion of a result", "no watching of papers", "no reactions that show",
                 "20 seconds", "\"stop\" in that time means the task does not start", "in case a new paper comes",
                 "replaces that file"):
        assert true in facts
    assert "Reading along" not in facts                      # nothing to switch on: Zalo gives the bot no other messages


# ---------- words before a paper, a paper that replaces another, and stop (review of 2026-12-25) ----------

WAITS = "I'll start a reference check of `a.pdf`, the paper you sent last"


async def reviewed(world, name="a.pdf"):
    """A paper that was reviewed before the scene begins."""
    await world.file(name)
    await world.text("review it")
    await world.settle()
    world.runs.clear()
    world.zalo.sent.clear()


def test_a_request_before_a_new_file_is_for_that_file_also_when_an_earlier_paper_is_known(patient):
    async def scene(world):
        await reviewed(world)
        await world.text("check the references")
        assert world.runs == [] and world.said()[-1].startswith(WAITS)
        await world.file("b.pdf")
        await world.settle()
        assert (only(world)["paper"], only(world)["task"], only(world)["note"]) == (
            "b.pdf", "references", "check the references")
        assert not any("a.pdf" in text for text in world.said()[1:])
    play(scene)


@pytest.mark.parametrize("words", ["", "here it is: "])
def test_a_request_before_a_new_link_is_for_that_link(patient, words):
    async def scene(world):
        await reviewed(world)
        await world.text("check the references")
        await world.text(f"{words}{LINK}")
        await world.settle()
        assert (only(world)["paper"], only(world)["task"]) == ("repo.zip", "references")
    play(scene)


def test_a_request_with_no_new_paper_starts_on_the_paper_sent_last_after_the_wait(env):
    async def scene(world):
        await reviewed(world)
        await world.text("check the references")
        assert not world.runs
        await world.settle()
        assert (only(world)["paper"], only(world)["task"]) == ("a.pdf", "references")
    play(scene)


@pytest.mark.parametrize("words", ["stop", "never mind"])
def test_stop_takes_back_a_request_that_waits_for_a_new_paper(patient, words):
    async def scene(world):
        await reviewed(world)
        await world.text("check the references")
        await world.text("are you still there?")
        assert "hasn't started yet" in world.said()[-1] and "new paper" in world.said()[-1]
        await world.text(words)
        await world.settle()
        assert world.runs == [] and world.said()[-1] == "Stopped. The reference check of `a.pdf` will not start."
        await world.file("b.pdf")
        await world.text("review it")
        await world.settle()
        assert only(world)["task"] == "review"
    play(scene)


def test_another_request_in_that_wait_replaces_the_first(env):
    async def scene(world):
        await reviewed(world)
        await world.text("check the references")
        await world.text("summarize it instead")
        assert "It will run with your new note" in world.said()[-1]
        await world.settle()
        assert only(world)["task"] == "summarize"
    play(scene)


def test_a_file_that_is_refused_keeps_the_request_for_the_next_one(patient):
    async def scene(world):
        await reviewed(world)
        await world.text("check the references")
        await world.file("b.pptx")
        await world.settle()
        assert world.runs == []
        await world.file("b.pdf")
        await world.settle()
        assert (only(world)["paper"], only(world)["task"]) == ("b.pdf", "references")
    play(scene)


@pytest.mark.parametrize("text, note", [(f"wrong file, use {LINK}", "wrong file, use"), (LINK, None),
                                        (f"stop, wrong file. {LINK} summarize it", None)])
def test_a_link_sent_while_a_file_waits_replaces_the_file(patient, text, note):
    async def scene(world):
        await world.file("wrong.pdf")
        await world.text(text)
        await world.settle()
        assert only(world)["paper"] == "repo.zip"
        assert "`wrong.pdf`" in world.said()[1] and "`alice/paper`" in world.said()[1]
        assert "summarize" in text or only(world)["note"] == note
    play(scene)


def test_a_request_while_the_file_is_downloaded_is_its_new_task(env):
    async def scene(world):
        gate = slow_download(world)
        await world.file("a.pdf")
        await world.text("review it")
        await world.text("check the references")
        assert world.said()[-1].startswith("The reference check of `a.pdf` hasn't started yet. It will run with")
        gate.set()
        await world.settle()
        assert only(world)["task"] == "references" and len(world.zalo.downloads) == 1
    play(scene)


def test_a_file_sent_again_is_used_for_what_was_asked_of_the_one_that_could_not_be_had(env):
    async def scene(world):
        await reviewed(world)
        world.zalo.stored.clear()
        await world.text("check the references")
        await world.settle()
        assert world.said()[-1] == zalo_logic.CANT_DOWNLOAD.format(name="a.pdf")
        await world.file("a.pdf")
        await world.settle()
        assert only(world)["task"] == "references"
    play(scene)


def test_stop_ends_everything_also_when_zalo_refuses_the_answer(patient):
    async def scene(world):
        gate = slow_download(world)
        await world.file("a.pdf")
        await world.text("review it")
        await world.file("b.pdf")
        await world.file("c.pdf", chat="other")
        world.zalo.refuse_message = 500
        await world.text("stop")
        world.zalo.refuse_message = None
        gate.set()
        await world.settle()
        assert world.runs == [] and not world.front.held
    play(scene)


def test_stop_reaches_a_link_while_the_model_reads_the_words_before_it(patient):
    async def slow(prompt):
        await asyncio.sleep(0.1)
        return "review"
    small_model(patient, {"task": slow})

    async def scene(world):
        await world.text("could you focus on the method section?")
        await world.give(update("link", link_url=LINK, caption=""))
        await world.text("stop")
        assert world.said()[-1] == "Stopped. The review of `alice/paper` will not start."
        await world.settle()
        assert world.runs == []
    play(scene)


@pytest.mark.parametrize("on_the_list", [True, False])
def test_the_owners_stop_all_reaches_files_and_requests_that_wait(patient, on_the_list):
    patient.setenv("ZALO_ALLOWED_USER_IDS", "alice,bob" + ",owner" * on_the_list)

    async def scene(world):
        await reviewed(world)
        await world.text("check the references")
        await world.file("b.pdf", uid="bob")
        await world.text("stop all", uid="owner")
        await world.settle()
        assert world.runs == []
        assert world.said("owner") == [
            "Stopped a reference check, which someone else had asked for. I've told them. "
            "Stopped a review, which someone else had asked for. I've told them."]
        assert "The bot's owner stopped this reference check" in world.said()[-1]
        assert "The bot's owner stopped this review" in world.said("bob")[-1]
    play(scene)


@pytest.mark.parametrize("name, content, taken", [
    ("p.pdf", b'{"error": "expired"}', False), ("p.docx", b"<Error>AccessDenied</Error>", False),
    ("p.zip", b"%PDF-1.4", False), ("p.pdf", b"\n%PDF-1.7 x", True), ("p.zip", b"PK\x03\x04", True),
    ("p.docx", b"PK\x03\x04", True), ("p.tex", b"\\documentclass{article}", True)])
def test_what_is_no_paper_by_its_first_bytes_could_not_be_downloaded(env, name, content, taken):
    async def scene(world):
        await world.file(name, content=content)
        await world.settle()
        assert len(world.runs) == taken
        assert taken or world.said()[-1] == zalo_logic.CANT_DOWNLOAD.format(name=name)
    play(scene)


def test_a_result_zalo_refused_is_kept_as_refused(env):
    async def scene(world):
        world.zalo.allow = zalo_logic.RESULT_REFUSED.format(noun="review", label="alice/paper", code=423)
        world.zalo.refuse_message = 423
        await world.text(LINK)
        await world.settle()
        kept = " ".join(turn.text for turn in world.front.handler.memory.turns("alice"))
        assert "posted 20" not in kept and world.zalo.allow in kept
    play(scene)


# ---------- posting a result ----------

def test_a_long_result_is_a_text_file_that_opens_with_its_accents(env):
    async def scene(world):
        world.answer = "# Review: Đánh giá\n" + "word " * 1000
        await world.file("bài báo.pdf")
        await world.settle()
        (chat, name, data, caption), = world.zalo.files
        assert (chat, name.startswith("review-"), name.endswith(".txt")) == ("alice", True, True)
        assert data.decode("utf-8-sig") == world.answer and data.startswith(b"\xef\xbb\xbf")
        assert caption.startswith("Review ready for bài báo.pdf") and "AI" in caption
    play(scene)


def test_a_result_zalo_will_not_take_as_a_file_is_posted_in_parts(env):
    async def scene(world):
        world.zalo.refuse_file = 432
        world.answer = "\n".join(f"line {i} " + "x" * 80 for i in range(100))
        await world.file()
        await world.settle()
        assert all(len(text) <= 2000 for text in world.said())
        posted = "\n".join(world.said())
        assert "line 0 " in posted and "line 99 " in posted
    play(scene)


def test_a_result_zalo_refuses_altogether_is_said_to_be_refused(env):
    async def scene(world):
        world.zalo.allow = zalo_logic.RESULT_REFUSED.format(noun="review", label="alice/paper", code=423)
        world.zalo.refuse_message = 423
        await world.text(LINK)
        await world.settle()
        assert world.said() == [world.zalo.allow]
    play(scene)


def test_a_failed_task_says_so_in_plain_words(env):
    async def scene(world):
        world.answer, world.error = "I had to stop early.", True
        await world.text(LINK)
        await world.settle()
        assert "Review incomplete for `alice/paper`" in world.said()[-1] and "I had to stop early." in world.said()[-1]
    play(scene)


def test_the_help_text_says_how_a_file_and_its_note_are_sent(env):
    async def scene(world):
        await world.text("help")
        assert world.said() == [zalo_logic.HELP] and len(zalo_logic.HELP) <= zalo_logic.TEXT_LIMIT
        assert "right after" in zalo_logic.HELP
    play(scene)


# ---------- the polling loop ----------

def poll(answers):
    """Run the loop over scripted getUpdates answers; returns (updates handled, waits made)."""
    handled, waits, script = [], [], iter(answers)

    async def get_updates():
        answer = next(script, None)
        if answer is None:
            raise asyncio.CancelledError
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def on_update(what):
        handled.append(what)

    async def sleep(seconds):
        waits.append(seconds)

    async def go():
        try:
            await zalo_logic.poll(get_updates, on_update, sleep=sleep)
        except asyncio.CancelledError:
            pass
        await asyncio.sleep(0)
    asyncio.run(go())
    return handled, waits


def test_the_loop_goes_on_after_quiet_polls_and_failures_and_waits_longer_each_time():
    first, second = update("text", text="a"), update("text", text="b")
    quiet, broken = zalo_logic.ZaloError(408, "timeout"), zalo_logic.ZaloError(503, "down")
    handled, waits = poll([quiet, first, broken, broken, broken, second])
    assert handled == [first, second]
    failed = [w for w in waits if w >= 1]
    assert len(failed) == 3 and failed == sorted(failed) and failed[0] < failed[-1]


def test_the_loop_ends_when_zalo_no_longer_takes_the_token():
    with pytest.raises(zalo_logic.ZaloError):
        poll([zalo_logic.ZaloError(401, "unauthorized")])


def test_settings_still_at_their_placeholder_are_missing():
    assert zalo_logic.missing_settings({"ZALO_BOT_TOKEN": "..."}) == ["ZALO_BOT_TOKEN"]
    assert zalo_logic.missing_settings({"ZALO_BOT_TOKEN": "123:abc"}) == []
