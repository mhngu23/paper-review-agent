"""What the Discord front end does with a message, driven with fake messages.

No Discord connection, no network, no model: the repository fetch and the review are fakes,
and the small-model call is replaced (or switched off with ACK_STYLE=template). A fake message
records the bot's reactions on it and the thread opened on it; a fake thread holds what was
sent there.
"""

import asyncio
import contextlib
import itertools
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402
import discord_bot  # noqa: E402
import replies  # noqa: E402

LINK = "https://github.com/alice/paper"
EYES, HOURGLASS, CHECK, WARNING = "\U0001F440", "\u23F3", "\u2705", "\u26A0\uFE0F"    # the emoji Discord shows
_ids = itertools.count(1000)


async def settle():
    """Let the reaction changes the handler has started reach the fake messages."""
    for _ in range(10):
        await asyncio.sleep(0)


class User:
    def __init__(self, id, bot=False):
        self.id, self.bot, self.mention = id, bot, f"<@{id}>"


BOT = User(1, bot=True)
ALICE = User(11)
OWNER = User(12)
STRANGER = User(13)
TEST_BOT = User(21, bot=True)
OTHER_BOT = User(22, bot=True)


class Attachment:
    def __init__(self, filename, data=b"%PDF-1.4 test"):
        self.filename, self.data, self.size = filename, data, len(data)

    async def save(self, path):
        Path(path).write_bytes(self.data)

    async def read(self):
        return self.data


class Reference:
    def __init__(self, message):
        self.message_id, self.resolved = message.id, message


class Message:
    def __init__(self, channel, author, content="", attachments=(), reply_to=None, mentions=()):
        self.id = next(_ids)
        self.channel, self.author, self.content = channel, author, content
        self.attachments, self.mentions = list(attachments), list(mentions)
        self.reference = Reference(reply_to) if reply_to else None
        self.guild = channel.guild
        self.replies: list[Message] = []
        self.reactions, self.reacted = [], []    # the bot's reactions on this message now; every one it added
        # The thread hanging off this message: `thread` is what the bot's cache shows, `flags`
        # what the message itself says, `_thread` the truth (see archive and hide_thread).
        self.thread = self._thread = None
        self.flags = types.SimpleNamespace(has_thread=False)

    async def create_thread(self, name):
        self.channel.thread_attempts.append(name)
        if self.guild is None:
            raise ValueError("This message does not have guild info attached.")
        if self.channel.thread_error:
            raise self.channel.thread_error
        if self._thread is not None:
            raise Refused("400 Bad Request: A thread has already been created for this message", code=160004)
        assert 1 <= len(name) <= 100, "Discord refuses a thread name of this length"
        assert not isinstance(self.channel, Thread), "Discord has no threads inside threads"
        self.thread = self._thread = Thread(self, name)
        self.flags.has_thread = True
        return self._thread

    async def fetch_thread(self):
        if self._thread is None:
            raise discord_bot.discord.HTTPException(types.SimpleNamespace(status=404, reason="Not Found"), "no thread")
        return self._thread

    def archive(self):
        """The thread is archived: no longer in the bot's cache, but the message says it has one."""
        self.thread = None

    def hide_thread(self):
        """The bot's copy of this message is older than its thread: nothing shows there is one."""
        self.thread, self.flags.has_thread = None, False

    async def add_reaction(self, emoji):
        if self.channel.react_error:
            raise self.channel.react_error
        self.reactions.append(emoji)
        self.reacted.append(emoji)

    async def remove_reaction(self, emoji, member):
        if self.channel.react_error:
            raise self.channel.react_error
        assert member is BOT, "the bot only ever removes its own reaction"
        self.reactions.remove(emoji)

    async def reply(self, text, file=None):
        atts = [Attachment(file.filename, file.fp.read())] if file else []
        sent = Message(self.channel, BOT, text, atts, reply_to=self, mentions=[self.author])
        self.channel.messages.append(sent)
        self.replies.append(sent)
        return sent

    @property
    def said(self):
        """The text of each reply the bot gave to this message."""
        return [r.content for r in self.replies]

    @property
    def result(self):
        """The bot's last message for this request: in the thread on it, else its last reply."""
        return self._thread.messages[-1] if self._thread and self._thread.messages else self.replies[-1]


class Refused(Exception):
    """What Discord raises when it refuses a call; `code` is its error code."""

    def __init__(self, text, code=50013):
        super().__init__(text)
        self.code = code


class Channel:
    """A server channel (or a DM with dm=True) holding its messages, oldest first. `react_error`,
    when set, is raised by every reaction call there, as Discord does without the permission;
    `thread_error` likewise by every attempt to open a thread on a message there, and `send_error`
    by every plain message sent there. `thread_attempts` are the names of the threads asked for."""

    def __init__(self, id=500, dm=False):
        self.id, self.guild, self.messages = id, (None if dm else object()), []
        self.react_error = self.thread_error = self.send_error = None
        self.thread_attempts = []
        self.typing_now = 0                      # how many typing indicators of the bot are on

    def post(self, author, content="", *, attachments=(), reply_to=None, mention=True):
        """A message from author; in a server it @mentions the review bot unless mention=False."""
        if mention and self.guild is not None:
            content = f"<@{BOT.id}> {content}"
        msg = Message(self, author, content, attachments, reply_to, mentions=[BOT] if mention else [])
        self.messages.append(msg)
        return msg

    async def send(self, text, file=None, silent=False):
        """A message of the bot that is not a reply. `quiet` lists the texts sent without a notification."""
        if self.send_error:
            raise self.send_error
        atts = [Attachment(file.filename, file.fp.read())] if file else []
        mentions = [u for u in (ALICE, OWNER, TEST_BOT) if u.mention in text]
        sent = Message(self, BOT, text, atts, mentions=mentions)
        sent.silent = silent
        self.messages.append(sent)
        return sent

    @property
    def texts(self):
        return [m.content for m in self.messages]

    async def history(self, before=None, limit=50):
        older = self.messages[:self.messages.index(before)] if before else self.messages
        for m in list(reversed(older))[:limit]:
            yield m

    async def fetch_message(self, message_id):
        return next(m for m in self.messages if m.id == message_id)

    @contextlib.asynccontextmanager
    async def typing(self):
        self.typing_now += 1
        try:
            yield
        finally:
            self.typing_now -= 1


