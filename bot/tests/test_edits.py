"""Which edited message the bot takes up as if it had just been sent: the shared rule, without a
chat SDK, and what each front end does with an edit it is told about."""

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import chat_logic  # noqa: E402
import teams_logic  # noqa: E402
import test_discord_bot as on_discord  # noqa: E402
import test_slack_logic as on_slack  # noqa: E402
import test_teams_logic as on_teams  # noqa: E402

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
HOUR = 3600.0


# ---------- the rule ----------

def takes(edits=None, *, addressed=True, before=False, posted=-HOUR, answered=False):
    """(whether the edit is taken up, how often the chat app was asked for an answer of the bot).
    posted: seconds from now; None when the front end cannot tell. The bot started 2 hours ago."""
    asked = []

    async def look():
        asked.append(1)
        return answered

    now = NOW.timestamp()
    edits = edits or chat_logic.Edits(since=now - 2 * HOUR)
    taken = asyncio.run(edits.newly_addressed("m1", addressed=addressed, before=before, now=now,
                                              posted=None if posted is None else now + posted, answered=look))
    return taken, len(asked)


def test_an_edit_that_adds_the_mention_is_taken_up():
    assert takes() == (True, 0)
    assert takes(before=None) == (True, 0)              # the text before the edit is not known


def test_an_edit_that_leaves_the_mention_as_it_was_or_has_none_is_not():
    assert takes(before=True)[0] is False
    assert takes(addressed=False)[0] is False
    assert takes(addressed=False, before=True)[0] is False


def test_an_edit_of_a_message_that_was_handled_is_not_taken_up_again():
    edits = chat_logic.Edits(since=0)
    assert edits.claim("m1") is True and edits.claim("m1") is False
    assert takes(edits)[0] is False


def test_an_old_message_and_one_of_unknown_age_are_left_alone():
    assert takes(posted=-25 * HOUR) == (False, 0)
    assert takes(posted=None) == (False, 0)


def test_for_a_message_from_before_the_start_the_chat_app_is_asked_whether_it_was_answered():
    assert takes(posted=-3 * HOUR, answered=True) == (False, 1)
    assert takes(posted=-3 * HOUR, answered=False) == (True, 1)


def test_the_messages_remembered_are_bounded():
    edits = chat_logic.Edits(since=0, limit=2)
    assert [edits.claim(k) for k in ("a", "b", "c")] == [True] * 3
    assert edits.claim("a") is True and edits.claim("c") is False


# ---------- Discord ----------

env = on_discord.env
ALICE, BOT, Attachment = on_discord.ALICE, on_discord.BOT, on_discord.Attachment


def discord_scene(scene, *, started=NOW - timedelta(hours=2)):
    async def go():
        world, ch = on_discord.World(), on_discord.Channel()
        world.at = NOW
        world.handler.edits.since = started.timestamp()
        await scene(world, ch)
    asyncio.run(go())


def forgot_the_mention(ch, text="review this", posted=NOW - timedelta(minutes=5)):
    msg = ch.post(ALICE, text, attachments=[Attachment("p.pdf")], mention=False)
    msg.created_at, msg.edited_at = posted, None
    return msg


async def edit(world, msg, *, mention=True, cached=True):
    """The requester edits msg; the bot is told, with the message as it was when it is cached."""
    import copy
    before = copy.copy(msg)
    msg.edited_at = NOW
    if mention:
        msg.content, msg.mentions = f"<@{BOT.id}> {before.content}", [BOT]
    await world.handler.handle_edit(msg, before if cached else None)
    await world.finish()


@pytest.mark.parametrize("cached", [True, False])
def test_discord_a_mention_added_by_an_edit_starts_the_review_once(env, cached):
    async def scene(world, ch):
        msg = await world.send(forgot_the_mention(ch))
        assert msg.replies == []
        await edit(world, msg, cached=cached)
        assert [r["paper"] for r in world.reviews] == ["p.pdf"] and len(msg.said) == 1
        await edit(world, msg, cached=False)                     # a typo fixed afterwards
        assert len(world.reviews) == 1 and len(msg.said) == 1
    discord_scene(scene)


def test_discord_an_edit_of_a_message_the_bot_answered_changes_nothing(env):
    async def scene(world, ch):
        msg = ch.post(ALICE, "are you there?")
        msg.created_at = NOW - timedelta(minutes=5)
        await world.send(msg)
        await edit(world, msg, cached=False)
        assert len(msg.said) == 1
    discord_scene(scene)


