"""How much the Discord front end reads from Discord for one message: lookups stay lazy.

Driven with the fake messages of test_discord_bot.py, which here also note every read the
handler makes: a walk through a channel's or thread's history, a message or a thread fetched by
ID, a file of an earlier message downloaded. The numbers are what the handler read before it
decided through bot/discord_logic.py, with one exception: a reply with words to a paper whose
thread holds no complete result reads that thread once more than it did (four walks, not three).
Since a question written as a reply to a paper became a discussion, the thread is read to see
whether the paper has a result, and then again for an earlier review. A change that reads more
than these numbers fails here.
"""

import asyncio
from collections import Counter

import pytest

import test_discord_bot as fakes
from test_discord_bot import ALICE, EYES, Attachment, Channel, World

env = fakes.env                 # the fixture: who is allowlisted, first replies as fixed text
READS = ("history", "fetch_message", "fetch_thread", "read")


@pytest.fixture
def seen(env):
    """Every read from Discord and every reaction the bot adds, in order, as (what, detail)."""
    events = []

    def noting(cls, name, what, detail):
        real = getattr(cls, name)
        if name == "history":
            def history(self, *args, **kwargs):
                events.append((what, detail(self, *args)))
                return real(self, *args, **kwargs)
            env.setattr(cls, name, history)
            return

        async def call(self, *args, **kwargs):
            events.append((what, detail(self, *args)))
            return await real(self, *args, **kwargs)
        env.setattr(cls, name, call)

    noting(Channel, "history", "history", lambda channel, *a: channel.id)
    noting(Channel, "fetch_message", "fetch_message", lambda channel, *a: channel.id)
    noting(fakes.Message, "fetch_thread", "fetch_thread", lambda message, *a: message.id)
    noting(Attachment, "read", "read", lambda attachment, *a: attachment.filename)
    noting(fakes.Message, "add_reaction", "reaction", lambda message, emoji: emoji)
    return events


def reads(events) -> dict:
    return dict(Counter(what for what, _ in events if what in READS))


def play(scene):
    async def go():
        return await scene(World(), Channel())
    return asyncio.run(go())


def uncached(msg):
    """The message msg replies to is not in the bot's cache: it has to be fetched."""
    msg.reference.resolved = None
    return msg


# ---------- a message that brings its own paper ----------

def test_a_paper_gets_the_eyes_before_anything_is_read(seen):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))    # a paper and its review
        del seen[:]
        await world.send(uncached(first.thread.post(ALICE, "here is the new version", reply_to=first.result,
                                                    attachments=[Attachment("p2.pdf")])))
        assert seen[0] == ("reaction", EYES)
        assert reads(seen) == {"fetch_message": 1, "read": 1}      # the review it points at, and its text
        assert world.reviews[1]["previous"] == "# Review 1"
    play(scene)


def test_a_repository_link_gets_the_eyes_before_anything_is_read(seen):
    async def scene(world, ch):
        world.github.visible.add("alice/paper")
        world.github.before_call = lambda: seen.append(("fetch", "github"))
        other = ch.post(ALICE, "an earlier message", mention=False)
        await world.send(uncached(ch.post(ALICE, fakes.LINK, reply_to=other)))
        assert [what for what, _ in seen[:3]] == ["reaction", "fetch_message", "fetch"]
        assert reads(seen) == {"fetch_message": 1}
    play(scene)


def test_a_paper_with_nothing_else_reads_nothing(seen):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, attachments=[Attachment("old.pdf")]))
        del seen[:]
        await world.send(ch.post(ALICE, "summarize this", attachments=[Attachment("p.pdf")]))
        assert reads(seen) == {}
    play(scene)


# ---------- messages that get a fixed reply ----------

def test_a_plain_message_in_a_server_channel_reads_nothing(seen):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        del seen[:]
        ask = await world.send(ch.post(ALICE, "hi, what can you do?"))
        assert ask.said == [fakes.discord_logic.HELP] and reads(seen) == {}
    play(scene)


def test_a_bare_mention_reads_its_place_once_and_no_result_file(seen):
    """It used to read nothing. Since the help text is only for a bare mention with nothing said
    before it, the place is read once to see whether anything was; a result there is not opened."""
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        del seen[:]
        await world.send(first.thread.post(ALICE, ""))
        assert reads(seen) == {"history": 1}
    play(scene)


def test_a_conversation_reply_reads_the_place_once_also_when_the_model_writes_it(seen, env):
    """In a DM the one read that looks for an earlier result is used again for the conversation;
    in a server channel, where no result is looked for, the conversation is the one read."""
    async def scene(world, ch):
        async def answer(system, prompt):
            return "Still here."

        env.setattr(fakes.replies, "_ask", answer)
        env.delenv("ACK_STYLE")
        for place in (Channel(dm=True), ch):
            del seen[:]
            ask = await world.send(place.post(ALICE, "are you there?"))
            assert ask.said == ["Still here."] and reads(seen) == {"history": 1}
    play(scene)