class Thread(Channel):
    """A thread hanging off a message of a server channel. Its ID is that message's, and the
    message itself is not among the thread's messages, as on Discord."""

    def __init__(self, starter, name):
        super().__init__(id=starter.id)
        self.guild, self.name = starter.guild, name
        self.parent, self.parent_id, self.starter_message = starter.channel, starter.channel.id, starter


class GitHub:
    """Stands in for core.fetch_github: repositories are invisible until listed in `visible`."""

    def __init__(self):
        self.visible, self.calls, self.before_call = set(), [], None

    def __call__(self, link, dest, *, requester_is_owner=False):
        self.calls.append((link.label, requester_is_owner))
        if self.before_call:
            self.before_call()
        if f"{link.owner}/{link.repo}" not in self.visible:
            raise core.AccessNeeded(link, "review-bot")
        path = Path(dest) / "repo.zip"
        path.write_bytes(b"PK")
        return path


class World:
    """A handler wired to a fake GitHub and a fake reviewer; `reviews` lists what was reviewed.
    `watched` are messages whose reactions are noted in `seen_while_running` during each task."""

    def __init__(self):
        self.github, self.reviews, self.tasks = GitHub(), [], []
        self.watched, self.seen_while_running, self.fail_next = [], [], False
        self.stages, self.now = [], 0.0          # (seconds since the one before, stage) of each task; the clock
        queue = core.ReviewQueue(review_fn=self._review, clock=lambda: self.now, later=lambda delay, fn: None)
        self.handler = discord_bot.Handler(queue, fetch=self.github)
        self.handler.me = BOT

    async def _review(self, paper, *, task="review", note=None, previous_review=None, on_stage=None):
        await settle()
        for seconds, stage in self.stages:
            self.now += seconds
            on_stage(stage)
        self.seen_while_running.append([list(m.reactions) for m in self.watched])
        self.tasks.append(task)
        self.reviews.append({"paper": paper.name, "note": note, "previous": previous_review})
        if self.fail_next:
            self.fail_next = False
            return core.ReviewResult("Stopped at the usage cap.", 0.1, 3, True, "error_max_turns")
        return core.ReviewResult(f"# Review {len(self.reviews)}", 0.1, 3, False, "success")

    async def send(self, msg):
        """Deliver msg to the bot and let any review it started finish."""
        await self.handler.handle(msg)
        worker = asyncio.create_task(self.handler.queue.worker())
        await self.handler.queue._queue.join()
        worker.cancel()
        await settle()
        return msg


@pytest.fixture
def env(monkeypatch):
    """Alice, the owner and the test bot are allowlisted; first replies are fixed text."""
    monkeypatch.setenv("DISCORD_ALLOWED_USER_IDS", f"{ALICE.id},{OWNER.id},{TEST_BOT.id}")
    monkeypatch.setenv("DISCORD_OWNER_USER_IDS", str(OWNER.id))
    monkeypatch.setenv("DISCORD_TEST_BOT_IDS", str(TEST_BOT.id))
    monkeypatch.delenv("DISCORD_ALLOWED_CHANNEL_IDS", raising=False)
    monkeypatch.setenv("ACK_STYLE", "template")
    return monkeypatch


@pytest.fixture
def model(env):
    """Switch model-written replies on, with the model replaced; model.calls lists the prompts."""
    class Model:
        answer = ""
        calls = []

    m = Model()
    m.calls = []

    async def fake_ask(system, prompt):
        m.calls.append(prompt)
        return m.answer

    env.setattr(replies, "_ask", fake_ask)
    env.delenv("ACK_STYLE")
    return m


def play(scene):
    """Run scene(world, channel) in a fresh event loop."""
    async def go():
        return await scene(World(), Channel())
    return asyncio.run(go())


# ---------- private repositories ----------

def test_private_repository_gets_an_access_request_naming_the_bot_account(env):
    async def scene(world, ch):
        msg = await world.send(ch.post(ALICE, LINK))
        assert len(msg.said) == 1 and "`review-bot`" in msg.said[0] and "`alice/paper`" in msg.said[0]
        assert world.reviews == []
    play(scene)


def test_saying_done_after_the_invitation_reviews_the_earlier_link_as_a_normal_review(env):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, f"{LINK} focus on the method"))
        world.github.visible.add("alice/paper")
        done = await world.send(ch.post(ALICE, "done"))
        assert [r["previous"] for r in world.reviews] == [None]
        assert "focus on the method" in world.reviews[0]["note"]
        assert done.result.attachments[0].filename == "review-paper.md"
    play(scene)


@pytest.mark.parametrize("words", ["Done!", "invited", "I added you", "ok try again"])
def test_every_way_of_saying_the_invitation_is_done_retries(env, words):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, LINK))
        world.github.visible.add("alice/paper")
        await world.send(ch.post(ALICE, words))
        assert len(world.reviews) == 1 and world.reviews[0]["previous"] is None
    play(scene)


def test_replying_to_the_access_request_reviews_the_earlier_link(env):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, LINK))
        world.github.visible.add("alice/paper")
        await world.send(ch.post(ALICE, "ok", reply_to=first.replies[0]))
        assert [r["previous"] for r in world.reviews] == [None]
    play(scene)


def test_a_done_retry_ignores_an_older_review_of_another_paper(env):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, attachments=[Attachment("old.pdf")]))
        await world.send(ch.post(ALICE, LINK))
        world.github.visible.add("alice/paper")
        await world.send(ch.post(ALICE, "try again"))
        assert [(r["paper"], r["previous"]) for r in world.reviews] == [("old.pdf", None), ("repo.zip", None)]
    play(scene)


