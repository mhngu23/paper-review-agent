"""Zalo adapter (Zalo Bot Platform, long polling). Run: python bot/zalo_bot.py

Polling connects out from this PC to Zalo, so no public URL is needed. It takes one token from
.env, ZALO_BOT_TOKEN, which Zalo sends to whoever creates the bot. docs/guides/zalo.md has the
setup steps.

This file is only the adapter: it calls Zalo's API, polls for updates and downloads a shared
file. What an update says and what the bot does with it live in bot/zalo_logic.py and
bot/chat_logic.py, which make no network call and are what the tests run. Importing this module
connects to nothing and needs no token.

Zalo has polling or a webhook, never both. A bot that has a webhook gets no updates here, so the
start stops with a message; --delete-webhook takes it off.

The token is part of every address the API is called at, so no address and no exception that
may hold one is ever printed.

Written from Zalo's documentation; unit tests only, not run against Zalo.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import urllib.parse
from pathlib import Path

import aiohttp
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import zalo_logic  # noqa: E402
from zalo_logic import ZaloError  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
API = "https://bot-api.zaloplatforms.com"
POLL_SECONDS = 30          # how long Zalo holds a poll open when there is no update
CALL_SECONDS = 30
FILE_SECONDS = 120         # an upload or a download


class Zalo:
    """Zalo's bot API for one bot (zalo_logic.Api)."""

    def __init__(self, session: aiohttp.ClientSession, token: str) -> None:
        self._session, self._token = session, token

    async def call(self, method: str, seconds: float = CALL_SECONDS, **body) -> object:
        """The result of one API method. Raises ZaloError when Zalo refuses or can't be reached."""
        kind = "data" if "data" in body else "json"
        content = body["data"] if kind == "data" else body
        problem = None
        try:
            async with self._session.post(f"{API}/bot{self._token}/{method}", **{kind: content},
                                          timeout=aiohttp.ClientTimeout(total=seconds)) as response:
                status, raw = response.status, await response.read()
        except (aiohttp.ClientError, TimeoutError, OSError, ValueError) as e:
            problem = type(e).__name__                  # its text may hold the address, and so the token
        if problem:
            raise ZaloError(None, f"{method} could not be called ({problem})")
        try:
            answer = json.loads(raw)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise ZaloError(status if status >= 400 else None, f"{method} got an answer that is not JSON")
        if not answer.get("ok"):
            code = answer.get("error_code")
            raise ZaloError(code if isinstance(code, int) else status, str(answer.get("description") or method))
        return answer.get("result")

    async def get_updates(self) -> object:
        """The next update. ZaloError 408 when none came in time: as Zalo says it, and also for an
        empty or HTML answer and a call that ran out of time, which Zalo's own plugin takes the
        same way."""
        try:
            return await self.call("getUpdates", POLL_SECONDS + 5, timeout=str(POLL_SECONDS))
        except ZaloError as e:
            if "not JSON" in str(e) and e.code in (None, 408, 504) or "(TimeoutError)" in str(e):
                raise ZaloError(zalo_logic.NO_UPDATE, "no update") from None
            raise

    async def send_message(self, chat: str, text: str) -> None:
        await self.call("sendMessage", chat_id=chat, text=text, parse_mode="markdown")

    async def send_file(self, chat: str, name: str, data: bytes, caption: str) -> None:
        form = aiohttp.FormData()
        form.add_field("chat_id", chat)
        form.add_field("file_name", name)
        form.add_field("caption", caption)
        form.add_field("file", data, filename=name, content_type="text/plain")
        await self.call("sendFile", FILE_SECONDS, data=form)

    async def typing(self, chat: str) -> None:
        await self.call("sendChatAction", chat_id=chat, action="typing")

    async def download(self, url: str) -> bytes | None:
        """The file at an address Zalo gave, or None. Sent without the token. Stops after
        core.MAX_FILE_BYTES + 1 bytes, which is enough for the file to be refused as too big."""
        if urllib.parse.urlsplit(url).scheme != "https":
            core.log("Zalo: a file was not downloaded: its address is not https")
            return None
        try:
            async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=FILE_SECONDS)) as response:
                if response.status != 200 or "text/html" in response.headers.get("Content-Type", ""):
                    core.log(f"Zalo: a file could not be downloaded (HTTP {response.status})")
                    return None
                data = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    data += chunk
                    if len(data) > core.MAX_FILE_BYTES:
                        break
                return bytes(data[:core.MAX_FILE_BYTES + 1])
        except (aiohttp.ClientError, TimeoutError, OSError, ValueError) as e:
            core.log(f"Zalo: a file could not be downloaded: {type(e).__name__}")
            return None


async def ready_to_poll(zalo: Zalo, delete_webhook: bool) -> bool:
    """True once the token works and no webhook is in the way."""
    try:
        me = await zalo.call("getMe")
    except ZaloError as e:
        print(f"Zalo did not accept the bot: {e}. Check ZALO_BOT_TOKEN in .env.", file=sys.stderr)
        return False
    me = me if isinstance(me, dict) else {}
    print(f"Zalo bot {me.get('account_name') or me.get('id')}; it can join groups: {bool(me.get('can_join_groups'))}")
    try:
        webhook = await zalo.call("getWebhookInfo")
    except ZaloError:                # what Zalo answers for a bot that never had one is not documented
        webhook = None
    if isinstance(webhook, dict) and webhook.get("url"):
        if not delete_webhook:
            print("This bot has a webhook, so Zalo gives no updates to a polling bot. If nothing else uses it, "
                  "start once with --delete-webhook.", file=sys.stderr)
            return False
        try:
            await zalo.call("deleteWebhook")
        except ZaloError as e:
            print(f"The webhook could not be deleted: {e}", file=sys.stderr)
            return False
        print("The webhook was deleted.")
    return True


async def run(token: str, delete_webhook: bool = False) -> int:
    """Poll Zalo and serve until interrupted."""
    async with aiohttp.ClientSession() as session:
        zalo = Zalo(session, token)
        if not await ready_to_poll(zalo, delete_webhook):
            return 2
        swept = core.sweep_work_root()
        if swept:
            print(f"deleted {swept} paper copies left by an earlier run")
        handler = zalo_logic.Handler(core.ReviewQueue())
        if not handler.allowed_users:
            print("WARNING: ZALO_ALLOWED_USER_IDS is empty, so nobody can request reviews. Write to the bot: its "
                  "answer has your Zalo ID.")
        front = zalo_logic.Front(handler, zalo, bot_name=os.environ.get("ZALO_BOT_NAME", "").strip() or None)
        worker = asyncio.create_task(handler.queue.worker())
        print("Waiting for messages. Stop with Ctrl+C.")
        try:
            await zalo_logic.poll(zalo.get_updates, front.on_update)
        except ZaloError as e:
            print(f"Zalo no longer accepts the token: {e}. Put the current one in .env and start again.",
                  file=sys.stderr)
            return 2
        finally:
            worker.cancel()
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    load_dotenv(REPO / ".env")
    if zalo_logic.missing_settings(os.environ):
        print("Set ZALO_BOT_TOKEN in .env (see docs/guides/zalo.md).", file=sys.stderr)
        return 2
    try:
        return asyncio.run(run(os.environ["ZALO_BOT_TOKEN"].strip(), "--delete-webhook" in argv))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
