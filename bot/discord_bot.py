"""Discord adapter. Run: python bot/discord_bot.py

Triggers (DM, or a message that @mentions the bot in an allowed channel):
- a paper attached (.pdf, .docx, .tex, .zip) or a GitHub repo link. If the bot account
  can't see the repo, the bot sends an access request naming the account to invite;
- "done" / "invited" / "try again" after that invitation, or a *reply* to the access
  request: the bot fetches the earlier link again and reviews it as a normal review;
- a *reply* to an earlier message: the bot reviews the paper in that message. If the
  message replied to is one of the bot's reviews, it re-reviews the original paper and
  says what changed since that review;
- "re-review" / "review it again" with nothing attached: the bot finds your latest paper
  in this chat (and its latest review, if any) and reviews it again.
Any other text in the message ("focus on the method section") is passed to the reviewer.
The text also selects the task (core.tasks.choose): a review unless it asks for a summary, a
writing check or a reference check. "summarize" with nothing attached works like "re-review":
the bot finds your latest paper in this chat. Only a review is compared with an earlier
review, and only files named review-*.md are taken for the bot's earlier reviews.

A message that asks for a task carries one state reaction of the bot (bot/reactions.py): eyes as
soon as it is seen to be a task request, the hourglass while the task waits behind another, then
a check mark or a warning; the eyes come off again if no task starts (an access request, a
paper that could not be fetched). A message that brings its own paper gets the eyes before
anything else is looked up. Needs the Add Reactions permission; without it only the
reaction is lost. From the eyes until the first reply is written the bot shows as typing.
Each first reply is timed (replies.start_timing) and one line is printed for it.

Where a task's messages go: the first reply is always a reply to the requester's message. For a
request in a server channel the bot then opens a thread on that message, named after the paper,
and sends the progress updates and the result there. A request made inside a thread uses that
thread; in a DM the progress updates are plain messages and the result a reply. When Discord
refuses the thread (no Create Public Threads permission), the result is a reply in the channel
as before and there are no progress updates. Needs Create Public Threads and Send Messages in
Threads. Because results now sit in threads, the search for an earlier paper and review also
looks in the threads hanging off the requester's messages and, from inside a thread, at the
message the thread hangs off.

Discussion (bot/discussion.py): a message that says something, with no paper, no task word and
none of the re-review words, gets a discussion reply instead of the help text when it is in a
thread or a DM that holds an earlier complete result of the bot, or is a reply to one of the
bot's results. A plain message in a server channel never is one: it gets the help text. The
conversation is the thread or the last messages of the DM (for a reply to a result posted in a
server channel, the last messages there). The bot hands over who said what there
(allowlisted members and itself, its latest results read from their files), fetches the paper
again as a re-review would and deletes it after the reply; a paper it cannot get means a reply
from the conversation alone, never an access request. The reply is a reply to the message, split
when it is long, with typing shown meanwhile; no reaction, no first reply, no progress updates,
and it does not wait behind a review. A failed one is one fixed apology.

Watched papers (bot/watching.py), for a `Handler` that was given a `Watching`: in a channel named
in DISCORD_WATCH_CHANNEL_IDS (a thread belongs to its parent channel) a complete review or
re-review makes its paper a watched paper of the thread the result is in (of the channel, when
no thread could be opened), and the message with the result ends with the line that says so. In
any other server channel the first review result ends, once, with the line that watching
exists. A DM is never watched. "deadline <date>" and "stop watching" are answered with fixed
text, before discussion, with no model call, no typing and no reaction, for any allowlisted
requester and for the owner (who needs no place on the allowlist for these two): in the paper's thread,
or in the channel as a reply to the request or to the bot's message about it. `Handler.tick`,
which the client's timer calls at start and every 6 hours, sends what is due: an offer or a
reminder in the paper's thread, the digest and the one introduction in the channel, and
confirms each one it posted. A message that cannot be sent is logged, the others still go out,
and a later round sends it again (bot/watching.py says for how long). All of these are the bot's own
messages: they start nothing.

Other bots are ignored, except the test bots listed in DISCORD_TEST_BOT_IDS, which are
treated like any requester (they still have to be on the allowlist).

Needs no privileged intents: Discord delivers message content and attachments for DMs
and for messages that mention the bot, which covers papers sent to the bot. Earlier
messages that didn't mention the bot can't be read without the Message Content intent.

`Handler` decides what a message is about and answers it; it only touches the few message
attributes the tests' fakes provide. `ReviewBot` is the thin discord.py client around it.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable

import discord
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import discussion  # noqa: E402
import reactions  # noqa: E402
import replies  # noqa: E402
import watching  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
CONSENT_NOTE = ("Only send papers you wrote, or that the author agreed to have reviewed. "
                "I delete my copy when the review is done; you can delete your message too.")
HELP = ("Send me a paper in a DM, or @mention me with it: attach a .pdf, .docx, .tex, or a .zip "
        "of the LaTeX source, or paste a GitHub repo link "
        "(e.g. https://github.com/user/repo/tree/main/paper). Say what you want done with it: a review "
        "(the default), or \"summarize\", \"check the writing\" or \"check the references\". "
        "To review something again, reply to it "
        f"(or to my review) and mention me, or just say \"re-review\". {watching.HELP_LINES} {CONSENT_NOTE}")
NOT_ALLOWED = "Sorry, you're not on this bot's allowlist. To be added, send its owner your Discord user ID: `{id}`"
NOTHING_WAITING = ("I don't have a repository link from you that's waiting on an invitation here. "
                   "Send the link again and I'll start the review.")
# Narrow on purpose: a discussion often says "review", "check" or "again" ("in your review it
# says ...", "did you check this against section 3?", "please explain issue 2 again"), and that
# must not start a re-review. So: "re-review" or "re-check" anywhere; otherwise only a note that
# is, as a whole, a short command ("review this", "check it again", "look at this once more",
# "and again", "try again"), with "please" and end punctuation allowed. A longer sentence or any
# question is not one.
_AGAIN = r"(?:again|once\s+more)"
_IT = r"(?:it|this|that)"
REREVIEW_WORDS = re.compile(
    r"\b(?:re-?review|re-?check)\b"
    r"|^\W*(?:(?:please|pls|and|ok|okay|now)\W+)*"
    rf"(?:(?:review|check)\s+{_IT}(?:\s+{_AGAIN})?"
    rf"|(?:review|check|look|try|run)(?:\s+(?:at\s+)?{_IT})?\s+{_AGAIN}"
    rf"|{_AGAIN})"
    r"(?:\W+(?:please|pls|now))*[\s.!]*$", re.IGNORECASE)
DONE_WORDS = core.DONE_WORDS
HISTORY_LIMIT = 50
THREAD_NAME_LIMIT = 100          # Discord's limit on a thread's name
TEXT_LIMIT = 2000                # Discord's limit on a message's text
RESULTS_READ = 3                 # the latest results of a conversation whose files are read for a discussion
WATCH_SETTING = "DISCORD_WATCH_CHANNEL_IDS"   # the channel IDs where watching is on; empty = nowhere
WATCH_PLATFORM = "discord"                    # how this front end's watched papers are marked
HAS_THREAD = 160004              # Discord's error code: "a thread has already been created for this message"
# Discord's emoji for the state reactions.
STATE_REACTIONS = {reactions.EYES: "\N{EYES}", reactions.HOURGLASS: "\N{HOURGLASS WITH FLOWING SAND}",
                   reactions.CHECK: "\N{WHITE HEAVY CHECK MARK}",
                   reactions.WARNING: "\N{WARNING SIGN}\N{VARIATION SELECTOR-16}"}


class Handler:
    """What the bot does with one message. `me` is the bot's own user, set once logged in."""

    def __init__(self, queue: core.ReviewQueue, *, fetch=core.fetch_github,
                 discussions: discussion.Discussions | None = None, watching: watching.Watching | None = None,
                 clock: Callable[[], datetime] | None = None) -> None:
        self.queue, self.fetch, self.me = queue, fetch, None
        # Watched papers: none unless the client gives a Watching. The time is the owner's local time.
        self.watching = watching
        self.clock = clock or (lambda: datetime.now().astimezone())
        self.watch_channels = core.id_set(WATCH_SETTING)
        self.discussions = discussions or discussion.Discussions()   # a fake discussion function in tests
        self.allowed_users = core.id_set("DISCORD_ALLOWED_USER_IDS")
        self.allowed_channels = core.id_set("DISCORD_ALLOWED_CHANNEL_IDS")
        self.owners = core.id_set("DISCORD_OWNER_USER_IDS")
        self.test_bots = core.id_set("DISCORD_TEST_BOT_IDS")
        self.greeted: set[int] = set()   # users who have seen the consent note
        # (channel, requester) -> (the access request's message ID, the message with the link).
        # In memory only: after a restart, "done" falls back to the recent history.
        self.pending: dict[tuple[int, int], tuple[int, object]] = {}
        self._react_refused: set[int] = set()    # channels where a refused reaction was already logged
        self._thread_refused: set[int] = set()   # the same for a refused thread,
        self._send_refused: set[int] = set()     # for a result that could not be sent in its thread
        self._progress_refused: set[int] = set()  # and for a refused progress update
        self._due_refused: set[tuple[str, str]] = set()   # (kind, channel) of due messages that failed

    # ---------- what is this message about? ----------

    def _mine(self, msg) -> bool:
        return msg.author.id == self.me.id

    def _addressed(self, msg) -> bool:
        if msg.guild is None:                      # a DM
            return True
        if not any(u.id == self.me.id for u in msg.mentions):
            return False
        channel_id = str(getattr(msg.channel, "parent_id", None) or msg.channel.id)
        return not self.allowed_channels or channel_id in self.allowed_channels \
            or str(msg.channel.id) in self.allowed_channels

    def _note(self, msg) -> str | None:
        text = re.sub(rf"<@!?{self.me.id}>", "", msg.content or "").strip()
        return text or None

    def _paper_in(self, msg):
        """("att", attachment) | ("gh", link) | ("bad", reason) | None."""
        if msg.attachments:
            ok = [a for a in msg.attachments if not core.check_file(a.filename, a.size)]
            if len(ok) == 1:
                return ("att", ok[0])
            if len(ok) > 1:
                return ("bad", "Please send one paper per message (zip several files together).")
            if not self._mine(msg):
                return ("bad", core.check_file(msg.attachments[0].filename, msg.attachments[0].size))
        link = core.find_github_link(msg.content or "")
        return ("gh", link) if link else None

    def _paper_and_note(self, msg):
        """The paper in msg and the note that goes with it. A GitHub link that is the paper
        is not part of the note."""
        found, note = self._paper_in(msg), self._note(msg)
        if found and found[0] == "gh":
            note = core.without_github_link(note)
        return found, note

    def _is_review(self, msg) -> bool:
        return self._mine(msg) and any(a.filename.startswith("review-") and a.filename.endswith(".md")
                                       for a in msg.attachments)

    def _is_review_for(self, msg, requester) -> bool:
        return self._is_review(msg) and any(u.id == requester.id for u in msg.mentions)

    def _is_review_for_a_member(self, msg) -> bool:
        return self._is_review(msg) and any(str(u.id) in self.allowed_users for u in msg.mentions)

    async def _review_text(self, msg) -> str | None:
        for a in msg.attachments:
            if a.filename.startswith("review-") and a.filename.endswith(".md"):
                return (await a.read()).decode("utf-8", errors="replace")
        return None

    async def _referenced(self, msg):
        ref = msg.reference
        if not ref or not ref.message_id:
            return None
        resolved = getattr(ref, "resolved", None)
        if resolved is not None and not isinstance(resolved, discord.DeletedReferencedMessage):
            return resolved
        try:
            return await msg.channel.fetch_message(ref.message_id)
        except discord.HTTPException:
            return None

    async def _thread_of(self, message):
        """The thread hanging off a message, or None. An archived thread is not in the client's
        cache: it is fetched when the message says it has one."""
        thread = getattr(message, "thread", None)
        if thread is None and getattr(getattr(message, "flags", None), "has_thread", False):
            thread = await self._fetch_thread(message)
        return thread

    async def _fetch_thread(self, message):
        try:
            return await message.fetch_thread()
        except Exception:                          # there is none, or it may not be read
            return None

    async def _starter(self, channel):
        """The message a thread hangs off (it is in the thread's parent channel, not in the
        thread's own history), or None when channel is not a thread or the message is gone."""
        if getattr(channel, "parent_id", None) is None:
            return None
        starter = getattr(channel, "starter_message", None)
        if starter is None:
            try:
                starter = await channel.parent.fetch_message(channel.id)   # a thread has its message's ID
            except Exception:
                return None
        return starter

    async def _request_of(self, review):
        """The request a review of the bot answered: the message it replies to or, for a review
        sent in the thread the bot opened, the message that thread hangs off."""
        return await self._referenced(review) or await self._starter(review.channel)

    async def _review_in_thread_of(self, message, requester):
        """The bot's latest review for requester in the thread hanging off message, if any."""
        thread = await self._thread_of(message)
        if thread is not None:
            async for h in thread.history(limit=HISTORY_LIMIT):
                if self._is_review_for(h, requester):
                    return h
        return None

    async def _review_before(self, channel, before, requester):
        """The bot's latest review for requester in channel before a message (None: up to now).
        A review of a request made in a server channel is in the thread on that request, so the
        threads hanging off the requester's own messages count as part of the channel. Inside a
        thread the latest review there counts whichever allowlisted member asked for it, so a
        co-author can ask for a re-review of the thread's paper."""
        shared = getattr(channel, "parent_id", None) is not None
        async for h in channel.history(before=before, limit=HISTORY_LIMIT):
            if self._is_review_for(h, requester) or (shared and self._is_review_for_a_member(h)):
                return h
            if h.author.id == requester.id:
                review = await self._review_in_thread_of(h, requester)
                if review is not None:
                    return review
        return None

    async def _latest_review_for(self, msg, paper_msg=None):
        """The bot's most recent review before msg that was addressed to msg's author: in the
        thread hanging off paper_msg (the message with the paper, when msg points at one), then
        where msg is, then, from inside a thread, in the channel the thread belongs to."""
        review = await self._review_in_thread_of(paper_msg, msg.author) if paper_msg is not None else None
        if review is None:
            review = await self._review_before(msg.channel, msg, msg.author)
        if review is None and getattr(msg.channel, "parent_id", None) is not None:
            parent = getattr(msg.channel, "parent", None)
            if parent is not None:
                try:
                    review = await self._review_before(parent, None, msg.author)
                except discord.HTTPException:
                    review = None
        return review

    async def _paper_for_request(self, req, hops: int = 3):
        """Find the paper a request was about: in the request itself, in what it replied to
        (following reviews back to their request), or the author's latest paper before it.
        Inside a thread with none of these, the search goes on from the message the thread
        hangs off: that is where the paper of a bot-made thread is."""
        while req is not None and hops > 0:
            found = self._paper_in(req)
            if found and found[0] != "bad":
                return req, found
            nxt = await self._referenced(req)
            if nxt is not None and self._is_review(nxt):
                nxt = await self._request_of(nxt)
            if nxt is None:
                paper_msg = await self._latest_paper_msg(req)
                if paper_msg:
                    return paper_msg, self._paper_in(paper_msg)
                nxt = await self._starter(req.channel)
                if nxt is None:
                    return None, None
            req, hops = nxt, hops - 1
        return None, None

    async def _latest_paper_msg(self, msg):
        async for h in msg.channel.history(before=msg, limit=HISTORY_LIMIT):
            if h.author.id == msg.author.id:
                found = self._paper_in(h)
                if found and found[0] != "bad":
                    return h
        return None

    async def _unreviewed_link_msg(self, msg):
        """The author's latest paper before msg, if it is a repo link the bot hasn't reviewed since."""
        async for h in msg.channel.history(before=msg, limit=HISTORY_LIMIT):
            if self._is_review_for(h, msg.author):
                return None
            if h.author.id == msg.author.id:
                if await self._review_in_thread_of(h, msg.author):
                    return None                    # reviewed since: the review is in the thread on h
                found = self._paper_in(h)
                if found and found[0] != "bad":
                    return h if found[0] == "gh" else None
        starter = await self._starter(msg.channel)     # in a thread: the message it hangs off
        if starter is not None and starter.author.id == msg.author.id:
            found = self._paper_in(starter)
            if found and found[0] == "gh":
                return starter
        return None

    # ---------- discussion ----------

    def _is_result(self, msg) -> bool:
        """True for a message of the bot that carries a complete result of any task as its file."""
        return self._mine(msg) and any(_is_result_file(a.filename) for a in msg.attachments)

    def _may_speak(self, msg) -> bool:
        """True if msg is from an allowlisted member, so it is part of a conversation handed to a
        discussion. Strangers never count, nor bots other than a listed test bot."""
        if msg.author.bot and str(msg.author.id) not in self.test_bots:
            return False
        return str(msg.author.id) in self.allowed_users

    async def _messages_of(self, place, before=None) -> list:
        """The last messages of a channel, thread or DM, oldest first, up to `before`. For a
        thread the message it hangs off comes first."""
        found = [h async for h in place.history(before=before, limit=HISTORY_LIMIT)]
        found.reverse()
        starter = await self._starter(place)
        return ([starter] if starter is not None else []) + found

    async def _earlier_conversation(self, msg, referenced):
        """(the conversation msg belongs to as its earlier messages, oldest first; the message to
        look for its paper from), when msg can be part of a discussion. That is: msg is in a
        thread or a DM that holds a result of the bot, or msg is a reply to one of the bot's
        results (in a server channel that is a result posted there because no thread could be
        opened). None otherwise, and when the conversation cannot be read. A plain message in a
        server channel is never one, whatever threads hang there: it gets the help text."""
        in_channel = msg.guild is not None and getattr(msg.channel, "parent_id", None) is None
        if in_channel and not (referenced is not None and self._is_result(referenced)):
            return None
        try:
            here = await self._messages_of(msg.channel, msg)
            return (here, msg) if any(self._is_result(m) for m in here) else None
        except Exception as e:                     # then the message is handled as before discussion
            core.log(f"could not read the Discord conversation for a discussion: {type(e).__name__}: {e}")
            return None

    async def _turns(self, messages) -> list[discussion.Turn]:
        """Messages (oldest first) as the turns of a conversation: the bot's own and those of
        allowlisted members, nobody else's. One of the bot's latest results carries the text of
        its file; an older one only names the file. A message that did not mention the bot
        arrives without its text (ADR 0001) and is left out."""
        read = [m.id for m in messages if self._is_result(m)][-RESULTS_READ:]
        turns = []
        for m in messages:
            mine = self._mine(m)
            if not mine and not self._may_speak(m):
                continue
            said = [(m.content or "").strip() if mine else self._note(m) or ""]
            for a in m.attachments:
                if not mine:
                    said.append(f"[attached: {a.filename}]")
                elif _is_result_file(a.filename):
                    data = None
                    if m.id in read and a.size <= core.MAX_FILE_BYTES:
                        try:
                            data = await a.read()
                        except Exception:          # the file is gone: the conversation goes on without it
                            data = None
                    said.append("\n" + data.decode("utf-8", errors="replace").strip() if data
                                else f"[result file {a.filename}]")
            body = "\n".join(part for part in said if part)
            if body:
                speaker = "bot" if mine else getattr(m.author, "display_name", None) or str(m.author.id)
                turns.append(discussion.Turn(speaker, body, result=self._is_result(m)))
        return turns

    async def _discuss(self, msg, note: str, earlier, anchor) -> None:
        """Write the discussion reply to msg and post it as a reply, in parts when it is long.
        earlier: the conversation before msg; anchor: the message its paper is looked for from.
        The bot shows as typing meanwhile. Never raises."""
        async def get_paper(inbox: Path) -> Path | None:
            _, found = await self._paper_for_request(anchor)
            if not found:
                return None
            kind, item = found
            if kind == "att":
                path = inbox / Path(item.filename).name
                await item.save(path)
                return path
            return await asyncio.to_thread(self.fetch, item, inbox,
                                           requester_is_owner=str(msg.author.id) in self.owners)

        try:
            async with msg.channel.typing():
                turns = await self._turns(earlier)
                name = getattr(msg.author, "display_name", None) or str(msg.author.id)
                turns.append(discussion.Turn(name, note))
                reply = await self.discussions.answer(discussion.transcript(turns), get_paper)
        except Exception as e:
            core.log(f"discussion reply failed in Discord channel {msg.channel.id}: {type(e).__name__}: {e}")
            reply = discussion.SORRY
        try:
            first, *rest = discussion.chunks(reply, TEXT_LIMIT)
            await msg.reply(first)
            for part in rest:
                await msg.channel.send(part)
        except Exception as e:
            core.log(f"could not post a discussion reply in Discord channel {msg.channel.id}: "
                  f"{type(e).__name__}: {e}")

    # ---------- watched papers ----------

    @staticmethod
    def _watch_key(place) -> tuple[str, str]:
        """(channel, thread) a watched paper is kept under for a result posted in place. A thread
        belongs to its parent channel; a result in the channel itself has the channel as both."""
        return str(getattr(place, "parent_id", None) or place.id), str(place.id)

    def _watching_on(self, msg) -> bool:
        """True where the owner turned watching on. Never in a DM, whatever the setting says."""
        return (self.watching is not None and msg.guild is not None
                and self._watch_key(msg.channel)[0] in self.watch_channels)

    async def _closing(self, msg, result: core.ReviewResult) -> tuple[str, bool]:
        """(the line the result's message ends with, whether its paper becomes a watched paper).
        Only a complete review counts, and never in a DM. Where watching is off the line that it
        exists is given once per channel."""
        if (self.watching is None or msg.guild is None or result.is_error
                or result.task != core.tasks.DEFAULT):
            return "", False
        if self._watching_on(msg):
            return watching.WATCHED_LINE, True
        try:
            first = await asyncio.to_thread(self.watching.once, WATCH_PLATFORM, self._watch_key(msg.channel)[0],
                                            watching.TOLD)
        except Exception as e:
            core.log(f"could not use the watched papers for Discord channel {msg.channel.id}: "
                  f"{type(e).__name__}: {e}")
            first = False
        return (watching.EXISTS_LINE if first else ""), False

    async def _record(self, msg, sent, label: str, result: core.ReviewResult, link, commit: str | None) -> None:
        """The review in the message `sent` makes its paper a watched paper of the place it was
        sent in. commit: the commit of the repository that was fetched for it, when known. Never
        raises: the review is posted already."""
        try:
            channel, thread = self._watch_key(sent.channel)
            await asyncio.to_thread(
                self.watching.record_review, platform=WATCH_PLATFORM, channel=channel, thread=thread, name=label,
                review=result.text, link=getattr(sent, "jump_url", "") or "", now=self.clock(),
                repository=f"{link.owner}/{link.repo}" if link is not None else None,
                branch=link.ref if link is not None else None, commit=commit)
        except Exception as e:
            core.log(f"could not record the review in Discord channel {msg.channel.id} as a watched paper: "
                  f"{type(e).__name__}: {e}")

    async def _control(self, msg, referenced, word: tuple[str, str]) -> None:
        """Carry out "deadline <date>" or "stop watching" and reply with the fixed answer. The
        paper is that of the thread msg is in; for a message in a server channel, that of the
        thread on the message it replies to (or on the request the bot's message there answered),
        else that of the channel."""
        places = [msg.channel]
        if msg.guild is not None and getattr(msg.channel, "parent_id", None) is None and referenced is not None:
            for anchor in (referenced, await self._request_of(referenced) if self._mine(referenced) else None):
                thread = await self._thread_of(anchor) if anchor is not None else None
                if thread is not None:
                    places.insert(0, thread)
                    break
        keys = [self._watch_key(place) for place in places]
        channel, thread = next((key for key in keys if self.watching.is_watched(WATCH_PLATFORM, *key)), keys[0])
        answer = await asyncio.to_thread(self.watching.control, WATCH_PLATFORM, channel, thread, word,
                                         self.clock(), on=self._watching_on(msg))
        await msg.reply(answer)                    # fixed text: no model call
        replies.reply_sent()

    async def tick(self, send: Callable[[int, str], Awaitable[object]]) -> None:
        """Send what is due for the watched papers now: the introduction of each channel that
        has not had it, then what `Watching.tick` returns. Only for Discord channels that have
        watching on; a message for any other place is dropped and counts as sent. send(place ID,
        text) posts in a channel or a thread and raises when it cannot. Each message it posted is
        confirmed to `Watching`; one that fails is logged (once per channel and kind until it
        works), the others still go out, and a later round gets it again."""
        if self.watching is None:
            return
        due = await asyncio.to_thread(self.watching.introductions, WATCH_PLATFORM, self.watch_channels)
        due += await asyncio.to_thread(self.watching.tick, self.clock())
        for message in due:
            failed = (message.kind, message.channel)
            try:
                if message.platform == WATCH_PLATFORM and message.channel in self.watch_channels:
                    await send(int(message.thread or message.channel), message.text)
                await asyncio.to_thread(self.watching.confirm, message, self.clock())
                self._due_refused.discard(failed)
            except Exception as e:
                if failed not in self._due_refused:
                    self._due_refused.add(failed)
                    core.log(f"could not post the {message.kind} in Discord channel {message.channel}: "
                          f"{type(e).__name__}: {e}")

    # ---------- handling ----------

    async def _say(self, msg, fixed: str):
        """Send a first reply: fixed, reworded as an answer to what the requester wrote."""
        async with msg.channel.typing():
            text = await replies.natural(fixed, self._note(msg))
        sent = await msg.reply(text)
        replies.reply_sent()
        return sent

    def _state_reaction(self, msg) -> core.StateFn:
        """The state callback for the request in msg: it keeps the bot's one state reaction on
        that message in step with the request. A refusal by Discord (no Add Reactions permission,
        a deleted message) is logged once per channel and otherwise ignored: it costs the
        requester only the reaction."""
        async def change(call) -> None:
            try:
                await call
            except Exception as e:
                if msg.channel.id not in self._react_refused:
                    self._react_refused.add(msg.channel.id)
                    core.log(f"could not react in Discord channel {msg.channel.id}: {type(e).__name__}: {e}")

        async def add(emoji: str) -> None:
            await change(msg.add_reaction(emoji))

        async def remove(emoji: str) -> None:
            await change(msg.remove_reaction(emoji, self.me))

        return reactions.state_reaction(STATE_REACTIONS, add, remove)

    async def _place(self, msg, label: str):
        """Where the progress updates and the result of the request in msg go: the thread the
        bot opens on msg (named after the paper) in a server channel, the thread msg is in, or
        the DM. None when no thread could be opened: then the result is a reply in the channel,
        as it was before threads, and there are no progress updates to fill the channel. Never
        raises; a refusal is logged once per channel."""
        if msg.guild is None or getattr(msg.channel, "parent_id", None) is not None:
            return msg.channel                     # a DM has no threads, and a thread cannot hold one
        try:
            thread = await self._thread_of(msg)    # somebody may have opened one already
            if thread is None:
                try:
                    thread = await msg.create_thread(name=_thread_name(label))
                except Exception as e:
                    if getattr(e, "code", None) != HAS_THREAD:
                        raise
                    thread = await self._fetch_thread(msg)
                    if thread is None:
                        raise
            return thread
        except Exception as e:
            self._log_once(self._thread_refused, msg.channel.id, "could not open a thread", e)
            return None

    @staticmethod
    def _log_once(logged: set[int], channel_id: int, what: str, e: Exception) -> None:
        if channel_id not in logged:
            logged.add(channel_id)
            core.log(f"{what} in Discord channel {channel_id}: {type(e).__name__}: {e}")

    async def handle(self, msg) -> None:
        if self._mine(msg) or (msg.author.bot and str(msg.author.id) not in self.test_bots):
            return
        if not self._addressed(msg):
            return
        replies.start_timing("discord")
        if str(msg.author.id) not in self.allowed_users:
            # The owner may always say "deadline <date>" and "stop watching", and nothing else.
            word = None
            if self.watching is not None and str(msg.author.id) in self.owners:
                found, note = self._paper_and_note(msg)
                if (not found and not core.has_overleaf_link(msg.content or "") and note
                        and not REREVIEW_WORDS.search(note) and core.tasks.choose(note) == core.tasks.DEFAULT):
                    word = watching.control_word(note)
            if word:
                await self._control(msg, await self._referenced(msg), word)
                return
            await msg.reply(NOT_ALLOWED.format(id=msg.author.id))    # fixed text: strangers get no model call
            replies.reply_sent()
            print(f"refused user {msg.author} (id {msg.author.id}): not on the allowlist")
            return

        found, note = self._paper_and_note(msg)
        source_msg, previous = msg, None
        key = (msg.channel.id, msg.author.id)
        waiting = self.pending.get(key)
        says_done = bool(note and DONE_WORDS.search(note))

        on_state, begun, job = self._state_reaction(msg), False, None

        async def begin() -> None:
            """msg is a task request: the eyes go on and the bot shows as typing, before the paper
            is fetched and before any model call."""
            nonlocal begun
            if not begun:
                begun = True
                on_state(core.RECEIVED)
                await asyncio.sleep(0)             # the reaction goes out first
                await typing.enter_async_context(msg.channel.typing())

        async with contextlib.AsyncExitStack() as typing:
            try:
                if found and found[0] != "bad":
                    await begin()                          # it brings its own paper: before anything is looked up
                referenced = await self._referenced(msg)
                retry = bool(waiting) and (referenced.id == waiting[0] if referenced else says_done)
                names_task = bool(note and (REREVIEW_WORDS.search(note)
                                            or core.tasks.choose(note) != core.tasks.DEFAULT))
                # "deadline <date>" and "stop watching": after every way to start a task, before discussion.
                word = watching.control_word(note) if self.watching is not None else None
                if (word and not found and not retry and not names_task
                        and not core.has_overleaf_link(msg.content or "")):
                    await self._control(msg, referenced, word)
                    return
                # A message that says something and names no task can be a discussion. "done"
                # is first looked up as the invitation for a link from before a restart.
                restart_link = talk = None
                if not found and not retry and note and not core.has_overleaf_link(msg.content or "") and not names_task:
                    if says_done and referenced is None:
                        restart_link = await self._unreviewed_link_msg(msg)
                    if restart_link is None:
                        talk = await self._earlier_conversation(msg, referenced)
                if found and found[0] == "bad":
                    await self._say(msg, found[1])
                    return
                if found:                                  # new paper in this message
                    if referenced and self._is_review(referenced):
                        previous = await self._review_text(referenced)   # new version of a reviewed paper
                elif core.has_overleaf_link(msg.content or ""):
                    await self._say(msg, core.OVERLEAF_HELP)
                    return
                elif retry:
                    source_msg = waiting[1]                # the invitation is done: a normal review of that link
                    found, note = self._paper_and_note(source_msg)
                elif talk is not None:                     # the conversation holds an earlier result
                    await self._discuss(msg, note, *talk)
                    return
                elif referenced:                           # "review this" as a reply
                    if self._is_review(referenced):
                        previous = await self._review_text(referenced)
                        referenced = await self._request_of(referenced)
                    source_msg, found = await self._paper_for_request(referenced)
                    if found is None:
                        await self._say(msg, "I couldn't find a paper in the message you replied to. Reply to the "
                                             "message with the file or link, or send the paper again.")
                        return
                    if previous is None:
                        review_msg = await self._latest_review_for(msg, source_msg)
                        previous = await self._review_text(review_msg) if review_msg else None
                elif note and (REREVIEW_WORDS.search(note) or core.tasks.choose(note) != core.tasks.DEFAULT):
                    # "re-review" or "summarize" with nothing attached
                    source_msg, found = await self._paper_for_request(msg)
                    if found is None:
                        await self._say(msg, f"I couldn't find a paper from you in the last {HISTORY_LIMIT} messages "
                                             "here. Send it again, or reply to the message that has it.")
                        return
                    review_msg = await self._latest_review_for(msg)
                    previous = await self._review_text(review_msg) if review_msg else None
                elif says_done:                            # "done", but the access request was before a restart
                    source_msg = restart_link
                    if source_msg is None:
                        await self._say(msg, NOTHING_WAITING)
                        return
                    found, note = self._paper_and_note(source_msg)
                else:
                    await self._say(msg, HELP)
                    return

                await begin()
                job = await self._job(msg, key, source_msg, found, note, previous, on_state)
            finally:
                if job is None and begun:
                    on_state(core.DROPPED)
            if job is None:
                return
            label, ahead, previous, task = job
            text = await replies.ack(label, ahead, followup=previous is not None, note=note, task=task)
        if msg.author.id not in self.greeted:
            self.greeted.add(msg.author.id)
            text += f"\n-# {CONSENT_NOTE}"
        await msg.reply(text)
        replies.reply_sent()

    async def _job(self, msg, key, source_msg, found, note: str | None, previous: str | None,
                   on_state: core.StateFn):
        """Get the paper found for msg's request and give the job to the review queue. Returns
        (label, jobs ahead, the review to compare with, task), or None when the requester was
        told why there is no job."""
        self.pending.pop(key, None)
        inbox = core.new_inbox()
        kind, item = found
        task = core.tasks.choose(note)
        commit = None                              # of a repository whose review will be watched
        if kind == "att":
            path, label = inbox / Path(item.filename).name, item.filename
            try:
                await item.save(path)
            except Exception:                      # e.g. the message was deleted: keep no partial copy
                core._rmtree(inbox)
                raise
        else:
            try:
                if task == core.tasks.DEFAULT and self._watching_on(msg):
                    # Asked just before the fetch, so a commit pushed while the review runs is new.
                    commit = await asyncio.to_thread(self.watching.latest_commit,
                                                     f"{item.owner}/{item.repo}", item.ref)
                path = await asyncio.to_thread(self.fetch, item, inbox,
                                               requester_is_owner=str(msg.author.id) in self.owners)
                commit = core.fetched_commit(path) or commit     # the fetch knows best, when it says
            except core.SourceError as e:
                core._rmtree(inbox)
                sent = await self._say(msg, str(e))
                if isinstance(e, core.AccessNeeded):
                    self.pending[key] = (sent.id, source_msg)
                return None
            except Exception:                      # anything unexpected: still keep no copy
                core._rmtree(inbox)
                raise
            label = item.label
        if task != core.tasks.DEFAULT:
            previous = None                        # only a review is compared with an earlier review

        place: asyncio.Task | None = None          # set as soon as the job is accepted
        posting: list[asyncio.Task] = []           # the progress updates, sent one after the other

        async def post(text: str, after: asyncio.Task | None) -> None:
            if after is not None:
                await after
            where = await place
            if where is None:
                return
            try:
                await where.send(text, silent=True)
            except Exception as e:                 # a progress update is never worth a task
                self._log_once(self._progress_refused, msg.channel.id, "could not post a progress update", e)

        def on_progress(text: str) -> None:
            posting.append(asyncio.ensure_future(post(text, posting[-1] if posting else None)))

        async def reply(result: core.ReviewResult) -> None:
            if posting:
                await asyncio.wait(posting)        # the result is the last message of the task
            closing, watch = await self._closing(msg, result)
            sent = await self._send_review(msg, await place, label, result, closing)
            if watch:
                await self._record(msg, sent, label, result, item if kind == "gh" else None, commit)

        try:
            ahead = self.queue.submit(core.Job(str(msg.author.id), path, reply, note=note,
                                               previous_review=previous, task=task), on_state, on_progress)
        except core.AlreadyQueued:
            await self._say(msg, "You already have a review in progress. I'll do one paper at a time.")
            return None
        except core.QueueFull:
            await self._say(msg, "The queue is full right now. Please try again later.")
            return None
        # Only an accepted job gets a thread. It is opened while the first reply is written; the
        # progress updates and the result wait for it.
        place = asyncio.ensure_future(self._place(msg, label))
        return label, ahead, previous, task

    async def _send_review(self, msg, place, label: str, result: core.ReviewResult, closing: str = ""):
        """Post the result of the request in msg and return the message that holds it. place is
        what _place gave: in the thread the bot opened the result is a message that mentions the
        requester; anywhere else it is a reply to msg. If the thread refuses it (no Send Messages
        in Threads permission), it is a reply in the channel: the result is never lost. closing,
        if any, is the line about watched papers that the message ends with."""
        stem = re.sub(r"[^\w.-]+", "_", Path(label).stem)[:80]
        head = f"{msg.author.mention} {core.tasks.status(result.task, not result.is_error)} for `{label}`."
        if closing:
            head += f"\n-# {closing}"

        async def send(to):
            if len(result.text) <= 1800 and result.is_error:
                return await to(f"{head}\n{result.text}")
            file = discord.File(io.BytesIO(result.text.encode("utf-8")),
                                filename=core.tasks.filename(result.task, stem))
            return await to(head, file=file)

        if place is not None and place.id != msg.channel.id:
            try:
                return await send(place.send)
            except Exception as e:
                self._log_once(self._send_refused, msg.channel.id, "could not post a result in its thread", e)
        return await send(msg.reply)