def test_done_when_the_repository_is_still_invisible_asks_again(env):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, LINK))
        done = await world.send(ch.post(ALICE, "done"))
        assert "`review-bot`" in done.said[0] and world.reviews == []
        world.github.visible.add("alice/paper")
        await world.send(ch.post(ALICE, "done"))
        assert len(world.reviews) == 1
    play(scene)


def test_done_after_a_restart_finds_the_link_in_recent_history(env):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, LINK))
        world.github.visible.add("alice/paper")
        world.handler.pending.clear()            # what a restart forgets
        await world.send(ch.post(ALICE, "done"))
        assert [r["previous"] for r in world.reviews] == [None]
    play(scene)


def test_done_with_no_earlier_link_says_to_send_the_link(env):
    async def scene(world, ch):
        done = await world.send(ch.post(ALICE, "done"))
        assert len(done.said) == 1 and "link" in done.said[0] and done.said[0] != discord_bot.HELP
        assert world.reviews == [] and world.github.calls == []
    play(scene)


def test_done_after_the_link_was_already_reviewed_does_not_review_it_again(env):
    async def scene(world, ch):
        world.github.visible.add("alice/paper")
        await world.send(ch.post(ALICE, LINK))
        done = await world.send(ch.post(ALICE, "done"))
        assert len(world.reviews) == 1 and "link" in done.said[0]
    play(scene)


def test_sending_the_link_again_after_the_invitation_starts_the_review(env):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, LINK))
        world.github.visible.add("alice/paper")
        await world.send(ch.post(ALICE, LINK))
        assert len(world.reviews) == 1
        late = await world.send(ch.post(ALICE, "done"))     # nothing is waiting any more
        assert len(world.reviews) == 1 and "link" in late.said[0]
    play(scene)


def test_owner_flag_is_passed_only_for_the_owner(env):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, LINK))
        await world.send(ch.post(OWNER, LINK))
        assert world.github.calls == [("alice/paper", False), ("alice/paper", True)]
    play(scene)


def test_nobody_is_the_owner_when_the_owner_setting_is_empty(env):
    env.delenv("DISCORD_OWNER_USER_IDS")

    async def scene(world, ch):
        await world.send(ch.post(OWNER, LINK))
        assert world.github.calls == [("alice/paper", False)]
    play(scene)


# ---------- who is answered ----------

def test_test_bot_on_the_allowlist_is_answered(env):
    async def scene(world, ch):
        msg = await world.send(ch.post(TEST_BOT, attachments=[Attachment("p.pdf")]))
        assert len(world.reviews) == 1 and len(msg.replies) == 1 and msg.result.attachments
    play(scene)


def test_test_bot_that_is_not_on_the_allowlist_is_refused(env):
    env.setenv("DISCORD_ALLOWED_USER_IDS", str(ALICE.id))

    async def scene(world, ch):
        msg = await world.send(ch.post(TEST_BOT, attachments=[Attachment("p.pdf")]))
        assert world.reviews == [] and "allowlist" in msg.said[0]
    play(scene)


def test_other_bots_are_ignored_even_when_allowlisted(env):
    env.setenv("DISCORD_ALLOWED_USER_IDS", f"{ALICE.id},{OTHER_BOT.id}")

    async def scene(world, ch):
        msg = await world.send(ch.post(OTHER_BOT, attachments=[Attachment("p.pdf")]))
        assert msg.replies == [] and world.reviews == []
    play(scene)


def test_the_bot_never_answers_itself(env):
    env.setenv("DISCORD_ALLOWED_USER_IDS", str(BOT.id))
    env.setenv("DISCORD_TEST_BOT_IDS", str(BOT.id))

    async def scene(world, ch):
        msg = await world.send(ch.post(BOT, attachments=[Attachment("p.pdf")]))
        assert msg.replies == [] and world.reviews == []
    play(scene)


def test_server_message_that_does_not_mention_the_bot_is_ignored(env):
    async def scene(world, ch):
        msg = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")], mention=False))
        assert msg.replies == [] and world.reviews == []
    play(scene)


def test_dm_needs_no_mention(env):
    async def go():
        world, dm = World(), Channel(dm=True)
        await world.send(dm.post(ALICE, attachments=[Attachment("p.pdf")], mention=False))
        assert len(world.reviews) == 1
    asyncio.run(go())


# ---------- first replies ----------

def test_allowlist_refusal_is_fixed_text_and_starts_no_model_call(model):
    async def scene(world, ch):
        msg = await world.send(ch.post(STRANGER, "hi, what can you do?"))
        assert msg.said == ["Sorry, you're not on this bot's allowlist. To be added, send its owner "
                            f"your Discord user ID: `{STRANGER.id}`"]
        assert model.calls == []
    play(scene)


def test_help_is_reworded_as_an_answer_to_what_the_requester_wrote(model):
    model.answer = ("I review paper drafts: send a .pdf or a link like https://github.com/user/repo/tree/main/paper "
                    "and I'll get to it.")

    async def scene(world, ch):
        msg = await world.send(ch.post(ALICE, "hi, what can you do?"))
        assert msg.said == [model.answer]
        assert "hi, what can you do?" in model.calls[0] and f"<@{BOT.id}>" not in model.calls[0]
    play(scene)


def test_help_falls_back_to_the_fixed_text_when_the_rewording_drops_the_example_link(model):
    model.answer = "I review paper drafts, just send one."

    async def scene(world, ch):
        msg = await world.send(ch.post(ALICE, "hi"))
        assert msg.said == [discord_bot.HELP]
    play(scene)


def test_access_request_is_reworded_but_keeps_the_account_name(model):
    model.answer = "Sure! I can't open `alice/paper` yet: invite `review-bot`, then say done."

    async def scene(world, ch):
        msg = await world.send(ch.post(ALICE, f"can you review {LINK} please"))
        assert msg.said == [model.answer]
        world.github.visible.add("alice/paper")
        await world.send(ch.post(ALICE, "done"))
        assert len(world.reviews) == 1
    play(scene)


