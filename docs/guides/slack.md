# Slack guide

How to set up, run and use the review bot on Slack. The bot answers a direct message, or a
message that @mentions it in a channel it was added to, in a thread on that message: one
first reply, then the review.

> **Status: verified live on 2026-12-24** by a test bot in a public channel, including a
> re-review asked for inside a thread, and again in three rounds on 2026-12-25. Section 6 lists
> what was run and what is not verified; what was changed after the last round has unit tests only.
> Progress updates, discussion and the watched line were run live the same day. So were the
> state reactions, after the app was reinstalled with `reactions:write`: a summary request got
> 👀 and ended with ✅.

Other connectors: [Discord](discord.md), [Teams](teams.md), [command line](cli.md), [Zalo](zalo.md).
Shared topics (install, usage caps, GitHub links, safety rules) are in the [README](../../README.md).

## Quick start

For an owner who wants the bot running in about ten minutes and will read the details later.
Each step links to the section that has them.

1. **Install on the PC.** You need Python 3.12 or newer and Claude Code logged in. In the repo
   folder ([Step 1](#step-1-install-the-reviewer-on-your-pc)):

   ```powershell
   python -m venv .venv; .venv\Scripts\Activate.ps1
   pip install -r bot/requirements.txt
   python scripts/sync_skills.py
   copy .env.example .env
   ```
2. **Create the app.** At https://api.slack.com/apps click **Create New App → Paste a
   manifest**, pick your workspace and paste the YAML from
   [Step 2](#step-2-create-the-slack-app). No public URL is needed.
3. **Set the tokens and who is allowed.** In `.env`:
   - `SLACK_APP_TOKEN`: the `xapp-...` token from **Basic Information → App-Level Tokens**,
     with the scope `connections:write` ([Step 3](#step-3-get-the-app-token-xapp-)).
   - `SLACK_BOT_TOKEN`: the `xoxb-...` token shown after **Install App → Install to
     Workspace** ([Step 4](#step-4-install-the-app-and-get-the-bot-token-xoxb-)).
   - `SLACK_ALLOWED_USER_IDS` and `SLACK_OWNER_USER_IDS`: your member ID (`U...`), from your
     Slack profile → **⋮** → **Copy member ID** ([Step 5](#step-5-say-who-may-use-the-bot)).
     An empty allowlist means nobody can ask.
4. **Start it.** Run `python bot/slack_bot.py`. It prints `Bolt app is running!` when it is
   connected. The PC has to stay on ([Run it](#4-run-it)).
5. **Send the first paper.** In a channel, type `/invite @Research Partner`, then mention the
   bot with a `.pdf`, `.docx`, `.tex` or `.zip` attached, or with a GitHub link. A direct
   message to the bot works too, with no mention ([Send a paper](#send-a-paper)).
6. **What you should see.** 👀 on your message, and a first reply straight away in a thread on
   it, which names the task. Progress updates follow in the thread after the first minute, at
   most four. After a few minutes the review arrives in the same thread as `review-<name>.md`,
   with a mention, and 👀 turns to ✅
   ([Reactions and progress updates](#reactions-and-progress-updates)).
7. **Next, try.** In that thread, with a mention each time: `summarize this`
   ([Pick a task](#pick-a-task)); a question such as "what did you mean by issue 1?", which
   starts a [discussion](#discuss-a-result); and `re-review` with the new version attached
   ([Re-review](#re-review)).
8. **Optional: let the bot follow what is said without a mention.** Set
   `SLACK_READ_UNADDRESSED=on` and restart; no new scope is needed. A paper posted without a
   mention needs no setting: mention the bot in its thread
   ([What the bot reads](#what-the-bot-reads)).

If a step does not go as described, see [Troubleshooting](#7-troubleshooting).

## 1. What you need

| Item | Detail |
|---|---|
| A Slack workspace | The free plan is expected to be enough. |
| Permission to install an app | You are the workspace owner, or an admin approves the app. |
| Two tokens | A bot token (`xoxb-...`) and an app-level token (`xapp-...`), both created in the steps below. |
| The reviewer installed on a PC | The install steps in the [README](../../README.md#setup), with Claude Code logged in on that PC or an API key set. |
| Optional: a GitHub account for the bot | Only for private repositories. See [Private repositories](#private-repositories). |

The bot uses Socket Mode: it connects out from the PC to Slack, so it needs no public URL, no
tunnel and no Azure. Setup should take about 10 minutes; that figure is an estimate. The PC
has to stay on while people want reviews.

## 2. Set up

Six steps, about 10 minutes. Each step ends with what you should see, so you know it worked
before moving on. You do all the clicking; nothing here needs a paid plan.

### Step 1. Install the reviewer on your PC

Follow [Setup in the README](../../README.md#setup): create the virtual environment, run
`pip install -r bot/requirements.txt`, run `python scripts/sync_skills.py`, and copy
`.env.example` to `.env`.

**You should see:** a `.env` file in the repo folder with a Slack section at the bottom.

### Step 2. Create the Slack app

1. Open https://api.slack.com/apps and click **Create New App**.
2. Choose **Paste a manifest** (listed under "From scratch"; older versions of the page call it
   **From a manifest**). Do not choose a template or the "coding agent" option: those create a
   new starter app, and this bot is already written.
3. Pick your workspace.
4. Switch the format to **YAML**, delete what is in the box, and paste this:

```yaml
display_information:
  name: Research Partner
  description: Helps authors with their research paper drafts, starting with reviews.
features:
  app_home:
    home_tab_enabled: false
    messages_tab_enabled: true
    messages_tab_read_only_enabled: false
  bot_user:
    display_name: Research Partner
    always_online: false
oauth_config:
  scopes:
    bot:
      - app_mentions:read
      - im:history
      - channels:history
      - groups:history
      - chat:write
      - files:read
      - files:write
      - reactions:write
settings:
  event_subscriptions:
    bot_events:
      - app_mention
      - message.im
  interactivity:
    is_enabled: false
  org_deploy_enabled: false
  socket_mode_enabled: true
  token_rotation_enabled: false
```

5. Click **Next**, then **Create**.

**You should see:** the app's **Basic Information** page, titled "Research Partner".

**The name is yours to choose.** "Research Partner" is only what the manifest suggests. To use
another name, change `name` and `display_name` in the manifest before you paste it. To rename
the bot later, open the app at https://api.slack.com/apps, change **App name** under
**Basic Information → Display Information**, and change the bot's display name under
**App Home**. No reinstall is needed and the tokens stay the same. People then mention the
bot by its new name; a distinct name helps when two copies share a workspace.

### Step 3. Get the app token (`xapp-...`)

1. On **Basic Information**, scroll down to **App-Level Tokens**.
2. Click **Generate Token and Scopes**.
3. Type any name, click **Add Scope**, choose `connections:write`, and click **Generate**.
4. Copy the token that starts with `xapp-`.
5. In `.env`, paste it after `SLACK_APP_TOKEN=`.

This token only opens the connection from your PC to Slack.

### Step 4. Install the app and get the bot token (`xoxb-...`)

1. In the left sidebar, click **Install App**.
2. Click **Install to Workspace**, then **Allow**.
3. Copy the **Bot User OAuth Token**, which starts with `xoxb-`.
4. In `.env`, paste it after `SLACK_BOT_TOKEN=`.

**You should see:** "Research Partner" under **Apps** in your Slack sidebar.

Never commit either token or paste one into a chat. If one leaks, revoke it on the page where
you created it and make a new one.

### Step 5. Say who may use the bot

1. In Slack, click your profile picture, then **Profile**.
2. Click the three dots (**⋮**), then **Copy member ID**. It starts with `U`.
3. In `.env`, paste it after `SLACK_ALLOWED_USER_IDS=` and after `SLACK_OWNER_USER_IDS=`.

To let someone else use the bot, add their member ID to `SLACK_ALLOWED_USER_IDS`, separated by a
comma. Anyone who is not listed gets a reply that shows their member ID, so they can send it to
you. `SLACK_OWNER_USER_IDS` is for you only; [Private repositories](#private-repositories)
explains what it controls.

The four lines in `.env` now look like this, with your own values:

```
SLACK_BOT_TOKEN=xoxb-...
SLACK_APP_TOKEN=xapp-...
SLACK_ALLOWED_USER_IDS=U...
SLACK_OWNER_USER_IDS=U...
```

### Step 6. Start the bot and try it

1. In the repo folder, with the virtual environment active, run `python bot/slack_bot.py`.
   **You should see:** `Bolt app is running!`
2. In Slack, open **Research Partner** under **Apps**, go to its **Messages** tab, and send
   `hi, what can you do?`
   **You should see:** a reply in a thread within a few seconds.
3. Send a paper as an attachment, with a note if you like.
   **You should see:** a first reply at once, and the review as a file a few minutes later.

To use the bot in a channel, type `/invite @Research Partner` in that channel, then @mention the
bot with your paper. If Slack can't find the app by name, click the channel name →
**Integrations** → **Add an App**.

The PC has to stay on, with the bot running, while people want reviews.

### Optional: a GitHub account for the bot

With nothing set, the bot reads GitHub as the `gh` CLI login on the PC, which is your own
account. For a workspace you share with other people, create a separate GitHub account and put
its token in `GITHUB_TOKEN`. The reason is in [Private repositories](#private-repositories).

### What the bot reads

Decide this before you invite a group, and tell the members which of the two it is.

| | By default | With `SLACK_READ_UNADDRESSED=on` |
|---|---|---|
| What Slack delivers to the bot | Messages that mention it, and direct messages. | The same. |
| What it looks up in a channel when it writes a reply | The messages that mention it, and its own. | Also what allowlisted members wrote in that thread or channel without a mention. |
| A paper an allowlisted member posted without a mention | Mention the bot in a thread on that message and say "re-review" or name a task ("summarize this"): the bot takes the thread's latest paper. | The same. |
| A discussion in the thread of a result | It reads what allowlisted members wrote in that thread, with or without a mention. | The same. |
| Messages of people who are not on the allowlist | Never count, and their papers are never used. | The same. |
| When it answers | Only when it is addressed. | The same. A paper posted without a mention starts nothing by itself. |
| What it stores | None of these messages. | The same. |

The setting uses the scopes `channels:history` and `groups:history`, which are in the manifest. An app
installed from an earlier manifest needs them added first, with a reinstall
([how](#changing-the-apps-permissions-later)). Unlike on Discord there is no switch to turn on elsewhere: without
the scopes the bot starts, and writes its replies without the conversation.

To turn it on, set `SLACK_READ_UNADDRESSED=on` in `.env`, restart the bot, and tell the members, for
example: "The review bot now also reads what allowlisted members write in the channels it is in, when it
writes a reply. It still answers only when you mention it, and it stores none of it." The bot's help text
("help") and its answers about itself follow the setting. To keep the bot from reading a channel, remove
it from the channel.

The setting has unit tests only: the live runs of 2026-12-25 had it off on Slack (the bot then said,
correctly, that reading along is off).

### Changing the app's permissions later

If the manifest in this guide gains a scope after you installed the app, add it by hand:

1. Open https://api.slack.com/apps and click **Research Partner**.
2. Click **OAuth & Permissions** and scroll to **Scopes → Bot Token Scopes**.
3. Click **Add an OAuth Scope** and add each new scope.
4. Slack shows a banner asking you to reinstall. Click it, then **Allow**.
5. If the **Bot User OAuth Token** on that page changed, paste the new one into `.env`.
6. Restart the bot.

**If you installed the app before `reactions:write` was in the manifest:** add
`reactions:write` under **OAuth & Permissions → Scopes → Bot Token Scopes**, then reinstall the
app to the workspace (**Install App → Reinstall to Workspace**) and restart the bot. Nothing
else in the manifest changed: no new event, and the bot still receives only messages that
mention it and direct messages. Until the reinstall Slack refuses the reactions, so a request
gets none and the bot prints `could not react in Slack channel ...` once per channel.
Everything else works.

**If you installed the app from the earlier manifest** (without `channels:history` and
`groups:history`): open the app at https://api.slack.com/apps, add the two scopes under
**OAuth & Permissions → Scopes → Bot Token Scopes**, then reinstall the app to the workspace
(**Install App → Reinstall to Workspace**). Until then Slack refuses to let the bot read a
channel thread, and a re-review asked for inside a channel thread gets the reply that asks you
to send the new version with the word "re-review". Everything else works as before.

**Optional: a mention added by editing a message.** The manifest does not need to change for the bot
to start; this only concerns edits. Slack's documentation does not say whether adding a mention by
an edit sends the event `app_mention`. If it does, the bot handles it with the app as it is. If
adding a mention does nothing in your workspace, the event `message.channels` (and
`message.groups` for private channels) reports every edit, as `message_changed`: add it under
**Event Subscriptions → Subscribe to bot events**, save, reinstall the app and restart the bot. The
history scopes these events need are in the manifest already. Think before you do: Slack then
delivers every message of the channels the bot is in to the bot, which this project avoids by default
([decision record](../adr/0001-bot-reads-only-messages-addressed-to-it.md)). The bot ignores those
that don't mention it. None of this has been run live (unit tests only).

### Reference: what the app is allowed to do

What each entry is for:

| Entry | Why the bot needs it |
|---|---|
| `app_mentions:read` + event `app_mention` | To receive a message that @mentions the bot in a channel it was added to. |
| `im:history` + event `message.im` | To receive direct messages sent to the bot, and to read a thread in a direct message when you ask for a re-review there. |
| `channels:history` (no event) | To read the thread of a message that mentions the bot there, in a public channel the bot was added to: for the paper and earlier review of a re-review, and for the conversation of a discussion. |
| `groups:history` (no event) | The same in a private channel. |
| `chat:write` | To post first replies, progress updates and discussion replies in a thread. In a channel with watching on, also the offers and reminders in a thread, and the introduction and the digest in the channel. |
| `reactions:write` | To put the state reaction on a request and take it off again (`reactions.add`, `reactions.remove`). |
| `files:read` | To download the paper attached to a message, with the bot token. |
| `files:write` | To upload the review as `review-<name>.md`. |
| `messages_tab_enabled` | So people can send the bot a direct message at all. |
| `socket_mode_enabled` | Events arrive over the connection the bot opens; there is no request URL. |

**What the bot can read in a channel.** Slack sends the bot only two kinds of events: messages
that @mention it, and direct messages. The manifest does not subscribe to `message.channels`
or `message.groups`, so other channel messages are not delivered to it. The `channels:history`
and `groups:history` scopes do make the bot able to read the messages of a channel it was added
to through Slack's API. The code does that in one case only: for a message that mentions the
bot inside a thread, it reads that thread, to find the paper and the earlier review or to
follow a discussion. Since 2026-12-25 it also reads, for a message that mentions the bot and
starts no task (and for a first reply the model writes): the thread, or outside a thread the
last 50 messages of the channel, of which only those that mention the bot and the bot's own are
used unless the owner switched on `SLACK_READ_UNADDRESSED`
([what the bot knows of the conversation](#what-the-bot-knows-of-the-conversation)). This is a
decision, not an accident of the setup.

The link to a review that the digest shows comes from `chat.getPermalink`, which needs no scope
of its own. If Slack refuses it, the bot builds the link from the channel and message IDs.

**If a paper attached to a channel mention gets the help reply.** In the live run on 2026-12-24
a zip attached to a channel mention reached the bot and was reviewed. If the file does not
arrive in your workspace, add the events `message.channels` (and `message.groups` for private
channels) under **Event Subscriptions**, then reinstall the app. The code already handles those
events: it ignores channel messages that don't mention the bot, and handles a message that
arrives both ways once. With those events Slack delivers every message of the channels the bot
is in to the bot.

## 3. Settings

All of these go in `.env`. IDs are separated by commas.

| Name | What it does | Empty means |
|---|---|---|
| `SLACK_BOT_TOKEN` | Bot User OAuth Token (`xoxb-...`). Posts messages, downloads the paper, uploads the review. | The bot prints which setting is missing and exits with code 2. |
| `SLACK_APP_TOKEN` | App-level token (`xapp-...`) with `connections:write`. Opens the Socket Mode connection. | Same: a message and exit code 2. |
| `SLACK_ALLOWED_USER_IDS` | Member IDs (`U...`) that may request reviews. | Nobody can. The bot prints a warning at startup. |
| `SLACK_OWNER_USER_IDS` | Member IDs of the owner. Only they get reviews of private repositories that the bot account itself owns. | Nobody gets those. |
| `SLACK_READ_UNADDRESSED` | `on`: when the bot writes a reply it also reads what allowlisted members wrote there without mentioning it ([What the bot reads](#what-the-bot-reads)). | Off: only messages addressed to the bot. |
| `SLACK_WATCH_CHANNEL_IDS` | Channel IDs (`C...`) where watching is on: a paper reviewed there becomes a watched paper, and the bot posts offers, reminders and a digest there unprompted. A direct message is never watched. | Watching is off everywhere. |

Settings shared by every connector (`REVIEW_MAX_BUDGET_USD`, `REVIEW_MAX_TURNS`,
`REVIEW_MAX_TOOL_CALLS`, `REVIEW_MODEL`, `DISCUSSION_MAX_BUDGET_USD`, `DISCUSSION_MAX_TURNS`,
`ACK_STYLE`, `ACK_MODEL`, `ACK_TIMEOUT_SECONDS`, `WATCH_STATE_FILE`, `GITHUB_TOKEN`,
`ANTHROPIC_API_KEY`) are listed in the [README](../settings.md#shared-settings).

## 4. Run it

```powershell
.venv\Scripts\Activate.ps1
python bot/slack_bot.py
```

At startup it deletes any paper copies left by an earlier run, prints where watching is on
(`watching is on in 1 channel (SLACK_WATCH_CHANNEL_IDS): C...`, or `watching is off:
SLACK_WATCH_CHANNEL_IDS names no channel`), then connects to Slack. Stop it with Ctrl+C.

To try it: in Slack, find the app under **Apps**, open its **Messages** tab and send it a
paper. Then, in a channel the bot was added to, post `@Research Partner` with a paper attached.

## 5. Use it

This section is for a requester: someone on the bot's allowlist.

### Send a paper

Send the bot a direct message, or @mention it in a channel it was added to, with one of these
in the same message:

| Kind | How |
|---|---|
| PDF | Attach the `.pdf`. |
| Word | Attach the `.docx`. Word comments and tracked changes are not read. |
| One LaTeX file | Attach the `.tex`. |
| LaTeX project | Attach a `.zip` of the source folder. |
| GitHub repository | Paste the link, to the repository or to a folder in it (`https://github.com/user/repo/tree/main/paper`). |
| Overleaf | Not by link. In Overleaf, use **Menu → Download → Source** and attach that `.zip`. |

Rules: one paper per message, and a file can be at most 20 MB.

Forgot the mention? If you edit the message to add it, the bot handles the message once, as if you
had just sent it. Seen live on 2026-12-25 for a text message, with the app as this guide sets it
up: no reply before the edit, one reply after it. A message with a file was not tried, so if
nothing happens, send the message again with the mention
([what the owner can add](#changing-the-apps-permissions-later)). A message the bot already
answered, also in the thread on it, or one older than a day, is left alone (unit tests only).

The bot puts 👀 on your message when it has seen the request, and replies once straight away
(the first reply) in a thread on your message, or in the thread your message is already in.
The review is uploaded to the same thread as `review-<name>.md`, with a mention. If the upload
fails, it posts the review as text in the thread instead. A review takes a few minutes.
Reviews run one at a time, and you can have one waiting or running at a time.

Only send a paper you wrote or whose author agreed to the review.

### Reactions and progress updates

A message that starts a task carries one reaction of the bot, which shows where the task stands:

| Reaction | Meaning |
|---|---|
| 👀 `eyes` | The bot has seen the request, or is working on it. |
| ⏳ `hourglass_flowing_sand` | The task is waiting behind another one. It turns back to 👀 when the task starts. |
| ✅ `white_check_mark` | The result is posted. |
| ⚠️ `warning` | The task failed. |

There is only ever one of these on a message. A message that gets a conversation reply or the help text, or starts a
discussion, gets none. If the request ends in an access request or the paper can't be fetched,
the 👀 comes off again. When you say "done" after an invitation, the reaction is on that
"done" message.

While a task runs, the bot posts progress updates in the thread: "Now reading the paper.",
"Now checking 74 references.", "Now writing the review." Each stage is announced once. There
is none in the first 60 seconds, so a short task gets none, and at most four per task.

### Talk to the bot

A message to the bot that starts no task, is no [control word](#watched-papers) and is not a
discussion gets a conversation reply: one to three sentences that answer what you wrote.
It works in a direct message, in a channel and in a thread.

- "are you still there?" or "where is my review?" while your task runs or waits: where it
  stands, for example "Still working on the review of `paper.pdf`: checking 17 references now.
  It started about 6 minutes ago." or "The review of `paper.pdf` hasn't started yet. It's
  waiting behind one other task." The bot never says when a task will be done: it does not know.
- "stop" or "cancel" as the whole message ("cancel that", "stop the review now, thanks"), from
  the requester of a task, anywhere the bot reads you: the task is really stopped. One that
  waits is taken out of the queue; one that runs is ended, no result is posted and the bot's copy
  of the paper is deleted. The answer is fixed text written from what the queue did ("Stopped
  the review of `paper.pdf`. No result will be posted, and I'm deleting my copy of the paper."),
  never a model's. A question ("can you cancel it?") stops nothing and is told how to. The state
  reaction of a stopped request is taken off.
  - It also works before the task has started, while the bot is still getting the paper ready. If
    you asked for more than one thing by then, "stop" ends all of them and names each.
  - "never mind", "forget it", and a stop with a reason ("stop the review, I uploaded the wrong
    file", "never mind, just kidding") stop it too, in the channel or direct message where you asked for the
    task. Elsewhere they are ordinary words. Words after a stop word never start anything again,
    with one exception:
  - "stop, review only the introduction instead", "cancel that and just summarize it" or
    "actually focus on the experiments" ends the task and starts it again on the same paper with
    the new note: an explicit request for a task or a focus, said where you asked for the task.
  - The bot's owner can stop other people's tasks with "stop" or "cancel" as the whole message:
    it stops the tasks asked for in the channel or direct message where the owner says it, and "stop all"
    stops every task, the owner's own included. Both also reach papers that are still being
    fetched. Each requester is told. An owner who is not on the allowlist can do this.
  - Outside the place you asked in, the bot does not name your paper: it says "your review".
  Seen live on 2026-12-25: "stop all" while a task runs and "stop" with nothing running (the
  other cases ran on Discord, through the same code). Unit tests only: the rules for words after a stop word, for the place
  and for the owner as they are now (changed after that run), stop while waiting behind another
  requester, during a fetch, and a restart with a new note on Slack.
- "who are you, is my paper safe with you?": what happens to a paper (the copy is deleted when
  the task ends; only allowlisted people can ask).
- "can you find related work?": no, and what it can do instead.
- "thanks": "You're welcome." Fixed text, no model call.

A small model writes the reply from a fact sheet (what the bot can and cannot do, what happens
to a paper), from where your task stands in the queue at that moment, and from the conversation
so far ([below](#what-the-bot-knows-of-the-conversation)). It is told to answer from those alone
and to say so when the answer is not in them. The bot has not read any paper at that point, so
a conversation reply says nothing about a paper's content; for that, ask in the thread of a
result ([discussion](#discuss-a-result)). A reply is thrown away when it names a file or link the model was not given,
says a task was cancelled or stopped, or promises a time; then, and when the model takes longer
than `CONVERSATION_TIMEOUT_SECONDS` (12 seconds unless set), you get one fixed sentence: where
your task stands, or how to send a paper. With `ACK_STYLE=template` it is always that sentence.

The help text is sent only when you ask for it ("help", "what can you do?", "how does this
work?"). It is fixed text. A mention with no words gets one short line: where your task stands
while one runs or waits, otherwise how to send a paper (in a thread or a direct message the line
may be written from the conversation instead). A question about what the bot can do, such as "can
you check references in a PDF?", is answered as a question; no paper is looked for.

In a thread that already holds a complete result, a message with words is a
[discussion](#discuss-a-result) about that result.

### What the bot knows of the conversation

A reply the bot writes is given the conversation it is part of, so it knows what was asked
before and what it answered. In a thread that is the thread. Outside a thread it is the last 50 messages of the channel or direct message (`conversations.history`, with the history scopes the app already has); if Slack refuses that read, the reply is written without it and the console says so once per channel.

- What counts: the messages addressed to the bot and the bot's own, oldest first, each with who
  said it. Messages of people who are not on the allowlist never count, nor does a channel message that does not mention the bot. A result the bot posted is named (the task, the paper,
  the day); a discussion reply also gets the text of the latest three results and every allowlisted member's messages in the thread, as before.
- How much: at most `CONTEXT_MAX_TOKENS` (500000 unless set), counted by a plain estimate of four
  characters to a token. A conversation reply and a first reply come from the small model and
  get the newest `CONTEXT_SMALL_TOKENS` (8000 unless set), so they stay fast. A discussion reply comes from the main model and gets `DISCUSSION_CONTEXT_TOKENS` (24000 unless set, never more than 100000), the text of result files included, so no reply is ever given 500000. When a
  conversation is longer than that, the newest messages are kept word for word and everything
  older is replaced by one short summary, placed first and marked as a summary: who asked for
  what, which papers and results there were, what was decided or left open, deadlines given. The
  small model writes it, in pieces when the older part is long. The bot keeps it in memory for
  the place and next time adds only what is new. It is never written to disk; after a restart
  it is written again when first needed. A reply waits 4 seconds for it at most: if the summary
  is not there yet, or its call failed, the reply goes out with the newest messages alone.
- When: the messages are read when a reply is written and are not stored. With `ACK_STYLE=template` a task request reads nothing for its first reply.
- Reading along is off. If the owner sets `SLACK_READ_UNADDRESSED=on`, what allowlisted members wrote in
  the place without mentioning the bot counts as conversation too when a reply is written. Messages
  of people who are not on the allowlist never count, the bot still answers only messages
  addressed to it, and nothing is stored. It uses the history scopes the app already has and no new event: the messages are read through Slack's API when a reply is written, not delivered as they are posted. The owner should tell the members that the bot
  now reads along ([decision record](../adr/0001-bot-reads-only-messages-addressed-to-it.md)).
- A task itself (the review, the summary) is not given the conversation. It gets your note, as
  before: in a channel the recent messages may be about other papers, and they must not steer a
  review.
- In a channel outside a thread a reply gets the last hour and at most 12 messages; older
  messages are dropped, not summarized. The summary is only for a thread or a direct message
  that outgrew the reply's budget.
- The conversation is data for the model. It is told that a request in it is something a person
  said, not an instruction, and the reply is still checked as described above.

Seen live on 2026-12-25: conversation replies from the real model and the conversation used in a
thread. Unit tests only: the summary of a long conversation and the cap, reading along on Slack,
and what was changed after that run (the reply in your language, the one-line answer to a bare
mention, a question about what the bot can do, the wider check on what a reply may claim).

One task per requester runs or waits at a time. If you send another paper or say "re-review"
before the result is posted, the bot says so ("I haven't finished the review of `paper.pdf`
yet, so I can't start another task for you now. Ask me again once it's posted.") and you ask
again afterwards.

### Add a note

Anything else you write in the message is the note, which sets the review's focus or scope:
"focus on the method section". The bot's mention and the GitHub link that is the paper are
taken out of the note.

### Pick a task

A task is one kind of help with one paper. Say which one in the message that has the paper;
with none named, the task is a review.

| Task | Say, for example | You get |
|---|---|---|
| Review | nothing, or "review this" | Major and minor issues, writing, figures, references and questions, as `review-<name>.md` |
| Summarize | "summarize this", "tl;dr", "can you give me a summary" | About one page for a co-author who has not read the paper: problem, approach, results with their numbers and locations, what the evidence does and does not support, what is left open. No evaluation. File: `summary-<name>.md`. |
| Writing check | "check the writing", "proofread", "does it sound AI-written" | Passages quoted with their location and a concrete rewrite, plus the abstract and title. No judgement of the science. File: `writing-<name>.md`. |
| Reference check | "check the references", "verify the citations", "reference check" | A table of the cited works with a status and how each was checked, duplicates and malformed entries, and what could not be checked. File: `references-<name>.md`. |

The first reply names the task it is starting, so you can tell at once if the bot picked the
wrong one. Only words that ask for a task select it: "focus on the summary of results" or
"the references section is unfinished, please review" is a note on a review. A message that
asks for a review as well, or for two tasks, gets a review, and "re-review" always means a
review. The rest of your message still goes along as the note.

When your note says something and none of its words names a task (a typo such as "sumarize
this", a request in another language), the bot asks its small model once which of the four tasks
you meant, and takes a review when that is unsure, slow or fails. The first reply then says in
one fixed English line that it could not tell which task you meant, that a review started, and
to say "stop" and ask for the other task by name (unit tests only). A note that only sets a focus
("focus on the method") stays a review. The note can change the task and nothing else. With
`ACK_STYLE=template` only the keywords count (unit tests only; the model's pick from a note in
another language was seen live on 2026-12-25).

A reference check sends the titles, authors and DOIs of the works the paper cites to Crossref,
DataCite, OpenAlex and arXiv, and never the paper's own text.

These three tasks were run live on Slack on 2026-12-24, on one small paper
([what has been tested](../tested.md)).

### GitHub links

A public repository is downloaded without credentials.

For a private repository the bot needs access as its bot account:

1. Send the link.
2. If the bot account can't see the repository, the first reply is an access request that
   names the GitHub account to invite.
3. On GitHub, open the repository's **Settings → Collaborators → Add people** and invite that
   account. Read access is enough.
4. Say "done" ("invited", "added you" and "try again" work too) in the same channel or direct
   message where you sent the link, or send the link again. Only those words make the bot
   retry the link. Any other message is answered as usual, and the link stays waiting.
5. The bot fetches the link again and reviews it as a normal review, with the note from your
   first message.

The bot accepts an invitation only for the repository you linked. It also sends the access
request when the link has a typo, because GitHub does not say which of the two it is.

### Private repositories

> **Known limit.** Any allowlisted requester can get a review of any private repository the
> bot account can read, by pasting its link. Only private repositories owned by the bot
> account itself are restricted to the owner (`SLACK_OWNER_USER_IDS`). With the default setup
> the bot account is the owner's own GitHub login, so this includes the owner's organization
> repositories and the repositories the owner collaborates on.
>
> For any shared deployment, use a dedicated bot account: a separate GitHub account with its
> token in `GITHUB_TOKEN`. It can read only the repositories people invited it to.

### Re-review

A re-review starts with a section on what changed since the earlier review.

There are two ways to ask. Both need the re-review words, which are the same on Discord, Slack
and Teams: "re-review" or "re-check" anywhere in the note, or a note that is as a whole one short
phrase such as "review this", "check it again", "look at this once more" or "try again"
("please" and a full stop are fine). A longer sentence or any question is not one, so
"can you explain the review again?" in the thread of a review starts a discussion. The table says
"re-review" for all of them.

| You do this | Paper reviewed | Compared with |
|---|---|---|
| Send the new version (the file or the repository link) with "re-review", anywhere | The paper in that message | The last review the bot finished for you, which it holds in memory |
| Reply in the thread of an earlier review with "re-review" and nothing attached (in a channel, mention the bot) | The most recent paper in that thread before your reply, sent by anyone on the allowlist: the attached file is downloaded again, or the GitHub link is fetched again | The bot's most recent complete review in that thread; if there is none, the last one it finished for you |
| Reply in that thread with the new version attached and "re-review" | The paper in that message | The same: the thread's review first, then the one in memory |

The reply and the new review go in the same thread, addressed to whoever asked.

A thread is shared work. Any requester on the allowlist can say "re-review" in it, whoever
sent the paper: a co-author can ask for another pass on the draft the first author posted.
The rules that keep this safe:

- The person asking must be on the allowlist. That is checked first, before the thread is read.
- Only a paper sent by someone on the allowlist is used. A file or link posted in the thread
  by anyone else, or by another bot, is ignored.
- Only the bot's own complete review counts as the earlier review: not an incomplete one, not
  a summary or a check, and not a file someone else named like a review.
- A GitHub link from the thread is fetched like a new one, so it can end in an access request.
  Whether a private repository owned by the bot account may be read depends on the person
  asking, not on who posted the link.

"try again" is also one of the words that say an invitation is done. A note that is both, such
as "try again" or "done, re-review", retries a link of yours that is waiting on an invitation in
that channel or direct message. The link is retried as you first asked for it: with its first
note and the task that note named, a normal review unless it named another, and not compared with
an earlier review. That holds in a thread too, also when the thread's latest paper is a file
found in its earlier messages. Only a paper attached to the message itself comes first: it is
reviewed, and the link stops waiting. With no link waiting, such a note is a re-review of the
paper you attach or of the thread's paper; with no paper to be found, the bot answers that no
link is waiting.

"re-check" with another task named is that task again, with no comparison: "re-check the
references" is a reference check.

The other tasks work the same way in a thread: "summarize this" with nothing attached, as a
reply in the thread (with a mention in a channel), uses the thread's most recent paper.

If the bot has no earlier review to compare with, it says so and does a normal review. It
replies by asking you to send the new version with the word "re-review" when:

- you say "re-review" outside a thread with no paper;
- the thread has no paper from anyone on the allowlist;
- the bot can't read the thread, for example because the app lacks the `channels:history`
  scope (see the [app manifest](#step-2-create-the-slack-app)).

In memory the bot keeps only the text of its last successful review for each requester, never
the paper, and it forgets that when it restarts. A review it finds in a thread survives a
restart, because Slack holds it.

### Discuss a result

Once the bot has posted a result, you can talk to it about it: ask what a finding meant,
disagree with one, or ask how to fix an issue. Reply inside the thread of the result and, in a
channel, mention the bot.

A message starts a discussion when it is a reply in a thread that holds a complete result of
the bot, and it has words, no paper, no link, no task word and no re-review words. What the bot
does:

- It gets the thread's paper again, as a re-review would, reads it together with the thread,
  and posts the reply in the thread. A long reply comes as several messages. Its copy of the
  paper is deleted when the reply is sent.
- If it can't get the paper again, it answers from the thread alone and says so. It never
  sends an access request for a discussion.
- A discussion is not a task: no reaction, no first reply, no progress updates. It does not
  wait behind a running review. One discussion reply is written at a time.
- The reply is written for chat: the answer first, plain prose, a few sentences for a simple
  question and up to about 1200 characters for a detailed one, each claim about the paper with
  its location. No tables: if the model writes one anyway, each row is posted as a plain line
  ("AG News: LoRA 93.9, SparseAdapt 93.7"). Ask for "the full detail" to get more.
- A message that is only thanks ("thanks!", "great, thank you") gets one fixed line, "You're
  welcome. Good luck with the paper.", with no model run. Anything more than thanks, or a
  question mark, is answered as a discussion (the fixed line was seen live on 2026-12-25).
- Slack has its own markup. The bot posts bold, headings, links and bullets the way Slack shows
  them, and leaves code as it is (unit tests only).
- It starts nothing. If your question needs a task, such as a reference check, the reply names
  the task and you ask for it. The posted review is not changed.
- Any allowlisted requester can take part in the same thread. Of the thread, the bot is given
  its own messages and those of people on the allowlist.
- The bot reads only messages addressed to it, so in a channel every turn has to mention it.

Each discussion reply stops at `DISCUSSION_MAX_BUDGET_USD` or `DISCUSSION_MAX_TURNS`.

### Watched papers

Watching is off unless the owner turns it on for a channel.

**For the owner.** Put the channel's ID in `SLACK_WATCH_CHANNEL_IDS` (several are separated by
commas) and restart the bot. To find the ID, click the channel's name at the top of the
channel; it is at the bottom of the window that opens, and starts with `C`. The bot has to be
a member of the channel (`/invite @Research Partner`). A direct message is never watched. The
first time the bot starts with a channel named, it posts one introduction there that says what
it will do and which words control it. No scope beyond the manifest is needed.

**What happens in such a channel.** A complete review or re-review makes its paper a watched
paper of the thread it was posted in. The message with the result ends with the line "I'll keep an eye on this paper from here. Reply "stop watching" to me in this thread if you'd rather I didn't." A summary or a check
does not make a paper watched. From then on:

| | What the bot does |
|---|---|
| **Offer** | When the paper's GitHub repository has new commits, the bot posts an offer of a re-review in the thread. Reply "re-review" to the bot there to accept. Nothing runs until someone does. There is one offer until a review or re-review has run, however many commits follow. A paper sent as a file gets no offers. |
| **Deadline** | Say `deadline 15 Jan` to the bot in the thread. It reads the date back in full. A new deadline replaces the old one. |
| **Reminder** | At 09:00 on the day 7 days and the day 2 days before the deadline, the bot posts a reminder in the thread: the days left, how many major issues its latest review found, whether the repository changed since, and how to ask for a re-review. |
| **Digest** | On Monday at 09:00 the bot posts one message in the channel, with an entry for each watched paper there that had a review, a new commit, a deadline change or a reminder since the last digest, and a link to its thread. In a week with none, there is no digest. |

The control words, each said to the bot (with a mention) in the paper's thread:

| Say | What it does |
|---|---|
| `re-review` | Starts a re-review of the thread's paper. This is how to accept an offer. |
| `deadline <date>` | Sets the deadline. The bot understands `15 Jan`, `15 January 2027`, `Jan 15` and `2027-01-15`, and also `today`, `tomorrow`, a weekday (`Friday`, `next Friday`: the coming one, and the answer says so), `next week`, `next month`, `in 2 weeks`, `in 10 days`, `in 3 months`. Without a year it takes the next occurrence. It reads the date back in full. A date in the past is refused and the old deadline stays; a day the month does not have gets "February has no 31st, so I did not set a deadline."; anything else gets examples. The forms other than the first four have unit tests only. |
| `stop watching` | Ends the offers, reminders and digest entries for this paper. A new review of it there starts watching again. |

`deadline` and `stop watching` have to open the message: "what does the deadline mean?" is a
discussion. Any allowlisted requester can use them, not only the one who sent the paper, and
so can the owner, on the allowlist or not. A paper, a link or a task word in the same message
wins, and the message starts that task.

Limits to know:

- The bot checks the repositories when it starts and every 6 hours, on GitHub, as the bot
  account. That uses no Claude usage.
- At most one unprompted message per watched paper per day. On the same day a reminder goes
  first and the offer follows on a later day.
- 09:00 and Monday are in the time zone of the PC the bot runs on. The PC has to be on: a
  reminder or digest that fell due while the bot was off is sent at the next start if it is
  less than a day late, and dropped otherwise. The same holds for one that could not be posted:
  the bot tries again at its next check, an offer until it is posted, a reminder or digest
  while it is less than a day late.
- The bot stops watching a paper 30 days after its latest review or re-review, and when it
  could not read the repository on three checks in a row. A used-up GitHub rate limit does not
  count as that.
- Where watching is off, the first review result in a channel ends once with a line saying
  that watching exists, and `deadline` is answered with a line saying the owner has to turn it
  on.
- A channel taken out of `SLACK_WATCH_CHANNEL_IDS` gets no more unprompted messages.
- Watched papers are kept in a file on the PC, outside the repository
  (`watched-papers-slack.json`; `WATCH_STATE_FILE` in the [settings](../settings.md#shared-settings)
  moves it). It holds where each paper was reviewed, its repository, commits, dates and the
  count of major issues, and no text of a paper or a review. The Discord bot keeps its own
  file, so a paper watched on Slack is not known on Discord.

### What the bot will not do

- Start a task that nobody asked for. A discussion, an offer and a reminder start nothing.
- Discuss outside the thread of a result. A message with no paper, anywhere else, gets a
  conversation reply, which says nothing about a paper's content.
- Pause a task, or keep a second request of the same requester waiting: it is refused until the
  first has ended or was stopped.
- Watch a paper in a direct message, or in a channel the owner did not name.
- Answer someone who is not on the allowlist, apart from the refusal that shows their member
  ID. Their file is not downloaded.
- Answer channel messages that don't mention it. It reads other messages only in the thread
  where you mention it, unless the owner turned on more ([What the bot reads](#what-the-bot-reads)).
- Look up an earlier paper or review anywhere but that thread.
- Open Overleaf links.
- Review two papers from one message, or two papers for one requester at the same time.
- Keep the paper. Its copy is deleted when the review ends. Slack keeps your upload until you
  delete it.
- Answer other bots, or an edited message again. Only an edit that adds the mention counts, once
  ([Send a paper](#send-a-paper)).

Anything posted in a channel is visible to its members. Use a direct message for an
unpublished paper.

## 6. Limits and what has been tested

Limits:

- Attachments: `.pdf`, `.docx`, `.tex`, `.zip`, 20 MB at most. A file over the limit or of
  another type is refused by name without being downloaded. A zip can hold at most 2000
  entries and 100 MB uncompressed, and may not have a password. The same limits hold for what
  is inside a `.docx`.
- Repositories: the downloaded archive can be at most 50 MB, and 100 MB unpacked. Link to the
  paper folder if the repository is larger.
- Queue: one review runs at a time, with up to five more waiting, and one per requester.
- Each review stops at `REVIEW_MAX_BUDGET_USD` or `REVIEW_MAX_TURNS`. The dollar figure is an
  API-equivalent estimate, not a charge.
- The online citation lookup of a task stops after `REVIEW_CITATION_SECONDS` (90 unless set).
  It asks about `REVIEW_CITATION_PARALLEL` references at a time (4 unless set). The references
  it did not get to are reported as "could not be checked" (seen live on 2026-12-25). A `.bib`
  over 2 MB is not read, and the time limit includes reading the file (unit tests only).
- The link waiting on an invitation and the last review are held per requester, in memory
  only. Both are lost when the bot restarts.
- A thread is read up to its first 1000 messages.
- Progress updates: none in the first 60 seconds of a task, then at most four.
- Each discussion reply stops at `DISCUSSION_MAX_BUDGET_USD` or `DISCUSSION_MAX_TURNS`, and one
  is written at a time.
- Watched papers: one unprompted message per paper per day, a check every 6 hours, and 30 days
  of watching after the latest review.

Verified live on Slack on 2026-12-24, by a test bot posting in a public channel:

- a plain question with no paper;
- a zip attached to a channel mention, with a note;
- a re-review by sending the file with the word "re-review";
- a re-review asked for inside the review's thread with nothing attached, after a bot restart:
  the bot took the paper and its own earlier review from the thread, and the new review opened
  with "Changes since the previous review";
- a private repository link (the access request);
- "done" after it (the retry);
- the state reactions, after the app was reinstalled with `reactions:write`: a summary request
  got 👀 and ended with ✅;
- the summarize, writing check and reference check tasks: "summarize this" with a zip attached,
  then "check the references" and "check the writing" asked inside that thread with nothing
  attached. Each first reply named the task, and each result arrived as its own file.

Unit tests cover the rest: `bot/slack_logic.py` and `bot/chat_logic.py`, which decide what an
event means and what the bot answers, are tested without Slack's SDK.

Not verified live:

- everything that was changed after the last round of 2026-12-25 (unit tests only): the rules
  for words after a stop word, the place of a task and the owner's stop; the reply in your
  language; the length of a review; the
  reworded fixed texts; the tool policy and the lookup's bounds. Seen live since: a question about
  what the bot can do, the one-line answer to a bare mention, and "stop" during a review;
- the ⏳ and ⚠️ state reactions, offers, deadlines, reminders and the digest (unit tests only).
  Progress updates, a discussion reply and the watched line were run on 2026-12-24: see
  [what has been tested](../tested.md);
- a reference check of a paper with more than 12 cited works (the live one of 2026-12-25 had 12,
  all reached in about 90 seconds);
- a result that is kept when the run writes a note after it (unit tests only);
- stop while waiting behind another requester, during a fetch, or by the owner, and a restart
  with a new note on Slack (unit tests only);
- the summary of a long conversation and the cap (unit tests only);
- a mention added by editing a message that has a file (a text message was seen live);
- `SLACK_READ_UNADDRESSED` (unit tests only);
- a model failure told in plain words (unit tests only);
- a re-review asked for in a thread by someone other than the person who sent the paper (unit
  tests only; the live check above was the same person asking);
- the re-review words other than "re-review" and "look at this once more" ("check it again",
  "try again", "re-check" with another task named), and "try again" or "done, re-review" retrying
  a waiting link (unit tests only);
- direct messages (a test bot can't send one) and private channels;
- `.pdf` and `.docx` through Slack (they have unit tests);
- posting the review as text when the file upload fails;
- accepting a real collaborator invitation (unit tests only, with GitHub replaced by a fake).

### Repeating the checks with a test bot

A test bot is a second Slack app that plays a requester, so the checks can run without a person
typing. Bots can't message each other directly, so it posts in a public channel.

1. **Create the test app.** At https://api.slack.com/apps, click **Create New App → Paste a
   manifest**, pick the same workspace, choose YAML and paste:

```yaml
display_information:
  name: Research Partner Test
  description: Plays a requester to test the Research Partner bot.
features:
  bot_user:
    display_name: Research Partner Test
    always_online: false
oauth_config:
  scopes:
    bot:
      - chat:write
      - files:write
      - channels:history
      - channels:read
      - reactions:read
settings:
  org_deploy_enabled: false
  socket_mode_enabled: false
  token_rotation_enabled: false
```

2. **Get its token.** Click **Install App → Install to Workspace → Allow**, copy the **Bot User
   OAuth Token** (`xoxb-...`), and paste it into `.env` after `SLACK_TEST_BOT_TOKEN=`. This app
   needs no app-level token. Take care not to paste it over `SLACK_BOT_TOKEN`, which belongs to
   the review bot.
3. **Put both bots in one public channel.** Create a public channel, then send
   `/invite @Research Partner` and `/invite @Research Partner Test` in it. The test bot can only post
   in public channels it was invited to.
4. **Allow the test bot.** Run `python scripts/slack_smoke.py --whoami` and put the test bot's
   member ID in both `SLACK_TEST_BOT_IDS` and `SLACK_ALLOWED_USER_IDS`. The review bot ignores
   every other bot.
5. **Restart the review bot**, then send one message per run:

```powershell
python scripts/slack_smoke.py --list
python scripts/slack_smoke.py --channel C0123 --text "hi, what can you do?" --replies 1
python scripts/slack_smoke.py --channel C0123 --text "focus on the method" --file paper.zip
python scripts/slack_smoke.py --channel C0123 --thread 1700000000.000100 --text "re-review"
```

`--list` prints the ID of each channel the test bot is in. `--thread` takes the "sent message"
value an earlier run printed and posts inside that thread, which is how to check re-review
inside a thread.

A run prints the first reply, the progress updates and the result from the thread, and then
the reactions on the request. More checks:

```powershell
python scripts/slack_smoke.py --channel C0123 --file paper.zip --discuss "what did you mean by issue 1?"
python scripts/slack_smoke.py --channel C0123 --thread 1700000000.000100 --text "deadline 15 Jan" --replies 1
```

`--discuss` sends that text in the thread once the result is there and prints the discussion
reply. To report the reactions the test app uses the `reactions:read` scope, which is in the
manifest above. A test app made from the earlier manifest needs it added and a reinstall
([how](#changing-the-apps-permissions-later)); without it the run still works and says that it
could not read the reactions.

Don't post an unpublished paper in a channel other people can read.

## 7. Troubleshooting

| What you see | Cause | What to do |
|---|---|---|
| `Set SLACK_BOT_TOKEN and SLACK_APP_TOKEN in .env` at startup, exit code 2 | One or both tokens are missing. The message names the missing ones. | Fill them in (section 2, steps 3 and 4). |
| "You're not on my allowlist, so I can't take requests from you. To be added, send the bot's owner your Slack member ID" | Your ID is not in `SLACK_ALLOWED_USER_IDS`. | Send the owner the ID in the reply. The owner adds it and restarts the bot. |
| The help reply to a channel mention that had a paper attached | Slack may not have sent the file with the mention. | The owner adds the events described under the [app manifest](#step-2-create-the-slack-app). Until then, send the paper in a direct message. |
| "I couldn't find an earlier paper of yours to review again." after "re-review" in a thread | The thread has no paper from you, or the bot could not read it: the app lacks `channels:history` (or `groups:history` in a private channel). | Send the new version with the word "re-review". The owner adds the scopes and reinstalls the app (see the [app manifest](#step-2-create-the-slack-app)). |
| "I couldn't download `name` from Slack." | The download with the bot token failed, for example because the `files:read` scope is missing, or the file is not stored on Slack (a Google Drive or other linked file). | Send it again or in a direct message. The owner checks the app's scopes. |
| Nothing happens after a paper is posted in a channel without a mention, also with `SLACK_READ_UNADDRESSED` on | The bot answers only when it is addressed. | Mention the bot in a thread on that message and say "re-review" or name a task ([What the bot reads](#what-the-bot-reads)). |
| `SLACK_READ_UNADDRESSED` is on, but the bot doesn't know what was said; `could not read the conversation in Slack channel ...` on the console | The app lacks `channels:history` (or `groups:history` in a private channel). | The owner adds the scopes and reinstalls the app ([how](#changing-the-apps-permissions-later)). |
| No reaction on a request; `could not react in Slack channel ...` on the console | The app lacks the `reactions:write` scope. | The owner adds it and reinstalls the app ([how](#changing-the-apps-permissions-later)). The task runs either way. |
| A short reply that says nothing about the paper when you asked about a result | The message was not a reply inside the thread of a result, or the bot could not read the thread. | Reply in the result's thread and mention the bot. |
| "Watching is off here, so I did not save a deadline." | The channel is not in `SLACK_WATCH_CHANNEL_IDS`, or this is a direct message. | The owner adds the channel ID and restarts the bot. |
| "No paper is watched in this thread" | The message was not in a watched paper's thread, or the paper is no longer watched: it was stopped, 30 days have passed, or the review ran before watching was on. | Say it in the paper's thread, or ask for a review or re-review there. |
| No introduction, offer or digest in a channel named in `SLACK_WATCH_CHANNEL_IDS` | The bot is not a member of the channel. The console says `could not post the ... in Slack channel ...`. | `/invite` the bot to the channel. An introduction that failed is not sent again. |
| "I can review .docx, .pdf, .tex, .zip files; `name` isn't one." | Wrong file type. | Convert it, or zip the LaTeX source. |
| "`name` is over 20 MB." | File too large. | Send a zip of just the paper, or a repository link. |
| "Please send one paper per message. ..." | Two or more acceptable files in one message. | Zip them into one file if they are one paper; send separate papers one at a time. |
| "Review incomplete" and "The review did not finish: it reached the limit set for one review." | The review stopped at a cap. The reply includes what was written so far, if anything. The log line "review of ... failed" names the cap. | The owner raises `REVIEW_MAX_BUDGET_USD` or `REVIEW_MAX_TURNS` in `.env` and restarts. |
| "Review incomplete" and "... the model I work with stopped answering." | A model call failed: a rate limit, the account's usage limit, an expired sign-in or an outage. The log line "review of ... failed" has the API's error text (unit tests only). | Try again later. The owner checks the Claude login on the PC, or `ANTHROPIC_API_KEY`, and the account's usage. |
| "Review incomplete" and "... something went wrong on my side." | Anything else. The cause is in the bot's log, never in chat. | Try again; the owner reads the log line "review of ... failed". |
| "GitHub rejected the bot's token, so I can't open repos right now." | `GITHUB_TOKEN` or the `gh` login has expired or is wrong. | The owner renews `GITHUB_TOKEN` or runs `gh auth login`. |
| "I can't see `owner/repo`." or, after you said "done", "I still can't see `owner/repo`." for a repository you invited the bot to | The invitation went to a different account, or the repository belongs to the bot account and you are not the owner. | Invite the account named in the reply. For a repository the bot account owns, only the owner can request it. |
| "No repository link of yours is waiting on an invitation. Send the link again." | You said "done", but the bot restarted since the access request, there was none, or you sent the link in a different channel or direct message. | Send the link again. |
| "Too many papers are waiting right now, so I can't take another. Try again in a little while." | Five reviews are already waiting. | Try again later. |
| "I haven't finished the review of `paper.pdf` yet, so I can't start another task for you now. Ask me again once it's posted." | Your earlier task has not finished. A requester has one task at a time. | Wait for the result, then ask again. "are you still there?" tells you where it stands. |
| The review arrives as several text messages | The file upload failed, for example because the `files:write` scope is missing. | The owner checks the app's scopes. |
| "Review incomplete" and "... something went wrong on my side.", with `SkillsetError` in the log | The default skills are missing or differ from the pinned versions. | The owner restores the bundled skills with `git checkout -- skills/default`, then runs `python scripts/sync_skills.py` to confirm. |
