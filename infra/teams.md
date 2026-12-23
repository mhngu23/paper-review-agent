# Microsoft Teams setup checklist

> **Not run against a tenant.** The Teams front end is covered by unit tests only. The steps
> below have not been checked end to end.

> **Requires org access.** You need a work or school Microsoft 365 tenant where custom
> app upload is allowed: either you're an admin, or IT turns on "Upload custom apps" for
> you. Personal / free Teams can't host custom bots. Everyone who uses the bot must be a
> member or guest of that tenant.

You do the portal sign-ins.

## 0. Test locally first (no tenant needed)
- [ ] Install the Microsoft 365 Agents Playground (`npm install -g @microsoft/m365agentsplayground`, needs Node.js).
- [ ] Leave `CONNECTIONS__...CLIENTID` empty in `.env` and run `python bot/teams_bot.py`. It listens on `localhost:3978`, unauthenticated.
- [ ] Run `agentsplayground -e http://localhost:3978/api/messages -c msteams`, then send a message and a file.

## 1. Azure (free tier is enough)
- [ ] **Azure account:** https://portal.azure.com.
- [ ] **App registration:** in **Microsoft Entra ID → App registrations → New registration**, choose single tenant. Copy the *Application (client) ID* and *Directory (tenant) ID*.
- [ ] **Client secret:** under **Certificates & secrets → New client secret**, copy the value into `.env`. It never goes into the repo; Azure Key Vault works too.
- [ ] **Azure Bot resource:** create an *Azure Bot* with pricing tier **F0 (free)**, type **Single Tenant**, using the existing app registration.

## 2. Tunnel to this PC
- [ ] Install Dev Tunnels (`winget install Microsoft.devtunnel`), then run `devtunnel user login`.
- [ ] Run `devtunnel create paper-review --allow-anonymous`, `devtunnel port create paper-review -p 3978` and `devtunnel host paper-review`.
- [ ] In the Azure Bot, under **Configuration → Messaging endpoint**, enter `https://<tunnel-host>/api/messages`.

## 3. Turn on Teams
- [ ] In the Azure Bot, under **Channels**, add **Microsoft Teams**.
- [ ] Fill in `.env`: CLIENTID, CLIENTSECRET, TENANTID, AUTHTYPE=ClientSecret. Then restart `python bot/teams_bot.py`.

## 4. Teams app package
- [ ] In `infra/teams/manifest.json`, replace `{{BOT_APP_ID}}` with the client ID and generate a new GUID for `id`.
- [ ] Add `color.png` (192×192) and `outline.png` (32×32, transparent), then zip the three files (not the folder).
- [ ] In Teams, go to **Apps → Manage your apps → Upload an app → Upload a custom app** and pick the zip.
- [ ] Allowlist: add the friends' Entra object IDs to `TEAMS_ALLOWED_USER_IDS`.
- [ ] Owner: put your own Entra object ID in `TEAMS_OWNER_USER_IDS`. Only the owner can have the bot review private repositories that belong to the bot's own GitHub account. Empty means nobody.

## What requesters can do
- **Send a paper:** attach a .pdf, .docx, .tex or a .zip of the LaTeX source, or paste a GitHub repo link, in a 1:1 chat or with an @mention. One paper per message.
- **Add a note:** any other text in the message ("focus on the method section") goes to the reviewer. The bot's own @mention and a GitHub link that is the paper are removed first.
- **Private repositories:** the bot reads GitHub as the bot account (`GITHUB_TOKEN` if set, else the `gh` CLI login, which is the owner's own account). If that account can't see the repository, the bot answers with an access request naming the account to invite. After inviting it, send the link again or just say "done": the bot retries the link it asked about with your next message that has no paper. That retry is a normal review. The bot accepts an invitation only for the linked repository, which needs a classic token with the `repo` scope. The owner-only rule (`TEAMS_OWNER_USER_IDS`) does not cover private repositories the account reads through an organization; the README explains why a dedicated bot account is safer for a shared deployment.
- **Re-review:** send the new version (file or link) in the same message as the word "re-review". The bot compares it with the last review it posted to you. If it has none, it says so and reviews normally.
- **First replies** are written by a small model in answer to what was said, with the fixed text as the fallback (`ACK_STYLE=template` turns the model off). The allowlist refusal is always fixed text. The bot does not hold a conversation.

None of this needs extra administrator permissions.

Limits:
- Files sent in a 1:1 chat arrive directly. Files in channels and group chats live in
  SharePoint, and the bot can't open them without Microsoft Graph permissions that an admin
  must grant, so it asks for the file in a 1:1 chat instead.
- The bot can't read Teams chat history, so "re-review" with nothing attached doesn't work
  here as it does on Discord: the new version has to be in the message.
- The pending link and the last review are kept per requester, in memory only. Only the text
  of the bot's own last successful review is kept, never the paper, and a failed or incomplete
  review doesn't replace it. Both are forgotten when the bot restarts.
- These features are covered by tests of `bot/teams_logic.py` without the Teams SDK. The
  adapter in `bot/teams_bot.py` has not been run against a real tenant.
