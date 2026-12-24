"""Slack adapter (Bolt for Python, Socket Mode). Run: python bot/slack_bot.py

Socket Mode connects out from this PC to Slack, so no public URL is needed. It takes two
tokens from .env: SLACK_BOT_TOKEN (xoxb-..., acts in the workspace) and SLACK_APP_TOKEN
(xapp-..., opens the connection). docs/guides/slack.md has the app manifest and the setup steps.

Triggers: a direct message to the bot, or an @mention in a channel the bot was added to,
with the paper attached or a GitHub repo link pasted. The bot answers at once in a thread
on that message, runs the review in the shared queue (bot/core.py), and uploads the review
to the same thread as review-<name>.md (summary-, writing- or references-<name>.md for the
other tasks). The requester's message carries one reaction that shows where its task stands
(reactions.add / reactions.remove, which need the reactions:write scope). "re-review" said inside a thread makes it read that thread
(conversations.replies) for the latest paper an allowlisted member sent and its own latest review.
Any other message that says something in a thread with an earlier result gets a discussion reply
there (bot/slack_logic.py, bot/discussion.py), read from the same thread.
In the channels named in SLACK_WATCH_CHANNEL_IDS a reviewed paper becomes a watched paper
(bot/watching.py): a timer started here calls `Front.tick` at start and every 6 hours, which
posts offers and reminders in the paper's thread and the digest and the introduction in the
channel. The link to a review comes from chat.getPermalink.

This file is only the adapter: it connects, downloads a shared file with the bot token,
posts a message, uploads a file, reads a thread and adds or removes a reaction. Which events count, what a message means, the first
replies and what is remembered per requester live in bot/slack_logic.py and
bot/chat_logic.py, which have no Slack import and are what the tests run. Importing this
module connects to nothing and needs no token.

Run live in a Slack workspace by a test bot on 2026-12-24 (docs/guides/slack.md says what was
covered), including a re-review inside a thread. The unit tests cover the decisions in
bot/slack_logic.py, not this file.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import slack_logic  # noqa: E402
import watching  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
THREAD_PAGE = 200          # messages per conversations.replies call
THREAD_PAGES = 5           # so at most the first 1000 messages of a thread are read
HISTORY_LIMIT = 50         # the recent messages of a channel or direct message read for a reply


async def download(url: str, token: str) -> bytes | None:
    """The file at a Slack url_private address, read with the bot token; None if Slack refuses
    or the address is not on Slack's own hosts (the token is never sent anywhere else).
    Stops after core.MAX_FILE_BYTES + 1 bytes, which is enough for the file to be refused as too big."""
    import aiohttp
    if not slack_logic.is_slack_file_url(url):
        print("Slack file download refused: the file is not stored on Slack", file=sys.stderr)
        return None
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as session:
            async with session.get(url, headers={"Authorization": f"Bearer {token}"}) as response:
                # Without the files:read scope Slack answers 200 with its HTML sign-in page.
                if response.status != 200 or "text/html" in response.headers.get("Content-Type", ""):
                    return None
                data = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    data += chunk
                    if len(data) > core.MAX_FILE_BYTES:
                        break
                return bytes(data[:core.MAX_FILE_BYTES + 1])
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        print(f"Slack file download failed: {type(e).__name__}", file=sys.stderr)
        return None


async def run(bot_token: str, app_token: str) -> None:
    """Connect to Slack and serve until interrupted."""
    from slack_bolt.adapter.socket_mode.aiohttp import AsyncSocketModeHandler
    from slack_bolt.async_app import AsyncApp

    app = AsyncApp(token=bot_token)
    client = app.client
    handler = slack_logic.Handler(core.ReviewQueue())

    async def fetch(url: str) -> bytes | None:
        return await download(url, bot_token)

    async def post(channel: str, thread_ts: str, text: str) -> None:
        await client.chat_postMessage(channel=channel, thread_ts=thread_ts or None, text=text,
                                      unfurl_links=False, unfurl_media=False)

    async def upload(channel: str, thread_ts: str, filename: str, content: str, comment: str) -> None:
        await client.files_upload_v2(channel=channel, thread_ts=thread_ts, filename=filename, title=filename,
                                     content=content, initial_comment=comment)

    async def thread(channel: str, root_ts: str) -> list[dict]:
        """The messages of a thread, oldest first. Raises SlackApiError if Slack refuses, e.g.
        missing_scope when the app lacks channels:history."""
        messages: list[dict] = []
        cursor = None
        for _ in range(THREAD_PAGES):
            page = await client.conversations_replies(channel=channel, ts=root_ts, limit=THREAD_PAGE,
                                                      cursor=cursor)
            messages += page.get("messages") or []
            cursor = (page.get("response_metadata") or {}).get("next_cursor")
            if not page.get("has_more") or not cursor:
                break
        return messages

    async def history(channel: str) -> list[dict]:
        """The recent messages of a channel or direct message. Raises SlackApiError if Slack
        refuses, e.g. missing_scope without the history scope for that kind of channel."""
        page = await client.conversations_history(channel=channel, limit=HISTORY_LIMIT)
        return page.get("messages") or []

    async def reaction(call, channel: str, ts: str, name: str) -> None:
        """Add or remove the bot's reaction on a message. Raises SlackApiError if Slack refuses,
        e.g. missing_scope without reactions:write; a reaction that is already there, or already
        gone, is not a refusal."""
        from slack_sdk.errors import SlackApiError
        try:
            await call(channel=channel, timestamp=ts, name=name)
        except SlackApiError as e:
            if e.response.get("error") not in ("already_reacted", "no_reaction"):
                raise

    async def react(channel: str, ts: str, name: str) -> None:
        await reaction(client.reactions_add, channel, ts, name)

    async def unreact(channel: str, ts: str, name: str) -> None:
        await reaction(client.reactions_remove, channel, ts, name)

    async def permalink(channel: str, ts: str) -> str:
        return (await client.chat_getPermalink(channel=channel, message_ts=ts))["permalink"]

    front = slack_logic.Front(handler, download=fetch, post=post, upload=upload, thread=thread,
                              react=react, unreact=unreact, permalink=permalink, history=history,
                              watching=watching.Watching(watching.state_path(slack_logic.WATCH_PLATFORM),
                                                         log=core.log))

    @app.event("message")
    async def on_message(event, context) -> None:
        await front.on_event(event, context.bot_user_id)

    @app.event("app_mention")
    async def on_mention(event, context) -> None:
        await front.on_event(event, context.bot_user_id)

    swept = core.sweep_work_root()
    if swept:
        print(f"deleted {swept} paper copies left by an earlier run")
    if not handler.allowed_users:
        print("WARNING: SLACK_ALLOWED_USER_IDS is empty, so nobody can request reviews.")
    print(watching.opt_in_line(slack_logic.WATCH_SETTING, front.watch_channels))
    if core.is_on(slack_logic.READS_ALL_SETTING):
        print(f"{slack_logic.READS_ALL_SETTING} is on: for a reply the bot also reads what allowlisted members "
              "wrote without mentioning it.")
    worker = asyncio.create_task(handler.queue.worker())
    timer = asyncio.create_task(watching.run_timer(front.tick, log=core.log))
    socket = AsyncSocketModeHandler(app, app_token)
    try:
        await socket.start_async()
    finally:
        worker.cancel()
        timer.cancel()
        await socket.close_async()


def main() -> int:
    load_dotenv(REPO / ".env")
    missing = slack_logic.missing_settings(os.environ)
    if missing:
        print(f"Set {' and '.join(missing)} in .env (see docs/guides/slack.md).", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(run(os.environ["SLACK_BOT_TOKEN"].strip(), os.environ["SLACK_APP_TOKEN"].strip()))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