@pytest.mark.parametrize("content, attachments, must_say", [
    ("here https://www.overleaf.com/project/abc123", [], "Overleaf"),
    ("my slides", [Attachment("talk.pptx")], "`talk.pptx`"),
    ("two", [Attachment("a.pdf"), Attachment("b.pdf")], "one paper per message"),
])
def test_refusals_go_through_the_rewording(model, content, attachments, must_say):
    async def scene(world, ch):
        msg = await world.send(ch.post(ALICE, content, attachments=attachments))
        assert len(model.calls) == 1 and content in model.calls[0] and must_say in model.calls[0]
        assert len(msg.said) == 1 and must_say in msg.said[0]      # the fake's empty answer falls back
        assert world.reviews == []
    play(scene)


def test_got_your_paper_reply_names_the_paper_and_shows_the_consent_note_once(env):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        second = await world.send(ch.post(ALICE, attachments=[Attachment("q.pdf")]))
        assert "`p.pdf`" in first.said[0] and discord_bot.CONSENT_NOTE in first.said[0]
        assert "`q.pdf`" in second.said[0] and discord_bot.CONSENT_NOTE not in second.said[0]
    play(scene)


# ---------- re-review, unchanged ----------

def test_saying_re_review_compares_against_the_latest_review(env):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        await world.send(ch.post(ALICE, "re-review please"))
        assert [(r["paper"], r["previous"]) for r in world.reviews] == [("p.pdf", None), ("p.pdf", "# Review 1")]
    play(scene)


def test_try_again_with_nothing_waiting_on_an_invitation_is_still_a_re_review(env):
    async def scene(world, ch):
        world.github.visible.add("alice/paper")
        await world.send(ch.post(ALICE, LINK))
        await world.send(ch.post(ALICE, "try again"))
        assert [r["previous"] for r in world.reviews] == [None, "# Review 1"]
    play(scene)


def test_replying_to_a_review_with_a_new_version_is_a_re_review(env):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        review = first.result
        await world.send(review.channel.post(ALICE, "new version", attachments=[Attachment("p2.pdf")],
                                             reply_to=review))
        assert world.reviews[1] == {"paper": "p2.pdf", "note": "new version", "previous": "# Review 1"}
    play(scene)


def test_replying_to_an_earlier_paper_reviews_it_against_the_latest_review(env):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        await world.send(ch.post(ALICE, "look at this once more", reply_to=first))
        assert [(r["paper"], r["previous"]) for r in world.reviews] == [("p.pdf", None), ("p.pdf", "# Review 1")]
    play(scene)


# ---------- the link is the paper, not part of the note ----------

def test_the_github_link_is_not_part_of_the_note_but_the_words_around_it_are(env):
    async def scene(world, ch):
        world.github.visible.add("alice/paper")
        await world.send(ch.post(ALICE, f"please review {LINK}, focus on the proofs"))
        assert world.reviews[0]["note"] == "please review, focus on the proofs"
    play(scene)


@pytest.mark.parametrize("text", [LINK, f"<{LINK}>", f"{LINK}/tree/main/paper?tab=readme#top"])
def test_a_message_that_is_only_a_github_link_has_no_note(env, text):
    async def scene(world, ch):
        world.github.visible.add("alice/paper")
        await world.send(ch.post(ALICE, text))
        assert [r["note"] for r in world.reviews] == [None]
    play(scene)


def test_the_note_kept_for_a_done_retry_has_no_link_either(env):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, f"{LINK} focus on the method"))
        world.github.visible.add("alice/paper")
        await world.send(ch.post(ALICE, "done"))
        assert world.reviews[0]["note"] == "focus on the method"
    play(scene)


# ---------- no copy left behind, no mass mentions ----------

def test_no_copy_is_left_when_the_attachment_cannot_be_saved(env):
    class Gone(Attachment):
        async def save(self, path):
            Path(path).write_bytes(b"%PDF part")
            raise RuntimeError("message deleted")

    async def scene(world, channel):
        before = set(core.WORK_ROOT.glob("inbox-*")) if core.WORK_ROOT.exists() else set()
        with pytest.raises(RuntimeError):
            await world.send(channel.post(ALICE, attachments=[Gone("p.pdf")]))
        assert set(core.WORK_ROOT.glob("inbox-*")) == before
    play(scene)


def test_no_copy_is_left_when_fetching_a_repository_fails_unexpectedly(env):
    async def scene(world, channel):
        def broken(link, dest, *, requester_is_owner=False):
            (Path(dest) / "repo-download.zip").write_bytes(b"PK the paper")
            raise RuntimeError("bad archive")
        world.handler.fetch = broken
        before = set(core.WORK_ROOT.glob("inbox-*")) if core.WORK_ROOT.exists() else set()
        with pytest.raises(RuntimeError):
            await world.send(channel.post(ALICE, LINK))
        assert set(core.WORK_ROOT.glob("inbox-*")) == before
    play(scene)


def test_the_client_never_pings_everyone_or_a_role():
    async def scene():
        allowed = discord_bot.ReviewBot().allowed_mentions
        assert allowed.everyone is False and allowed.roles is False
    asyncio.run(scene())


@pytest.mark.parametrize("value", ["", "  ", "..."])
def test_the_bot_does_not_start_without_a_real_token(monkeypatch, capsys, value):
    monkeypatch.setattr(discord_bot, "load_dotenv", lambda *a, **k: None)   # keep the real .env out
    monkeypatch.setenv("DISCORD_TOKEN", value)   # "..." is the placeholder from .env.example
    monkeypatch.setattr(discord_bot.ReviewBot, "run", lambda self, token: pytest.fail("connected"))
    assert discord_bot.main() == 2
    assert "DISCORD_TOKEN" in capsys.readouterr().err


# ---------- tasks ----------

