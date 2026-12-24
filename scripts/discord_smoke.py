"""Send the review bot one message as the test bot and print what it answers.

The test bot is a second Discord application that plays a requester, so the Discord
front end can be checked without a person typing. Its token is DISCORD_TEST_TOKEN in
.env; the review bot must list the test bot's ID in DISCORD_TEST_BOT_IDS and in
DISCORD_ALLOWED_USER_IDS. Bots can't DM each other, so this posts in a server channel.

  python scripts/discord_smoke.py --list
  python scripts/discord_smoke.py --channel ID --text "focus on the method" --file paper.zip
  python scripts/discord_smoke.py --channel ID --text "re-review" --reply-to MESSAGE_ID
  python scripts/discord_smoke.py --channel ID --file paper.zip --discuss "what did you mean by issue 1?"
  python scripts/discord_smoke.py --channel THREAD_ID --text "deadline 15 Jan" --replies 1

One request per run. It waits for the review bot's answers to that message and prints them:
the replies to the message, and the messages in the thread the review bot opens on it (the
progress updates and the result; a thread's ID is the ID of the message it hangs off). Then it
prints the reactions on the request. With --discuss it also sends that text in the thread once
the result is there and prints the discussion reply. It saves a result's attachment if --out is
given, and exits. It never prints a token.

Discord gives a bot the text of a message only when the message mentions it or replies to it.
The result and a discussion reply do; a progress update does not, so its text is printed only
with --message-content, which needs the Message Content intent turned on for the TEST
application in the Developer Portal. The review bot itself never needs that intent.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import os
import re
import sys
from pathlib import Path

import discord
from dotenv import load_dotenv

REPO = Path(__file__).resolve().parent.parent
RESULT_HEAD = re.compile(r"\b(?:ready|incomplete) for `")    # "Review ready for `paper.zip`."
SETTLE_SECONDS = 3          # the last reaction and the later parts of a long reply follow the first message


def id_from_token(token: str) -> int | None:
    """A Discord bot token starts with the bot's user ID in base64."""
    try:
        head = token.split(".")[0]
        return int(base64.b64decode(head + "=" * (-len(head) % 4)).decode())
    except (ValueError, UnicodeDecodeError):
        return None