def test_discord_a_link_preview_is_no_edit(env):
    async def scene(world, ch):
        msg = ch.post(ALICE, "review this", attachments=[Attachment("p.pdf")])
        msg.created_at, msg.edited_at = NOW, None                # Discord reports the preview as an update
        await world.handler.handle_edit(msg, None)
        assert msg.replies == [] and world.reviews == []
    discord_scene(scene)


@pytest.mark.parametrize("trace", ["reaction", "reply", None])
def test_discord_after_a_restart_a_message_with_a_trace_of_the_bot_counts_as_handled(env, trace):
    async def scene(world, ch):
        msg = forgot_the_mention(ch)
        if trace == "reaction":
            msg.reactions = [type("Reaction", (), {"me": True})()]
        elif trace == "reply":
            await msg.reply("Got it.")
        said = len(msg.said)
        await edit(world, msg, cached=False)
        assert len(world.reviews) == (0 if trace else 1) and len(msg.said) == (said if trace else 1)
    discord_scene(scene, started=NOW)


def test_discord_an_edited_message_of_yesterday_is_left_alone(env):
    async def scene(world, ch):
        msg = forgot_the_mention(ch, posted=NOW - timedelta(days=2))
        await edit(world, msg)
        assert msg.replies == [] and world.reviews == []
    discord_scene(scene)


# ---------- Slack ----------

@pytest.fixture
def slack_env(monkeypatch):
    monkeypatch.setenv("SLACK_ALLOWED_USER_IDS", "U1, U2")
    monkeypatch.setenv("ACK_STYLE", "template")
    return monkeypatch


TS = f"{NOW.timestamp() - 300:.4f}"
MENTIONED = f"<@{on_slack.BOT}> review this"


def slack_scene(scene, *, started=NOW - timedelta(hours=2)):
    async def go():
        world = on_slack.World()
        world.at = NOW
        world.front.edits.since = started.timestamp()
        await scene(world)
    asyncio.run(go())


def changed(text=MENTIONED, before="review this", *, edited=True, ts=TS, **more):
    """Slack's `message_changed` event for a message with a paper."""
    message = {"type": "message", "user": "U1", "text": text, "ts": ts, "files": [on_slack.pdf()], **more}
    if edited:
        message["edited"] = {"user": "U1", "ts": f"{NOW.timestamp():.4f}"}
    event = {"type": "message", "subtype": "message_changed", "hidden": True, "channel": "C1",
             "channel_type": "channel", "ts": f"{NOW.timestamp():.4f}", "message": message}
    if before is not None:
        event["previous_message"] = {"type": "message", "user": "U1", "text": before, "ts": ts}
    return event


def test_slack_a_mention_added_by_an_edit_starts_the_review_once(slack_env):
    async def scene(world):
        await world.get(changed())
        assert len(world.reviews) == 1 and world.uploads[0][:2] == ("C1", TS)     # in a thread on that message
        await world.get(changed(f"{MENTIONED} please", MENTIONED))
        await world.get(changed(before=None))
        await world.get(on_slack.mention(text=MENTIONED, files=[on_slack.pdf()], ts=TS, edited={"user": "U1", "ts": "1"}))
        assert len(world.reviews) == 1
    slack_scene(scene)


def test_slack_an_edit_reported_as_an_app_mention_is_taken_up_by_the_same_rule(slack_env):
    async def scene(world):
        edited = {"edited": {"user": "U1", "ts": "1"}}
        await world.get(on_slack.mention(text=MENTIONED, files=[on_slack.pdf()], ts=TS, **edited))
        assert len(world.reviews) == 1
        old = f"{NOW.timestamp() - 90000:.4f}"
        assert await world.get(on_slack.mention(text=MENTIONED, files=[on_slack.pdf()], ts=old, **edited)) == []
        assert len(world.reviews) == 1
    slack_scene(scene)


def test_slack_other_changes_of_a_message_start_nothing(slack_env):
    async def scene(world):
        await world.get(changed(edited=False))                                # a link preview
        await world.get(changed(before=MENTIONED))                            # the mention was there before
        await world.get(changed("review this please"))                        # still no mention
        await world.get(changed(user=on_slack.BOT))                           # the bot's own message
        direct = changed("review this please")
        direct.update(channel="D1", channel_type="im")                        # was addressed to the bot already
        await world.get(direct)
        assert world.reviews == [] and world.posts == []
    slack_scene(scene)


