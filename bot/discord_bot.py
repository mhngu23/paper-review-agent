"""Discord adapter. Run: python bot/discord_bot.py

Triggers (DM, or a message that @mentions the bot in an allowed channel):
- a paper attached (.pdf, .docx, .tex, .zip) or a public GitHub repo link;
- a *reply* to an earlier message: the bot reviews the paper in that message. If the
  message replied to is one of the bot's reviews, it re-reviews the original paper and
  says what changed since that review;
- "re-review" / "review it again" with nothing attached: the bot finds your latest paper
  in this chat (and its latest review, if any) and reviews it again.
Any other text in the message ("focus on the method section") is passed to the reviewer.

Needs no privileged intents: Discord delivers message content and attachments for DMs
and for messages that mention the bot, which covers papers sent to the bot. Earlier
messages that didn't mention the bot can't be read without the Message Content intent.
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import sys
from pathlib import Path

import discord
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import replies  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
CONSENT_NOTE = ("Only send papers you wrote, or that the author agreed to have reviewed. "
                "I delete my copy when the review is done; you can delete your message too.")
HELP = ("Send me a paper in a DM, or @mention me with it: attach a .pdf, .docx, .tex, or a .zip "
        "of the LaTeX source, or paste a public GitHub repo link "
        "(e.g. https://github.com/user/repo/tree/main/paper). To review something again, reply to it "
        f"(or to my review) and mention me, or just say \"re-review\". {CONSENT_NOTE}")
REREVIEW_WORDS = re.compile(r"\b(re-?review|review|again|re-?check|look)\b", re.IGNORECASE)
HISTORY_LIMIT = 50


class ReviewBot(discord.Client):
    def __init__(self) -> None:
        super().__init__(intents=discord.Intents.default())
        self.queue = core.ReviewQueue()
        self.allowed_users = core.id_set("DISCORD_ALLOWED_USER_IDS")
        self.allowed_channels = core.id_set("DISCORD_ALLOWED_CHANNEL_IDS")
        self.greeted: set[int] = set()   # users who have seen the consent note

    async def setup_hook(self) -> None:
        swept = core.sweep_work_root()
        if swept:
            print(f"deleted {swept} paper copies left by an earlier run")
        self.loop.create_task(self.queue.worker())

    async def on_ready(self) -> None:
        print(f"logged in as {self.user} (id {self.user.id})")
        if not self.allowed_users:
            print("WARNING: DISCORD_ALLOWED_USER_IDS is empty, so nobody can request reviews.")

    # ---------- what is this message about? ----------

    def _addressed(self, msg: discord.Message) -> bool:
        if isinstance(msg.channel, discord.DMChannel):
            return True
        if self.user not in msg.mentions:
            return False
        channel_id = str(getattr(msg.channel, "parent_id", None) or msg.channel.id)
        return not self.allowed_channels or channel_id in self.allowed_channels \
            or str(msg.channel.id) in self.allowed_channels

    def _note(self, msg: discord.Message) -> str | None:
        text = re.sub(rf"<@!?{self.user.id}>", "", msg.content or "").strip()
        return text or None

    def _paper_in(self, msg: discord.Message):
        """("att", attachment) | ("gh", link) | ("bad", reason) | None."""
        if msg.attachments:
            ok = [a for a in msg.attachments if not core.check_file(a.filename, a.size)]
            if len(ok) == 1:
                return ("att", ok[0])
            if len(ok) > 1:
                return ("bad", "Please send one paper per message (zip several files together).")
            if not (msg.author == self.user):
                return ("bad", core.check_file(msg.attachments[0].filename, msg.attachments[0].size))
        link = core.find_github_link(msg.content or "")
        return ("gh", link) if link else None

    def _is_review(self, msg: discord.Message) -> bool:
        return msg.author == self.user and any(a.filename.startswith("review-") and a.filename.endswith(".md")
                                               for a in msg.attachments)

    async def _review_text(self, msg: discord.Message) -> str | None:
        for a in msg.attachments:
            if a.filename.startswith("review-") and a.filename.endswith(".md"):
                return (await a.read()).decode("utf-8", errors="replace")
        return None

    async def _referenced(self, msg: discord.Message) -> discord.Message | None:
        ref = msg.reference
        if not ref or not ref.message_id:
            return None
        if isinstance(ref.resolved, discord.Message):
            return ref.resolved
        try:
            return await msg.channel.fetch_message(ref.message_id)
        except discord.HTTPException:
            return None

    async def _latest_review_for(self, msg: discord.Message) -> discord.Message | None:
        """The bot's most recent review before msg that was addressed to msg's author."""
        async for h in msg.channel.history(before=msg, limit=HISTORY_LIMIT):
            if self._is_review(h) and msg.author in h.mentions:
                return h
        return None

    async def _paper_for_request(self, req: discord.Message | None, hops: int = 3):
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

    async def _latest_paper_msg(self, msg: discord.Message) -> discord.Message | None:
        async for h in msg.channel.history(before=msg, limit=HISTORY_LIMIT):
            if h.author == msg.author:
                found = self._paper_in(h)
                if found and found[0] != "bad":
                    return h
        return None

    # ---------- handling ----------

    async def on_message(self, msg: discord.Message) -> None:
        if msg.author.bot or not self._addressed(msg):
            return
        if str(msg.author.id) not in self.allowed_users:
            await msg.reply("Sorry, you're not on this bot's allowlist. To be added, send its owner "
                            f"your Discord user ID: `{msg.author.id}`")
            print(f"refused user {msg.author} (id {msg.author.id}): not on the allowlist")
            return

        note = self._note(msg)
        source_msg, previous = msg, None
        found = self._paper_in(msg)
        referenced = await self._referenced(msg)

        if found and found[0] == "bad":
            await msg.reply(found[1])
            return
        if found:                                  # new paper in this message
            if referenced and self._is_review(referenced):
                previous = await self._review_text(referenced)   # new version of a reviewed paper
        elif core.has_overleaf_link(msg.content or ""):
            await msg.reply(core.OVERLEAF_HELP)
            return
        elif referenced:                           # "review this" as a reply
            if self._is_review(referenced):
                previous = await self._review_text(referenced)
                referenced = await self._referenced(referenced)
            source_msg, found = await self._paper_for_request(referenced)
            if found is None:
                await msg.reply("I couldn't find a paper in the message you replied to. Reply to the message "
                                "with the file or link, or send the paper again.")
                return
            if previous is None:
                review_msg = await self._latest_review_for(msg)
                previous = await self._review_text(review_msg) if review_msg else None
        elif note and REREVIEW_WORDS.search(note):  # "re-review" with nothing attached
            source_msg, found = await self._paper_for_request(msg)
            if found is None:
                await msg.reply(f"I couldn't find a paper from you in the last {HISTORY_LIMIT} messages here. "
                                "Send it again, or reply to the message that has it.")
                return
            review_msg = await self._latest_review_for(msg)
            previous = await self._review_text(review_msg) if review_msg else None
        else:
            await msg.reply(HELP)
            return

        inbox = core.new_inbox()
        kind, item = found
        if kind == "att":
            path, label = inbox / Path(item.filename).name, item.filename
            await item.save(path)
        else:
            try:
                path = await asyncio.to_thread(core.download_github, item, inbox)
            except core.SourceError as e:
                core._rmtree(inbox)
                await msg.reply(str(e))
                return
            label = item.label
        await self._submit(msg, path, label, note=note, previous=previous)

    async def _submit(self, msg: discord.Message, path: Path, label: str, *,
                      note: str | None, previous: str | None) -> None:
        async def reply(result: core.ReviewResult) -> None:
            await self._send_review(msg, label, result)

        try:
            ahead = self.queue.submit(core.Job(str(msg.author.id), path, reply, note=note, previous_review=previous))
        except core.AlreadyQueued:
            await msg.reply("You already have a review in progress. I'll do one paper at a time.")
            return
        except core.QueueFull:
            await msg.reply("The queue is full right now. Please try again later.")
            return
        async with msg.channel.typing():
            text = await replies.ack(label, ahead, followup=previous is not None, note=note)
        if msg.author.id not in self.greeted:
            self.greeted.add(msg.author.id)
            text += f"\n-# {CONSENT_NOTE}"
        await msg.reply(text)

    async def _send_review(self, msg: discord.Message, label: str, result: core.ReviewResult) -> None:
        stem = re.sub(r"[^\w.-]+", "_", Path(label).stem)[:80]
        status = "Review ready" if not result.is_error else f"Review incomplete ({result.subtype})"
        head = f"{msg.author.mention} {status} for `{label}`."
        if len(result.text) <= 1800 and result.is_error:
            await msg.reply(f"{head}\n{result.text}")
            return
        file = discord.File(io.BytesIO(result.text.encode("utf-8")), filename=f"review-{stem}.md")
        await msg.reply(head, file=file)


def main() -> int:
    load_dotenv(REPO / ".env")
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        print("Set DISCORD_TOKEN in .env (see infra/discord.md).", file=sys.stderr)
        return 2
    ReviewBot().run(token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
