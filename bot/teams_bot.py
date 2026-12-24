"""Microsoft Teams adapter (Microsoft 365 Agents SDK). Run: python bot/teams_bot.py

REQUIRES a work or school Microsoft 365 tenant that allows custom app upload
(developer access). Personal / free Teams cannot host custom bots. Without a
tenant you can still test locally with the Microsoft 365 Agents Playground.

Triggers: a 1:1 chat with the bot, or an @mention in a channel or group chat,
with the paper attached or a GitHub repo link pasted. The bot answers at once, runs
the review in the shared queue (bot/core.py), and posts the review later in the same
conversation. Channel files live in SharePoint; without Graph permissions the bot
can't open them and asks for the file in a 1:1 chat instead.

This file is only the adapter. What a message means, the first replies, and what is
remembered (per requester a link waiting on an invitation and the last review for a
re-review; per conversation the turns addressed to the bot and its replies, in memory
only) live in bot/teams_logic.py, which has no SDK import and is what the tests run.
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

from microsoft_agents.activity import load_configuration_from_env  # noqa: E402
from microsoft_agents.authentication.msal import MsalConnectionManager  # noqa: E402
from microsoft_agents.hosting.aiohttp import (CloudAdapter, jwt_authorization_middleware,  # noqa: E402
                                              start_agent_process)
from microsoft_agents.hosting.core import (AgentApplication, Authorization, MemoryStorage,  # noqa: E402
                                           MessageFactory, TurnContext, TurnState)
from microsoft_agents.hosting.core.app import AttachmentDownloader, M365AttachmentDownloader  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import teams_logic  # noqa: E402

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
HANDLER = teams_logic.Handler(QUEUE)   # reads TEAMS_ALLOWED_USER_IDS / TEAMS_OWNER_USER_IDS (Entra object IDs)
APP_ID = os.environ.get(_SC + "CLIENTID", "")


def _user_id(context: TurnContext) -> str:
    user = context.activity.from_property
    return getattr(user, "aad_object_id", None) or user.id


@AGENT_APP.activity("message")
async def on_message(context: TurnContext, state: TurnState) -> None:
    files = [f for f in (state.temp.input_files or []) if f.filename]
    names = [a.name for a in (context.activity.attachments or []) if a.name]
    reference = context.activity.get_conversation_reference()
    requester = context.activity.from_property
    bot = getattr(context.activity, "recipient", None)

    async def deliver(label: str, result: core.ReviewResult) -> None:
        async def send(ctx: TurnContext) -> None:
            mention = f"<at>{requester.name}</at>"
            msg = MessageFactory.text(teams_logic.result_message(mention, label, result))
            msg.entities = [{"type": "mention", "text": mention,
                             "mentioned": {"id": requester.id, "name": requester.name}}]
            await ctx.send_activity(msg)
        await ADAPTER.continue_conversation(APP_ID, reference.get_continuation_activity(), send)

    conversation = getattr(context.activity, "conversation", None)
    await HANDLER.handle(_user_id(context), context.activity.text, files, names,
                         context.send_activity, deliver, bot_name=getattr(bot, "name", None),
                         conversation_id=getattr(conversation, "id", None),
                         speaker=getattr(requester, "name", None), message_id=context.activity.id)


@AGENT_APP.activity("messageUpdate")
async def on_message_update(context: TurnContext, state: TurnState) -> None:
    """A message edited so that it now mentions the bot is handled as if it had just been sent.
    Not `AGENT_APP.message_update`: it looks for "event_type", and Teams sends "eventType"."""
    activity = context.activity
    if not teams_logic.is_edit(activity.channel_data):
        return
    bot_id = getattr(activity.recipient, "id", None)
    conversation = activity.conversation
    addressed = any(m.mentioned is not None and m.mentioned.id == bot_id for m in activity.get_mentions())
    if await HANDLER.takes_edit(activity.id, getattr(conversation, "id", None), addressed=addressed,
                                personal=getattr(conversation, "conversation_type", None) == "personal"):
        # The SDK takes the bot's own mention out of the text (by its ID) only for a new message.
        activity.text = context.remove_recipient_mention(activity)
        await on_message(context, state)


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
