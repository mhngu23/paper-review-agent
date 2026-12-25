# Zalo guide

How to set up, run and use the review bot on Zalo, through the Zalo Bot Platform. The bot
answers in a private chat with one person. Groups are written for but are a beta at Zalo.

> **Status: unit tests only; not run against Zalo.** The connector was written from Zalo's
> documentation as it stood on 2026-12-25. Nothing below has been tried with a real bot.
> [Section 6](#6-limits-and-what-has-been-tested) lists what a live run has to settle, and
> [the live check](#live-check) is the script for it.

**Different on Zalo.** A file cannot carry your words, so [you write them right after the
file](#send-a-paper). There are no state reactions, no threads, no discussion of a result and no
watched papers, which the [Discord](discord.md) and [Slack](slack.md) guides describe.

Other connectors: [Discord](discord.md), [Slack](slack.md), [Teams](teams.md),
[command line](cli.md). Shared topics (install, usage caps, GitHub links, safety rules) are in
the [README](../../README.md).

## Quick start

For an owner who wants the shortest path and will read the details later.

1. **Install on the PC.** You need Python 3.12 or newer and Claude Code logged in. In the repo
   folder:

   ```powershell
   python -m venv .venv; .venv\Scripts\Activate.ps1
   pip install -r bot/requirements.txt
   python scripts/sync_skills.py
   copy .env.example .env
   ```
2. **Create the bot in Zalo**, on your phone ([Create the bot](#create-the-bot)): search for the
   official account **Zalo Bot Manager**, choose **Tạo bot** in its menu, and give a name that
   starts with `Bot`. Zalo sends you the token as a message.
3. **Put the token in `.env`** as `ZALO_BOT_TOKEN`. It goes nowhere else: not in a chat, not in
   the repository.
4. **Check the token:** `python scripts/zalo_smoke.py`. It should end with `The token works.`
5. **Start the bot:** `python bot/zalo_bot.py`. No tunnel or public address is needed. Read
   [the note on a second connector](#4-run-it) first if another one runs on this PC.
6. **Allow yourself.** Write anything to the bot in Zalo. It answers that you are not on the
   allowlist and gives your Zalo ID. Put that ID in `ZALO_ALLOWED_USER_IDS` and
   `ZALO_OWNER_USER_IDS`, then stop the bot (Ctrl+C) and start it again.
7. **Send the first paper.** Attach a `.pdf`, `.docx`, `.tex` or `.zip`, then write what you want
   within about 20 seconds, for example `summarize this`. Write nothing and you get a review.
8. **What you should see.** An answer that it has the file, a second one that names the task, up
   to four progress updates, then the result: a message when it is short, else a `.txt` file.

Then run [the live check](#live-check). If a step does not go as described, see
[Troubleshooting](#7-troubleshooting).

## 1. What you need

| Item | Detail |
|---|---|
| A Zalo account on a phone | It creates the bot and receives its token. |
| The reviewer installed on a PC | The install steps in the [README](../../README.md#setup), with Claude Code logged in on that PC or an API key set. |
| Optional: a second Zalo account | To check what a second requester and a stranger see. |
| Optional: a GitHub account for the bot | Only for private repositories. See [GitHub links](../github-links.md). |

Zalo's free plan (Basic) allows 3 bots, and for each bot 50 users, 3000 sent messages a month and
3 groups (beta), as [Zalo's home page](https://bot.zaloplatforms.com/) gave it on 2026-12-25.

## 2. Set up

### Create the bot

From [Zalo's own steps](https://bot.zaloplatforms.com/docs/create-bot/):

1. In the Zalo app, search for the official account **Zalo Bot Manager**.
2. Choose **Tạo bot** in the menu of its chat. That opens **Zalo Bot Creator**.
3. Enter the bot's name. It has to start with `Bot`, for example `Bot Research Partner`.
4. Tap **Tạo Bot**. Zalo sends the bot's details and its token to your Zalo account.
5. Put the token in `.env` as `ZALO_BOT_TOKEN`. Anyone who has it controls the bot. If it leaks,
   reset it in the settings of Zalo Bot Creator; Zalo then sends a new one.

Zalo's documentation names no review or approval step.

### Who may use it

- **Allowlist.** Put the requesters' Zalo IDs in `ZALO_ALLOWED_USER_IDS`, separated by commas.
  Empty means nobody. A person who is not on it is told so and shown their ID, once an hour at
  most, which they send to you.
- **Owner.** Put your own ID in `ZALO_OWNER_USER_IDS`. Only an owner gets reviews of private
  repositories that the bot account itself owns. An owner can stop other people's tasks: "stop"
  stops those asked for in the same chat, "stop all" every task, also a file that still waits for
  its note or is being downloaded. Each requester is told. That works also for an owner who is
  not on the allowlist, and nothing else does.

Tell the people you allow that they are talking to an AI system and what happens to a paper.
[Zalo's terms](https://bot.zaloplatforms.com/docs/terms/) make that the bot owner's duty. The help
text covers the paper, and every result says that an AI model wrote it.

## 3. Settings

All of these go in `.env`.

| Name | What it does | Empty means |
|---|---|---|
| `ZALO_BOT_TOKEN` | The bot's token. | The bot does not start. |
| `ZALO_ALLOWED_USER_IDS` | Zalo IDs that may ask for tasks. | Nobody can. |
| `ZALO_OWNER_USER_IDS` | Zalo IDs of the owner. | Nobody has the owner's rights. |
| `ZALO_BOT_NAME` | The bot's name exactly as a mention in a group shows it, without the `@`. The bot takes it out of a message, so that "@Bot Research Partner stop" is read as "stop". Only for groups. | The name stays in the message, and "stop" or "done" in a group is not understood. |

Settings shared by every connector are in [Login, usage caps and
settings](../settings.md#shared-settings).

## 4. Run it

```powershell
.venv\Scripts\Activate.ps1
python bot/zalo_bot.py
```

It asks Zalo for new messages all the time (long polling), so it needs no public address. Zalo's
documentation recommends polling for development and a webhook for production, "to avoid missing
events". Zalo's own OpenClaw plugin polls too. The PC has to stay on.

> **Another connector on the same PC.** All connectors share one temporary folder. At its start each
> deletes only what nothing was written to for two hours, so it leaves the copies of a task that
> another connector is running. Copies left by a crash go at the first start after those two hours.
> Each connector has a queue of its own, so two of them can run two tasks at the same time.

A bot can have polling or a webhook, not both. If a webhook is set the bot says so and does not
start; `python bot/zalo_bot.py --delete-webhook` takes it off, once. Two programs must not poll
with the same token.

## 5. Use it

This section is for a requester.

### Send a paper

| Kind | How |
|---|---|
| PDF, Word, one LaTeX file | Send the `.pdf`, `.docx` or `.tex` in a private chat with the bot. |
| LaTeX project | Send a `.zip` of the source folder, in a private chat. |
| GitHub repository | Paste the link, to the repository or to a folder in it. Your note can be in the same message. |
| Overleaf | Not by link. In Overleaf, use **Menu → Download → Source** and send that `.zip`. |

One paper at a time, 20 MB at most. Whether Zalo passes on all four file types is not documented.

**A file and its note.** On Zalo they are two messages. Either order works:

- The file, then your words: the bot says it has the file and waits about 20 seconds. What you
  write in that time is the note, and the task starts at once. With nothing written, it is a
  review.
- Your words, then the file: "check the references" is kept for ten minutes and used for the
  paper you send next. A remark that names no task ("the method is new") is kept for two. If you
  sent another paper within the last day, the request may start on that one:
  see [Another task on the same paper](#pick-a-task).

A GitHub link sent in those 20 seconds replaces the file. The bot says so, and the words around the
link are the link's note. A request for another task while the file is still being downloaded changes
the task; it does not start a second one.

"stop", "never mind" or "stop, wrong file" in those 20 seconds means the task does not start, and
"stop, just summarize it" starts it with that request. A question ("how long does it take?")
is answered and is not taken for the note, unless the small model that tells the two apart does
not answer in time.

Only send a paper you wrote or whose author agreed.

### Pick a task

| Task | Say, for example |
|---|---|
| Review | nothing, or "review this" |
| Summarize | "summarize this" |
| Writing check | "check the writing" |
| Reference check | "check the references" |

Anything else you write is the focus: "focus on the method section". You can write in Vietnamese:
when none of the English words above is in the note, a small model works out which task you mean,
and takes a review when it is unsure. When the model does not answer within 8 seconds
(`TASK_CHOICE_TIMEOUT_SECONDS`), a review starts and the first reply says so in one English line and
how to get another task. With `ACK_STYLE=template` only the English words count.

**Another task on the same paper.** Write "check the references" after a review, without the
file. The bot says which paper it will use and waits about 20 seconds. If you send a new file or a
GitHub link in that time, the request is for that one. If you say "stop", nothing starts.
After a GitHub repository there is no such wait: the task starts on the repository at once.

The bot remembers for a day where Zalo keeps the file you sent last, not the file itself, and
downloads it again. When Zalo no longer serves it, the bot asks for the file and uses your request
for it when it comes.

### Re-review

Say "re-review", then send the new file. For a GitHub repository "re-review" alone is enough: the
bot fetches it again. It compares with the last review it finished for you, which it forgets when
it restarts.

### Stop a task

"stop" or "cancel" as the whole message ends your task, in whichever chat with the bot you say it:
nothing is posted and the bot's copy is deleted. It works while the file waits for your note, while
a request waits for a new paper, while the paper is downloaded, while the task waits behind another, and while it runs. "never mind", "forget it"
and a stop with a reason ("stop, I sent the wrong file") work in the chat where you asked for the
task.

"stop, review only the introduction instead" or "actually focus on the experiments" starts the task
again on the same paper with the new note. Other words after "stop" only stop it. These words have
to be in English.

### Private repositories

The bot asks you to invite its GitHub account, and tries again when you say "done". See
[GitHub links](../github-links.md).

### Talk to the bot

A message that starts no task gets a short answer from what the bot knows: where your task
stands, what it can do, what happens to a paper, what was said earlier in the chat. A question about
what it can do ("can you summarize papers?") is answered and starts nothing. It has not
read your paper at that point and says nothing about its content. "help" gives the help text.

Zalo gives a bot no earlier messages, so the bot keeps what was said to it and what it answered
in memory. Nothing of it is written to disk and a restart forgets it.

### In a group

Zalo calls groups a beta, and its group page says the feature is in internal testing. If your bot
can join one, the group's leader adds it from the link in Zalo Bot Creator. The bot then gets only
messages that mention it or reply to it. Send a GitHub link there, not a file: a file cannot
mention the bot. Everyone in the group sees the result.

## 6. Limits and what has been tested

- Tested: unit tests of `bot/zalo_logic.py` and `bot/zalo_bot.py`, with Zalo replaced by a fake
  built from its documentation.
- Each message the bot sends counts against the month's quota. A task usually takes 3 to
  7 messages: one or two at the start, up to four progress updates, the result. When the quota is used up the bot can't answer at all; the console says `Zalo error 429`.
- Zalo may refuse a text for "sensitive words" (error 423). The bot then tries the result as text,
  and says in the chat if that is refused too.
- Your upload passes through Zalo's servers and stays in the chat until you delete it there.
- An edited message is not seen: Zalo documents no event for it.
- Pictures and voice messages are not read. A sticker gets no answer.

### Live check

Zalo does not let a bot write to a bot, so a person sends these. Stop `bot/zalo_bot.py` first.

**What Zalo sends.** Run `python scripts/zalo_smoke.py --watch --again 600 --answer` and send the
bot the messages below. The script prints the shape of each update, never the text, a file name
or the token.

| Send | What to look for |
|---|---|
| "hello" | Your Zalo ID; a formatted answer and a file `sample.txt` that opens with its Vietnamese letters |
| A `.pdf`, a `.docx`, a `.tex` and a `.zip`, one by one | `message.file.received` for each, `download at once` with the right size, and whether `after 600 s` still works |
| The same files again, reading the console | The `host` of each file's address. Write it down: the bot accepts any public https host today, and the real one could be made the only one. `failed` for a good file can mean a redirect to plain http or to an address that is not public; the console line says which |
| A file with words, if the app offers it | `with words: True` would mean the wait is not needed |
| A pasted GitHub link, alone and with words | `holds a GitHub link: True` both times |
| In a group, if the bot can join: a mention, a reply to the bot, a file | Which of them arrive, and whether `ZALO_BOT_NAME` was found |

**What a requester sees.** Start `python bot/zalo_bot.py` and use a paper you may share.

| Send | What should come back |
|---|---|
| `help` | The help text |
| A `.pdf`, then `summarize this` within 20 seconds | "Got `...`", then a reply that names a summary, then the summary |
| `check the references`, without a file | "I'll start a reference check of `...`, the paper you sent last", and after about 20 seconds that task |
| `check the references`, then a new `.pdf` within 20 seconds | A reference check of the new paper and none of the old one |
| A `.pdf`, then a GitHub link within 20 seconds | "OK, I won't start on ...", then a review of the repository |
| A `.pdf` and nothing else | "Got `...`", a review starting after about 20 seconds, progress updates, and the review as a `.txt` file |
| `are you still there?` while it runs | Where the task stands |
| A `.pdf`, then `stop` within 20 seconds | "Stopped. The review of ... will not start ...", and no task |
| `stop` while a task runs | "Stopped the ...", and no result |
| `stop, just summarize it` while a review runs | "Stopped the ... and started it again ...", then one summary and no review |
| `re-review`, then the new version | A review that starts with what changed |
| `tóm tắt bài này giúp mình`, then a file | A summary |
| Anything, from a second Zalo account that is not allowed | The refusal with that account's ID. Needs a second account |

Write what happened, with the date, in [what has been tested](../tested.md).

## 7. Troubleshooting

| What you see | Cause | What to do |
|---|---|---|
| `Set ZALO_BOT_TOKEN in .env` | The token is missing or still `...`. | Put the token in `.env`. |
| `Zalo did not accept the bot: ...` | A wrong or reset token, or no connection. | Copy the newest token from Zalo's message. |
| `This bot has a webhook, ...` | A webhook is set for this bot. | Start once with `--delete-webhook`, if nothing else uses it. |
| "You're not on my allowlist ..." | Your Zalo ID is not in `ZALO_ALLOWED_USER_IDS`. | Send the ID in the message to the owner, who adds it and restarts the bot. |
| No answer at all | The bot is not running, another program polls with the same token, the quota is used up, or you were refused less than an hour ago. | Read the console. |
| "There's nothing I can read in that message ..." | A picture or voice message, or a file Zalo did not pass on. | Send the file as a `.zip`, or a GitHub link. |
| "I couldn't download ..." | Zalo no longer serves the file, or sent something that is not a file of that type. | Send it again. The owner reads the reason in the console. |
| A task is about to start on an older paper | You wrote the request first, and the new file has not come yet. | Send the new file within 20 seconds, or say "stop". |
| "The review of ... has ended, but Zalo refused to post all of the result here" | Zalo refused the text or the quota ran out. The number is Zalo's [error code](https://bot.zaloplatforms.com/docs/error-code/). | The owner reads the console. |
| A review started, but you wanted something else | Your words came after the 20 seconds. | Say "stop, check the writing instead". |
