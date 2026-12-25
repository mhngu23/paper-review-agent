# GitHub links and private repositories

[← Back to the README](../README.md)

Paste a link to a repository, or to one folder in it
(`https://github.com/user/repo/tree/main/paper`). The link is the paper; any other text in the
message is the note for the reviewer. A branch name may hold slashes
(`.../tree/feature/x/paper`): the bot finds out where the branch ends and the folder begins.

> [!WARNING]
> **Private repositories.** Any allowlisted requester can get a review of any private
> repository the bot account can read, by pasting its link. Only private repositories owned by
> the bot account itself are restricted to the owner. By default the bot account is the owner's
> own GitHub login, so that includes the owner's organization repositories and the ones they
> collaborate on.
>
> **For any shared deployment, use a dedicated bot account**: a separate GitHub account with
> its token in `GITHUB_TOKEN`. It can read only the repositories people invited it to.

<details>
<summary><b>How private repositories work</b></summary>

- **Bot account.** The bot reads GitHub as one account: `GITHUB_TOKEN` if set, else the `gh`
  CLI login on the PC. Public repositories are downloaded without credentials.
- **Access request.** If the bot account can't see the repository, the bot answers with an
  access request that names the account to invite. After inviting it, the requester says
  "done" (or sends the link again) and the bot fetches the link as a normal review. If that
  can't start (another task of theirs runs, GitHub can't be reached), they say "done" again
  later.
- **Invitations.** The bot accepts an invitation only for the repository a requester linked.
  It never touches any other invitation. Accepting needs a token that is allowed to do so; a
  classic token with the `repo` scope is. Accepting a real invitation has not been tried.
- **Owner-only rule.** A private repository owned by the bot account is fetched only for the
  IDs in `DISCORD_OWNER_USER_IDS` / `TEAMS_OWNER_USER_IDS` / `SLACK_OWNER_USER_IDS`. Everyone
  else gets the access request. With those settings empty, nobody can. The command line
  always acts as the owner.
- **What a classic token can reach.** GitHub documents the classic `repo` scope as full
  access to the public and private repositories the account can access. That is why the
  token should belong to an account that can reach as little as possible.

</details>