def test_a_first_reply_written_by_the_model_reads_the_place_once_after_the_eyes(seen, env):
    """With fixed first replies (the other tests here) a paper reads nothing. A model-written
    first reply is given the conversation: one history read, after the eyes are on."""
    async def scene(world, ch):
        async def answer(system, prompt):
            return "Got p.pdf, starting the review now."

        env.setattr(fakes.replies, "_ask", answer)
        env.delenv("ACK_STYLE")
        await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        assert seen[0] == ("reaction", EYES) and reads(seen) == {"history": 1}
    play(scene)


def test_a_plain_message_in_a_dm_reads_the_dm_once(seen):
    async def scene(world, ch):
        dm = Channel(dm=True)
        ask = await world.send(dm.post(ALICE, "hello there"))
        assert ask.said == [fakes.discord_logic.HOW] and reads(seen) == {"history": 1}
    play(scene)


def test_a_request_for_help_reads_nothing_also_in_a_dm(seen):
    async def scene(world, ch):
        ask = await world.send(Channel(dm=True).post(ALICE, "hi, what can you do?"))
        assert ask.said == [fakes.discord_logic.HELP] and reads(seen) == {}
    play(scene)


def test_a_control_word_reads_nothing(seen, tmp_path):
    async def scene():
        world, ch = World(watching=fakes.watching.Watching(tmp_path / "watched.json")), Channel()
        world.at = fakes.datetime(2026, 1, 5, tzinfo=fakes.timezone.utc)
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        del seen[:]
        await world.send(first.thread.post(ALICE, "deadline 15 Jan"))
        assert reads(seen) == {}
    asyncio.run(scene())


# ---------- messages that need history ----------

def test_a_discussion_message_in_a_thread_reads_no_more_than_before(seen):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        del seen[:]
        ask = await world.send(first.thread.post(ALICE, "what did you mean by issue 2?"))
        assert ask.said == ["Section 4 has it."]
        # The thread is read for the conversation, with the file of the result in it, and once
        # more for the paper.
        assert reads(seen) == {"history": 2, "read": 1}
    play(scene)


def test_a_re_review_with_nothing_attached_reads_no_more_than_before(seen):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        del seen[:]
        await world.send(ch.post(ALICE, "re-review"))
        assert world.reviews[1]["previous"] == "# Review 1"
        assert reads(seen) == {"history": 3, "read": 1}
    play(scene)


def test_a_reply_to_a_paper_reads_no_more_than_before(seen):
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        del seen[:]
        await world.send(ch.post(ALICE, "look at this once more", reply_to=first))
        assert world.reviews[1]["previous"] == "# Review 1"
        assert reads(seen) == {"history": 1, "read": 1}
    play(scene)


def test_a_question_as_a_reply_to_a_paper_that_has_a_result_reads_its_thread_once(seen):
    # Before a question as a reply to a paper was a discussion, this message started a re-review,
    # which read the same: the thread once for the review, and the review's file.
    async def scene(world, ch):
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        del seen[:]
        ask = await world.send(ch.post(ALICE, "focus on the method", reply_to=first))
        assert ask.said == ["Section 4 has it."] and len(world.reviews) == 1
        assert reads(seen) == {"history": 1, "read": 1}      # the thread on the paper, and the result in it
    play(scene)


def test_a_reply_with_words_to_a_paper_that_has_no_thread_reads_no_more_than_before(seen):
    async def scene(world, ch):
        paper = ch.post(ALICE, attachments=[Attachment("q.pdf")], mention=False)
        await world.send(ch.post(ALICE, "focus on the method", reply_to=paper))
        assert len(world.reviews) == 1
        assert reads(seen) == {"history": 1}     # for an earlier review; none to look for a result in
    play(scene)


def test_a_reply_with_words_to_a_paper_whose_thread_holds_no_result_reads_that_thread_once_more(seen):
    # The one case that reads more than before (it read {"history": 3}): the thread on the paper
    # is read to see whether the paper has a result (it has only a failed one), then again for an
    # earlier review.
    async def scene(world, ch):
        world.fail_next = True
        first = await world.send(ch.post(ALICE, attachments=[Attachment("p.pdf")]))
        del seen[:]
        await world.send(ch.post(ALICE, "focus on the method", reply_to=first))
        assert len(world.reviews) == 2
        assert reads(seen) == {"history": 4}
    play(scene)


def test_done_after_a_restart_reads_no_more_than_before(seen):
    async def scene(world, ch):
        await world.send(ch.post(ALICE, fakes.LINK))
        world.github.visible.add("alice/paper")
        world.handler.pending.clear()            # what a restart forgets
        del seen[:]
        await world.send(ch.post(ALICE, "done"))
        assert len(world.reviews) == 1 and reads(seen) == {"history": 1}
    play(scene)


def test_done_with_nothing_waiting_reads_no_more_than_before(seen):
    async def scene(world, ch):
        dm = Channel(dm=True)
        await world.send(dm.post(ALICE, "done"))
        assert reads(seen) == {"history": 2}     # for a link from before a restart, then for an earlier result
    play(scene)
