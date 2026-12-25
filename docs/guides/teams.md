# Microsoft Teams guide

How to set up, run and use the review bot on Microsoft Teams. The bot answers a 1:1 chat, or
an @mention in a channel or group chat, with one first reply and then the review as a message.

> **Status: unit tests only.** The Teams connector has not been run against a Microsoft 365
> tenant, and the setup steps below have not been checked end to end. Section 6 lists what is
> not verified.

**Not on Teams yet.** The state reactions, progress updates, discussion and watched papers
(offers, deadlines, reminders, the digest) that the [Discord](discord.md) and [Slack](slack.md)
guides describe are not available on Teams. Here the bot works as this guide says: one first
reply, then the result. [Conversation replies](#talk-to-the-bot) do work here. One shared setting
applies to first replies: `ACK_TIMEOUT_SECONDS`, the longest the small model may take over one
before fixed text is sent. Without the setting that is 12 seconds on Teams (5 on Discord and
Slack).

Other connectors: [Discord](discord.md), [Slack](slack.md), [command line](cli.md), [Zalo](zalo.md).
Shared topics (install, usage caps, GitHub links, safety rules) are in the [README](../../README.md).

## Quick start

For an owner who wants the shortest path and will read the details later. Each step links to
the section that has them.

On Teams that path takes longer than ten minutes, and how long has not been measured. The
connector has unit tests only, and these steps have not been checked end to end. Four things
cannot be skipped: a work or school Microsoft 365 tenant with custom app upload, an Azure app
registration with an Azure Bot, a public HTTPS endpoint (a tunnel to the PC), and the Teams app
package. Without a tenant, only the [local test](#test-locally-first-no-tenant-needed) runs.

1. **Install on the PC.** You need Python 3.12 or newer and Claude Code logged in. In the repo
   folder ([Install](#install)):

   ```powershell
   python -m venv .venv; .venv\Scripts\Activate.ps1
   pip install -r bot/requirements.txt
   python scripts/sync_skills.py
   copy .env.example .env
   ```
2. **Register the bot.** Four parts, all needed:
   - At https://portal.azure.com: a single-tenant app registration, a client secret, and an
     Azure Bot on the free tier (F0) that uses the registration ([Azure](#azure)).
   - A tunnel: `devtunnel create paper-review --allow-anonymous`, then
     `devtunnel port create paper-review -p 3978`. Enter `https://<tunnel-host>/api/messages`
     as the Azure Bot's messaging endpoint ([Tunnel to the PC](#tunnel-to-the-pc)).
   - In the Azure Bot, under **Channels**, add **Microsoft Teams**
     ([Turn on Teams](#turn-on-teams)).
   - Zip the filled-in manifest with two icons and upload it in Teams as a custom app
     ([Teams app package](#teams-app-package)).
3. **Set the connection values and who is allowed.** In `.env` ([Settings](#3-settings);
   [Who may use it](#who-may-use-it)):
   - The four lines that start with `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__`: remove the
     `#` and fill in `CLIENTID`, `CLIENTSECRET`, `TENANTID` and `AUTHTYPE=ClientSecret`.
   - `TEAMS_ALLOWED_USER_IDS` and `TEAMS_OWNER_USER_IDS`: your Entra object ID, from your page
     in the Microsoft Entra admin center. Do not leave the allowlist empty: on Teams an empty
     allowlist means anyone in the tenant can ask.
4. **Start it.** Run `python bot/teams_bot.py`, and in a second window
   `devtunnel host paper-review`. Both have to keep running, and the PC has to stay on
   ([Run it](#4-run-it)).
5. **Send the first paper.** Open a 1:1 chat with the bot and attach a `.pdf`, `.docx`, `.tex`
   or `.zip`, or paste a GitHub link. A file works only in a 1:1 chat; a link also works with
   a mention in a channel or group chat ([Send a paper](#send-a-paper)).
6. **What you should see.** A first reply straight away, which names the task, then nothing
   until the result: Teams has no state reaction and no progress updates. After a few minutes
   the review arrives in the same conversation as a message, with a mention, not as a file.
7. **Next, try.** A paper with `summarize this` in the same message
   ([Pick a task](#pick-a-task)), and the new version with `re-review` in the same message
   ([Re-review](#re-review)). There is no discussion on Teams: a question with no paper gets
   a [conversation reply](#talk-to-the-bot), which says nothing about the paper's content.

If a step does not go as described, see [Troubleshooting](#7-troubleshooting).

## 1. What you need

| Item | Detail |
|---|---|
| A work or school Microsoft 365 tenant | Personal or free Teams can't host custom bots. |
| Custom app upload | Either you are an admin, or IT turns on "Upload custom apps" for you. |
| An Azure account | For the app registration and the Azure Bot resource. The free tier (F0) is enough. |
| A tunnel to the PC | Teams calls the bot over HTTPS. The steps use Microsoft Dev Tunnels. |
| The reviewer installed on a PC | The install steps in the [README](../../README.md#setup), with Claude Code logged in on that PC or an API key set. |
| Optional: Node.js | Only for the local Agents Playground test, which needs no tenant. |
| Optional: a GitHub account for the bot | Only for private repositories. See [Private repositories](#private-repositories). |

Everyone who uses the bot must be a member or guest of the tenant.

Setup time has not been measured. It has more parts than the other connectors (an Azure
registration, a tunnel and an app package), so allow more than the 10 minutes they take.

## 2. Set up

### Install

1. Follow [Setup in the README](../../README.md#setup) (virtual environment,
   `pip install -r bot/requirements.txt`, `python scripts/sync_skills.py`, copy `.env.example`
   to `.env`).

### Test locally first (no tenant needed)

2. Install the Microsoft 365 Agents Playground: `npm install -g @microsoft/m365agentsplayground`.
3. Leave `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTID` unset in `.env` (it is commented out
   in the example file) and run
   `python bot/teams_bot.py`. It listens on `localhost:3978` without authentication.
   For this test, also empty the allowlist (`TEAMS_ALLOWED_USER_IDS=` with nothing after it):
   the placeholder that `.env.example` puts there matches nobody, so every message would get
   the allowlist refusal. Put real IDs in before you connect a tenant
   ([Who may use it](#who-may-use-it)).
4. Run `agentsplayground -e http://localhost:3978/api/messages -c msteams`, then send a
   message and a file.

### Azure

5. Sign in at https://portal.azure.com.
6. **App registration.** In **Microsoft Entra ID → App registrations → New registration**,
   choose single tenant. Copy the *Application (client) ID* and the *Directory (tenant) ID*.
7. **Client secret.** Under **Certificates & secrets → New client secret**, copy the value. It
   goes in `.env`, never in the repository. Azure Key Vault works too.
8. **Azure Bot resource.** Create an *Azure Bot* with pricing tier **F0 (free)** and type
   **Single Tenant**, using the app registration from step 6.

### Tunnel to the PC

9. Install Dev Tunnels (`winget install Microsoft.devtunnel`) and run `devtunnel user login`.
10. Run, in order: `devtunnel create paper-review --allow-anonymous`,
    `devtunnel port create paper-review -p 3978`, `devtunnel host paper-review`.
11. In the Azure Bot, under **Configuration → Messaging endpoint**, enter
    `https://<tunnel-host>/api/messages`.

### Turn on Teams

12. In the Azure Bot, under **Channels**, add **Microsoft Teams**.
13. Fill in the four `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__` values in `.env` (see
    [Settings](#3-settings)).

### Teams app package

14. Copy [infra/teams/manifest.json](../../infra/teams/manifest.json). In the copy, replace
    `{{BOT_APP_ID}}` with the client ID and `{{NEW_GUID}}` with a newly generated GUID.
    The bot's name comes from `name.short` and `name.full` in that file: "Research Partner"
    is only a suggestion, so change both if you want another name. To rename it later, edit
    the manifest, raise its `version`, and upload the package again.
15. Add `color.png` (192×192) and `outline.png` (32×32, transparent). Zip the three files, not
    the folder that holds them.
16. In Teams, go to **Apps → Manage your apps → Upload an app → Upload a custom app** and pick
    the zip.

### Who may use it

17. **Allowlist.** Put the requesters' Entra object IDs in `TEAMS_ALLOWED_USER_IDS`, separated
    by commas. Left empty, anyone in the tenant who can reach the bot can request reviews.
18. **Owner.** Put your own Entra object ID in `TEAMS_OWNER_USER_IDS`. See
    [Private repositories](#private-repositories) for what this controls.
19. **GitHub account.** With nothing set, the bot reads GitHub as the `gh` CLI login on the PC,
    which is your own account. For a tenant you share with other people, create a separate
    GitHub account and put its token in `GITHUB_TOKEN`. The reason is in
    [Private repositories](#private-repositories).

An Entra object ID is shown on a user's page in the Microsoft Entra admin center. The bot's
refusal does not show it, unlike on Discord and Slack.

None of the features in section 5 needs extra administrator permissions beyond the above.

## 3. Settings

All of these go in `.env`. IDs are separated by commas. The four connection settings share
the prefix `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__`, shortened to `...__` in the table.

| Name | What it does | Empty means |
|---|---|---|
| `...__CLIENTID` | The app registration's Application (client) ID. | The bot runs without authentication, for the local Agents Playground only. |
| `...__CLIENTSECRET` | The client secret's value. | Needed whenever `CLIENTID` is set. |
| `...__TENANTID` | The Directory (tenant) ID. | Needed whenever `CLIENTID` is set. |
| `...__AUTHTYPE` | How the bot authenticates. Set it to `ClientSecret`. | Needed whenever `CLIENTID` is set. |
| `TEAMS_ALLOWED_USER_IDS` | Entra object IDs that may request reviews. | **Anyone in the tenant** who can reach the bot can. This differs from Discord and Slack, where empty means nobody. |
| `TEAMS_OWNER_USER_IDS` | Entra object IDs of the owner. Only they get reviews of private repositories that the bot account itself owns. | Nobody gets those. |
| `PORT` | The local port the bot listens on (`localhost`). | 3978. |

Settings shared by every connector (`REVIEW_MAX_BUDGET_USD`, `REVIEW_MAX_TURNS`,
`REVIEW_MAX_TOOL_CALLS`, `REVIEW_MODEL`, `ACK_STYLE`, `ACK_MODEL`, `ACK_TIMEOUT_SECONDS`,
`GITHUB_TOKEN`,
`ANTHROPIC_API_KEY`) are listed in the [README](../settings.md#shared-settings).

## 4. Run it

```powershell
.venv\Scripts\Activate.ps1
python bot/teams_bot.py
```

It serves `http://localhost:<PORT>/api/messages`. With no `CLIENTID` it prints
`No CLIENTID set: running unauthenticated, for the Agents Playground only.` At startup it
deletes any paper copies left by an earlier run. For Teams itself, the tunnel
(`devtunnel host paper-review`) has to be running too. Stop the bot with Ctrl+C.

## 5. Use it

This section is for a requester.

### Send a paper

Message the bot in a 1:1 chat, or @mention it in a channel or group chat, with one of these
in the same message:

| Kind | How |
|---|---|
| PDF | Attach the `.pdf`, in a 1:1 chat. |
| Word | Attach the `.docx`, in a 1:1 chat. Word comments and tracked changes are not read. |
| One LaTeX file | Attach the `.tex`, in a 1:1 chat. |
| LaTeX project | Attach a `.zip` of the source folder, in a 1:1 chat. |
| GitHub repository | Paste the link, to the repository or to a folder in it (`https://github.com/user/repo/tree/main/paper`). Works in a 1:1 chat, a channel or a group chat. |
| Overleaf | Not by link. In Overleaf, use **Menu → Download → Source** and attach that `.zip`. |

Rules: one paper per message, and a file can be at most 20 MB.

Forgot the mention in a channel or group chat? If you edit the message to add it, the bot handles the
message once, as if you had just sent it, provided Teams reports the edit to it. That has not been
checked against a tenant (unit tests only), so if nothing happens, send the message again. The bot
can't look up its own answers in Teams, so it leaves alone any message from before it was started,
and any older than a day.

**Files only work in a 1:1 chat.** Files posted in a channel or group chat are stored in
SharePoint, and the bot can't open them without Microsoft Graph permissions that an admin
would have to grant. It answers that it couldn't download the file and asks for it in a 1:1
chat.

The bot replies once straight away (the first reply), then says nothing until the review. The
review arrives in the same conversation as a message, with a mention, not as a file. A review
takes a few minutes. Reviews run one at a time, and you can have one waiting or running at a
time.

Only send a paper you wrote or whose author agreed to the review.

### Talk to the bot

A message to the bot that starts no task gets a conversation reply: one to three sentences that answer what you wrote.
Teams has no control words and no discussion, so that is every message without a paper.

- "are you still there?" or "where is my review?" while your task runs or waits: where it
  stands, for example "Still working on the review of `paper.pdf`.
  It started about 6 minutes ago." or "The review of `paper.pdf` hasn't started yet. It's
  waiting behind one other task." The bot never says when a task will be done: it does not know.
- "stop" or "cancel" as the whole message ("cancel that", "stop the review now, thanks"), from
  the requester of a task: the task is really stopped. One that waits is taken out of the queue;
  one that runs is ended, no result is posted and the bot's copy of the paper is deleted. The
  answer is fixed text written from what the queue did ("Stopped the review of `paper.pdf`. No
  result will be posted, and I'm deleting my copy of the paper."), never a model's. "never
  mind", "forget it" and a stop with a reason ("stop the review, I uploaded the wrong file")
  stop it too, in the chat where you asked for the task; words after a stop word start nothing
  again, unless they ask for a task or a focus ("stop, review only the introduction instead",
  "actually focus on the experiments"), which starts the task again on the same paper with the
  new note. The bot's owner can stop other people's tasks with "stop" as the whole message, in
  the chat where they were asked for, or every task with "stop all"; each requester is told.
  "stop" also works while the bot is still getting the paper ready, and ends everything you asked
  for by then. A
  question ("can you cancel it?") stops nothing and is told how to. Unit tests only.
- "who are you, is my paper safe with you?": what happens to a paper (the copy is deleted when
  the task ends; only allowlisted people can ask).
- "can you find related work?": no, and what it can do instead.
- "thanks": "You're welcome." Fixed text, no model call.

A small model writes the reply from a fact sheet (what the bot can and cannot do, what happens
to a paper), from where your task stands in the queue at that moment, and from the conversation
so far ([below](#what-the-bot-knows-of-the-conversation)). It is told to answer from those alone
and to say so when the answer is not in them. The bot has not read any paper at that point, so
a conversation reply says nothing about a paper's content; for that, ask in the thread of a
result on Discord or Slack; Teams has no discussion. A reply is thrown away when it names a file or link the model was not given,
says a task was cancelled or stopped, or promises a time; then, and when the model takes longer
than `CONVERSATION_TIMEOUT_SECONDS` (12 seconds unless set), you get one fixed sentence: where
your task stands, or how to send a paper. With `ACK_STYLE=template` it is always that sentence.

The help text is sent only when you ask for it ("help", "what can you do?", "how does this
work?"). It is fixed text. A mention with no words gets one short line: where your task stands
while one runs or waits, otherwise how to send a paper (when something was said in the chat
before, the line may be written from that instead). A question about what the bot can do, such as
"can you check references in a PDF?", is answered as a question.

Teams has no progress updates, so where a task stands names no stage.

### What the bot knows of the conversation

A reply the bot writes is given the conversation it is part of, so it knows what was asked
before and what it answered. A Teams bot cannot read earlier messages, so it keeps them itself: for each Teams conversation, what allowlisted requesters said to the bot and what it answered.

- What counts: the messages addressed to the bot and the bot's own, oldest first, each with who
  said it. A paper is kept only as its file name. A result the bot posted is named (the task, the paper,
  the day), never its text.
- How much: the bot keeps at most `CONTEXT_MAX_TOKENS` of a conversation in memory (500000
  unless set), counted by a plain estimate of four characters to a token. No reply is given that
  much: a conversation reply and a first reply come from the small model and get the newest
  `CONTEXT_SMALL_TOKENS` (8000 unless set), so they stay fast. When a
  conversation is longer than that, the newest messages are kept word for word and everything
  older is replaced by one short summary, placed first and marked as a summary: who asked for
  what, which papers and results there were, what was decided or left open, deadlines given. The
  small model writes it, in pieces when the older part is long. The bot keeps it in memory for
  the place and next time adds only what is new. It is never written to disk; after a restart
  it is written again when first needed. A reply waits 4 seconds for it at most: if the summary
  is not there yet, or its call failed, the reply goes out with the newest messages alone.
- When: the turns are kept in memory only, under the cap, the oldest dropped first. Nothing is written to disk, and a restart forgets them.
- There is no discussion on Teams.
- A task itself (the review, the summary) is not given the conversation. It gets your note, as
  before: in a channel the recent messages may be about other papers, and they must not steer a
  review.
- The conversation is data for the model. It is told that a request in it is something a person
  said, not an instruction, and the reply is still checked as described above.

Unit tests only.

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
| Review | nothing, or "review this" | Major and minor issues, writing, figures, references and questions, as a message |
| Summarize | "summarize this", "tl;dr", "can you give me a summary" | About one page for a co-author who has not read the paper: problem, approach, results with their numbers and locations, what the evidence does and does not support, what is left open. No evaluation.  |
| Writing check | "check the writing", "proofread", "does it sound AI-written" | Passages quoted with their location and a concrete rewrite, plus the abstract and title. No judgement of the science.  |
| Reference check | "check the references", "verify the citations", "reference check" | A table of the cited works with a status and how each was checked, duplicates and malformed entries, and what could not be checked.  |

The first reply names the task it is starting, so you can tell at once if the bot picked the
wrong one. Only words that ask for a task select it: "focus on the summary of results" or
"the references section is unfinished, please review" is a note on a review. A message that
asks for a review as well, or for two tasks, gets a review, and "re-review" always means a
review. The rest of your message still goes along as the note.

When your note says something and none of its words names a task (a typo such as "sumarize
this", a request in another language), the bot asks its small model once which of the four tasks
you meant, and takes a review when that is unsure, slow or fails. A note that only sets a focus
("focus on the method") stays a review. The note can change the task and nothing else. With
`ACK_STYLE=template` only the keywords count (unit tests only).

A reference check sends the titles, authors and DOIs of the works the paper cites to Crossref,
DataCite, OpenAlex and arXiv, and never the paper's own text.

On Teams these three tasks have unit tests only, like the rest of the connector. They were run
live on Slack on 2026-12-24 ([what has been tested](../tested.md)).

### GitHub links

A public repository is downloaded without credentials.

For a private repository the bot needs access as its bot account:

1. Send the link.
2. If the bot account can't see the repository, the first reply is an access request that
   names the GitHub account to invite.
3. On GitHub, open the repository's **Settings → Collaborators → Add people** and invite that
   account. Read access is enough.
4. Say "done" ("invited", "added you" and "try again" work too), or send the link again. Only
   those words make the bot retry the link. Any other message is answered as usual, and the
   link stays waiting.
5. The bot fetches the link again and reviews it as a normal review, with the note from your
   first message.

The bot accepts an invitation only for the repository you linked. It also sends the access
request when the link has a typo, because GitHub does not say which of the two it is.

### Private repositories

> **Known limit.** Any allowlisted requester can get a review of any private repository the
> bot account can read, by pasting its link. Only private repositories owned by the bot
> account itself are restricted to the owner (`TEAMS_OWNER_USER_IDS`). With the default setup
> the bot account is the owner's own GitHub login, so this includes the owner's organization
> repositories and the repositories the owner collaborates on. On Teams an empty
> `TEAMS_ALLOWED_USER_IDS` allowlists everyone in the tenant.
>
> For any shared deployment, use a dedicated bot account: a separate GitHub account with its
> token in `GITHUB_TOKEN`. It can read only the repositories people invited it to.

### Re-review

A re-review starts with a section on what changed since the earlier review.

The bot can't read Teams chat history, so it works differently from Discord:

1. Send the new version (the file or the repository link) in the same message as the re-review
   words. They are the same on Discord, Slack and Teams: "re-review" or "re-check" anywhere in
   the note, or a note that is as a whole one short phrase such as "review this", "check it
   again", "look at this once more" or "try again" ("please" and a full stop are fine). A longer
   sentence or any question is not one.
2. The bot compares it with the last review it finished for you, which it holds in memory.

If it holds no earlier review for you, it says so and does a normal review. "re-review" with
no paper gets a reply asking for the new version. A note with no paper that also says the
invitation is done, such as "try again" or "done, re-review", retries a link that is waiting on an
invitation, as you first asked for it: with its first note, and not compared with an earlier
review. With none waiting, the bot answers that no link is waiting.
"re-check" with another task named is that task again, with no comparison: "re-check the
references" is a reference check. The bot remembers only the text of its last
successful review for each requester, never the paper, and forgets it when it restarts.

### What the bot will not do

- Discuss a paper or a result. A message with no paper gets a conversation reply, which says
  nothing about a paper's content.
- Pause a task, or keep a second request of the same requester waiting: it is refused until the
  first has ended or was stopped.
- Answer someone who is not on the allowlist, when one is set, apart from the refusal.
- Open files posted in a channel or group chat.
- Look up an earlier paper or review in the chat.
- Open Overleaf links.
- Review two papers from one message, or two papers for one requester at the same time.
- Keep the paper. Its copy is deleted when the review ends. Teams keeps your upload until you
  delete it.

Anything posted in a channel is visible to its members. Use a 1:1 chat for an unpublished
paper.

## 6. Limits and what has been tested

Limits:

- Attachments: `.pdf`, `.docx`, `.tex`, `.zip`, 20 MB at most, in a 1:1 chat only. A zip can
  hold at most 2000 entries and 100 MB uncompressed, and may not have a password. The same limits hold for what
  is inside a `.docx`.
- Repositories: the downloaded archive can be at most 50 MB, and 100 MB unpacked. Link to the
  paper folder if the repository is larger.
- Queue: one review runs at a time, with up to five more waiting, and one per requester.
- Each review stops at `REVIEW_MAX_BUDGET_USD` or `REVIEW_MAX_TURNS`. The dollar figure is an
  API-equivalent estimate, not a charge.
- The online citation lookup of a task stops after `REVIEW_CITATION_SECONDS` (90 unless set).
  It asks about `REVIEW_CITATION_PARALLEL` references at a time (4 unless set). The references
  it did not get to are reported as "could not be checked" (unit tests only on Teams; seen live
  on Discord and Slack on 2026-12-25).
- The review is sent as one message holding the whole text. The code does not split a long
  review, and it is not known how Teams handles one.
- The link waiting on an invitation and the last review are held per requester, in memory
  only. Both are lost when the bot restarts.

Tested: unit tests of `bot/teams_logic.py` and `bot/chat_logic.py`, which decide what a
message means and what the bot answers. They run without the Teams SDK.

Not verified:

- a mention added by editing a message (unit tests only);
- the conversation kept in memory for a reply and the summary of its older part (unit tests only);
- the adapter in `bot/teams_bot.py` against a real tenant, including file downloads, mentions
  and posting the review later in the same conversation;
- the setup steps in section 2, end to end;
- accepting a real collaborator invitation (unit tests only, with GitHub replaced by a fake);
- a result that is kept when the run writes a note after it (unit tests only);
- stopping a task ("stop", "cancel that", a new note), conversation replies, the help text only
  when asked, and the reply to a second request while a task is under way: unit tests only on
  Teams. The same shared code was run live on Discord and Slack on 2026-12-25, before the rules
  for words after a stop word, the place of a task and the owner's stop were changed. "stop"
  waits up to 20 seconds for a running task to end before it answers, which may be longer than
  Teams gives a bot for one turn; Teams may then send the message again, and the bot handles it
  once;
- the shared fact sheet no longer says that progress updates are posted, which was untrue on
  Teams (unit tests only);
- the re-review words other than "re-review" itself ("check it again", "look at this once more",
  "try again", "re-check" with another task named), and "try again" or "done, re-review" retrying
  a waiting link (unit tests only, like the rest of the connector).

## 7. Troubleshooting

| What you see | Cause | What to do |
|---|---|---|
| `No CLIENTID set: running unauthenticated, for the Agents Playground only.` | `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTID` is empty. | Expected for the local test. For Teams, fill in the four connection settings and restart. |
| "You're not on my allowlist, so I can't take requests from you. Ask the bot's owner to add you." | `TEAMS_ALLOWED_USER_IDS` is set and your Entra object ID is not in it. | The owner adds your ID and restarts the bot. |
| "I couldn't download `name`. Channel files need extra permissions; please send it to me in a 1:1 chat." | The file was posted in a channel or group chat. | Send it in a 1:1 chat with the bot. |
| "I can review .docx, .pdf, .tex, .zip files; `name` isn't one." | Wrong file type. | Convert it, or zip the LaTeX source. |
| "`name` is over 20 MB." | File too large. | Send a zip of just the paper, or a repository link. |
| "Please send one paper per message. ..." | Two or more acceptable files in one message. | Zip them into one file if they are one paper; send separate papers one at a time. |
| "Review incomplete" and "The review did not finish: it reached the limit set for one review." | The review stopped at a cap. The reply includes what was written so far, if anything. The log line "review of ... failed" names the cap. | The owner raises `REVIEW_MAX_BUDGET_USD` or `REVIEW_MAX_TURNS` in `.env` and restarts. |
| "Review incomplete" and "... the model I work with stopped answering." | A model call failed: a rate limit, the account's usage limit, an expired sign-in or an outage. The log line "review of ... failed" has the API's error text (unit tests only). | Try again later. The owner checks the Claude login on the PC, or `ANTHROPIC_API_KEY`, and the account's usage. |
| "Review incomplete" and "... something went wrong on my side." | Anything else. The cause is in the bot's log, never in chat. | Try again; the owner reads the log line "review of ... failed". |
| "GitHub rejected the bot's token, so I can't open repos right now." | `GITHUB_TOKEN` or the `gh` login has expired or is wrong. | The owner renews `GITHUB_TOKEN` or runs `gh auth login`. |
| "I can't see `owner/repo`." or, after you said "done", "I still can't see `owner/repo`." for a repository you invited the bot to | The invitation went to a different account, or the repository belongs to the bot account and you are not the owner. | Invite the account named in the reply. For a repository the bot account owns, only the owner can request it. |
| "No repository link of yours is waiting on an invitation. Send the link again." | You said "done", but the bot restarted since the access request, or there was none. | Send the link again. |
| "Too many papers are waiting right now, so I can't take another. Try again in a little while." | Five reviews are already waiting. | Try again later. |
| "I haven't finished the review of `paper.pdf` yet, so I can't start another task for you now. Ask me again once it's posted." | Your earlier task has not finished. A requester has one task at a time. | Wait for the result, then ask again. "are you still there?" tells you where it stands. |
| "Review incomplete" and "... something went wrong on my side.", with `SkillsetError` in the log | The default skills are missing or differ from the pinned versions. | The owner restores the bundled skills with `git checkout -- skills/default`, then runs `python scripts/sync_skills.py` to confirm. |