@pytest.mark.parametrize("text, task, filename, status", [
    ("summarize this", "summarize", "summary-p.md", "Summary ready"),
    ("proofread", "writing", "writing-p.md", "Writing check ready"),
    ("reference check", "references", "references-p.md", "Reference check ready"),
    ("focus on the summary of results", "review", "review-p.md", "Review ready"),
])
def test_the_note_selects_the_task_and_the_result_is_named_after_it(env, text, task, filename, status):
    async def scene(world, ch):
        msg = await world.send(ch.post(ALICE, text, attachments=[Attachment("p.pdf")]))
        assert world.tasks == [task]
        assert core.tasks.get(task).noun in msg.said[0]
        assert msg.result.attachments[0].filename == filename
        assert msg.result.content == f"{ALICE.mention} {status} for `p.pdf`."
    play(scene)


def test_summarize_with_nothing_attached_finds_the_latest_paper_and_is_not_a_re_review(env):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        await world.send(ch.post(ALICE, "summarize it"))
        assert world.tasks == ["review", "summarize"]
        assert [(r["paper"], r["previous"]) for r in world.reviews] == [("p.pdf", None), ("p.pdf", None)]
    play(scene)


def test_the_bots_summary_is_never_taken_for_an_earlier_review(env):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, "tl;dr", attachments=[Attachment("p.pdf")]))
        summary = first.result
        assert not world.handler._is_review(summary)
        await world.send(ch.post(ALICE, "re-review"))
        assert world.tasks == ["summarize", "review"] and world.reviews[1]["previous"] is None
        # Replying to the summary still finds the paper it was about, with nothing to compare against.
        await world.send(summary.channel.post(ALICE, "review this", reply_to=summary))
        assert [(r["paper"], r["previous"]) for r in world.reviews][2] == ("p.pdf", "# Review 2")
    play(scene)


def test_replying_to_a_review_with_a_task_runs_that_task_without_the_review(env):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        await world.send(first.thread.post(ALICE, "check the references", reply_to=first.result))
        assert world.tasks == ["review", "references"]
        assert [(r["paper"], r["previous"]) for r in world.reviews] == [("p.pdf", None), ("p.pdf", None)]
    play(scene)


def test_a_link_that_waited_on_an_invitation_keeps_its_task(env):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, f"{LINK} check the writing"))
        world.github.visible.add("alice/paper")
        await world.send(ch.post(ALICE, "done"))
        assert world.tasks == ["writing"]
    play(scene)


def test_help_names_the_tasks():
    for word in ("summarize", "check the writing", "check the references"):
        assert word in discord_bot.HELP


# ---------- state reactions on the requester's message ----------

def test_a_request_gets_eyes_while_its_task_runs_and_a_check_mark_when_the_result_is_posted(env):
    async def scene(world, ch):
        msg = ch.post(ALICE, attachments=[Attachment("p.pdf")])
        world.watched = [msg]
        await world.send(msg)
        assert world.seen_while_running == [[[EYES]]]
        assert msg.reactions == [CHECK] and msg.reacted == [EYES, CHECK]
    play(scene)


def test_eyes_is_on_a_link_before_the_repository_is_fetched(env):
    async def scene(world, ch):
        msg, seen = ch.post(ALICE, LINK), []
        world.github.visible.add("alice/paper")
        world.github.before_call = lambda: seen.append(list(msg.reactions))
        await world.send(msg)
        assert seen == [[EYES]] and msg.reactions == [CHECK]
    play(scene)


def test_eyes_is_on_the_request_before_the_first_reply_is_asked_of_the_model(env):
    async def scene(world, ch):
        msg, seen = ch.post(ALICE, attachments=[Attachment("p.pdf")]), []

        async def fake_ask(system, prompt):
            seen.append(list(msg.reactions))
            return ""

        env.setattr(replies, "_ask", fake_ask)
        env.delenv("ACK_STYLE")
        await world.send(msg)
        assert seen == [[EYES]]
    play(scene)


def test_the_bot_is_typing_and_the_eyes_are_on_before_the_first_reply_is_asked_of_the_model(env):
    async def scene(world, ch):
        msg, seen = ch.post(ALICE, LINK), []
        world.github.visible.add("alice/paper")

        async def fake_ask(system, prompt):
            seen.append((list(msg.reactions), ch.typing_now > 0))
            return ""

        env.setattr(replies, "_ask", fake_ask)
        env.delenv("ACK_STYLE")
        await world.send(msg)
        assert seen == [([EYES], True)] and ch.typing_now == 0
    play(scene)


def test_the_bot_is_typing_while_the_repository_is_fetched(env):
    async def scene(world, ch):
        msg, seen = ch.post(ALICE, LINK), []
        world.github.visible.add("alice/paper")
        world.github.before_call = lambda: seen.append(ch.typing_now > 0)
        await world.send(msg)
        assert seen == [True] and ch.typing_now == 0
    play(scene)


def test_eyes_is_on_a_new_version_before_the_earlier_review_is_read(env):
    async def scene(world, ch):
        review = (await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))).result
        msg, seen = review.channel.post(ALICE, attachments=[Attachment("p2.pdf")], reply_to=review), []
        read = review.attachments[0].read

        async def reading():
            seen.append(list(msg.reactions))
            return await read()

        review.attachments[0].read = reading
        await world.send(msg)
        assert seen == [[EYES]] and world.reviews[-1]["previous"] == "# Review 1" and msg.reactions == [CHECK]
        assert review.channel.typing_now == 0
    play(scene)


def test_a_request_loses_its_eyes_when_the_earlier_review_cannot_be_read(env):
    async def scene(world, ch):
        review = (await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))).result
        msg = review.channel.post(ALICE, attachments=[Attachment("p2.pdf")], reply_to=review)

        async def gone():
            raise RuntimeError("the attachment is gone")

        review.attachments[0].read = gone
        with pytest.raises(RuntimeError):
            await world.handler.handle(msg)
        await settle()
        assert msg.reacted == [EYES] and msg.reactions == [] and review.channel.typing_now == 0
    play(scene)


