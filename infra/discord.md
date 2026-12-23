# Discord setup checklist (free, ~10 minutes)

You do the sign-ins. Nothing here needs Azure or a paid plan.

- [ ] **Create the app.** At https://discord.com/developers/applications, click **New Application** and name it (e.g. Paper Reviewer).
- [ ] **Get the token.** Under **Bot**, click **Reset Token** and copy it into `.env` as `DISCORD_TOKEN`. Never commit it or paste it in chat; if it leaks, reset it.
- [ ] **Leave privileged intents off.** Under **Bot → Privileged Gateway Intents**, keep everything off. The bot only reads DMs and messages that @mention it, which Discord delivers without the Message Content intent.
- [ ] **Optional: make it private.** Under **Bot**, turn off **Public Bot** so only you can add it to servers.
- [ ] **Invite it.** Under **OAuth2 → URL Generator**, pick scope `bot` and the permissions *View Channels*, *Send Messages*, *Send Messages in Threads*, *Attach Files* and *Read Message History*. Open the URL and add the bot to your private server.
- [ ] **Allowlist.** In Discord, turn on **Settings → Advanced → Developer Mode**. Right-click each friend → **Copy User ID**, and put the IDs in `DISCORD_ALLOWED_USER_IDS` (comma-separated). Optionally, right-click the review channel → **Copy Channel ID** for `DISCORD_ALLOWED_CHANNEL_IDS`.
- [ ] **Owner.** Put your own user ID in `DISCORD_OWNER_USER_IDS`. Private repositories that belong to the bot's own GitHub account are reviewed only for these IDs; leave it empty and nobody can have them reviewed. This rule does not cover private repositories the account reads through an organization.
- [ ] **GitHub account.** With nothing set, the bot reads GitHub as the `gh` CLI login on this PC, which is your own account. For a server shared with other people, create a separate GitHub account and put a classic token with the `repo` scope in `GITHUB_TOKEN` (the README explains why). The bot accepts an invitation only for a repository a requester linked.
- [ ] **Optional: test bot.** To run the checks without typing them, create a second application, invite it to the same server, and put its user ID in `DISCORD_TEST_BOT_IDS` and in `DISCORD_ALLOWED_USER_IDS`. The bot ignores every other bot. Bots can't DM each other, so the test bot has to @mention the review bot in a channel. Put the test bot's token in `DISCORD_TEST_TOKEN`; then, with the review bot running, `python scripts/discord_smoke.py --list` shows the channels it can post in and `python scripts/discord_smoke.py --channel ID --text "focus on the method" --file paper.zip` sends one message and prints the replies.
- [ ] **Run:** `python bot/discord_bot.py`. The PC has to stay on while people want reviews.
- [ ] **Test:** DM the bot a paper, or post `@Paper Reviewer` with a file in the channel.
- [ ] **Test a private repository.** Send a link to one. The bot names the GitHub account to invite; invite it, then say "done" (or reply to that message, or send the link again).

The first reply to each message is written by a small model, with fixed text as the fallback; `ACK_STYLE=template` turns the model off. The bot does not hold a conversation: one first reply, then the review.

Privacy notes: anything posted in a server channel is visible to its members, so prefer
DMs for unpublished papers. Discord keeps the uploaded file until the sender deletes
their message; the bot deletes its own copy after the review.
