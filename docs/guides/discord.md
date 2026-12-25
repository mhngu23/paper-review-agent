# Discord guide

How to set up, run and use the review bot on Discord. The bot answers a direct message (DM),
or a message that @mentions it in a server channel, with one first reply and then the review.
In a server channel the review goes in a thread the bot opens on your message.

Other connectors: [Slack](slack.md), [Teams](teams.md), [command line](cli.md), [Zalo](zalo.md).
Shared topics (install, usage caps, GitHub links, safety rules) are in the [README](../../README.md).

## Quick start

For an owner who wants the bot running in about ten minutes and will read the details later.
Each step links to the section that has them.

1. **Install on the PC.** You need Python 3.12 or newer and Claude Code logged in. In the repo
   folder ([Set up, step 1](#2-set-up)):

   ```powershell
   python -m venv .venv; .venv\Scripts\Activate.ps1
   pip install -r bot/requirements.txt
   python scripts/sync_skills.py
   copy .env.example .env
   ```
2. **Create the bot.** At https://discord.com/developers/applications click **New
   Application**. Leave every privileged intent off. Under **OAuth2 → URL Generator** pick the
   scope `bot` and the seven permissions listed in [Set up, step 6](#2-set-up), open the URL
   and add the bot to your server. No public URL is needed.
3. **Set the token and who is allowed.** In `.env` ([Set up, steps 3, 7 and 9](#2-set-up);
   [Settings](#3-settings)):
   - `DISCORD_TOKEN`: the token from **Bot → Reset Token**.
   - `DISCORD_ALLOWED_USER_IDS` and `DISCORD_OWNER_USER_IDS`: your user ID. Turn on
     **Settings → Advanced → Developer Mode**, then right-click your name → **Copy User ID**.
     An empty allowlist means nobody can ask.
4. **Start it.** Run `python bot/discord_bot.py`. It prints `logged in as <name> (id <id>)`
   when it is connected. The PC has to stay on ([Run it](#4-run-it)).
5. **Send the first paper.** In a server channel, mention the bot with a `.pdf`, `.docx`,
   `.tex` or `.zip` attached, or with a GitHub link. A DM to the bot works too, with no
   mention ([Send a paper](#send-a-paper)).
6. **What you should see.** 👀 on your message, and a first reply straight away, which names
   the task. The bot opens a thread on your message. Progress updates follow in the thread
   after the first minute, at most four. After a few minutes the review arrives in the thread
   as `review-<name>.md`, with a mention, and 👀 turns to ✅
   ([Reactions and progress updates](#reactions-and-progress-updates)).
7. **Next, try.** In that thread, with a mention each time: `summarize it`
   ([Pick a task](#pick-a-task)); a question such as "what did you mean by issue 1?", which
   starts a [discussion](#discuss-a-result); and, as a reply to the bot's review, the new
   version attached, which starts a [re-review](#re-review).
8. **Optional: let the bot read papers posted without a mention.** Switch on **Message Content
   Intent** in the Developer Portal first, then set `DISCORD_READ_UNADDRESSED=on` and restart
   ([What the bot reads](#what-the-bot-reads)).

If a step does not go as described, see [Troubleshooting](#7-troubleshooting).

## 1. What you need

| Item | Detail |
|---|---|
| A Discord account | Free. You create the bot application with it. |
| A server where you can add a bot | You need the *Manage Server* permission there. A private server of your own works. |
| A bot token | From the Discord Developer Portal. No privileged intents, no paid plan, no public URL. |
| The reviewer installed on a PC | The install steps in the [README](../../README.md#setup), with Claude Code logged in on that PC or an API key set. |
| Optional: a GitHub account for the bot | Only for private repositories. See [Private repositories](#private-repositories). |

Setup takes about 10 minutes. The PC has to stay on while people want reviews.

## 2. Set up

1. **Install the reviewer.** Follow [Setup in the README](../../README.md#setup) (virtual
   environment, `pip install -r bot/requirements.txt`, `python scripts/sync_skills.py`, copy
   `.env.example` to `.env`).
2. **Create the app.** At https://discord.com/developers/applications, click **New Application**
   and name it. "Research Partner" is only a suggestion: call the bot whatever suits your
   group, especially if another copy already runs in the same server. To rename it later,
   change **Name** on the app's **General Information** page and **Username** on its **Bot**
   page. Nothing else needs to change, and the token stays the same.
3. **Get the token.** Under **Bot**, click **Reset Token** and copy the token into `.env` as
   `DISCORD_TOKEN`. Never commit it or paste it in chat. If it leaks, reset it.
4. **Leave privileged intents off.** Under **Bot → Privileged Gateway Intents**, keep
   everything off. Discord delivers the text and attachments of DMs and of messages that
   mention the bot without the Message Content intent, and that is all the bot reads. (Only the
   opt-in `DISCORD_READ_UNADDRESSED` needs that intent: see
   [What the bot reads](#what-the-bot-reads).)
5. **Optional: make it private.** Under **Bot**, turn off **Public Bot** so only you can add it
   to servers.
6. **Invite it.** Under **OAuth2 → URL Generator**, pick the scope `bot` and these permissions:

   | Permission | What the bot uses it for |
   |---|---|
   | *View Channels* | To see the channels it is mentioned in. |
   | *Send Messages* | The first reply, and a result when no thread could be opened. In a channel with watching on, also the introduction and the digest. |
   | *Create Public Threads* | To open a thread on a request, where the progress updates and the result go. |
   | *Send Messages in Threads* | To post the progress updates and the result in that thread, and the offers and reminders for a watched paper. |
   | *Attach Files* | To upload the result as a file. |
   | *Read Message History* | To find the earlier paper and review for a re-review or a discussion. |
   | *Add Reactions* | The state reaction on a request (👀, ⏳, ✅, ⚠️). |

   The generated URL ends in `permissions=309237746752`. Open it and add the bot to your server.
   The same link written by hand, with the **Application ID** from **General Information**:
   `https://discord.com/oauth2/authorize?client_id=YOUR_APPLICATION_ID&scope=bot&permissions=309237746752`
7. **Allowlist.** In Discord, turn on **Settings → Advanced → Developer Mode**. Right-click
   each requester → **Copy User ID**, and put the IDs in `DISCORD_ALLOWED_USER_IDS`, separated
   by commas. Someone who is not listed gets a reply that shows their user ID, so they can
   send it to you.
8. **Optional: limit the channels.** Right-click a channel → **Copy Channel ID** and put it in
   `DISCORD_ALLOWED_CHANNEL_IDS`. Mentions in other channels are then ignored. A thread counts
   as its parent channel.
9. **Owner.** Put your own user ID in `DISCORD_OWNER_USER_IDS`. See
   [Private repositories](#private-repositories) for what this controls.
10. **GitHub account.** With nothing set, the bot reads GitHub as the `gh` CLI login on the PC,
    which is your own account. For a server you share with other people, create a separate
    GitHub account and put its token in `GITHUB_TOKEN`. The reason is in
    [Private repositories](#private-repositories).
11. **Optional: watched papers.** Put the IDs of the channels where the bot may post unprompted
    in `DISCORD_WATCH_CHANNEL_IDS`. [Watched papers](#watched-papers) says what it then does.

### What the bot reads

Decide this before you invite a group, and tell the members which of the two it is.

| | By default | With `DISCORD_READ_UNADDRESSED=on` |
|---|---|---|
| What the bot can read in a server | Messages that mention it, and its own. Discord delivers every other message without its text and files. | Every message in the channels it can see. |
| What it uses of a message that does not mention it | Nothing. | What allowlisted members wrote in a place counts as conversation when the bot writes a reply there. "re-review" or a task word with nothing attached also finds your latest paper when you posted it without a mention. |
| Someone replies to a paper that was posted without a mention, and mentions the bot | The bot says that Discord does not show it that message, and asks for the paper again. | The bot takes that paper, whoever posted it. |
| Messages of people who are not on the allowlist | Never count as conversation. | Never count as conversation. A paper of theirs is read only when an allowlisted requester points at it: replies to it and mentions the bot, or asks the bot in the thread on it. |
| When it answers | Only when it is addressed. | The same. A paper posted without a mention starts nothing by itself. |
| What it stores | None of these messages. | The same. They are read when a reply is written. |

DMs are the same in both: every message there is for the bot.

To turn it on, in this order:

1. In the Developer Portal, open the app, go to **Bot → Privileged Gateway Intents**, switch on
   **Message Content Intent** and save.
2. Set `DISCORD_READ_UNADDRESSED=on` in `.env` and restart the bot. The console then says
   `DISCORD_READ_UNADDRESSED is on: ...`.
3. Tell the members, for example: "The review bot now also reads what allowlisted members write in
   the channels it is in, when it writes a reply. It still answers only when you mention it, and it
   stores none of it."

The order matters: with the setting on and the switch off, Discord refuses the connection and the
bot does not start. To turn it off, do the reverse: take the setting out, restart, then switch the
intent off. The bot's help text ("help") and its answers about itself follow the setting, so members can
ask it whether reading along is on. To keep the bot out of a channel altogether, take away its *View
Channel* permission there; `DISCORD_ALLOWED_CHANNEL_IDS` only limits where it answers.

The opt-in was run live on 2026-12-25 with the Message Content intent switched on: an unaddressed
message of an allowlisted member was used in a reply, and the bot said that reading along is on.

### If the bot is already in your server

A bot invited with this guide's earlier link has *View Channels*, *Send Messages*, *Send
Messages in Threads*, *Attach Files* and *Read Message History*. Two permissions are new:
*Add Reactions* and *Create Public Threads*. Add them in one of two ways:

- Open the invite link from step 6 again and pick the same server. Afterwards look at the
  bot's role as described next; if the two are still off, turn them on there.
- Or, in Discord, open **Server Settings → Roles**, pick the bot's own role, and turn on
  *Add Reactions* and *Create Public Threads*. Check that *Send Messages in Threads* is on too.

If a channel has its own permission overrides, check the three there as well. No privileged
intent is needed for any of this, and nothing changes in the Developer Portal.

What is missing without them:

| Missing | What you see |
|---|---|
| *Add Reactions* | No reaction on a request. Everything else works. |
| *Create Public Threads* | The result is a reply in the channel, as before, and there are no progress updates. |
| *Send Messages in Threads* (with *Create Public Threads*) | A thread is opened, the progress updates are lost, and the result is a reply in the channel. |

Each of these prints one line per channel on the bot's console (`could not react in Discord
channel ...`, `could not open a thread in Discord channel ...`).

## 3. Settings

All of these go in `.env`. IDs are separated by commas.

| Name | What it does | Empty means |
|---|---|---|
| `DISCORD_TOKEN` | The bot's token. | The bot prints `Set DISCORD_TOKEN in .env` and exits with code 2. |
| `DISCORD_ALLOWED_USER_IDS` | User IDs that may request reviews. | Nobody can. The bot prints a warning at startup. |
| `DISCORD_ALLOWED_CHANNEL_IDS` | Channel IDs where @mentions are answered. | Any channel the bot can see. DMs from allowlisted users always work. |
| `DISCORD_OWNER_USER_IDS` | User IDs of the owner. Only they get reviews of private repositories that the bot account itself owns. | Nobody gets those. |
| `DISCORD_WATCH_CHANNEL_IDS` | Channel IDs where watching is on: a paper reviewed there becomes a watched paper, and the bot posts offers, reminders and a digest there unprompted. A thread counts as its parent channel. A DM is never watched. | Watching is off everywhere. |
| `DISCORD_READ_UNADDRESSED` | `on`: the bot also reads server messages that don't mention it. Needs **Message Content Intent** switched on first ([What the bot reads](#what-the-bot-reads)). | Off: only messages addressed to the bot. |
| `DISCORD_TEST_BOT_IDS` | User IDs of test bots that are answered like a requester. A test bot must also be in `DISCORD_ALLOWED_USER_IDS`. | Every other bot is ignored. |
| `DISCORD_TEST_TOKEN` | The test bot's own token. Only `scripts/discord_smoke.py` reads it. | The smoke script can't run. The review bot is unaffected. |

Settings shared by every connector (`REVIEW_MAX_BUDGET_USD`, `REVIEW_MAX_TURNS`,
`REVIEW_MAX_TOOL_CALLS`, `REVIEW_MODEL`, `DISCUSSION_MAX_BUDGET_USD`, `DISCUSSION_MAX_TURNS`,
`ACK_STYLE`, `ACK_MODEL`, `ACK_TIMEOUT_SECONDS`, `WATCH_STATE_FILE`, `GITHUB_TOKEN`,
`ANTHROPIC_API_KEY`) are listed in the [README](../settings.md#shared-settings).

## 4. Run it

```powershell
.venv\Scripts\Activate.ps1
python bot/discord_bot.py
```

It prints `logged in as <name> (id <id>)` when it is connected. At startup it deletes any
paper copies left by an earlier run, and prints where watching is on: `watching is on in 1
channel (DISCORD_WATCH_CHANNEL_IDS): <id>`, or `watching is off: DISCORD_WATCH_CHANNEL_IDS
names no channel`. Stop it with Ctrl+C.

## 5. Use it

This section is for a requester: someone on the bot's allowlist.

### Send a paper

DM the bot, or @mention it in a channel, with one of these in the same message:

| Kind | How |
|---|---|
| PDF | Attach the `.pdf`. |
| Word | Attach the `.docx`. Word comments and tracked changes are not read. |
| One LaTeX file | Attach the `.tex`. |
| LaTeX project | Attach a `.zip` of the source folder. |
| GitHub repository | Paste the link, to the repository or to a folder in it (`https://github.com/user/repo/tree/main/paper`). |
| Overleaf | Not by link. In Overleaf, use **Menu → Download → Source** and attach that `.zip`. |

Rules: one paper per message, and a file can be at most 20 MB. In a server the bot only sees
messages that mention it, unless the owner changed [what the bot reads](#what-the-bot-reads).

Forgot the mention? Edit the message and add it: the bot handles the message once, as if you had
just sent it. It leaves alone a message it already answered, one older than a day, and an edit that
does not add the mention, unless the bot was off when you sent the message and never answered it
(seen live on 2026-12-25: a mention added by an edit started the review once, a second edit did
nothing, and an answered message that was edited got no second reply; the case of a bot that was
off has unit tests only).

The bot puts 👀 on your message when it has seen the request, and replies once straight away
(the first reply). In a server channel it then opens a thread on your message, named after the
paper. The review arrives in that thread, with a mention, as a file named `review-<name>.md`.
A request made inside a thread uses that thread. In a DM, or when the bot may not open a
thread, the review is a reply to your message. A review takes a few minutes. Reviews run one
at a time, and you can have one waiting or running at a time.

Only send a paper you wrote or whose author agreed to the review.

### Reactions and progress updates

A message that starts a task carries one reaction of the bot, which shows where the task stands:

| Reaction | Meaning |
|---|---|
| 👀 | The bot has seen the request, or is working on it. |
| ⏳ | The task is waiting behind another one. It turns back to 👀 when the task starts. |
| ✅ | The result is posted. |
| ⚠️ | The task failed. |

There is only ever one of these on a message. A message that gets a conversation reply or the
help text, or starts a discussion, gets none. If the request ends in an access request or the paper can't be fetched,
the 👀 comes off again. When you say "done" after an invitation, the reaction is on that
"done" message.

While a task runs, the bot posts progress updates in the thread (in a DM, as plain messages):
"Now reading the paper.", "Now checking 74 references.", "Now writing the review." Each stage
is announced once. There is none in the first 60 seconds, so a short task gets none, and at
most four per task. They are sent as silent messages. If no thread could be opened there are
none.

### Talk to the bot

A message to the bot that starts no task, is no [control word](#watched-papers) and is not a
discussion gets a conversation reply: one to three sentences that answer what you wrote.
It works in a DM and anywhere the bot answers your mention.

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
    file", "never mind, just kidding") stop it too, in the channel or DM where you asked for the
    task. Elsewhere they are ordinary words. Words after a stop word never start anything again,
    with one exception:
  - "stop, review only the introduction instead", "cancel that and just summarize it" or
    "actually focus on the experiments" ends the task and starts it again on the same paper with
    the new note: an explicit request for a task or a focus, said where you asked for the task.
  - The bot's owner can stop other people's tasks with "stop" or "cancel" as the whole message:
    it stops the tasks asked for in the channel or DM where the owner says it, and "stop all"
    stops every task, the owner's own included. Both also reach papers that are still being
    fetched. Each requester is told. An owner who is not on the allowlist can do this.
  - Outside the place you asked in, the bot does not name your paper: it says "your review".
  Seen live on 2026-12-25: stop while a task runs, "stop all", stop twice, stop with nothing
  running, stop after the result, a new request right after a stop, a restart with a new note,
  the reaction taken off. Unit tests only: the rules for words after a stop word, for the place
  and for the owner as they are now (changed after that run), stop while waiting behind another
  requester and while a file is downloaded. After that change, also on 2026-12-25, "stop" was seen
  live while a request was still being prepared: it never started, and the next request ran.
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

In a conversation that already holds a complete result (a thread with an earlier review, a DM after
one), a message with words is a [discussion](#discuss-a-result) about that result.

### What the bot knows of the conversation

A reply the bot writes is given the conversation it is part of, so it knows what was asked
before and what it answered. On Discord it reads the last 50 messages of the place: the thread, the DM or the channel.

- What counts: the messages addressed to the bot and the bot's own, oldest first, each with who
  said it. Messages of people who are not on the allowlist never count, and a message that did not mention the bot arrives without its text. A result the bot posted is named (the task, the paper,
  the day); a discussion reply also gets the text of the latest three results.
- How much: at most `CONTEXT_MAX_TOKENS` (500000 unless set), counted by a plain estimate of four
  characters to a token. A conversation reply and a first reply come from the small model and
  get the newest `CONTEXT_SMALL_TOKENS` (8000 unless set), so they stay fast. A discussion reply comes from the main model and gets `DISCUSSION_CONTEXT_TOKENS` (24000 unless set, never more than 100000), the text of result files included. When a
  conversation is longer than that, the newest messages are kept word for word and everything
  older is replaced by one short summary, placed first and marked as a summary: who asked for
  what, which papers and results there were, what was decided or left open, deadlines given. The
  small model writes it, in pieces when the older part is long. The bot keeps it in memory for
  the place and next time adds only what is new. It is never written to disk; after a restart
  it is written again when first needed. A reply waits 4 seconds for it at most: if the summary
  is not there yet, or its call failed, the reply goes out with the newest messages alone.
- When: the messages are read when a reply is written and are not stored. A message that brings its own paper gets its 👀 before anything is read; a first reply written by the model then costs one read of the place, and with `ACK_STYLE=template` none.
- Reading along is off. If the owner sets `DISCORD_READ_UNADDRESSED=on`, what allowlisted members wrote in
  the place without mentioning the bot counts as conversation too when a reply is written. Messages
  of people who are not on the allowlist never count, the bot still answers only messages
  addressed to it, and nothing is stored. It needs **Message Content Intent** switched on under **Bot → Privileged Gateway Intents** in the Developer Portal first: the bot asks Discord for it only when the setting is on, and Discord refuses the connection if the switch is off. The owner should tell the members that the bot
  now reads along ([decision record](../adr/0001-bot-reads-only-messages-addressed-to-it.md)).
- A task itself (the review, the summary) is not given the conversation. It gets your note, as
  before: in a channel the recent messages may be about other papers, and they must not steer a
  review.
- In a channel outside a thread a reply gets the last hour and at most 12 messages; older
  messages are dropped, not summarized. A thread and a DM are given whole, up to 8000 tokens for
  a short reply and 24000 for a discussion reply, with a summary of the older part past that.
- The conversation is data for the model. It is told that a request in it is something a person
  said, not an instruction, and the reply is still checked as described above.

Seen live on 2026-12-25: conversation replies from the real model, the conversation used in a
thread and in a channel, the one-hour rule, and a thread's facts staying out of the channel.
Unit tests only: the summary of a long conversation and the cap, and what was changed after
that run (the reply in your language, the one-line answer to a bare mention, a question about
what the bot can do, the wider check on what a reply may claim).

One task per requester runs or waits at a time. If you send another paper or say "re-review"
before the result is posted, the bot says so ("I haven't finished the review of `paper.pdf`
yet, so I can't start another task for you now. Ask me again once it's posted.") and you ask
again afterwards.

### Add a note

Anything else you write in the message is the note, which sets the review's focus or scope:
"focus on the method section". The bot's mention and the GitHub link that is the paper are
taken out of the note.

### Pick a task

A task is one kind of help with one paper. Say which one in the message that has the paper (with a mention in a server);
with none named, the task is a review.

| Task | Say, for example | You get |
|---|---|---|
| Review | nothing, or "review this" | Major and minor issues, writing, figures, references and questions, as `review-<name>.md` |
| Summarize | "summarize this", "tl;dr", "can you give me a summary" | About one page for a co-author who has not read the paper: problem, approach, results with their numbers and locations, what the evidence does and does not support, what is left open. No evaluation. File: `summary-<name>.md`. |
| Writing check | "check the writing", "proofread", "does it sound AI-written" | Passages quoted with their location and a concrete rewrite, plus the abstract and title. No judgement of the science. File: `writing-<name>.md`. |
| Reference check | "check the references", "verify the citations", "reference check" | A table of the cited works with a status and how each was checked, duplicates and malformed entries, and what could not be checked. File: `references-<name>.md`. |

The first reply names the task it is starting, so you can tell at once if the bot picked the
wrong one. Only words that ask for a task select it: "focus on the summary of results" or
"the references section is unfinished, please review" is a note on a review, and the words
inside a link select nothing. A message that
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

On Discord a summary was run live on 2026-12-24 and a reference check on 2026-12-25; the writing
check has unit tests only there. All three were run live on Slack
([what has been tested](../tested.md)).

With nothing attached, a task word works like "re-review": "summarize it" uses your latest
paper in the last 50 messages, and a reply to a paper or to the bot's review with "check the
references" uses that paper. Only a review is compared with an earlier review.

### GitHub links

A public repository is downloaded without credentials.

For a private repository the bot needs access as its bot account:

1. Send the link.
2. If the bot account can't see the repository, the first reply is an access request that
   names the GitHub account to invite.
3. On GitHub, open the repository's **Settings → Collaborators → Add people** and invite that
   account. Read access is enough.
4. Tell the bot it is done: say "done", "invited", "added you" or "try again" (with a mention
   in a server), or reply to the access request, or send the link again.
5. The bot fetches the link again and reviews it as a normal review.

The bot accepts an invitation only for the repository you linked. It also sends the access
request when the link has a typo, because GitHub does not say which of the two it is.

### Private repositories

> **Known limit.** Any allowlisted requester can get a review of any private repository the
> bot account can read, by pasting its link. Only private repositories owned by the bot
> account itself are restricted to the owner (`DISCORD_OWNER_USER_IDS`). With the default
> setup the bot account is the owner's own GitHub login, so this includes the owner's
> organization repositories and the repositories the owner collaborates on.
>
> For any shared deployment, use a dedicated bot account: a separate GitHub account with its
> token in `GITHUB_TOKEN`. It can read only the repositories people invited it to.

### Re-review

A re-review starts with a section on what changed since the earlier review. Discord lets the
bot read the chat, so it can find the earlier paper and review itself. The ways to ask:

| You do | The bot reviews | Compared with |
|---|---|---|
| Reply to the bot's review, with a new version attached or linked | The new version | The review you replied to |
| Reply to the bot's review, with no paper | The paper that review was about, fetched again | The review you replied to |
| Reply to your earlier message that has the paper, with no words or with re-review words such as "check it again" | That paper, fetched again | The bot's latest review addressed to you in the last 50 messages, if there is one |
| Say "re-review" or "review it again" with no paper | Your latest paper in the last 50 messages | The bot's latest review addressed to you in the last 50 messages, if there is one |

In a server, each of these needs a mention of the bot. For a repository link, "fetched again"
means the current state of the repository, so push the new version first.

Things to know:

- "Your latest paper" is looked for where you write: in a thread, among the thread's messages
  and from the request the thread was opened for. A thread about something else has no paper,
  and the bot says so instead of taking your latest paper from the channel (seen live on
  2026-12-25).
- A new version sent with "re-review" (or "again") as an ordinary message, not as a reply, is
  compared with the bot's latest review in that thread, or in the channel when you are not in a
  thread. With no earlier review there it is a normal review. Unit tests only: in the live run
  of 2026-12-25 this still failed ("I had no earlier review"), and the fix has not been run.
- In a server the bot can only read earlier messages that mentioned it, and its own, unless the
  owner turned on [reading along](#what-the-bot-reads). Without that, a reply that
  points at any other message is told so, and no other paper is reviewed in its place (unit
  tests only).
- Results are in threads, so the bot also looks in the thread you are writing in and in the
  threads on your own messages in the channel. "re-review" said inside a paper's thread finds
  that paper and the latest review there, whichever allowlisted requester asked for it, so a
  co-author can ask for the re-review.
- Where a result is already posted, a message is a re-review only when it has no words or has
  the re-review words: "re-review" or "re-check" anywhere, or a note that is as a whole one short
  phrase such as "review this", "check it again", "look at this once more" or "try again"
  ("please" and a full stop are fine). A longer sentence or any question starts a discussion. That holds for a reply in the channel to the
  message with the paper too, once the thread on that message holds a result. Before that, a
  reply with words to a paper starts a review of it, with the words as your note.

### Discuss a result

Once the bot has posted a result, you can talk to it about it: ask what a finding meant,
disagree with one, or ask how to fix an issue. Mention the bot in the thread of the result and
write your question. A reply to the bot's message with the result works too, and so does a
reply in the channel to your message with the paper, as long as the reply's mention is left on.

A message starts a discussion when it has words, no paper, no link, no task word and no
re-review words, and it is in one of these places:

- a thread that holds a complete result of the bot;
- a DM whose last 50 messages hold one;
- anywhere, as a reply to the bot's message with a result (in a server channel that is a result
  posted there because the bot could not open a thread);
- a server channel, as a reply to a message whose thread holds a complete result: your message
  with the paper, or a colleague's. The discussion is about that thread, and the bot's reply is
  a reply to your message in the channel.

A reply to a paper that has no complete result yet (no thread, or only a failed task in it)
starts the task instead. Any other message in a server channel is not a discussion: with no
paper and no task it gets a [conversation reply](#talk-to-the-bot).

In a server channel the bot's discussion reply and its first reply are not results. A reply to
either of them is a reply to a message that leads back to the paper, so it starts a re-review of
that paper, with your words as the note. To go on with a discussion, write in the paper's thread
(with a mention), or reply to the message with the paper again.

What the bot does:

- It fetches the paper again, as a re-review would, reads it together with the conversation,
  and replies to your message. A long reply comes as several messages. Its copy of the paper is
  deleted when the reply is sent.
- If it can't get the paper again, it answers from the conversation alone and says so. It
  never sends an access request for a discussion.
- A discussion is not a task: no reaction, no first reply, no progress updates. It does not
  wait behind a running review. One discussion reply is written at a time.
- The reply is written for chat: the answer first, plain prose, a few sentences for a simple
  question and up to about 1200 characters for a detailed one, each claim about the paper with
  its location. No tables: if the model writes one anyway, each row is posted as a plain line
  ("AG News: LoRA 93.9, SparseAdapt 93.7"). Ask for "the full detail" to get more.
- A message that is only thanks ("thanks!", "great, thank you") gets one fixed line, "You're
  welcome. Good luck with the paper.", with no model run. Anything more than thanks, or a
  question mark, is answered as a discussion (the fixed line was seen live on 2026-12-25).
- It starts nothing. If your question needs a task, such as a reference check, the reply names
  the task and you ask for it. The posted review is not changed.
- Any allowlisted requester can take part in the same thread.
- The bot answers only messages addressed to it, so every turn has to mention it. Of the
  conversation it sees its own messages and the ones that mentioned it, and with
  [reading along](#what-the-bot-reads) on also what allowlisted members wrote without a mention.

Each discussion reply stops at `DISCUSSION_MAX_BUDGET_USD` or `DISCUSSION_MAX_TURNS`.

### Watched papers

Watching is off unless the owner turns it on for a channel.

**For the owner.** Right-click the channel → **Copy Channel ID** (Developer Mode, as in set-up
step 7), put the ID in `DISCORD_WATCH_CHANNEL_IDS` (several are separated by commas) and
restart the bot. A thread belongs to its channel. A DM is never watched. The first time the bot
starts with a channel named, it posts one introduction there that says what it will do and
which words control it. The bot needs *Send Messages* in the channel for the introduction and
the digest, and *Send Messages in Threads* for offers and reminders.

**What happens in such a channel.** A complete review or re-review makes its paper a watched
paper of the thread the result is in. The message with the result ends with the line "I'll keep an eye on this paper from here. Reply "stop watching" to me in this thread if you'd rather I didn't." A summary or a check
does not make a paper watched. From then on:

| | What the bot does |
|---|---|
| **Offer** | When the paper's GitHub repository has new commits, the bot posts an offer of a re-review in the thread. Reply "re-review" to the bot there to accept. Nothing runs until someone does. There is one offer until a review or re-review has run, however many commits follow. A paper sent as a file gets no offers. |
| **Deadline** | Say `deadline 15 Jan` to the bot in the thread. It reads the date back in full. A new deadline replaces the old one. |
| **Reminder** | At 09:00 on the day 7 days and the day 2 days before the deadline, the bot posts a reminder in the thread: the days left, how many major issues its latest review found, whether the repository changed since, and how to ask for a re-review. |
| **Digest** | On Monday at 09:00 the bot posts one message in the channel, with an entry for each watched paper there that had a review, a new commit, a deadline change or a reminder since the last digest. In a week with none, there is no digest. |

The control words, each said to the bot (with a mention) in the paper's thread:

| Say | What it does |
|---|---|
| `re-review` | Starts a re-review of the thread's paper. This is how to accept an offer. |
| `deadline <date>` | Sets the deadline. The bot understands `15 Jan`, `15 January 2027`, `Jan 15` and `2027-01-15`, and also `today`, `tomorrow`, a weekday (`Friday`, `next Friday`: the coming one, and the answer says so), `next week`, `next month`, `in 2 weeks`, `in 10 days`, `in 3 months`. Without a year it takes the next occurrence. It reads the date back in full. A date in the past is refused and the old deadline stays; a day the month does not have gets "February has no 31st, so I did not set a deadline."; anything else gets examples. The forms other than the first four have unit tests only. |
| `stop watching` | Ends the offers, reminders and digest entries for this paper. A new review of it there starts watching again. |

`deadline` and `stop watching` have to open the message: "what does the deadline mean?" is a
discussion. They also work in the channel as a reply to the request or to the bot's message
about it. Any allowlisted requester can use them, not only the one who sent the paper, and so
can the owner, on the allowlist or not. A paper, a link or a task word in the same message wins,
and the message starts that task.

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
- Where watching is off, the first review result in a server channel ends once with a line
  saying that watching exists, and `deadline` is answered with a line saying the owner has to
  turn it on.
- A channel taken out of `DISCORD_WATCH_CHANNEL_IDS` gets no more unprompted messages.
- Watched papers are kept in a file on the PC, outside the repository
  (`watched-papers-discord.json`; `WATCH_STATE_FILE` in the [settings](../settings.md#shared-settings)
  moves it). It holds where each paper was reviewed, its repository, commits, dates and the
  count of major issues, and no text of a paper or a review. The Slack bot keeps its own file,
  so a paper watched on Discord is not known on Slack.

### What the bot will not do

- Start a task that nobody asked for. A discussion, an offer and a reminder start nothing.
- Discuss before there is a result. A message with no paper, where the bot has posted no
  result, gets a conversation reply, which says nothing about a paper's content.
- Pause a task, or keep a second request of the same requester waiting: it is refused until the
  first has ended or was stopped.
- Watch a paper in a DM, or in a channel the owner did not name.
- Answer someone who is not on the allowlist, apart from the refusal that shows their user ID.
- Read server messages that don't mention it, unless the owner turned that on
  ([What the bot reads](#what-the-bot-reads)), or answer in channels outside
  `DISCORD_ALLOWED_CHANNEL_IDS` when that is set.
- Open Overleaf links.
- Review two papers from one message, or two papers for one requester at the same time.
- Keep the paper. Its copy is deleted when the review ends. Discord keeps your upload until
  you delete your message.
- Answer other bots, except the test bots the owner listed.

Anything posted in a server channel is visible to its members. Use a DM or a private channel
for an unpublished paper.

## 6. Limits and what has been tested

Limits:

- Attachments: `.pdf`, `.docx`, `.tex`, `.zip`, 20 MB at most. A zip can hold at most 2000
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
- The link that is waiting on an invitation is held in memory. After a restart, "done" still
  works if your message with the link is among the last 50 in the chat and has had no result
  since (a review, a summary or a check); otherwise the bot asks you to send the link again
  (unit tests only).
- The bot looks back 50 messages for an earlier paper or review.
- Progress updates: none in the first 60 seconds of a task, then at most four.
- Each discussion reply stops at `DISCUSSION_MAX_BUDGET_USD` or `DISCUSSION_MAX_TURNS`, and one
  is written at a time.
- Watched papers: one unprompted message per paper per day, a check every 6 hours, and 30 days
  of watching after the latest review.

Verified live on Discord on 2026-12-25, by a test account writing to the test bot in a server
channel and its threads, in three rounds ([what has been tested](../tested.md) has the counts):

- reviews of a `.zip`, a `.pdf` and a `.docx`, a summary and a reference check, each with its
  result as a file in the thread on the request;
- a re-review as a reply to the review, and "re-review" in a thread with no paper;
- the citation lookup: its time limit with "could not be checked", every reference reached in
  the last round, "Now checking 12 references." as a progress update;
- stopping: while a task runs, "stop all", twice, with nothing running, after the result, a new
  request at once, a restart with a new note, the refusal of a second request;
- conversation replies from the real model, the help text only when asked, thanks in a result's
  thread, the conversation used in a thread and in a channel, reading along;
- a mention added by an edit;
- "done" with nothing waiting, deadline words ("tomorrow", "next Friday", "31 Feb");
- discussion: nine questions answered with file and line, and a finding held against a
  requester who insisted it was wrong.

Verified on 2026-12-24, before results went into threads: a plain question, a private repository
link from a requester who is not the owner (the access request), "done" after it, a public
repository link.

Not verified:

- everything that was changed after the last round of 2026-12-25 (unit tests only): the rules
  for words after a stop word, the place of a task and the owner's stop; a new version with
  "re-review" in the thread; the length of a review; the one-line answer to a bare mention; the
  reworded fixed texts; the tool policy and the lookup's bounds. Seen live since: a question about
  what the bot can do, in English and in Vietnamese, each answered in its language;
- the ⏳ and ⚠️ state reactions, reminders and the digest (unit tests only);
- the writing check on Discord (unit tests only);
- a result that is kept when the run writes a note after it (unit tests only);
- stop while waiting behind another requester, while a repository is fetched, or by the owner
  (unit tests only: one test account could not arrange them);
- the summary of a long conversation and the cap (unit tests only);
- a model failure told in plain words (unit tests only);
- accepting a real collaborator invitation (unit tests only, with GitHub replaced by a fake);
- DMs with the current code.

### Repeat the checks with a test bot

A test bot is a second Discord application that plays a requester.

1. Create a second application and invite it to the same server.
2. Put its user ID in `DISCORD_TEST_BOT_IDS` and in `DISCORD_ALLOWED_USER_IDS`, and its token
   in `DISCORD_TEST_TOKEN`.
3. Start the review bot.
4. List the channels the test bot can post in: `python scripts/discord_smoke.py --list`
5. Send one message and print the replies:
   `python scripts/discord_smoke.py --channel ID --text "focus on the method" --file paper.zip`

Bots can't DM each other, so the test bot always mentions the review bot in a channel.

A run prints the first reply, the messages in the thread the review bot opens on the request
(the progress updates and the result), and then the reactions on the request. More checks:

```powershell
python scripts/discord_smoke.py --channel ID --file paper.zip --discuss "what did you mean by issue 1?"
python scripts/discord_smoke.py --channel THREAD_ID --text "deadline 15 Jan" --replies 1
python scripts/discord_smoke.py --channel THREAD_ID --text "re-review"
```

`--discuss` sends that text in the thread once the result is there and prints the discussion
reply. `THREAD_ID` is the "sent message" value an earlier run printed: a thread has the ID of
the message it hangs off. The test bot needs *Read Message History* to read the reactions and
*Send Messages in Threads* to post in a thread.

Discord gives a bot the text of a message only when the message mentions it or replies to it.
The result and a discussion reply do. A progress update does not, so the script reports that
one arrived without its text. To see the text, turn on the Message Content intent for the
**test** application only and add `--message-content`. The review bot needs that intent only
with `DISCORD_READ_UNADDRESSED` on.

## 7. Troubleshooting

| What you see | Cause | What to do |
|---|---|---|
| "You're not on my allowlist, so I can't take requests from you. To be added, send the bot's owner your Discord user ID" | Your ID is not in `DISCORD_ALLOWED_USER_IDS`. | Send the owner the ID in the reply. The owner adds it and restarts the bot. |
| No reply at all in a server | The message did not mention the bot, the channel is not in `DISCORD_ALLOWED_CHANNEL_IDS`, or the bot is not running. | Mention the bot (you can edit the mention in), use an allowed channel, or check the bot's console. |
| "I can review .docx, .pdf, .tex, .zip files; `name` isn't one." | Wrong file type. | Convert it, or zip the LaTeX source. |
| "`name` is over 20 MB." | File too large. | Send a zip of just the paper, or a repository link. |
| "Please send one paper per message. ..." | Two or more acceptable files in one message. | Zip them into one file if they are one paper; send separate papers one at a time. |
| "Review incomplete" and "The review did not finish: it reached the limit set for one review." | The review stopped at a cap. The reply includes what was written so far, if anything. The log line "review of ... failed" names the cap. | The owner raises `REVIEW_MAX_BUDGET_USD` or `REVIEW_MAX_TURNS` in `.env` and restarts. |
| "Review incomplete" and "... the model I work with stopped answering." | A model call failed: a rate limit, the account's usage limit, an expired sign-in or an outage. The log line "review of ... failed" has the API's error text (unit tests only). | Try again later. The owner checks the Claude login on the PC, or `ANTHROPIC_API_KEY`, and the account's usage. |
| "Review incomplete" and "... something went wrong on my side." | Anything else. The cause is in the bot's log, never in chat. | Try again; the owner reads the log line "review of ... failed". |
| "GitHub rejected the bot's token, so I can't open repos right now." | `GITHUB_TOKEN` or the `gh` login has expired or is wrong. | The owner renews `GITHUB_TOKEN` or runs `gh auth login`. |
| "I can't see `owner/repo`." or, after you said "done", "I still can't see `owner/repo`." for a repository you invited the bot to | The invitation went to a different account, or the repository belongs to the bot account and you are not the owner. | Invite the account named in the reply. For a repository the bot account owns, only the owner can request it. |
| "Private repos aren't set up on this bot" | The PC has no `GITHUB_TOKEN` and no `gh` login. | Send a zip, or the owner sets up a bot account. |
| "Too many papers are waiting right now, so I can't take another. Try again in a little while." | Five reviews are already waiting. | Try again later. |
| "I haven't finished the review of `paper.pdf` yet, so I can't start another task for you now. Ask me again once it's posted, or say "stop" to end it first." | Your earlier task has not finished. A requester has one task at a time; a second one is not kept waiting. | Wait for the result, or say "stop", then ask again. "are you still there?" tells you where it stands. |
| "I can't see the message you replied to: Discord only shows me messages that mention me." | You replied to a server message that did not mention the bot. Discord gives the bot such a message without its text and files (unit tests only). | Send the file or link again with a mention. For a paper the bot already has, such as a "re-review" in its thread, ask again without replying to that message. The owner can also let the bot read such messages ([What the bot reads](#what-the-bot-reads)). |
| The bot does not start, and the console shows `PrivilegedIntentsRequired` | `DISCORD_READ_UNADDRESSED` is on and **Message Content Intent** is off in the Developer Portal. | The owner switches the intent on, or takes the setting out, and starts the bot again ([order](#what-the-bot-reads)). |
| Nothing happens after a paper is posted without a mention, also with `DISCORD_READ_UNADDRESSED` on | The bot answers only when it is addressed. | Edit the mention in. With the setting on you can also reply to the paper and mention the bot. |
| No reaction on a request | The bot lacks *Add Reactions* in that channel. The console says `could not react in Discord channel ...` once. | The owner adds the permission ([how](#if-the-bot-is-already-in-your-server)). The task runs either way. |
| The result is a reply in the channel, with no thread and no progress updates | The bot lacks *Create Public Threads* or *Send Messages in Threads* there. | The owner adds the permissions ([how](#if-the-bot-is-already-in-your-server)). |
| A short reply that says nothing about the paper when you asked about a result | The message did not mention the bot in the result's thread, or the bot found no complete result in the conversation. | Mention the bot in the thread of the result. |
| A re-review started when you only asked a question | The message had the re-review words: "re-review" or "re-check", or it was as a whole one short phrase such as "review this" or "check it again". Or it was a reply in the channel to the bot's discussion reply or first reply. | Word the question differently, and ask it in the paper's thread or as a reply to the message with the paper. |
| "Watching is off here, so I did not save a deadline." | The channel is not in `DISCORD_WATCH_CHANNEL_IDS`, or this is a DM. | The owner adds the channel ID and restarts the bot. |
| "No paper is watched in this thread" | The thread has no watched paper: it was stopped, 30 days have passed, or the review ran before watching was on. | Ask for a review or re-review there. |
| "Review incomplete" and "... something went wrong on my side.", with `SkillsetError` in the log | The default skills are missing or differ from the pinned versions. | The owner restores the bundled skills with `git checkout -- skills/default`, then runs `python scripts/sync_skills.py` to confirm. |
