"""Send the review bot one message as the test bot and print what it answers.

The test bot is a second Discord application that plays a requester, so the Discord
front end can be checked without a person typing. Its token is DISCORD_TEST_TOKEN in
.env; the review bot must list the test bot's ID in DISCORD_TEST_BOT_IDS and in
DISCORD_ALLOWED_USER_IDS. Bots can't DM each other, so this posts in a server channel.

  python scripts/discord_smoke.py --list
  python scripts/discord_smoke.py --channel ID --text "focus on the method" --file paper.zip
  python scripts/discord_smoke.py --channel ID --text "re-review" --reply-to MESSAGE_ID

One message per run. It waits for the review bot's replies to that message, prints them,
saves a review attachment if --out is given, and exits. It never prints a token.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import os
import sys
from pathlib import Path

import discord
from dotenv import load_dotenv

REPO = Path(__file__).resolve().parent.parent


def id_from_token(token: str) -> int | None:
    """A Discord bot token starts with the bot's user ID in base64."""
    try:
        head = token.split(".")[0]
        return int(base64.b64decode(head + "=" * (-len(head) % 4)).decode())
    except (ValueError, UnicodeDecodeError):
        return None


class Smoke(discord.Client):
    def __init__(self, args: argparse.Namespace, review_bot_id: int) -> None:
        super().__init__(intents=discord.Intents.default())
        self.args, self.review_bot_id = args, review_bot_id
        self.sent: discord.Message | None = None
        self.got_review = asyncio.Event()
        self.replies = 0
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
            return
        self.exit_code = 0

    async def on_message(self, msg: discord.Message) -> None:
        if self.sent is None or msg.author.id != self.review_bot_id:
            return
        if not msg.reference or msg.reference.message_id != self.sent.id:
            return
        self.replies += 1
        print(f"--- reply {self.replies} (message {msg.id}) ---")
        print(msg.content)
        for a in msg.attachments:
            print(f"[attachment] {a.filename} ({a.size} bytes)")
            if self.args.out:
                self.args.out.mkdir(parents=True, exist_ok=True)
                await a.save(self.args.out / a.filename)
        # The first reply to a paper is followed by the review; other first replies are final.
        is_review = msg.content.find("Review ready") >= 0 or msg.content.find("Review incomplete") >= 0
        if is_review or self.replies >= self.args.replies:
            self.got_review.set()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="list channels the test bot can post in, then exit")
    parser.add_argument("--channel", type=int, help="channel ID to post in")
    parser.add_argument("--text", help="message text (the review bot's mention is added for you)")
    parser.add_argument("--file", type=Path, help="file to attach")
    parser.add_argument("--reply-to", type=int, help="post as a reply to this message ID")
    parser.add_argument("--replies", type=int, default=2,
                        help="stop after this many replies (default 2: first reply, then the review)")
    parser.add_argument("--wait", type=int, default=900, help="seconds to wait for the replies (default 900)")
    parser.add_argument("--out", type=Path, help="folder to save reply attachments in")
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