@pytest.mark.parametrize("trace, reviews", [("reaction", 0), ("reply", 0), ("refused", 0), (None, 1)])
def test_slack_after_a_restart_a_message_with_a_trace_of_the_bot_counts_as_handled(slack_env, trace, reviews):
    async def scene(world):
        own = {"user": "U1", "ts": TS, "text": MENTIONED}
        world.threads[("C1", TS)] = [own]
        if trace == "reaction":
            own["reactions"] = [{"name": "eyes", "users": ["U2", on_slack.BOT]}]
        elif trace == "reply":
            world.threads[("C1", TS)].append({"user": on_slack.BOT, "ts": f"{float(TS) + 5:.4f}", "text": "Got it."})
        elif trace == "refused":
            world.thread_error = RuntimeError("missing_scope")               # it cannot tell: no second answer
        await world.get(changed())
        assert len(world.reviews) == reviews
    slack_scene(scene, started=NOW)


@pytest.mark.parametrize("scope", [True, False])
def test_slack_a_paper_already_reviewed_through_its_thread_is_not_reviewed_again(slack_env, scope):
    """A co-author asked in the thread; then the author edits the mention in."""
    async def scene(world):
        world.threads[("C1", TS)] = [{"user": "U1", "ts": TS, "text": "review this"}]
        if scope:
            world.threads[("C1", TS)].append(world.review_in_thread(user="U2", ts=f"{float(TS) + 60:.4f}"))
        else:
            world.thread_error = RuntimeError("missing_scope")      # it remembers what it handled since the start
        await world.get(changed())
        assert len(world.reviews) == (0 if scope else 1)
    slack_scene(scene)


def test_slack_in_a_thread_only_the_bots_next_message_is_an_answer(slack_env):
    async def scene(world):
        def later(seconds, user, text):
            return {"user": user, "ts": f"{float(TS) + seconds:.4f}", "text": text}
        world.threads[("C1", "1.0")] = [{"user": "U1", "ts": TS, "text": "review this"},
                                        later(5, "U2", f"<@{on_slack.BOT}> are you there?"),
                                        later(9, on_slack.BOT, "Still here.")]
        await world.get(changed(thread_ts="1.0"))
        assert len(world.reviews) == 1
    slack_scene(scene, started=NOW)


# ---------- Teams ----------

def teams_edit(handler, message_id, *, addressed=True, personal=False):
    return asyncio.run(handler.takes_edit(message_id, "19:abc@thread.tacv2;messageid=1", addressed=addressed,
                                          personal=personal))


def teams_id(ago):
    """Teams names a channel message by the millisecond it was posted at."""
    return str(int((NOW.timestamp() - ago) * 1000))


def teams_handler():
    handler = teams_logic.Handler(on_teams.core.ReviewQueue(), clock=lambda: NOW)
    handler.edits.since = NOW.timestamp() - 2 * HOUR
    return handler


def test_teams_an_edit_that_mentions_the_bot_is_taken_up_when_it_can_tell_it_was_not_answered():
    handler = teams_handler()
    assert teams_edit(handler, teams_id(60)) is True
    assert teams_edit(handler, teams_id(60), addressed=False) is False
    assert teams_edit(handler, teams_id(60), personal=True) is False         # every message there is for the bot
    assert teams_edit(handler, teams_id(3 * HOUR)) is False                  # from before the start: it cannot look
    assert teams_edit(handler, "f:1a2b") is False                            # when it was posted is not known


def test_teams_a_message_is_handled_once(monkeypatch):
    monkeypatch.setenv("TEAMS_ALLOWED_USER_IDS", "alice")
    monkeypatch.setenv("ACK_STYLE", "template")
    handler, said, message = teams_handler(), [], teams_id(60)

    async def say(text):
        said.append(text)

    async def go():
        for _ in range(2):
            await handler.handle("alice", "hello", [], [], say, None, conversation_id="19:abc@thread.tacv2",
                                 message_id=message)
    asyncio.run(go())
    assert len(said) == 1 and teams_edit(handler, message) is False


def test_teams_only_an_edit_counts_as_one():
    assert teams_logic.is_edit({"eventType": "editMessage"})
    assert not teams_logic.is_edit({"eventType": "undeleteMessage"})
    assert not teams_logic.is_edit(None) and not teams_logic.is_edit({})
