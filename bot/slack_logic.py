"""The Slack side of bot/chat_logic.py, free of Slack's SDK so it runs in tests.

`decide` and `Handler` are the shared ones, set up with the Slack settings, wording and
mention format. `Front` turns one Slack event (a dict) into a call to `Handler`: it drops
events that are not for the bot, handles a message once even when Slack sends it as both
`app_mention` and `message`, refuses strangers before any download, downloads the one paper,
and posts first replies and the review in a thread on the requester's message.
bot/slack_bot.py is the thin adapter that connects to Slack and gives `Front` three
callables: download a file, post a message, upload a file.
"""

from __future__ import annotations

import html
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Mapping, Sequence

import chat_logic
import core
from chat_logic import CONSENT_NOTE, NO_EARLIER_REVIEW, NOTHING_WAITING, Action

# The shared wording is re-exported so the adapter and the tests only import this module.
__all__ = ["CONSENT_NOTE", "NO_EARLIER_REVIEW", "NOTHING_WAITING", "Action", "Front", "Handler", "decide",
           "missing_settings", "note_of", "plain", "to_mrkdwn"]

HELP = ("Send me a paper in a direct message, or @mention me with it in a channel I've been added to: attach "
        "a .pdf, .docx, .tex, or a .zip of the LaTeX source, or paste a GitHub repo link "
        "(e.g. https://github.com/user/repo/tree/main/paper). Anything else you write goes to the reviewer "
        "as a note. To have a new version compared with my last review, send it with the word "
        f"\"re-review\". {CONSENT_NOTE}")
NOT_ALLOWED = "Sorry, you're not on this bot's allowlist. To be added, send its owner your Slack member ID: `{id}`"
REREVIEW_NEEDS_PAPER = ("I can't look up earlier papers in Slack. Send the new version (the file or the "
                        "repository link) in the same message as the word \"re-review\", and I'll compare it "
                        "with my last review.")
CANT_DOWNLOAD = "I couldn't download `{name}` from Slack. Please send it again, or send it to me in a direct message."
SETTINGS = ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN")
TEXT_LIMIT = 3500          # characters per message when a review has to be posted as text
_LINK = re.compile(r"<((?:https?://|mailto:)[^|>\s]+)(?:\|[^>]*)?>")

DownloadFn = Callable[[str], Awaitable[bytes | None]]            # (url) -> the bytes, None if it failed
PostFn = Callable[[str, str, str], Awaitable[object]]            # (channel, thread_ts, text)
UploadFn = Callable[[str, str, str, str, str], Awaitable[object]]   # (channel, thread_ts, filename, content, comment)


def plain(text: str | None) -> str:
    """Slack message text with its <https://link|label> wrappers and &amp; escapes undone."""
    return html.unescape(_LINK.sub(lambda m: m.group(1).removeprefix("mailto:"), text or ""))


def note_of(text: str | None, bot_id: str | None = None) -> str | None:
    """The message text without the bot's own <@mention>; None if nothing is left."""
    text = plain(text)
    if bot_id:
        text = re.sub(rf"<@{re.escape(bot_id)}(?:\|[^>]*)?>", " ", text)
    return " ".join(text.split()) or None


def quiet(text: str) -> str:
    """text with <!channel>, <!here>, <!everyone> and <!subteam^...> turned into plain words."""
    return re.sub(r"<!(\w+)[^>]*>", r"@\1", text)


def to_mrkdwn(text: str) -> str:
    """Text written with **bold** as Slack shows it (*bold*). A first reply is partly written by
    a model from the requester's words, so it must not notify a whole channel or a group."""
    return re.sub(r"\*\*(.+?)\*\*", r"*\1*", quiet(text))


def missing_settings(env: Mapping[str, str]) -> list[str]:
    """The settings python bot/slack_bot.py can't start without and that env doesn't have."""
    def unset(value: str) -> bool:   # empty, or still the "xoxb-..." placeholder from .env.example
        return not value or value.endswith("...")
    return [name for name in SETTINGS if unset((env.get(name) or "").strip())]


# SLACK_ALLOWED_USER_IDS / SLACK_OWNER_USER_IDS hold Slack member IDs (U...); an empty allowlist = nobody.
PLATFORM = chat_logic.Platform(
    allowed_env="SLACK_ALLOWED_USER_IDS", owners_env="SLACK_OWNER_USER_IDS", empty_allows_anyone=False,
    help=HELP, not_allowed=NOT_ALLOWED, rereview_needs_paper=REREVIEW_NEEDS_PAPER, cant_download=CANT_DOWNLOAD,
    note_of=note_of)