def _is_result_file(name: str) -> bool:
    """True for the name a result of any task is uploaded under (review-*.md, summary-*.md, ...)."""
    return name.endswith(".md") and any(name.startswith(core.tasks.filename(task, "")[:-len(".md")])
                                        for task in core.tasks.NAMES)


def _thread_name(label: str) -> str:
    """The name of the thread for a paper: its label, cut to what Discord allows."""
    name = " ".join(label.split()) or "paper"
    return name if len(name) <= THREAD_NAME_LIMIT else name[:THREAD_NAME_LIMIT - 1].rstrip() + "\N{HORIZONTAL ELLIPSIS}"


class ReviewBot(discord.Client):
    def __init__(self) -> None:
        # First replies are partly written by a model from the requester's words: never ping
        # @everyone, @here or a role. The requester's own mention in a review still works.
        super().__init__(intents=discord.Intents.default(),
                         allowed_mentions=discord.AllowedMentions(everyone=False, roles=False))
        self.handler = Handler(core.ReviewQueue(),
                               watching=watching.Watching(watching.state_path(WATCH_PLATFORM), log=core.log))

    async def setup_hook(self) -> None:
        swept = core.sweep_work_root()
        if swept:
            print(f"deleted {swept} paper copies left by an earlier run")
        print(watching.opt_in_line(WATCH_SETTING, self.handler.watch_channels))
        self.loop.create_task(self.handler.queue.worker())
        self.loop.create_task(self._watch())

    async def _watch(self) -> None:
        """The timer of the watched papers: at start and then every 6 hours."""
        await self.wait_until_ready()
        await watching.run_timer(lambda: self.handler.tick(self._send_due), log=core.log)

    async def _send_due(self, place_id: int, text: str) -> None:
        """Send an offer, reminder, digest or introduction in a server channel or thread."""
        place = self.get_channel(place_id) or await self.fetch_channel(place_id)   # an archived thread is fetched
        if getattr(place, "guild", None) is None:
            raise RuntimeError(f"{place_id} is not a server channel (a DM is never watched)")
        await place.send(text)

    async def on_ready(self) -> None:
        self.handler.me = self.user
        print(f"logged in as {self.user} (id {self.user.id})")
        if not self.handler.allowed_users:
            print("WARNING: DISCORD_ALLOWED_USER_IDS is empty, so nobody can request reviews.")

    async def on_message(self, msg: discord.Message) -> None:
        self.handler.me = self.user
        await self.handler.handle(msg)


def main() -> int:
    load_dotenv(REPO / ".env")
    token = (os.environ.get("DISCORD_TOKEN") or "").strip()
    if not token or token.endswith("..."):   # empty, or still the placeholder from .env.example
        print("Set DISCORD_TOKEN in .env (see docs/guides/discord.md).", file=sys.stderr)
        return 2
    ReviewBot().run(token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
