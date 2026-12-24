# Slack guide

How to set up, run and use the review bot on Slack. The bot answers a direct message, or a
message that @mentions it in a channel it was added to, in a thread on that message: one
first reply, then the review.

> **Status: verified live on 2026-12-24** by a test bot in a public channel, including a
> re-review asked for inside a thread. Section 6 lists what was run and what is not verified.

Other connectors: [Discord](discord.md), [Teams](teams.md), [command line](cli.md).
Shared topics (install, usage caps, GitHub links, safety rules) are in the [README](../../README.md).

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

### Changing the app's permissions later

If the manifest in this guide gains a scope after you installed the app, add it by hand:

1. Open https://api.slack.com/apps and click **Research Partner**.
2. Click **OAuth & Permissions** and scroll to **Scopes → Bot Token Scopes**.
3. Click **Add an OAuth Scope** and add each new scope.
4. Slack shows a banner asking you to reinstall. Click it, then **Allow**.
5. If the **Bot User OAuth Token** on that page changed, paste the new one into `.env`.
6. Restart the bot.

**If you installed the app from the earlier manifest** (without `channels:history` and
`groups:history`): open the app at https://api.slack.com/apps, add the two scopes under
**OAuth & Permissions → Scopes → Bot Token Scopes**, then reinstall the app to the workspace
(**Install App → Reinstall to Workspace**). Until then Slack refuses to let the bot read a
channel thread, and a re-review asked for inside a channel thread gets the reply that asks you
to send the new version with the word "re-review". Everything else works as before.

### Reference: what the app is allowed to do

What each entry is for:

| Entry | Why the bot needs it |
|---|---|
| `app_mentions:read` + event `app_mention` | To receive a message that @mentions the bot in a channel it was added to. |
| `im:history` + event `message.im` | To receive direct messages sent to the bot, and to read a thread in a direct message when you ask for a re-review there. |
| `channels:history` (no event) | To read the thread of a message that mentions the bot and asks for a re-review, in a public channel the bot was added to. |
| `groups:history` (no event) | The same in a private channel. |
| `chat:write` | To post first replies in a thread. |
| `files:read` | To download the paper attached to a message, with the bot token. |
| `files:write` | To upload the review as `review-<name>.md`. |
| `messages_tab_enabled` | So people can send the bot a direct message at all. |
| `socket_mode_enabled` | Events arrive over the connection the bot opens; there is no request URL. |

**What the bot can read in a channel.** Slack sends the bot only two kinds of events: messages
that @mention it, and direct messages. The manifest does not subscribe to `message.channels`
or `message.groups`, so other channel messages are not delivered to it. The `channels:history`
and `groups:history` scopes do make the bot able to read the messages of a channel it was added
to through Slack's API. The code does that in one case only: when a message that mentions the
bot asks for a re-review inside a thread, it reads that thread.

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

