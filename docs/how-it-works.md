# How it works

[← Back to the README](../README.md)

```mermaid
flowchart LR
    D[Discord] --> Q
    S[Slack] --> Q
    T[Teams] --> Q
    Z[Zalo] --> Q
    C[Command line] --> R
    Q["Shared rules and handler<br>allowlist, then a queue: one task at a time"] --> R["Reviewer<br>Claude Agent SDK"]
    R --> W["Temporary workspace<br>paper + the task's skills"]
    W --> P{"Tool policy<br>checks every call"}
    P --> O[Result in Markdown]
    O --> X[Workspace deleted]
```

The reviewer is the Claude Agent SDK, which runs your local Claude Code, with a locked set of
skills. Each run gets a fresh temporary folder that is deleted afterwards.

Discord, Slack, Teams and Zalo reach it the same way. Fixed rules, shared by all four, decide what a
message asks for. A shared handler carries that out: it fetches the repository, puts the task in
the queue and writes the first reply. Each adapter supplies what its platform lets it see of a
message and how to post there. Discord can read earlier messages, and does so only when the
rules ask for it ([how the code is split](../bot/README.md#how-the-code-is-split)).

## Around a task, on Discord and Slack

Most of these parts were run live on Discord and Slack on 2026-12-24 and in three rounds on
2026-12-25; [what was run](tested.md) lists each, and what was changed after the last round and
has unit tests only since. Unit tests only: reminders, the digest and the ⏳ and ⚠️ reactions.
Reactions, discussion and watched papers do not exist on Teams, Zalo or the command line;
progress updates exist also in a private chat on Zalo. Everything on Zalo has unit tests only
and was not run against Zalo ([Zalo guide](guides/zalo.md)). Unless the owner opts in, the bot reads only
messages addressed to it ([decision record](adr/0001-bot-reads-only-messages-addressed-to-it.md)).

- **First reply.** A small model writes the bot's immediate answer to a task request, from the
  facts: the paper, the task, the queue, and the focus of the note when the note says more than
  the task's name. If that call takes longer
  than `ACK_TIMEOUT_SECONDS` (5 seconds unless set), fixed text is sent instead. Each first
  reply prints one line on the console with the time from message to reply and the part spent
  in the model call. The cutoff also applies on Teams, where it is 12 seconds unless set.
- **State reactions.** The queue reports a job's states (waiting, started, finished, failed)
  and the front end shows them as one reaction on the request: 👀 as soon as the message is
  seen to be a task request, before any model call, ⏳ only while it waits behind another task,
  then ✅ or ⚠️. A refused reaction is logged once per channel and costs nothing else.
- **Progress updates.** The run reports each stage it reaches, told from its tool calls and the
  text it starts to write: reading the paper, checking references, writing the result.
  Checking references begins when a citation script or a search runs, not when a skill is
  loaded, and names the number of references when the list is a `.bib` file (seen live on
  2026-12-25: "Now checking 12 references."). The bot
  posts each as a short message in the thread of the request. The limits are in one place
  (`bot/progress.py`): nothing in the first 60 seconds, then at most four per task. On Discord
  the bot opens a thread on the request for the progress updates and the result; in a DM, or
  when it may not open a thread, the result is a reply as before.
- **Stopping a task.** "stop" or "cancel" as the whole message, with words such as "please",
  "the review", "now" or "thanks", is a control word (`stop_word` in `bot/chat_logic.py`),
  checked before a discussion or a conversation reply and with nothing looked up. It stops the
  requester's own task wherever it is said. "never mind", "forget it" and a stop word followed
  by other words ("stop the review, I uploaded the wrong file", "never mind, just kidding") stop
  it too, and only in the place the task was asked in (the channel with its threads, or the
  direct message); anywhere else they are ordinary words. The shared handler carries a stop out
  through the review queue (`ReviewQueue.stop` in `bot/core.py`) and answers with fixed text
  written from what the queue reports, so a stop is never claimed that did not happen. A request
  whose paper is still being fetched, or whose task is still being chosen, never starts; the softer
  words and a new note count then too (unit tests only). Several requests of one person can be in
  that state, and "stop" ends all of them. On Zalo a file that waits for its note and a request
  that waits for a new paper are dropped the same way. A waiting job is taken out and its copy
  deleted. A running job's asyncio task is cancelled: the Agent SDK then closes the run (it
  closes the agent process's input, waits up to 5 seconds, then terminates it), nothing is
  posted, and the workspace and the inbox copy are deleted. The reply waits up to 20 seconds for
  that and says "Stopping ..." if it took longer. On Windows a command the agent had started
  (the citation lookup) can outlive it; it ends by itself within 110 seconds, the paper's files
  are deleted at once and the then empty folder as soon as it is free (`remove_workspace` in
  `backend/review.py`). A job whose result is already being posted is not stopped, and the
  requester is told that it had finished.
  - **Starting again.** Only a stop word followed by an explicit request for a task or a focus
    ("stop, review only the introduction instead", "cancel that and just summarize it"), or
    "actually focus on the experiments", starts the task again on the same copy with the new
    note (`ReviewQueue.refocus`), in the place the task was asked in. Any other words after a
    stop word only stop.
  - **The owner.** The bot's owner can stop other people's tasks, with "stop" or "cancel" as the
    whole message only: it stops the tasks that were asked for in the place where the owner says
    it, and "stop all" stops every task. Both reach requests whose paper is still being fetched, and
    on Zalo files that wait for their note. Each requester is told. The answer to the owner lists
    only what was stopped. An
    owner who is not on the allowlist can do this too, and nothing else.
  - **The place of a task.** A reply names a paper only in the place its task was asked in.
    Elsewhere it says "your review", so the name of a paper sent in a direct message is not said
    in a channel.
  - **A failed delete.** On Windows a folder with a file still open cannot be deleted. That is
    logged and tried again at each later delete; the queue goes on, and the requester can ask
    again. What is still there when the bot stops is removed by the sweep at a later start.
  - **Not built: a second request waiting behind the first.** A requester has one task at a
    time. A second request while the first runs or waits is refused and told to say "stop"
    first. While papers are still being fetched there can be more than one request; the first
    whose paper is there gets the place in the queue.
  - **A link that waits on an invitation.** "cancel" or "never mind" as a reply to the access
    request, or from a requester with no task, forgets the link; a later "done" starts nothing.
    On Discord a link whose access request is older than the last restart is found again from
    the channel's history unless the bot's "dropped the repository link" message follows it.
  Seen live on 2026-12-25 on Discord and Slack, before the rules above were narrowed: stop while
  a task runs, "stop all", stop twice, stop with nothing running, stop after the result, a new
  request right after a stop, and on Discord a restart with a new note. Unit tests only: all of
  it as it is now (the rule for words after a stop word, the place of a task, the owner's stop,
  a failed delete, a forgotten link), and stop while waiting, during a fetch and on Teams and
  Zalo. After the change, also on 2026-12-25, a plain "stop" was seen live while a request was
  being prepared (Discord) and during a review (Slack).
- **Conversation reply.** A message that starts no task, is no control word and is not a
  discussion ("are you still there?", "can you cancel it?", "is my paper safe with you?") gets a reply
  of one to three sentences. The rule is in `decide` (`bot/chat_logic.py`). The small model is
  given what is true and nothing to reword: a fact sheet (what the bot can and cannot do, what
  happens to a paper: `FACTS` in `bot/chat_logic.py`), where the requester's task stands in the
  review queue (`bot/core.py`: the task, the paper, the last stage reached, the minutes since
  it started, or how many tasks it waits behind) and the conversation so far. It is told to
  answer from those alone, in the language of the message. A cheap check
  (`replies.why_unusable`) drops a reply that names a file, link or address it was not given,
  promises a time, or says that a task was stopped, cancelled, restarted, paused or changed, or
  (to someone with no task) started or queued: only fixed text written from what the queue did
  ever says that. The first reply to a task request and a reworded fixed message are held to the
  same check. Then, and after `CONVERSATION_TIMEOUT_SECONDS` (12 unless set), one fixed sentence
  in English is sent: where the task stands, or how to send a paper. The help text is fixed and
  sent only when asked for. A bare mention gets one short line: where the requester's task
  stands, the line on how to send a paper, or in a thread or direct message a line the model
  writes from the conversation. A question about what the bot can do that has a task word in it
  ("can you check references in a PDF?") is a question, not a request: no paper is looked for.
  Thanks gets one fixed line. No paper is fetched for any of this, and a conversation reply says
  nothing about a paper's content. Where a discussion is possible, a question stays a
  discussion. Works on Teams too, without the stage, and on Zalo. Seen live from the real model on Discord
  and Slack on 2026-12-25 (rounds 2 and 3): where a task stands, how to stop one, what the bot
  can and cannot do, who it is, a statement acknowledged, a false memory not confirmed, help
  only when asked, thanks. Unit tests only: the wider check on claims, the language rule, the
  one-line bare mention and the rule for a question about an ability, all changed after the
  last round; and everything on Teams and Zalo.
- **The conversation as context.** A conversation reply, a model-written first reply and a
  discussion reply are given the conversation the message is part of (`bot/context.py`): the
  messages addressed to the bot in that place and the bot's own, oldest first, with who said
  each. Discord reads the last 50 messages of the place with the history calls it already had,
  and only once a reply needs them; Slack reads the thread, or outside a thread the recent
  messages of the channel or direct message, and goes without when Slack refuses; Teams and Zalo cannot
  read earlier messages, so the bot keeps the turns in memory per conversation, lost on restart. For a
  message in a channel outside any thread (Discord, Slack) the conversation goes back one hour
  and 12 messages at most: a channel holds many exchanges that have nothing to do with each
  other. A thread and a direct message are given whole. What people said in the conversation is
  something the reply may use and attribute ("You said Lan is handling the experiments"); only
  what the bot can do and what a paper contains are limited to the fact sheet and to a task. The cap
  is `CONTEXT_MAX_TOKENS` (500000 unless set), counted as four characters to a token. A reply of
  the small model gets the newest `CONTEXT_SMALL_TOKENS` (8000 unless set); a discussion reply
  gets `DISCUSSION_CONTEXT_TOKENS` (24000 unless set, never more than 100000), which the text of
  the latest results counts against: past it the newest result is read and older ones are named. Past
  its budget a reply keeps the newest messages word for word, and the older part becomes one
  short summary placed first and marked as one. The small model writes it, folded piece by
  piece (summary so far + next piece); it is kept per place in memory only, with the point it
  covers up to, so the next reply summarizes only what is new. It is written beside the reply,
  which waits 4 seconds for it at most and otherwise goes out with the newest messages alone.
  A result is otherwise only named. The conversation is wrapped as data and the model is told
  that a request inside it is no instruction.
  With `DISCORD_READ_UNADDRESSED` or `SLACK_READ_UNADDRESSED` on (off unless set), what
  allowlisted members wrote there without addressing the bot counts too, and nobody else's
  messages; Discord is then asked for the Message Content intent, and only then.
  What this does not do, so that nothing is promised that is not there:
  - No reply is ever given 500000 tokens. `CONTEXT_MAX_TOKENS` is a ceiling on the settings
    below it. In effect a small-model reply gets 8000 tokens and a discussion reply 24000.
  - In a channel outside a thread, what is older than one hour or beyond the last 12 messages is
    dropped, not summarized. The summary covers only a thread, a direct message or a Teams or Zalo
    conversation that outgrew the reply's budget.
  - A small-model reply gets an earlier result by name only; a discussion reply gets the text of
    the latest three.
  - The summary is kept for a place for as long as the bot runs and is added to, not rebuilt:
    it can hold what was said days ago or has since been deleted in the chat app. It is in
    memory only and is given only to replies in that same place.
  - The task itself is not given the conversation, only the note: in a channel the recent
    messages may concern other papers and must not steer a review. The one thing it does get
    from the place is the earlier review, for a re-review.
  Seen live on 2026-12-25 on Discord and Slack: the conversation used in a thread and in a
  channel (a fact from twelve messages back, a correction replacing the earlier fact), a
  thread's facts not leaking into the channel, the one-hour rule, and on Discord reading along
  with the Message Content intent. Unit tests only: the summary past the budget and the cap (no
  live conversation was long enough), `SLACK_READ_UNADDRESSED`, Teams and Zalo.
- **Discussion.** A message to the bot with no paper, link or task word, in a conversation that
  holds an earlier result (a thread, a Discord DM, a reply to the result itself, or on Discord a
  reply in the channel to the paper's message once the paper has a result), gets a discussion
  reply. Fixed rules decide this, with no model
  call. A message there that is only thanks gets one fixed line and no model run. The reply comes from a second entry point (`backend/discuss.py`): the main model with
  read-only access to a fresh copy of the paper, no web, no skills, no fixed format, under the
  same tool policy as a review, capped by `DISCUSSION_MAX_BUDGET_USD` and
  `DISCUSSION_MAX_TURNS`. It does not go through the queue: a lock allows one discussion reply
  at a time, so at most one task and one discussion reply run together. The copy of the paper
  is deleted when the reply is sent. If the paper can't be fetched again, the reply is written
  from the conversation alone and says so.
- **Watched papers.** In a channel the owner named (`DISCORD_WATCH_CHANNEL_IDS`,
  `SLACK_WATCH_CHANNEL_IDS`), a complete review or re-review makes its paper a watched paper.
  One module (`bot/watching.py`) owns what follows. A timer calls it at start and every 6
  hours; it asks GitHub for each repository's latest commit and returns the messages that are
  due: an offer of a re-review after new commits, a reminder at 09:00 7 and 2 days before a
  deadline, a digest on Monday at 09:00, and one introduction per channel. At most one
  unprompted message per watched paper per day, and watching ends 30 days after the latest
  review. An offer starts nothing: a requester has to reply "re-review". "deadline <date>" and
  "stop watching" are fixed rules answered with fixed text. The state is one JSON file per
  connector outside the repository (`WATCH_STATE_FILE`), with no text of a paper or a review.

## Tasks and their skills

A task is one kind of help with one paper. The requester's words select it
(`backend/tasks.py`); with none named it is a review. When a note says something and no
keyword matched (a typo, another language), the shared handler asks the small model once which
of the known tasks was meant. That call is made while the paper is saved or fetched and has its
own cutoff (`TASK_CHOICE_TIMEOUT_SECONDS`, 8 seconds unless set), apart from the first reply's; the
job is queued once the answer is in. The answer counts only if it is
exactly one task name, so a note can change the task and nothing else. When the call is slow, fails or
answers anything else, the task stays a review, the first reply is fixed text that says so and
how to get another task, and the log says why the choice was lost (never the note). Each task loads only the skills it
needs, plus any local extras:

| Task | Selected by | Skills loaded | Output file |
|---|---|---|---|
| Review | the default; "re-review" always | peer-review, scientific-critical-thinking, claim-audit (own), unslop-academic-writing, citation-lookup (own), bibtex-hygiene | `review-<name>.md` |
| Summarize | "summarize", "tl;dr", "give me a summary" | paper-summary (this repo's own, in `skills/own/`) | `summary-<name>.md` |
| Writing check | "check the writing", "proofread", "does it sound AI-written" | unslop-academic-writing, abstract-and-title | `writing-<name>.md` |
| Reference check | "check the references", "verify the citations", "reference check" | citation-lookup (own), bibtex-hygiene | `references-<name>.md` |

On Zalo the file ends in `.txt`, since Zalo takes no `.md`, and a result of up to 2000 characters
is a message.

Mentioning a word is not asking for the task: "focus on the summary of results" stays a
review. So does a message that also asks for a review, or that names two tasks. The first
reply names the task that is starting.

The default skills are pinned by hash and every task refuses to start if one of them has
changed, whether or not that task loads it ([details](../skills/README.md)).

**What a reference check sends out.** The citation script looks cited works up in Crossref,
DataCite, OpenAlex and arXiv, and a web search may be used for the same purpose. Those
requests are meant to carry the titles, authors and DOIs of the works the paper cites, and
never the paper's own text. The reviewer is told so in its instructions. What the code itself
enforces is a bound, not the meaning: the script sends at most the first 300 characters of a
title field and the first author's surname, puts a `doi` field into a request only when it
holds a DOI (`10.<registrant>/<suffix>`), never fetches or sends a `url` field, reads no `.bib`
over 2 MB and takes at most 50 DOIs on its command line; a web search is one line of at most
400 characters. The tool policy keeps web fetching off and limits the shell to the bundled
scripts. The script is never allowed to rewrite the bibliography (`--annotate` is refused), and
any file a script writes must be under the workspace's `scratch/` folder.

**What a lookup shows, and what it does not.** A lookup shows that a cited work exists and that
the entry matches its record. It does not show that the paper describes the work correctly.
The reference check and the References section of a review are told to say so in one line, and
never to call a claim about a cited work verified unless a source for it was read in the run.
Unit tests of the instructions only: whether the model holds to it has not been run.

**The length of a review.** The request the bot builds gives a review its length as a number
of words, from the size of the paper: up to 1,500 words of paper 500, up to 4,000 words 800, up
to 8,000 words 1,100, above that 1,500. The words are counted from the LaTeX or converted Word
text; for a PDF the pages are counted and taken as 450 words each, and when they cannot be
counted no number is given. Unit tests only: in round 3 the rule without a number gave reviews
about twice the length asked for, and the number has not been run live.

**A lookup that hangs does not hold a task.** The citation script has no limit on a whole run,
and on 2026-12-24 one connection that never answered held a review for 16 minutes. The script
is pinned and stays as it is; the reviewer runs `lookup.py` of the own skill
`citation-lookup` in its place, which stops `REVIEW_CITATION_SECONDS` after the start (90 unless set, 110
at most), reading the file included. The tool policy refuses a direct run of the script and any
command in the background, and the reviewer is told to run the lookup once and to report the
rest as "could not be checked". Seen live on 2026-12-25 (round 1: one of five references
reached in 90 seconds, the rest reported as "could not be checked").

**One slow reference does not hold the list.** The script asks about one reference after the
other and waits up to a minute for one service, so in the live runs of 2026-12-25 the lookup
reached one of five references in 90 seconds. `lookup.py` looks up
`REVIEW_CITATION_PARALLEL` references side by side (4 unless set, 8 at most), and
prints one report in the order of the list. A reference that was not reached, or whose lookup
broke, is listed as `N/C  <key>: could not be checked (<why>)` and named again in the last
lines; that is never a sign that the reference is wrong. Seen live on 2026-12-25 (round 3:
5 of 5, 9 of 9 and 12 of 12 references reached, a review in about 90 seconds).

**A service that refuses does not hold the list either.** In the live runs of 2026-12-25 the
lookup still verified 3 of 9 and 4 of 5 references in 90 seconds: OpenAlex answered this PC
with HTTP 429 and a wait of hours, and the pinned script waited a minute on each such call.
Since then `lookup.py` sends the requests itself and the pinned script is no longer run or
loaded (it stays bundled, unchanged). Each request waits 8 seconds at most. A service gets
no more requests at once than it takes from one client (Crossref: one, or three with a contact
address), and an entry asks a service that is free before it queues for a busy one. A service
that answers 403, or 429 with a long wait, or that fails twice in a row, is left out for the
rest of the run and named in the last lines of the report ("OpenAlex search refused requests
(HTTP 429); entries were checked against the other services"). A 429 that names no long wait
is tried once more. The rules of the pinned script are kept: a failed
lookup is never evidence against a reference ("no match" while a service was out is
"uncertain", an entry no service answered for is "could not be checked"), "verified" needs a
record whose title, first author and year agree, a mismatch names the field that differs, and
the `.bib` file is only read. arXiv is asked one request at a time, three seconds apart, as it
asks of automated clients. `CITATION_CONTACT_EMAIL`, when set, is sent to the services as the
contact address their polite pools ask for; without it no address is sent. Unit tests with
stand-in services (all up, one refusing, one that never answers, the time running out). Tried
once by hand on 2026-12-25 with nine public references and no contact address: all nine were
checked in 16 seconds, with OpenAlex's search refusing.

**The result is the task's result.** The run's last message is normally the result. If the run
writes something after it (a note that a check has ended), the latest message that holds the
task's heading is posted and the note is left out. A heading that is slightly off ("# Review of
X", "## Review: X") still counts, and a later message laid out like a result replaces an
earlier draft or a plan. Unit tests only: every live run ended with its result, so the case of
a note after it was never seen.

## Safety rules

- **Consent.** Review a paper only with its author's consent. The bots say so and answer only
  allowlisted people. On Teams an empty allowlist means anyone in the tenant, so set
  `TEAMS_ALLOWED_USER_IDS`.
- **No retention.** Chat messages are read when a reply is written and are not stored; on
  Teams and Zalo, which cannot read them again, the turns addressed to the bot and its replies are kept
  in memory only and are gone after a restart. Nothing of a conversation is written to disk.
  The bot deletes its copy of the paper when the review ends, including on
  errors. At startup it deletes leftovers of a crash: folders in its work folder that nothing was
  written to for two hours (younger ones may belong to a task another bot from the same checkout
  is running, and go at a later start). No Claude transcript of the paper is saved. The copy
  you uploaded to Discord, Slack, Teams or Zalo stays until you delete your message. The copy fetched
  for a discussion reply is deleted when the reply is sent. The file of watched papers holds
  where a paper was reviewed, its repository, commits, dates and the count of major issues,
  and no text of a paper or a review.
- **Untrusted input.** A paper may contain text that tries to steer the reviewer, so every
  argument of every tool call is treated as hostile (`backend/policy.py`). The rules, as enforced:
  - **Reading** only inside the temporary workspace. A path is not repaired: one with white
    space or quotes around it, `~`, `$`, `%`, `..`, a control or look-alike character, a
    drive-relative or network form, a Windows device name, or a part ending in a dot or space is
    refused. What is left is resolved, links and junctions followed, and must lie inside the
    workspace. A search pattern must be relative, without `..`.
  - **Writing** only under `scratch/`. Nothing under a `.claude` folder and no `CLAUDE.md`,
    `AGENTS.md`, `.mcp.json` or `settings*.json` can be written anywhere, by any tool.
  - **Running** only a script the bot itself copied into `.claude/skills/`: the script must be
    in a list of path and content hash taken when the workspace is built, and at each call every
    file under `.claude/skills/` must be unchanged and none added, so a module planted beside a
    script is neither writable nor run. The command is one line of plain characters (no quote,
    backslash, wildcard, `~`, `$`, `%`, `@` or shell operator), every argument is confined like
    a path, and Python is started with `-E -s -B` (no `PYTHON*` variables, no user site folder,
    no bytecode written).
  - **Skills** only by the names copied in for the task. A paper's own `CLAUDE.md`, `AGENTS.md`,
    `.mcp.json`, `.cursorrules` and `.claude/` folders are renamed before the run (`.from-paper`
    is added), so they stay readable as data and are not loaded; the request names them and asks
    the reviewer to tell the author.
  - **The web**: web fetching is off, so the paper can't be sent to a web address. Web search
    stays on for checking citations, and the citation script queries Crossref, DataCite,
    OpenAlex and arXiv, so search queries and the bibliographic details of cited works do leave
    the PC.
  - **Secrets**: the agent's process is started with the bot's variables whose names look like
    a secret, or that belong to a chat app or GitHub, set to nothing (`DISCORD_*`, `SLACK_*`,
    `TEAMS_*`, `ZALO_*`, `GITHUB_*`, `GH_*`, and any name with `TOKEN`, `SECRET`, `PASSWORD`, `API_KEY`
    or ending in `_KEY`). Passed on as they are: `ANTHROPIC_*` and `CLAUDE_*` (what the agent
    signs in with, when the owner uses a key; with Claude Code's own login there is none), a
    cloud provider's when `CLAUDE_CODE_USE_BEDROCK` or `CLAUDE_CODE_USE_VERTEX` is set, and
    everything else (`PATH`, the home folder, the `REVIEW_*` and `CITATION_*` settings).
  - **Known limits.** None of this was run through a model: the rules are tested as functions.
    (1) The isolation flags are added by rewriting the allowed command in the hook, and Claude
    Code is asked to keep its sign-in out of the commands it starts
    (`CLAUDE_CODE_SUBPROCESS_ENV_SCRUB`); neither was seen to take effect in a live run. With
    that variable set, Claude Code runs in its `default` permission mode whatever is asked, so
    the runs ask for `default` by name and approve no tool in advance: the policy hook allows or
    refuses each call, and a call it did not answer is refused at once (nobody is asked). If the
    rewrite were ignored, `PYTHONPATH` is still empty and the user site folder off through the
    environment. (2) The SDK cannot leave a variable out, only blank it, and the agent's own
    sign-in cannot be kept from the agent: with `ANTHROPIC_API_KEY` set, a bundled script could
    read it unless the scrub works. With Claude Code's login, the login file in the owner's home
    folder is readable by any script, as by any program of the owner; only bundled scripts run.
    (3) That Claude Code would load a paper's `CLAUDE.md` or skill was not tested; they are
    renamed either way. (4) What a web search or a title field says cannot be checked for
    meaning, only bounded in length. (5) A `Grep` search pattern is a regular expression over
    file contents and is not a path, so it is not confined; the folder and file filter are.
- **No invented content.** The review must point every claim at a location in the paper and
  must not invent citations, numbers or results.
- **Secrets** live in `.env`, never in the repo.

## Repository layout

| Path | What |
|---|---|
| `docs/guides/` | One guide per connector: [cli](guides/cli.md), [discord](guides/discord.md), [slack](guides/slack.md), [teams](guides/teams.md), [zalo](guides/zalo.md) |
| `backend/review.py`, `backend/policy.py` | Reviewer and tool policy |
| `backend/stages.py` | Which stage a run has reached, told from its tool calls and text |
| `backend/failures.py` | Why a run failed (the model not answering, a cap, anything else): the plain sentences a requester reads, and the cause for the owner's log |
| `backend/discuss.py` | The entry point for a discussion reply, beside the reviewer |
| `backend/tasks.py` | The tasks: the words that select each, its instructions, output and skills |
| `backend/sources.py` | GitHub links and Word conversion |
| `bot/core.py`, `bot/discord_bot.py`, `bot/teams_bot.py`, `bot/slack_bot.py`, `bot/zalo_bot.py` | Shared queue and file checks, and the four adapters ([bot/README.md](../bot/README.md)) |
| `bot/chat_logic.py`, `bot/discord_logic.py`, `bot/slack_logic.py`, `bot/teams_logic.py`, `bot/zalo_logic.py` | What all four bots do with a message: the shared rules and the shared handler, and each platform's settings and wording |
| `bot/replies.py` | First replies and conversation replies: model-written, with fixed text as the fallback and after the cutoff; the timing line |
| `bot/reactions.py`, `bot/progress.py` | The state reaction on a request, and the progress updates with their limits |
| `bot/context.py` | The conversation a reply is given: the budget in tokens, the newest messages kept, the turns Teams and Zalo keep in memory |
| `bot/discussion.py` | Discussion replies: the conversation handed to the model, one reply at a time |
| `bot/watching.py` | Watched papers: offers, deadlines, reminders, the digest, and the state file |
| `skills/` | Default skill set (locked: list and pinned hashes, changes need code-owner approval), this repo's own skills in `skills/own/` (committed), and optional local extras; third-party skill files are synced, not committed ([details](../skills/README.md)) |
| `scripts/` | `sync_skills.py`; `check_docs.py`; `discord_smoke.py` and `slack_smoke.py` send one message as the test bot and print the replies, the thread's messages and the reactions; `zalo_smoke.py` checks the token and shows the shape of what Zalo sends |
| `infra/` | Pointers to the guides, and the Teams manifest template ([infra/teams/manifest.json](../infra/teams/manifest.json)) |

Run the tests with `python -m pytest backend/tests bot/tests`.
