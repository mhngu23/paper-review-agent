"""Check a Zalo bot's token, and show what Zalo sends for each kind of message.

Zalo's documentation leaves some things open (which files reach a bot, for how long their
address works, what a mention or a pasted link looks like). This prints the shape of each update
so that they can be settled: the names of its fields, the type and length of each value, and for
a file its extension, size, host and whether it could be downloaded. It never prints a token, a
message's text, a file's name or its address, and keeps no file. It does print your Zalo ID,
which the allowlist needs.

  python scripts/zalo_smoke.py                  the token, groups, the webhook; then exit
  python scripts/zalo_smoke.py --watch          print the shape of each message you send the bot
  python scripts/zalo_smoke.py --watch --again 600     and download each file again after 600 seconds
  python scripts/zalo_smoke.py --watch --answer        and answer with a formatted text and a .txt file

Stop bot/zalo_bot.py first: Zalo gives each update to one reader only. A bot can't write to a
bot on Zalo, so a person sends the messages (docs/guides/zalo.md has the list).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
import urllib.parse
from pathlib import Path

import aiohttp
from dotenv import load_dotenv

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "bot"))
import core  # noqa: E402
import zalo_bot  # noqa: E402
import zalo_logic  # noqa: E402

SHOWN = ("event_name", "message_type", "chat_type", "is_bot", "date", "file_size")    # values that say nothing private
SAMPLE = "**Bold**, *italic* and `my_paper_v2.pdf`.\n- one\n- two\nTiếng Việt: đánh giá bài báo."


def shape(value: object, name: str = "") -> object:
    """value with every text replaced by its length, except the fields in SHOWN."""
    if isinstance(value, dict):
        return {k: shape(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [shape(v) for v in value]
    if isinstance(value, str) and name not in SHOWN:
        return f"text of {len(value)}"
    return value


def notes(update: object, bot_name: str | None) -> list[str]:
    """What the open questions need to know of an update, without its content."""
    message = zalo_logic.read(update)
    if message is None:
        return ["the bot would not answer this one"]
    lines = [f"your Zalo ID: {message.uid}", f"in a group: {message.group}",
             f"holds a GitHub link: {core.find_github_link(message.text) is not None}"]
    if message.group:
        taken_out = (zalo_logic.note_of(message.text, bot_name) or "") != (zalo_logic.note_of(message.text) or "")
        lines.append(f"the text has an @: {'@' in message.text}; ZALO_BOT_NAME was found and taken out: {taken_out}")
    if message.file:
        lines.append(f"a file: {Path(message.file.name).suffix or 'no extension'}, "
                     f"host {urllib.parse.urlsplit(message.file.url).hostname}, with words: {bool(message.text)}")
    return lines


async def fetched(zalo: zalo_bot.Zalo, file: zalo_logic.Shared, after: int = 0) -> None:
    if after:
        await asyncio.sleep(after)
    data = await zalo.download(file.url)
    when = f"after {after} s" if after else "at once"
    print(f"  download {when}: {'failed' if data is None else f'{len(data)} bytes'}")


async def run(token: str, args: argparse.Namespace) -> int:
    async with aiohttp.ClientSession() as session:
        zalo = zalo_bot.Zalo(session, token)
        if not await zalo_bot.ready_to_poll(zalo, delete_webhook=False):
            return 1
        print("The token works.")
        if not args.watch:
            return 0
        print("Send the bot something. Stop with Ctrl+C.")
        bot_name = os.environ.get("ZALO_BOT_NAME", "").strip() or None
        later: set[asyncio.Task] = set()

        async def on_update(update: object) -> None:
            print(f"--- {time.strftime('%H:%M:%S')} ---\n  {shape(update)}")
            for line in notes(update, bot_name):
                print(f"  {line}")
            message = zalo_logic.read(update)
            if message is None:
                return
            if message.file:
                await fetched(zalo, message.file)
                if args.again:
                    later.add(asyncio.ensure_future(fetched(zalo, message.file, args.again)))
            if args.answer:
                try:
                    await zalo.send_message(message.chat, SAMPLE)
                    await zalo.send_file(message.chat, "sample.txt", SAMPLE.encode("utf-8-sig"), "A sample file")
                    print("  answered with a text and a file")
                except zalo_logic.ZaloError as e:
                    print(f"  could not answer: {e}")

        await zalo_logic.poll(zalo.get_updates, on_update)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--watch", action="store_true", help="print the shape of each update until stopped")
    parser.add_argument("--again", type=int, default=0, metavar="SECONDS", help="download each file again after this long")
    parser.add_argument("--answer", action="store_true", help="answer each message with a sample text and file")
    args = parser.parse_args()
    load_dotenv(REPO / ".env")
    sys.stdout.reconfigure(encoding="utf-8")
    if zalo_logic.missing_settings(os.environ):
        print("Set ZALO_BOT_TOKEN in .env (see docs/guides/zalo.md).", file=sys.stderr)
        return 2
    try:
        return asyncio.run(run(os.environ["ZALO_BOT_TOKEN"].strip(), args))
    except zalo_logic.ZaloError as e:
        print(f"Zalo refused: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
