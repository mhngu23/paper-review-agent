# Slack setup checklist (free plan works, ~10 minutes)

**Status: the Slack front end is covered by unit tests only. It has not been run in a Slack
workspace yet**, so treat the first run as a test and expect to adjust something. The parts
no test can cover are listed at the end.

You need to be allowed to install apps in the workspace (the workspace owner, or an admin
approves it). The bot uses Socket Mode: it connects out from your PC to Slack, so it needs
no public URL, no tunnel and no Azure.

- [ ] **Create the app from the manifest.** At https://api.slack.com/apps, click **Create New App → From a manifest**, pick the workspace, choose YAML and paste the manifest below.
- [ ] **App token (`SLACK_APP_TOKEN`).** Under **Basic Information → App-Level Tokens**, click **Generate Token and Scopes**, add the scope `connections:write`, and copy the `xapp-...` token into `.env` as `SLACK_APP_TOKEN`. This token only opens the Socket Mode connection.
- [ ] **Bot token (`SLACK_BOT_TOKEN`).** Under **Install App**, click **Install to Workspace** and allow it. Copy the **Bot User OAuth Token** (`xoxb-...`) into `.env` as `SLACK_BOT_TOKEN`. Never commit either token or paste it in chat; if one leaks, revoke it on the same page.
- [ ] **Allowlist.** In Slack, open a person's profile → **⋮ → Copy member ID** (it starts with `U`). Put the IDs in `SLACK_ALLOWED_USER_IDS`, comma-separated. Empty means nobody can request reviews. Someone who isn't listed gets a reply that shows their member ID, so they can send it to you.
- [ ] **Owner.** Put your own member ID in `SLACK_OWNER_USER_IDS`. Private repositories that belong to the bot's own GitHub account are reviewed only for these IDs; leave it empty and nobody can have them reviewed. This rule does not cover private repositories the account reads through an organization.
- [ ] **GitHub account.** With nothing set, the bot reads GitHub as the `gh` CLI login on this PC, which is your own account. For a workspace shared with other people, create a separate GitHub account and put a classic token with the `repo` scope in `GITHUB_TOKEN` (the README explains why).
- [ ] **Run:** `python bot/slack_bot.py`. Without the two tokens it prints which one is missing and exits with code 2. The PC has to stay on while people want reviews.
- [ ] **Test in a direct message.** In Slack, find the app under **Apps**, open its **Messages** tab and send it a paper (.pdf, .docx, .tex or a .zip of LaTeX source) or a GitHub link.
- [ ] **Test in a channel.** Add the bot to a channel (`/invite @Paper Reviewer`), then post `@Paper Reviewer` with the paper attached. The bot answers in a thread on your message and uploads the review there as `review-<name>.md`.
- [ ] **Test a private repository.** Send a link to one. The bot names the GitHub account to invite; invite it, then say "done" (or send the link again).

## App manifest

```yaml
display_information:
  name: Paper Reviewer
  description: Reviews research paper drafts for their authors.
features:
  app_home:
    home_tab_enabled: false
    messages_tab_enabled: true
    messages_tab_read_only_enabled: false
  bot_user:
    display_name: Paper Reviewer
    always_online: false
oauth_config:
  scopes:
    bot:
      - app_mentions:read
      - im:history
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

What each entry is for:

| Entry | Why the bot needs it |
|---|---|
| `app_mentions:read` + event `app_mention` | To receive a message that @mentions the bot in a channel it was added to. |
| `im:history` + event `message.im` | To receive direct messages sent to the bot. |
| `chat:write` | To post first replies in a thread. |
| `files:read` | To download the paper attached to a message (with the bot token). |
| `files:write` | To upload the review as `review-<name>.md`. |
| `messages_tab_enabled` | So people can send the bot a direct message at all. |
| `socket_mode_enabled` | Events arrive over the connection the bot opens; no request URL. |

The bot does not ask for `channels:history`, so it can't read channel messages that don't
mention it.

## How it behaves

Same as the Teams front end ([teams.md](teams.md)): one paper per message, the rest of the
text is the note for the reviewer, GitHub links public and private, one first reply and then
the review. Slack-specific points:

- Replies go in a thread on the requester's message (or in the thread the message is already in).
- Slack lets a bot read only the messages it is sent, so a **re-review** compares against the
  last review the bot holds in memory for that requester: send the new version together with
  the word "re-review". That memory, and a repository link waiting on an invitation, are lost
  when the bot restarts.
- A file over 20 MB or of another type is refused by name without being downloaded.
- If the upload of the review fails, the bot posts the review as text in the thread instead.

Privacy notes: anything posted in a channel is visible to its members, so prefer direct
messages for unpublished papers. Slack keeps the uploaded paper until the sender deletes it;
the bot deletes its own copy after the review.

## Not verified yet

These depend on a real workspace and are untested:

- the Socket Mode connection and the two event subscriptions as listed in the manifest;
- whether Slack includes the attached files in the `app_mention` event. If a paper attached to
  a channel mention gets the help text instead of a review, add the scope `channels:history`
  (and `groups:history` for private channels) and the events `message.channels`
  (`message.groups`), then reinstall the app. The code already handles those events and
  ignores channel messages that don't mention the bot; a message that arrives both ways is
  handled once;
- the file download with the bot token, and the upload of the review file;
- how first replies look in Slack's own text formatting.