def decide(text: str | None, files: Sequence[tuple[str, int]], **known) -> Action:
    """chat_logic.decide for a Slack message."""
    return chat_logic.decide(PLATFORM, plain(text), files, **known)


class Handler(chat_logic.Handler):
    """chat_logic.Handler with the Slack settings and wording."""

    def __init__(self, queue: core.ReviewQueue, *, fetch=core.fetch_github) -> None:
        super().__init__(PLATFORM, queue, fetch=fetch)


@dataclass
class File:
    """A file shared in a message. content is empty when the file was not downloaded."""
    filename: str
    content: bytes
    declared_size: int


class Front:
    """Feeds Slack events to a Handler and sends what it says back to Slack."""

    def __init__(self, handler: chat_logic.Handler, *, download: DownloadFn, post: PostFn,
                 upload: UploadFn) -> None:
        self.handler, self.download, self.post, self.upload = handler, download, post, upload
        self._seen: deque[tuple[str, str]] = deque(maxlen=500)   # (channel, ts) of the messages handled
        # Member IDs of test bots: the only bots answered, and they still have to be on the allowlist.
        self.test_bots = core.id_set("SLACK_TEST_BOT_IDS")

    def _for_me(self, event: Mapping, bot_id: str | None) -> bool:
        """True for a requester's own message that is a direct message or mentions the bot."""
        if event.get("subtype") not in (None, "file_share"):   # edits, deletions, joins, bot_message, ...
            return False
        if not event.get("user") or event["user"] == bot_id:
            return False
        if event.get("bot_id") and event["user"] not in self.test_bots:
            return False
        if not event.get("channel") or not event.get("ts"):
            return False
        return (event.get("type") == "app_mention" or event.get("channel_type") == "im"
                or bool(bot_id and f"<@{bot_id}" in (event.get("text") or "")))

    async def _files(self, shared: Sequence[Mapping]) -> tuple[list[File], list[str]]:
        """The files of a message and the names of those that could not be downloaded. Only a
        single acceptable paper is downloaded; anything else is refused by name and size."""
        files = [File(f.get("name") or f.get("title") or "file", b"", int(f.get("size") or 0)) for f in shared]
        ok = [i for i, f in enumerate(files) if not core.check_file(f.filename, f.declared_size)]
        if len(ok) != 1:
            return files, []
        paper, url = files[ok[0]], shared[ok[0]].get("url_private_download") or shared[ok[0]].get("url_private")
        content = await self.download(url) if url else None
        if not content:
            return [], [paper.filename]
        paper.content, paper.declared_size = content, len(content)   # the real size is what counts
        return files, []

    async def on_event(self, event: Mapping, bot_id: str | None) -> None:
        """Handle one `message` or `app_mention` event. bot_id is the bot's own member ID."""
        if not self._for_me(event, bot_id):
            return
        channel, uid = event["channel"], event["user"]
        if (channel, event["ts"]) in self._seen:     # the same message as app_mention and as message
            return
        self._seen.append((channel, event["ts"]))
        thread = event.get("thread_ts") or event["ts"]

        async def send(text: str) -> None:
            await self.post(channel, thread, to_mrkdwn(text))

        async def deliver(label: str, result: core.ReviewResult) -> None:
            await self._send_review(channel, thread, uid, label, result)

        if not self.handler.permits(uid):            # before any download
            await send(self.handler.refusal(uid))
            print(f"refused Slack user {uid}: not on the allowlist")
            return
        files, failed = await self._files(event.get("files") or [])
        await self.handler.handle(uid, plain(event.get("text")), files, failed, send, deliver, bot_name=bot_id)

    async def _send_review(self, channel: str, thread: str, uid: str, label: str,
                           result: core.ReviewResult) -> None:
        stem = re.sub(r"[^\w.-]+", "_", Path(label).stem)[:80]
        status = "Review ready" if not result.is_error else "Review incomplete"
        head = f"<@{uid}> {status} for `{quiet(label)}`."
        if len(result.text) <= 1800 and result.is_error:
            await self.post(channel, thread, f"{head}\n{result.text}")
            return
        try:
            await self.upload(channel, thread, f"review-{stem}.md", result.text, head)
        except Exception as e:                       # e.g. no files:write scope: the review is not lost
            print(f"Slack file upload failed ({e!r}); posting the review as text")
            await self.post(channel, thread, f"{head} I couldn't upload it as a file, so here it is as text.")
            for start in range(0, len(result.text), TEXT_LIMIT):
                await self.post(channel, thread, result.text[start:start + TEXT_LIMIT])
