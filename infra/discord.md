# Discord setup checklist (free, ~10 minutes)

You do the sign-ins. Nothing here needs Azure or a paid plan.

- [ ] **Create the app.** At https://discord.com/developers/applications, click **New Application** and name it (e.g. Paper Reviewer).
- [ ] **Get the token.** Under **Bot**, click **Reset Token** and copy it into `.env` as `DISCORD_TOKEN`. Never commit it or paste it in chat; if it leaks, reset it.
- [ ] **Leave privileged intents off.** Under **Bot → Privileged Gateway Intents**, keep everything off. The bot only reads DMs and messages that @mention it, which Discord delivers without the Message Content intent.
- [ ] **Optional: make it private.** Under **Bot**, turn off **Public Bot** so only you can add it to servers.
- [ ] **Invite it.** Under **OAuth2 → URL Generator**, pick scope `bot` and the permissions *View Channels*, *Send Messages*, *Send Messages in Threads*, *Attach Files* and *Read Message History*. Open the URL and add the bot to your private server.
- [ ] **Allowlist.** In Discord, turn on **Settings → Advanced → Developer Mode**. Right-click each friend → **Copy User ID**, and put the IDs in `DISCORD_ALLOWED_USER_IDS` (comma-separated). Optionally, right-click the review channel → **Copy Channel ID** for `DISCORD_ALLOWED_CHANNEL_IDS`.
- [ ] **Run:** `python bot/discord_bot.py`. The PC has to stay on while people want reviews.
- [ ] **Test:** DM the bot a paper, or post `@Paper Reviewer` with a file in the channel.

Privacy notes: anything posted in a server channel is visible to its members, so prefer
DMs for unpublished papers. Discord keeps the uploaded file until the sender deletes
their message; the bot deletes its own copy after the review.
