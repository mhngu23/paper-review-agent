"""Microsoft Teams adapter (Microsoft 365 Agents SDK). Run: python bot/teams_bot.py

REQUIRES a work or school Microsoft 365 tenant that allows custom app upload
(developer access). Personal / free Teams cannot host custom bots. Without a
tenant you can still test locally with the Microsoft 365 Agents Playground.

Triggers: a 1:1 chat with the bot, or an @mention in a channel or group chat,
with the paper attached. The bot answers at once, runs the review in the
shared queue (bot/core.py), and posts the review later in the same conversation.
Channel files live in SharePoint; without Graph permissions the bot can't open
them and asks for the file in a 1:1 chat instead.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from aiohttp import web
from dotenv import load_dotenv

REPO = Path(__file__).resolve().parent.parent
load_dotenv(REPO / ".env")  # before the SDK reads CONNECTIONS__* settings
_SC = "CONNECTIONS__SERVICE_CONNECTION__SETTINGS__"
PLAYGROUND = not os.environ.get(_SC + "CLIENTID")
if PLAYGROUND:  # no Azure app registration yet: local, unauthenticated, Agents Playground only
    os.environ[_SC + "ANONYMOUS_ALLOWED"] = "True"

from microsoft_agents.activity import Attachment, load_configuration_from_env  # noqa: E402
from microsoft_agents.authentication.msal import MsalConnectionManager  # noqa: E402
from microsoft_agents.hosting.aiohttp import (CloudAdapter, jwt_authorization_middleware,  # noqa: E402
                                              start_agent_process)
from microsoft_agents.hosting.core import (AgentApplication, Authorization, MemoryStorage,  # noqa: E402
                                           MessageFactory, TurnContext, TurnState)
from microsoft_agents.hosting.core.app import AttachmentDownloader, M365AttachmentDownloader  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402

CONSENT_NOTE = ("Only send papers you wrote, or that the author agreed to have reviewed. "
                "I delete my copy when the review is done.")
HELP = ("Send me a paper in this 1:1 chat, or @mention me with it: attach a .pdf, .docx, .tex, "
        "or a .zip of the LaTeX source, or paste a public GitHub repo link. " + CONSENT_NOTE)

CONFIG = load_configuration_from_env(os.environ)
STORAGE = MemoryStorage()
CONNECTION_MANAGER = MsalConnectionManager(**CONFIG)
ADAPTER = CloudAdapter(connection_manager=CONNECTION_MANAGER)
AUTHORIZATION = Authorization(STORAGE, CONNECTION_MANAGER, **CONFIG)
AGENT_APP = AgentApplication[TurnState](
    storage=STORAGE, adapter=ADAPTER, authorization=AUTHORIZATION,
    file_downloaders=[M365AttachmentDownloader(CONNECTION_MANAGER), AttachmentDownloader()],
    **CONFIG,
)
QUEUE = core.ReviewQueue()
ALLOWED_USERS = core.id_set("TEAMS_ALLOWED_USER_IDS")   # Entra object IDs (aadObjectId)
APP_ID = os.environ.get(_SC + "CLIENTID", "")


def _user_id(context: TurnContext) -> str:
    user = context.activity.from_property
    return getattr(user, "aad_object_id", None) or user.id


@AGENT_APP.activity("message")
async def on_message(context: TurnContext, state: TurnState) -> None:
    uid = _user_id(context)
    if ALLOWED_USERS and uid not in ALLOWED_USERS:
        await context.send_activity("Sorry, you're not on this bot's allowlist. Ask its owner to add you.")
        return

    files = [f for f in (state.temp.input_files or []) if f.filename]
    names = [a.name for a in (context.activity.attachments or []) if a.name]
    link = core.find_github_link(context.activity.text or "") if not files else None
    if link:
        import asyncio
        inbox = core.new_inbox()
        try:
            path = await asyncio.to_thread(core.download_github, link, inbox)
        except core.SourceError as e:
            core._rmtree(inbox)
            await context.send_activity(str(e))
            return
        await _queue(context, uid, path, link.label)
        return
    if not files and core.has_overleaf_link(context.activity.text or ""):
        await context.send_activity(core.OVERLEAF_HELP)
        return
    if not files:
        if names:  # e.g. a channel file stored in SharePoint that we can't download
            await context.send_activity(f"I couldn't download `{names[0]}`. "
                                        "Channel files need extra permissions; please send it to me in a 1:1 chat.")
        else:
            await context.send_activity(HELP)
        return
    papers = [f for f in files if not core.check_file(f.filename, len(f.content))]
    if not papers:
        await context.send_activity(core.check_file(files[0].filename, len(files[0].content)))
        return
    if len(papers) > 1:
        await context.send_activity("Please send one paper per message (zip several files together).")
        return

    paper = papers[0]
    inbox = core.new_inbox()
    path = inbox / Path(paper.filename).name
    path.write_bytes(paper.content)
    await _queue(context, uid, path, paper.filename)


async def _queue(context: TurnContext, uid: str, path: Path, label: str) -> None:
    reference = context.activity.get_conversation_reference()
    requester = context.activity.from_property

    async def reply(result: core.ReviewResult) -> None:
        async def send(ctx: TurnContext) -> None:
            status = "Review ready" if not result.is_error else f"Review incomplete ({result.subtype})"
            mention = f"<at>{requester.name}</at>"
            msg = MessageFactory.text(f"{mention} {status} for `{label}`.\n\n{result.text}")
            msg.entities = [{"type": "mention", "text": mention,
                             "mentioned": {"id": requester.id, "name": requester.name}}]
            await ctx.send_activity(msg)
        await ADAPTER.continue_conversation(APP_ID, reference.get_continuation_activity(), send)

    try:
        ahead = QUEUE.submit(core.Job(uid, path, reply))
    except core.AlreadyQueued:
        await context.send_activity("You already have a review in progress. I'll do one paper at a time.")
        return
    except core.QueueFull:
        await context.send_activity("The queue is full right now. Please try again later.")
        return
    where = "starting now" if ahead == 0 else f"{ahead} review(s) ahead of yours"
    await context.send_activity(f"Got `{label}`. Working on it ({where}); "
                                f"a full review takes a few minutes. {CONSENT_NOTE}")


async def messages(request: web.Request) -> web.Response:
    return await start_agent_process(request, request.app["agent_app"], request.app["adapter"])


async def _start_worker(app: web.Application) -> None:
    import asyncio
    core.sweep_work_root()
    app["worker"] = asyncio.create_task(QUEUE.worker())


def main() -> None:
    app = web.Application(middlewares=[jwt_authorization_middleware])
    app.router.add_post("/api/messages", messages)
    app["agent_configuration"] = CONNECTION_MANAGER.get_default_connection_configuration()
    app["agent_app"] = AGENT_APP
    app["adapter"] = ADAPTER
    app.on_startup.append(_start_worker)
    port = int(os.environ.get("PORT", 3978))
    if not APP_ID:
        print("No CLIENTID set: running unauthenticated, for the Agents Playground only.")
    web.run_app(app, host="localhost", port=port)


if __name__ == "__main__":
    main()
