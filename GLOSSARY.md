# Research partner agent

A bot that helps authors with their own research paper drafts, starting with reviews, reached through a chat platform or the command line.

## Language

**Requester**:
An allowlisted person who asks the bot for a task on a paper.
_Avoid_: User, sender, author (the author may be someone else)

**Paper**:
The draft a requester submits: a PDF, a Word document, LaTeX source, or a repository holding the source.
_Avoid_: Document, submission, manuscript

**Task**:
One kind of help the agent gives with one paper, such as a review or a summary. A requester picks the task in their message; with none named, the task is a review.
_Avoid_: Mode, command, feature, skill (a skill is a tool a task uses)

**Summary**:
The result of the summarize task: about one page that tells a co-author who has not read the paper what it claims and shows, with no evaluation. The short text that stands in for the older part of a long conversation when a reply is written is called "the summary of the earlier conversation", always in full, and is never a result.
_Avoid_: Abstract, digest, overview

**Writing check**:
The result of the writing task: quoted passages with a location and a rewrite, with no judgement of the science.
_Avoid_: Proofread, edit, polish

**Reference check**:
The result of the references task: for each cited work, whether it exists and matches, and how that was checked.
_Avoid_: Citation audit, bibliography review

**Own skill**:
A skill written for this repo and committed under `skills/own/`, as opposed to a default skill, which is someone else's work and only pinned here.
_Avoid_: Custom skill, built-in skill

**Review**:
The written assessment of one paper that the bot posts when it has finished reading it.
_Avoid_: Report, feedback

**Re-review**:
A review of a paper the bot has reviewed before, which states what changed since the earlier review.
_Avoid_: Follow-up, second pass

**Venue**:
The conference or journal a paper is aimed at, as a requester names it. A watched paper keeps its venue.
_Avoid_: Conference (a venue may be a journal), target, track

**Rubric**:
What one venue asks of a paper, for one year: the criteria its reviewers judge by and its submission requirements. A review for a venue is still a review, organised by that venue's rubric.
_Avoid_: Checklist (venues have their own checklists), guidelines, template

**Reviewer comments**:
What a venue's reviewers wrote about a paper its authors submitted. A requester gives them to the bot for a rebuttal.
_Avoid_: Reviews (a review is the bot's own assessment), referee reports, feedback

**Rebuttal**:
The result of the rebuttal task: a draft of the authors' answer to the reviewer comments on their paper.
_Avoid_: Response, reply, author response

**First reply**:
The bot's single immediate answer to a requester's message, written to read like a person wrote it. Only progress updates may come between it and the result.
_Avoid_: Ack, first responder, greeting

**Conversation reply**:
The bot's short answer to a requester's message that starts no task and is not part of a discussion, written from what is true about the bot and about the requester's task.
_Avoid_: Chat reply, small talk, status answer

**Place**:
Where a message is, as its audience: a channel together with its threads, or a direct message. A task belongs to the place it was asked in: its paper is named only there, and the soft stop words and a new note count only there.
_Avoid_: Room, context, location (a location is a spot in a paper)

**Reading along**:
The owner's opt-in by which, when the bot writes a reply, what allowlisted members wrote in the place without addressing the bot counts as conversation too. Off unless the owner sets it; the bot still answers only messages addressed to it and stores nothing.
_Avoid_: Mode, listening, monitoring

**Fact sheet**:
The fixed list of what is true about the bot (what it can and cannot do, what happens to a paper, how it is set up) that a conversation reply is written from.
_Avoid_: Knowledge base, system facts

**Progress update**:
A short message the bot posts in the thread of a request while a task runs, naming the stage it has reached.
_Avoid_: Status, progress line, heartbeat

**State reaction**:
The single emoji the bot keeps on a requester's message to show where the task it started has got to: seen, waiting, done or failed. A task its requester stopped loses it.
_Avoid_: Status emoji, ack reaction

**Control word**:
A fixed phrase a requester sends the bot, carried out by fixed rules and answered with fixed text. About a watched paper: "deadline" with a date, or "stop watching". About their own task: "stop" or "cancel" as the whole message, which really stops it wherever it is said; "never mind", "forget it" or a stop followed by other words, which stop it in the place it was asked in; and a stop followed by an explicit request for a task or a focus, which starts it again on the same paper. The owner's "stop" stops the tasks of the place it is said in, "stop all" every task.
_Avoid_: Command, slash command

**Re-review words**:
What a requester writes to ask for a re-review: "re-review" or "re-check", or a note that is as a whole one short phrase such as "check it again". A longer sentence or a question is not one.
_Avoid_: Re-review command, short command, trigger

**Discussion**:
A free-form exchange between a requester and the bot about a paper and its results, in the paper's thread or in reply to the paper once it has a result. It is not a task: it has no fixed format and does not wait behind one.
_Avoid_: Chat, quick answer, Q&A, follow-up

**Watched paper**:
A paper the bot keeps track of after a task, in a channel where the owner has turned this on, until a requester tells it to stop.
_Avoid_: Tracked paper, subscription, followed paper

**Offer**:
A message the bot posts unprompted to propose a re-review of a watched paper whose repository has changed. Nothing runs until a requester asks for it.
_Avoid_: Suggestion, nudge, prompt

**Deadline**:
The date a requester gives the bot for a watched paper.
_Avoid_: Due date, submission date

**Reminder**:
A message the bot posts unprompted in a watched paper's thread shortly before its deadline.
_Avoid_: Alert, notification, nudge

**Digest**:
A weekly message the bot posts unprompted in a channel, with one entry for each watched paper there that changed.
_Avoid_: Summary (a summary is a task's result), report, roundup

**Note**:
What a requester writes alongside a paper. It selects the task and sets its focus or scope.
_Avoid_: Instruction, prompt, comment

**Bot account**:
The code-host account the bot acts as, which requesters invite to a private repository. It may be the owner's own account or a dedicated one.
_Avoid_: Service account, machine user

**Owner**:
The person who runs a copy of the bot and whose login and usage limits it relies on.
_Avoid_: Admin, deployer, host

**Access request**:
A first reply that asks the requester to invite the bot account to a private repository.
_Avoid_: Permission prompt