def test_a_request_behind_another_task_gets_the_hourglass_until_its_own_task_starts(env):
    async def scene(world, ch):
        first = ch.post(ALICE, attachments=[Attachment("p.pdf")])
        second = ch.post(OWNER, attachments=[Attachment("q.pdf")])
        world.watched = [first, second]
        await world.handler.handle(first)
        await world.handler.handle(second)
        await settle()
        assert (first.reactions, second.reactions) == ([EYES], [HOURGLASS])
        await world.send(ch.post(ALICE, "hello"))                    # runs both tasks
        assert world.seen_while_running == [[[EYES], [HOURGLASS]], [[CHECK], [EYES]]]
        assert (first.reactions, second.reactions) == ([CHECK], [CHECK])
    play(scene)


def test_a_failed_task_leaves_a_warning_on_the_request(env):
    async def scene(world, ch):
        world.fail_next = True
        msg = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        assert msg.reactions == [WARNING]
    play(scene)


def test_a_message_that_only_gets_a_fixed_reply_gets_no_reaction(env):
    async def scene(world, ch):
        sent = [await world.send(ch.post(ALICE, "hi, what can you do?")),                # the help text
                await world.send(ch.post(STRANGER, attachments=[Attachment("p.pdf")])),  # not on the allowlist
                await world.send(ch.post(ALICE, attachments=[Attachment("notes.txt")])),
                await world.send(ch.post(ALICE, "done")),                                # nothing is waiting
                await world.send(ch.post(ALICE, "re-review"))]                           # no paper to find
        assert [len(m.said) for m in sent] == [1] * 5 and world.reviews == []
        assert [m.reacted for m in sent] == [[]] * 5
    play(scene)


def test_a_request_that_ends_in_an_access_request_loses_its_eyes_and_gets_no_other_reaction(env):
    async def scene(world, ch):
        msg = await world.send(ch.post(ALICE, LINK))
        assert "`review-bot`" in msg.said[0] and world.reviews == []
        assert msg.reacted == [EYES] and msg.reactions == []
    play(scene)


def test_a_retried_access_request_reacts_on_the_message_that_said_done(env):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, LINK))
        world.github.visible.add("alice/paper")
        done = await world.send(ch.post(ALICE, "done"))
        assert len(world.reviews) == 1
        assert first.reactions == [] and done.reactions == [CHECK]
    play(scene)


def test_a_request_the_queue_refuses_loses_its_eyes(env):
    async def scene(world, ch):
        world.handler.queue = core.ReviewQueue(review_fn=world._review, maxsize=1)
        first = ch.post(ALICE, attachments=[Attachment("p.pdf")])
        again = ch.post(ALICE, attachments=[Attachment("p.pdf")])     # Alice already has a task under way
        other = ch.post(OWNER, attachments=[Attachment("q.pdf")])     # the queue is full
        for msg in (first, again, other):
            await world.handler.handle(msg)
        await settle()
        assert "already" in again.said[0] and "full" in other.said[0]
        assert (first.reactions, again.reactions, other.reactions) == ([EYES], [], [])
        assert again.reacted == [EYES] and other.reacted == [EYES]
    play(scene)


def test_a_request_whose_attachment_cannot_be_saved_loses_its_eyes(env):
    async def scene(world, ch):
        class Gone(Attachment):
            async def save(self, path):
                raise RuntimeError("the message was deleted")

        msg = ch.post(ALICE, attachments=[Gone("p.pdf")])
        with pytest.raises(RuntimeError):
            await world.handler.handle(msg)
        await settle()
        assert msg.reacted == [EYES] and msg.reactions == []
    play(scene)


def test_a_task_runs_when_discord_refuses_the_reaction_and_that_is_logged_once_per_channel(env, capsys):
    async def scene(world, ch):
        other = Channel(id=600)
        ch.react_error = other.react_error = RuntimeError("403 Forbidden: Missing Permissions")
        sent = [await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")])),
                await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")])),
                await world.send(other.post(ALICE, attachments=[Attachment("p.pdf")]))]
        assert [m.result.attachments[0].filename for m in sent] == ["review-p.md"] * 3
        assert [m.reactions for m in sent] == [[]] * 3
    play(scene)
    lines = [line for line in capsys.readouterr().out.splitlines() if "react" in line]
    assert len(lines) == 2 and "500" in lines[0] and "600" in lines[1] and "Forbidden" in lines[0]


# ---------- how long the first reply took ----------

def first_reply_lines(capsys):
    return [line for line in capsys.readouterr().out.splitlines() if line.startswith("first reply on ")]


def test_each_first_reply_logs_its_time_and_the_part_spent_in_the_model_call(model, capsys):
    async def scene(world, ch):
        model.answer = "Got p.pdf, starting now."
        paper = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))   # the "got your paper" reply
        model.answer = ""
        hello = await world.send(ch.post(ALICE, "hi, what can you do?"))      # the help text, the rewording unusable
        link = await world.send(ch.post(ALICE, LINK))                         # an access request
        assert [len(m.said) for m in (paper, hello, link)] == [1, 1, 1]
        await world.send(ch.post(ALICE, "hello", mention=False))              # not for the bot: no reply, no line
    play(scene)
    lines = first_reply_lines(capsys)
    assert len(lines) == 3 and all(line.startswith("first reply on discord: ") for line in lines)
    assert all("s from message to reply, " in line and "s in the model call (" in line for line in lines)
    assert lines[0].endswith("(model-written)") and "fixed text" in lines[1] and "fixed text" in lines[2]


def test_a_slow_model_call_is_cut_off_and_the_fixed_text_is_the_first_reply(env, capsys):
    async def scene(world, ch):
        async def slow(system, prompt):
            await asyncio.sleep(30)

        env.setattr(replies, "_ask", slow)
        env.delenv("ACK_STYLE")
        env.setenv("ACK_TIMEOUT_SECONDS", "0.05")
        msg = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        assert "`p.pdf`" in msg.said[0] and len(world.reviews) == 1
    play(scene)
    assert first_reply_lines(capsys)[0].endswith("(fixed text: the model call timed out)")


# ---------- a thread for each request, with the progress updates and the result ----------

READING, WRITING = core.Stage(core.stages.READING), core.Stage(core.stages.WRITING)
LONG = [(90, READING), (240, core.Stage(core.stages.REFERENCES, 74)), (200, WRITING)]


