# Discord guide

How to set up, run and use the review bot on Discord. The bot answers a direct message (DM),
or a message that @mentions it in a server channel, with one first reply and then the review.

Other connectors: [Slack](slack.md), [Teams](teams.md), [command line](cli.md).
Shared topics (install, usage caps, GitHub links, safety rules) are in the [README](../../README.md).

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
   mention the bot without the Message Content intent, and that is all the bot reads.
5. **Optional: make it private.** Under **Bot**, turn off **Public Bot** so only you can add it
   to servers.
6. **Invite it.** Under **OAuth2 → URL Generator**, pick the scope `bot` and the permissions
   *View Channels*, *Send Messages*, *Send Messages in Threads*, *Attach Files* and *Read
   Message History*. Open the generated URL and add the bot to your server.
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

## 3. Settings

All of these go in `.env`. IDs are separated by commas.

| Name | What it does | Empty means |
|---|---|---|
| `DISCORD_TOKEN` | The bot's token. | The bot prints `Set DISCORD_TOKEN in .env` and exits with code 2. |
| `DISCORD_ALLOWED_USER_IDS` | User IDs that may request reviews. | Nobody can. The bot prints a warning at startup. |
| `DISCORD_ALLOWED_CHANNEL_IDS` | Channel IDs where @mentions are answered. | Any channel the bot can see. DMs from allowlisted users always work. |
| `DISCORD_OWNER_USER_IDS` | User IDs of the owner. Only they get reviews of private repositories that the bot account itself owns. | Nobody gets those. |
| `DISCORD_TEST_BOT_IDS` | User IDs of test bots that are answered like a requester. A test bot must also be in `DISCORD_ALLOWED_USER_IDS`. | Every other bot is ignored. |
| `DISCORD_TEST_TOKEN` | The test bot's own token. Only `scripts/discord_smoke.py` reads it. | The smoke script can't run. The review bot is unaffected. |

Settings shared by every connector (`REVIEW_MAX_BUDGET_USD`, `REVIEW_MAX_TURNS`,
`REVIEW_MAX_TOOL_CALLS`, `REVIEW_MODEL`, `ACK_STYLE`, `ACK_MODEL`, `ACK_TIMEOUT_SECONDS`,
`GITHUB_TOKEN`,
`ANTHROPIC_API_KEY`) are listed in the [README](../settings.md#shared-settings).

## 4. Run it

```powershell
.venv\Scripts\Activate.ps1
python bot/discord_bot.py
```

It prints `logged in as <name> (id <id>)` when it is connected. At startup it deletes any
paper copies left by an earlier run. Stop it with Ctrl+C.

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
messages that mention it.

The bot replies once straight away (the first reply), then says nothing until the review. The
review arrives as a reply to your message, with a mention, as a file named `review-<name>.md`.
A review takes a few minutes. Reviews run one at a time, and you can have one waiting or
running at a time.

Only send a paper you wrote or whose author agreed to the review.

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
"the references section is unfinished, please review" is a note on a review. A message that
asks for a review as well, or for two tasks, gets a review, and "re-review" always means a
review. The rest of your message still goes along as the note.

A reference check sends the titles, authors and DOIs of the works the paper cites to Crossref,
DataCite, OpenAlex and arXiv, and never the paper's own text.

These three tasks have unit tests only so far; none has been run against a model.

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
| Reply to your earlier message that has the paper | That paper, fetched again | The bot's latest review addressed to you in the last 50 messages, if there is one |
| Say "re-review" or "review it again" with no paper | Your latest paper in the last 50 messages | The bot's latest review addressed to you in the last 50 messages, if there is one |

In a server, each of these needs a mention of the bot. For a repository link, "fetched again"
means the current state of the repository, so push the new version first.

Two things to know:

- A new paper sent as an ordinary message, not as a reply to a review, is always a normal
  review, even if the note says "re-review".
- In a server the bot can only read earlier messages that mentioned it, and its own.

### What the bot will not do

- Hold a conversation. Each message gets one first reply; a message with no paper gets the
  help text.
- Answer someone who is not on the allowlist, apart from the refusal that shows their user ID.
- Read server messages that don't mention it, or answer in channels outside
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
  entries and 100 MB uncompressed.
- Repositories: the downloaded archive can be at most 50 MB, and 100 MB unpacked. Link to the
  paper folder if the repository is larger.
- Queue: one review runs at a time, with up to five more waiting, and one per requester.
- Each review stops at `REVIEW_MAX_BUDGET_USD` or `REVIEW_MAX_TURNS`. The dollar figure is an
  API-equivalent estimate, not a charge.
- The link that is waiting on an invitation is held in memory. After a restart, "done" still
  works if your message with the link is among the last 50 in the chat and has not been
  reviewed since; otherwise the bot asks you to send the link again.
- The bot looks back 50 messages for an earlier paper or review.

Verified live on Discord on 2026-12-24, by a test bot posting in a server channel:

- a plain question with no paper;
- a `.zip` of LaTeX source with a note;
- a re-review by replying to the review;
- a private repository link from a requester who is not the owner (the access request);
- "done" after it (the retry);
- a public repository link.

Not verified:

- accepting a real collaborator invitation (unit tests only, with GitHub replaced by a fake);
- DMs with the current code;
- `.pdf` and `.docx` through Discord in that session (they have unit tests).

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

## 7. Troubleshooting

| What you see | Cause | What to do |
|---|---|---|
| "Sorry, you're not on this bot's allowlist. To be added, send its owner your Discord user ID" | Your ID is not in `DISCORD_ALLOWED_USER_IDS`. | Send the owner the ID in the reply. The owner adds it and restarts the bot. |
| No reply at all in a server | The message did not mention the bot, the channel is not in `DISCORD_ALLOWED_CHANNEL_IDS`, or the bot is not running. | Mention the bot, use an allowed channel, or check the bot's console. |
| "I can review .docx, .pdf, .tex, .zip files; `name` isn't one." | Wrong file type. | Convert it, or zip the LaTeX source. |
| "`name` is over 20 MB." | File too large. | Send a zip of just the paper, or a repository link. |
| "Please send one paper per message (zip several files together)." | Two or more acceptable files in one message. | Zip them into one file. |
| "Review incomplete", with "it reached the per-review usage cap" or "the per-review turn cap" | The review stopped at a cap. The reply includes what was written so far, if anything. | The owner raises `REVIEW_MAX_BUDGET_USD` or `REVIEW_MAX_TURNS` in `.env` and restarts. |
| "GitHub rejected the bot's token, so I can't open repos right now." | `GITHUB_TOKEN` or the `gh` login has expired or is wrong. | The owner renews `GITHUB_TOKEN` or runs `gh auth login`. |
| "I can't see `owner/repo`." for a repository you invited the bot to | The invitation went to a different account, or the repository belongs to the bot account and you are not the owner. | Invite the account named in the reply. For a repository the bot account owns, only the owner can request it. |
| "Private repos aren't set up on this bot" | The PC has no `GITHUB_TOKEN` and no `gh` login. | Send a zip, or the owner sets up a bot account. |
| "The queue is full right now. Please try again later." | Five reviews are already waiting. | Try again later. |
| "You already have a review in progress. I'll do one paper at a time." | Your earlier review has not finished. | Wait for it. |
| "The review failed: SkillsetError ..." | The default skills are missing or differ from the pinned versions. | The owner restores the bundled skills with `git checkout -- skills/default`, then runs `python scripts/sync_skills.py` to confirm. |