Settings shared by every connector (`REVIEW_MAX_BUDGET_USD`, `REVIEW_MAX_TURNS`,
`REVIEW_MAX_TOOL_CALLS`, `REVIEW_MODEL`, `ACK_STYLE`, `ACK_MODEL`, `ACK_TIMEOUT_SECONDS`,
`GITHUB_TOKEN`,
`ANTHROPIC_API_KEY`) are listed in the [README](../settings.md#shared-settings).

## 4. Run it

```powershell
.venv\Scripts\Activate.ps1
python bot/slack_bot.py
```

At startup it deletes any paper copies left by an earlier run, then connects to Slack. Stop it
with Ctrl+C.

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

The bot replies once straight away (the first reply) in a thread on your message, or in the
thread your message is already in. It then says nothing until the review, which it uploads to
the same thread as `review-<name>.md`, with a mention. If the upload fails, it posts the
review as text in the thread instead. A review takes a few minutes. Reviews run one at a
time, and you can have one waiting or running at a time.

Only send a paper you wrote or whose author agreed to the review.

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

A reference check sends the titles, authors and DOIs of the works the paper cites to Crossref,
DataCite, OpenAlex and arXiv, and never the paper's own text.

These three tasks have unit tests only so far; none has been run against a model.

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

There are two ways to ask. Both need the word "re-review" or "review it again".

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

### What the bot will not do

- Hold a conversation. Each message gets one first reply; a message with no paper gets the
  help text.
- Answer someone who is not on the allowlist, apart from the refusal that shows their member
  ID. Their file is not downloaded.
- React to channel messages that don't mention it. It reads other messages only in the thread
  where you mention it and ask for a re-review, or name another task without a paper.
- Look up an earlier paper or review anywhere but that thread.
- Open Overleaf links.
- Review two papers from one message, or two papers for one requester at the same time.
- Keep the paper. Its copy is deleted when the review ends. Slack keeps your upload until you
  delete it.
- Answer other bots, or edited messages.

Anything posted in a channel is visible to its members. Use a direct message for an
unpublished paper.

## 6. Limits and what has been tested

Limits:

- Attachments: `.pdf`, `.docx`, `.tex`, `.zip`, 20 MB at most. A file over the limit or of
  another type is refused by name without being downloaded. A zip can hold at most 2000
  entries and 100 MB uncompressed.
- Repositories: the downloaded archive can be at most 50 MB, and 100 MB unpacked. Link to the
  paper folder if the repository is larger.
- Queue: one review runs at a time, with up to five more waiting, and one per requester.
- Each review stops at `REVIEW_MAX_BUDGET_USD` or `REVIEW_MAX_TURNS`. The dollar figure is an
  API-equivalent estimate, not a charge.
- The link waiting on an invitation and the last review are held per requester, in memory
  only. Both are lost when the bot restarts.
- A thread is read up to its first 1000 messages.

Verified live on Slack on 2026-12-24, by a test bot posting in a public channel:

- a plain question with no paper;
- a zip attached to a channel mention, with a note;
- a re-review by sending the file with the word "re-review";
- a re-review asked for inside the review's thread with nothing attached, after a bot restart:
  the bot took the paper and its own earlier review from the thread, and the new review opened
  with "Changes since the previous review";
- a private repository link (the access request);
- "done" after it (the retry).

Unit tests cover the rest: `bot/slack_logic.py` and `bot/chat_logic.py`, which decide what an
event means and what the bot answers, are tested without Slack's SDK.

Not verified live:

- the summarize, writing check and reference check tasks (unit tests only; not run against a
  model);
- a re-review asked for in a thread by someone other than the person who sent the paper (unit
  tests only; the live check above was the same person asking);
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

Don't post an unpublished paper in a channel other people can read.

## 7. Troubleshooting

| What you see | Cause | What to do |
|---|---|---|
| `Set SLACK_BOT_TOKEN and SLACK_APP_TOKEN in .env` at startup, exit code 2 | One or both tokens are missing. The message names the missing ones. | Fill them in (section 2, steps 3 and 4). |
| "Sorry, you're not on this bot's allowlist. To be added, send its owner your Slack member ID" | Your ID is not in `SLACK_ALLOWED_USER_IDS`. | Send the owner the ID in the reply. The owner adds it and restarts the bot. |
| The help reply to a channel mention that had a paper attached | Slack may not have sent the file with the mention. | The owner adds the events described under the [app manifest](#step-2-create-the-slack-app). Until then, send the paper in a direct message. |
| "I couldn't find an earlier paper of yours to review again." after "re-review" in a thread | The thread has no paper from you, or the bot could not read it: the app lacks `channels:history` (or `groups:history` in a private channel). | Send the new version with the word "re-review". The owner adds the scopes and reinstalls the app (see the [app manifest](#step-2-create-the-slack-app)). |
| "I couldn't download `name` from Slack." | The download with the bot token failed, for example because the `files:read` scope is missing, or the file is not stored on Slack (a Google Drive or other linked file). | Send it again or in a direct message. The owner checks the app's scopes. |
| "I can review .docx, .pdf, .tex, .zip files; `name` isn't one." | Wrong file type. | Convert it, or zip the LaTeX source. |
| "`name` is over 20 MB." | File too large. | Send a zip of just the paper, or a repository link. |
| "Please send one paper per message (zip several files together)." | Two or more acceptable files in one message. | Zip them into one file. |
| "Review incomplete", with "it reached the per-review usage cap" or "the per-review turn cap" | The review stopped at a cap. The reply includes what was written so far, if anything. | The owner raises `REVIEW_MAX_BUDGET_USD` or `REVIEW_MAX_TURNS` in `.env` and restarts. |
| "GitHub rejected the bot's token, so I can't open repos right now." | `GITHUB_TOKEN` or the `gh` login has expired or is wrong. | The owner renews `GITHUB_TOKEN` or runs `gh auth login`. |
| "I can't see `owner/repo`." for a repository you invited the bot to | The invitation went to a different account, or the repository belongs to the bot account and you are not the owner. | Invite the account named in the reply. For a repository the bot account owns, only the owner can request it. |
| "I don't have a repository link from you that's waiting on an invitation." | You said "done", but the bot restarted since the access request, there was none, or you sent the link in a different channel or direct message. | Send the link again. |
| "The queue is full right now. Please try again later." | Five reviews are already waiting. | Try again later. |
| "You already have a review in progress. I'll do one paper at a time." | Your earlier review has not finished. | Wait for it. |
| The review arrives as several text messages | The file upload failed, for example because the `files:write` scope is missing. | The owner checks the app's scopes. |
| "The review failed: SkillsetError ..." | The default skills are missing or differ from the pinned versions. | The owner restores the bundled skills with `git checkout -- skills/default`, then runs `python scripts/sync_skills.py` to confirm. |
