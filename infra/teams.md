# Microsoft Teams setup checklist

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

Limits: files sent in a 1:1 chat arrive directly. Files in channels and group chats live in
SharePoint, and the bot can't open them without Microsoft Graph permissions that an admin
must grant, so it asks for the file in a 1:1 chat instead.