def test_a_request_in_a_server_channel_gets_a_thread_named_after_the_paper_with_the_result_in_it(env):
    async def scene(world, ch):
        msg = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        assert msg.thread.name == "p.pdf"
        assert [m.content for m in msg.thread.messages] == [f"{ALICE.mention} Review ready for `p.pdf`."]
        assert msg.result.attachments[0].filename == "review-p.md"
        assert len(msg.said) == 1 and "`p.pdf`" in msg.said[0]       # the first reply stays in the channel
        assert len(ch.messages) == 2 and msg.reactions == [CHECK]    # and the reaction on the request
    play(scene)


def test_progress_updates_go_in_the_thread_before_the_result_and_not_in_the_channel(env):
    async def scene(world, ch):
        world.stages = LONG
        msg = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        assert msg.thread.texts == ["Now reading the paper.", "Now checking 74 references.",
                                    "Now writing the review.", f"{ALICE.mention} Review ready for `p.pdf`."]
        assert [m.silent for m in msg.thread.messages] == [True, True, True, False]   # only the result notifies
        assert len(ch.messages) == 2 and len(msg.said) == 1
    play(scene)


def test_a_task_that_finishes_within_a_minute_puts_only_the_result_in_its_thread(env):
    async def scene(world, ch):
        world.stages = [(5, READING), (40, WRITING)]
        msg = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        assert msg.thread.texts == [f"{ALICE.mention} Review ready for `p.pdf`."]
    play(scene)


def test_in_a_dm_progress_updates_are_plain_messages_and_no_thread_is_asked_for(env):
    async def go():
        world, dm = World(), Channel(dm=True)
        world.stages = LONG
        msg = await world.send(dm.post(ALICE, attachments=[Attachment("p.pdf")]))
        assert dm.thread_attempts == [] and msg.thread is None
        assert dm.texts[2:] == ["Now reading the paper.", "Now checking 74 references.",
                                "Now writing the review.", f"{ALICE.mention} Review ready for `p.pdf`."]
        assert len(msg.replies) == 2 and msg.replies[-1].attachments[0].filename == "review-p.md"
        assert msg.reactions == [CHECK]
    asyncio.run(go())


def test_a_request_inside_a_thread_uses_that_thread_and_asks_for_no_other(env):
    async def scene(world, ch):
        opened = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        thread = opened.thread
        world.stages = LONG
        msg = await world.send(thread.post(ALICE, "version two", attachments=[Attachment("p2.pdf")]))
        assert ch.thread_attempts == ["p.pdf"] and thread.thread_attempts == []
        assert thread.texts[-4:] == ["Now reading the paper.", "Now checking 74 references.",
                                     "Now writing the review.", f"{ALICE.mention} Review ready for `p2.pdf`."]
        assert msg.replies[-1].attachments[0].filename == "review-p2.md" and msg.reactions == [CHECK]
        assert len(ch.messages) == 2                                  # nothing more in the channel
    play(scene)


def test_when_discord_refuses_the_thread_the_result_is_a_reply_in_the_channel_and_that_is_logged_once(env, capsys):
    async def scene(world, ch):
        other = Channel(id=600)
        ch.thread_error = other.thread_error = Refused("403 Forbidden (error code: 50013): Missing Permissions")
        world.stages = LONG
        sent = [await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")])),
                await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")])),
                await world.send(other.post(ALICE, attachments=[Attachment("p.pdf")]))]
        for msg in sent:
            assert msg.thread is None and len(msg.said) == 2
            assert msg.replies[-1].attachments[0].filename == "review-p.md" and msg.reactions == [CHECK]
        assert not any("Now " in text for text in ch.texts + other.texts)    # the channel is not filled
        assert len(world.reviews) == 3
    play(scene)
    lines = [line for line in capsys.readouterr().out.splitlines() if "thread" in line]
    assert len(lines) == 2 and "500" in lines[0] and "600" in lines[1] and "Forbidden" in lines[0]


def test_a_message_that_already_has_a_thread_gets_its_result_there(env):
    async def scene(world, ch):
        for known in (True, False):              # the bot sees the thread at once; or only when Discord says so
            msg = ch.post(ALICE, attachments=[Attachment("p.pdf")])
            thread = await msg.create_thread("somebody else's thread")
            if not known:
                msg.hide_thread()
            await world.send(msg)
            assert thread.texts == [f"{ALICE.mention} Review ready for `p.pdf`."] and len(msg.said) == 1
    play(scene)


def test_a_long_paper_name_is_cut_to_the_length_discord_allows_for_a_thread_name(env):
    async def scene(world, ch):
        name = "a very long title of a paper " * 5 + ".pdf"
        msg = await world.send(ch.post(ALICE, attachments=[Attachment(name)]))
        assert 90 < len(msg.thread.name) <= 100 and msg.thread.name.startswith("a very long title of a paper a very")
        assert len(msg.thread.messages) == 1
    play(scene)


def test_a_thread_for_a_repository_is_named_after_the_repository(env):
    async def scene(world, ch):
        world.github.visible.add("alice/paper")
        msg = await world.send(ch.post(ALICE, LINK))
        assert msg.thread.name == "alice/paper"
    play(scene)


def test_a_request_that_starts_no_task_gets_no_thread(env):
    async def scene(world, ch):
        world.handler.queue = core.ReviewQueue(review_fn=world._review, maxsize=1)
        sent = [await world.send(ch.post(ALICE, LINK)),                           # an access request
                await world.send(ch.post(ALICE, "hi, what can you do?"))]         # the help text
        first = ch.post(ALICE, attachments=[Attachment("p.pdf")])
        again = ch.post(ALICE, attachments=[Attachment("p.pdf")])                # Alice already has a task
        other = ch.post(OWNER, attachments=[Attachment("q.pdf")])                # the queue is full
        for msg in (first, again, other):
            await world.handler.handle(msg)
        await settle()
        assert [m.thread for m in sent + [again, other]] == [None] * 4 and ch.thread_attempts == ["p.pdf"]
    play(scene)