class Smoke(discord.Client):
    def __init__(self, args: argparse.Namespace, review_bot_id: int) -> None:
        intents = discord.Intents.default()
        if args.message_content:
            intents.message_content = True
        super().__init__(intents=intents)
        self.args, self.review_bot_id = args, review_bot_id
        self.sent: discord.Message | None = None
        self.got_review = asyncio.Event()
        self.replies = 0
        self.updates = 0
        self.result: discord.Message | None = None        # the message that carries the result, once seen
        self.question: discord.Message | None = None      # the --discuss message, once sent
        self.got_discussion = asyncio.Event()
        self.exit_code = 1

    async def on_ready(self) -> None:
        try:
            await self._run()
        except Exception as e:  # report and leave; never hang
            print(f"smoke failed: {type(e).__name__}: {e}", file=sys.stderr)
        finally:
            await self.close()

    async def _run(self) -> None:
        if self.args.list:
            for guild in self.guilds:
                for ch in guild.text_channels:
                    perms = ch.permissions_for(guild.me)
                    if perms.send_messages and perms.view_channel:
                        seen = guild.get_member(self.review_bot_id) is not None
                        print(f"{ch.id}  #{ch.name}  (server: {guild.name}; review bot cached as member: {seen})")
            self.exit_code = 0
            return
        channel = self.get_channel(self.args.channel) or await self.fetch_channel(self.args.channel)
        text = f"<@{self.review_bot_id}> {self.args.text or ''}".strip()
        kwargs: dict = {}
        if self.args.file:
            kwargs["file"] = discord.File(self.args.file)
        if self.args.reply_to:
            kwargs["reference"] = discord.MessageReference(message_id=self.args.reply_to, channel_id=channel.id)
        self.sent = await channel.send(text, **kwargs)
        print(f"sent message {self.sent.id}")
        try:
            await asyncio.wait_for(self.got_review.wait(), self.args.wait)
        except asyncio.TimeoutError:
            print(f"timed out after {self.args.wait}s with {self.replies} repl{'y' if self.replies == 1 else 'ies'}")
            await self._report(channel)
            return
        await asyncio.sleep(SETTLE_SECONDS)
        await self._report(channel)
        if self.args.discuss and not await self._discuss(channel):
            return
        self.exit_code = 0

    async def _report(self, channel) -> None:
        """Print the reactions on the request and how many messages its thread got."""
        try:
            fresh = await channel.fetch_message(self.sent.id)
            found = []
            for reaction in fresh.reactions:
                by_bot = any([user.id == self.review_bot_id async for user in reaction.users()])
                found.append(f"{reaction.emoji} x{reaction.count}" + (" (review bot)" if by_bot else ""))
            print(f"reactions on the request: {', '.join(found) or 'none'}")
        except discord.DiscordException as e:
            print(f"could not read the reactions on the request: {type(e).__name__}: {e}")
        print(f"progress updates seen: {self.updates}")

    async def _thread(self):
        """The thread on the request, or None when the review bot opened none."""
        try:
            return self.get_channel(self.sent.id) or await self.fetch_channel(self.sent.id)
        except discord.DiscordException:
            return None

    async def _discuss(self, channel) -> bool:
        """Send the --discuss text where the result is and print the discussion reply. True if one came."""
        thread = await self._thread()
        text = f"<@{self.review_bot_id}> {self.args.discuss}"
        if thread is not None:
            self.question = await thread.send(text)
        elif self.result is not None:              # no thread: the result was a reply in the channel
            self.question = await channel.send(text, reference=self.result)
        else:
            self.question = await channel.send(text)
        print(f"sent discussion message {self.question.id} in {'the thread' if thread is not None else 'the channel'}")
        try:
            await asyncio.wait_for(self.got_discussion.wait(), self.args.discuss_wait)
        except asyncio.TimeoutError:
            print(f"timed out after {self.args.discuss_wait}s with no discussion reply")
            return False
        await asyncio.sleep(SETTLE_SECONDS)        # a long reply comes in several messages
        return True

    def _in_thread(self, msg: discord.Message) -> bool:
        """True for a message in the thread on the request, or, when the request was itself made
        inside a thread, for a message there that replies to nothing."""
        if msg.channel.id == self.sent.id:
            return True
        return (isinstance(self.sent.channel, discord.Thread) and msg.channel.id == self.sent.channel.id
                and msg.reference is None)

    async def _show(self, msg: discord.Message) -> None:
        print(msg.content or "(no text delivered: the message does not mention the test bot; see --message-content)")
        for a in msg.attachments:
            print(f"[attachment] {a.filename} ({a.size} bytes)")
            if self.args.out:
                self.args.out.mkdir(parents=True, exist_ok=True)
                await a.save(self.args.out / a.filename)

    async def on_message(self, msg: discord.Message) -> None:
        if self.sent is None or msg.author.id != self.review_bot_id:
            return
        if msg.type is discord.MessageType.thread_starter_message:    # Discord's own first line of a thread
            return
        answers = msg.reference.message_id if msg.reference else None
        if self.question is not None:              # after the discussion message, only its answers count
            if answers == self.question.id:
                print(f"--- discussion reply (message {msg.id}) ---")
                await self._show(msg)
                self.got_discussion.set()
            elif self.got_discussion.is_set() and msg.channel.id == self.question.channel.id and answers is None:
                print(f"--- discussion reply, continued (message {msg.id}) ---")
                await self._show(msg)
            return
        if answers == self.sent.id:
            self.replies += 1
            print(f"--- reply {self.replies} (message {msg.id}) ---")
            await self._show(msg)
            # The first reply to a paper is followed by the review; other first replies are final.
            is_review = msg.content.find("Review ready") >= 0 or msg.content.find("Review incomplete") >= 0
            if is_review or msg.attachments:
                self.result = msg
            if is_review or self.replies >= self.args.replies:
                self.got_review.set()
        elif self._in_thread(msg):
            if msg.attachments or RESULT_HEAD.search(msg.content):
                self.replies += 1
                self.result = msg
                print(f"--- reply {self.replies}: the result, in the thread (message {msg.id}) ---")
                await self._show(msg)
                self.got_review.set()
            else:                                  # not counted by --replies
                self.updates += 1
                print(f"--- progress update {self.updates} (message {msg.id}) ---")
                await self._show(msg)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="list channels the test bot can post in, then exit")
    parser.add_argument("--channel", type=int, help="channel ID to post in (a thread's ID posts inside that thread)")
    parser.add_argument("--text", help="message text (the review bot's mention is added for you)")
    parser.add_argument("--file", type=Path, help="file to attach")
    parser.add_argument("--reply-to", type=int, help="post as a reply to this message ID")
    parser.add_argument("--replies", type=int, default=2,
                        help="stop after this many replies (default 2: first reply, then the review); "
                             "progress updates are printed and not counted")
    parser.add_argument("--wait", type=int, default=900, help="seconds to wait for the replies (default 900)")
    parser.add_argument("--out", type=Path, help="folder to save reply attachments in")
    parser.add_argument("--discuss", metavar="TEXT",
                        help="once the result is there, send this in its thread (mention added) and print "
                             "the discussion reply")
    parser.add_argument("--discuss-wait", type=int, default=300,
                        help="seconds to wait for the discussion reply (default 300)")
    parser.add_argument("--message-content", action="store_true",
                        help="ask Discord for the text of every message, so progress updates are printed in "
                             "full; the TEST application needs the Message Content intent turned on")
    args = parser.parse_args()
    if not args.list and args.channel is None:
        parser.error("give --channel ID, or --list to see the channels")
    if args.file and not args.file.is_file():
        parser.error(f"no such file: {args.file}")

    load_dotenv(REPO / ".env")
    token = os.environ.get("DISCORD_TEST_TOKEN")
    review_bot_id = id_from_token(os.environ.get("DISCORD_TOKEN") or "")
    if not token or review_bot_id is None:
        print("Set DISCORD_TEST_TOKEN (test bot) and DISCORD_TOKEN (review bot) in .env.", file=sys.stderr)
        return 2
    sys.stdout.reconfigure(encoding="utf-8")
    client = Smoke(args, review_bot_id)
    client.run(token, log_handler=None)
    return client.exit_code


if __name__ == "__main__":
    sys.exit(main())
