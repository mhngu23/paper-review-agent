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
from pathlib import Path

import discord
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import reactions  # noqa: E402
import replies  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
CONSENT_NOTE = ("Only send papers you wrote, or that the author agreed to have reviewed. "
                "I delete my copy when the review is done; you can delete your message too.")
HELP = ("Send me a paper in a DM, or @mention me with it: attach a .pdf, .docx, .tex, or a .zip "
        "of the LaTeX source, or paste a GitHub repo link "
        "(e.g. https://github.com/user/repo/tree/main/paper). Say what you want done with it: a review "
        "(the default), or \"summarize\", \"check the writing\" or \"check the references\". "
        "To review something again, reply to it "
        f"(or to my review) and mention me, or just say \"re-review\". {CONSENT_NOTE}")
NOT_ALLOWED = "Sorry, you're not on this bot's allowlist. To be added, send its owner your Discord user ID: `{id}`"
NOTHING_WAITING = ("I don't have a repository link from you that's waiting on an invitation here. "
                   "Send the link again and I'll start the review.")
REREVIEW_WORDS = re.compile(r"\b(re-?review|review|again|re-?check|look)\b", re.IGNORECASE)
DONE_WORDS = core.DONE_WORDS
HISTORY_LIMIT = 50
# Discord's emoji for the state reactions.
STATE_REACTIONS = {reactions.EYES: "\N{EYES}", reactions.HOURGLASS: "\N{HOURGLASS WITH FLOWING SAND}",
                   reactions.CHECK: "\N{WHITE HEAVY CHECK MARK}",
                   reactions.WARNING: "\N{WARNING SIGN}\N{VARIATION SELECTOR-16}"}


class Handler:
    """What the bot does with one message. `me` is the bot's own user, set once logged in."""

    def __init__(self, queue: core.ReviewQueue, *, fetch=core.fetch_github) -> None:
        self.queue, self.fetch, self.me = queue, fetch, None
        self.allowed_users = core.id_set("DISCORD_ALLOWED_USER_IDS")
        self.allowed_channels = core.id_set("DISCORD_ALLOWED_CHANNEL_IDS")
        self.owners = core.id_set("DISCORD_OWNER_USER_IDS")
        self.test_bots = core.id_set("DISCORD_TEST_BOT_IDS")
        self.greeted: set[int] = set()   # users who have seen the consent note
        # (channel, requester) -> (the access request's message ID, the message with the link).
        # In memory only: after a restart, "done" falls back to the recent history.
        self.pending: dict[tuple[int, int], tuple[int, object]] = {}
        self._react_refused: set[int] = set()    # channels where a refused reaction was already logged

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

    async def _latest_review_for(self, msg):
        """The bot's most recent review before msg that was addressed to msg's author."""
        async for h in msg.channel.history(before=msg, limit=HISTORY_LIMIT):
            if self._is_review_for(h, msg.author):
                return h
        return None

    async def _paper_for_request(self, req, hops: int = 3):
        """Find the paper a request was about: in the request itself, in what it replied to
        (following reviews back to their request), or the author's latest paper before it."""
        while req is not None and hops > 0:
            found = self._paper_in(req)
            if found and found[0] != "bad":
                return req, found
            nxt = await self._referenced(req)
            if nxt is not None and self._is_review(nxt):
                nxt = await self._referenced(nxt)
            if nxt is None:
                paper_msg = await self._latest_paper_msg(req)
                return (paper_msg, self._paper_in(paper_msg)) if paper_msg else (None, None)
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
                found = self._paper_in(h)
                if found and found[0] != "bad":
                    return h if found[0] == "gh" else None
        return None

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
                    print(f"could not react in Discord channel {msg.channel.id}: {type(e).__name__}: {e}"[:300])

        async def add(emoji: str) -> None:
            await change(msg.add_reaction(emoji))

        async def remove(emoji: str) -> None:
            await change(msg.remove_reaction(emoji, self.me))

        return reactions.state_reaction(STATE_REACTIONS, add, remove)

    async def handle(self, msg) -> None:
        if self._mine(msg) or (msg.author.bot and str(msg.author.id) not in self.test_bots):
            return
        if not self._addressed(msg):
            return
        replies.start_timing("discord")
        if str(msg.author.id) not in self.allowed_users:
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
                if found and found[0] == "bad":
                    await self._say(msg, found[1])
                    return
                if found:                                  # new paper in this message
                    if referenced and self._is_review(referenced):
                        previous = await self._review_text(referenced)   # new version of a reviewed paper
                elif core.has_overleaf_link(msg.content or ""):
                    await self._say(msg, core.OVERLEAF_HELP)
                    return
                elif waiting and (referenced.id == waiting[0] if referenced else says_done):
                    source_msg = waiting[1]                # the invitation is done: a normal review of that link
                    found, note = self._paper_and_note(source_msg)
                elif referenced:                           # "review this" as a reply
                    if self._is_review(referenced):
                        previous = await self._review_text(referenced)
                        referenced = await self._referenced(referenced)
                    source_msg, found = await self._paper_for_request(referenced)
                    if found is None:
                        await self._say(msg, "I couldn't find a paper in the message you replied to. Reply to the "
                                             "message with the file or link, or send the paper again.")
                        return
                    if previous is None:
                        review_msg = await self._latest_review_for(msg)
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
                    source_msg = await self._unreviewed_link_msg(msg)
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
        if kind == "att":
            path, label = inbox / Path(item.filename).name, item.filename
            try:
                await item.save(path)
            except Exception:                      # e.g. the message was deleted: keep no partial copy
                core._rmtree(inbox)
                raise
        else:
            try:
                path = await asyncio.to_thread(self.fetch, item, inbox,
                                               requester_is_owner=str(msg.author.id) in self.owners)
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
        task = core.tasks.choose(note)
        if task != core.tasks.DEFAULT:
            previous = None                        # only a review is compared with an earlier review

        async def reply(result: core.ReviewResult) -> None:
            await self._send_review(msg, label, result)

        try:
            ahead = self.queue.submit(core.Job(str(msg.author.id), path, reply, note=note,
                                               previous_review=previous, task=task), on_state)
        except core.AlreadyQueued:
            await self._say(msg, "You already have a review in progress. I'll do one paper at a time.")
            return None
        except core.QueueFull:
            await self._say(msg, "The queue is full right now. Please try again later.")
            return None
        return label, ahead, previous, task

    async def _send_review(self, msg, label: str, result: core.ReviewResult) -> None:
        stem = re.sub(r"[^\w.-]+", "_", Path(label).stem)[:80]
        head = f"{msg.author.mention} {core.tasks.status(result.task, not result.is_error)} for `{label}`."
        if len(result.text) <= 1800 and result.is_error:
            await msg.reply(f"{head}\n{result.text}")
            return
        file = discord.File(io.BytesIO(result.text.encode("utf-8")), filename=core.tasks.filename(result.task, stem))
        await msg.reply(head, file=file)


class ReviewBot(discord.Client):
    def __init__(self) -> None:
        # First replies are partly written by a model from the requester's words: never ping
        # @everyone, @here or a role. The requester's own mention in a review still works.
        super().__init__(intents=discord.Intents.default(),
                         allowed_mentions=discord.AllowedMentions(everyone=False, roles=False))
        self.handler = Handler(core.ReviewQueue())

    async def setup_hook(self) -> None:
        swept = core.sweep_work_root()
        if swept:
            print(f"deleted {swept} paper copies left by an earlier run")
        self.loop.create_task(self.handler.queue.worker())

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