def test_a_progress_update_that_fails_does_not_stop_the_task_and_is_logged_once(env, capsys):
    async def scene(world, ch):
        world.stages = LONG
        msg = ch.post(ALICE, attachments=[Attachment("p.pdf")])
        await world.handler.handle(msg)
        await settle()
        send = msg.thread.send

        async def no_progress(text, file=None, silent=False):
            if file is None:
                raise Refused("403 Forbidden: Missing Access")
            return await send(text, file=file, silent=silent)

        msg.thread.send = no_progress
        await world.send(ch.post(ALICE, "hello"))                    # runs the task
        assert msg.thread.texts == [f"{ALICE.mention} Review ready for `p.pdf`."] and msg.reactions == [CHECK]
    play(scene)
    lines = [line for line in capsys.readouterr().out.splitlines() if "progress update" in line]
    assert len(lines) == 1 and "500" in lines[0] and "Missing Access" in lines[0]


def test_a_result_the_thread_refuses_is_a_reply_in_the_channel(env, capsys):
    async def scene(world, ch):
        msg = ch.post(ALICE, attachments=[Attachment("p.pdf")])
        await world.handler.handle(msg)
        await settle()
        msg.thread.send_error = Refused("403 Forbidden: Missing Permissions")   # no Send Messages in Threads
        world.stages = LONG
        await world.send(ch.post(ALICE, "hello"))                    # runs the task
        assert msg.thread.messages == [] and msg.replies[-1].attachments[0].filename == "review-p.md"
        assert (await msg.replies[-1].attachments[0].read()) == b"# Review 1" and msg.reactions == [CHECK]
    play(scene)
    assert sum("could not post a result in its thread" in line for line in capsys.readouterr().out.splitlines()) == 1


# ---------- the earlier paper and review, now that results are in threads ----------

def test_re_review_inside_the_thread_finds_the_paper_and_the_review_there(env):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        await world.send(ch.post(OWNER, attachments=[Attachment("other.pdf")]))   # the channel moves on
        again = await world.send(first.thread.post(ALICE, "re-review please"))
        assert [(r["paper"], r["previous"]) for r in world.reviews][2] == ("p.pdf", "# Review 1")
        assert again.result.attachments[0].filename == "review-p.md" and again.result.channel is first.thread
        assert ch.thread_attempts == ["p.pdf", "other.pdf"]
    play(scene)


def test_re_review_inside_the_thread_works_when_the_bot_no_longer_holds_the_first_message(env):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        first.thread.starter_message = None      # not in the cache after a restart: it is fetched
        await world.send(first.thread.post(ALICE, "re-review"))
        assert [(r["paper"], r["previous"]) for r in world.reviews] == [("p.pdf", None), ("p.pdf", "# Review 1")]
    play(scene)


def test_a_second_re_review_inside_the_thread_compares_with_the_latest_review_there(env):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        await world.send(first.thread.post(ALICE, "re-review"))
        await world.send(first.thread.post(ALICE, "and again"))
        assert [r["previous"] for r in world.reviews] == [None, "# Review 1", "# Review 2"]
    play(scene)


def test_a_task_without_a_paper_inside_the_thread_runs_on_the_paper_of_the_thread(env):
    async def scene(world, ch):
        world.github.visible.add("alice/paper")
        first = await world.send(ch.post(ALICE, f"{LINK} focus on the proofs"))
        msg = await world.send(first.thread.post(OWNER, "summarize it"))         # a co-author in the thread
        assert world.tasks == ["review", "summarize"] and world.reviews[1]["paper"] == "repo.zip"
        assert msg.result.attachments[0].filename == "summary-paper.md"
    play(scene)


def test_re_review_in_the_thread_of_a_request_that_had_no_paper_of_its_own_finds_the_paper(env):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        second = await world.send(ch.post(ALICE, "re-review"))       # its thread hangs off a message with no paper
        assert second.thread.name == "p.pdf"
        await world.send(second.thread.post(ALICE, "review it again"))
        assert [(r["paper"], r["previous"]) for r in world.reviews] == [
            ("p.pdf", None), ("p.pdf", "# Review 1"), ("p.pdf", "# Review 2")]
    play(scene)


def test_replying_in_the_channel_to_the_paper_compares_with_the_review_in_its_thread(env):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        await world.send(ch.post(ALICE, attachments=[Attachment("q.pdf")]))      # a later review of another paper
        first.archive()                          # an old thread is not in the bot's cache
        await world.send(ch.post(ALICE, "look at this once more", reply_to=first))
        assert [(r["paper"], r["previous"]) for r in world.reviews][2] == ("p.pdf", "# Review 1")
    play(scene)


def test_re_review_in_the_channel_compares_with_the_latest_review_whichever_thread_holds_it(env):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        await world.send(ch.post(ALICE, "re-review"))
        await world.send(ch.post(ALICE, "re-review"))
        assert [r["previous"] for r in world.reviews] == [None, "# Review 1", "# Review 2"]
    play(scene)


def test_done_inside_a_thread_after_a_restart_finds_the_link_the_thread_hangs_off(env):
    async def scene(world, ch):
        world.github.visible.add("alice/paper")
        world.fail_next = True
        first = await world.send(ch.post(ALICE, LINK))               # the task failed: there is no review
        done = await world.send(first.thread.post(ALICE, "try again"))
        assert [r["paper"] for r in world.reviews] == ["repo.zip", "repo.zip"]
        assert done.result.attachments[0].filename == "review-paper.md"
    play(scene)


def test_an_access_request_inside_a_thread_is_retried_there(env):
    async def scene(world, ch):
        opened = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        await world.send(opened.thread.post(ALICE, LINK))
        world.github.visible.add("alice/paper")
        done = await world.send(opened.thread.post(ALICE, "done"))
        assert [(r["paper"], r["previous"]) for r in world.reviews] == [("p.pdf", None), ("repo.zip", None)]
        assert done.result.channel is opened.thread and ch.thread_attempts == ["p.pdf"]
    play(scene)
