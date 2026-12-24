import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402
import progress  # noqa: E402


def _paper(name="p.pdf"):
    inbox = core.new_inbox()
    path = inbox / name
    path.write_bytes(b"%PDF-1.4 test")
    return path


def test_check_file():
    assert core.check_file("a.pdf", 10) is None
    assert core.check_file("a.ZIP", 10) is None
    assert core.check_file("a.exe", 10)
    assert core.check_file("a.pdf", core.MAX_FILE_BYTES + 1)


def test_queue_runs_replies_and_deletes():
    async def go():
        seen, replies = [], []

        async def fake_review(p, **kw):
            seen.append(p.read_bytes())
            return core.ReviewResult("# Review", 0.1, 3, False, "success")

        async def reply(r):
            replies.append(r.text)

        q = core.ReviewQueue(review_fn=fake_review, maxsize=2)
        worker = asyncio.create_task(q.worker())
        p = _paper()
        assert q.submit(core.Job("u1", p, reply)) == 0
        try:
            q.submit(core.Job("u1", _paper(), reply))
            raise AssertionError("duplicate accepted")
        except core.AlreadyQueued:
            pass
        await q._queue.join()
        worker.cancel()
        assert replies == ["# Review"] and seen == [b"%PDF-1.4 test"]
        assert not p.parent.exists(), "paper must be deleted after review"
    asyncio.run(go())


def test_review_error_still_replies_and_deletes():
    async def go():
        replies = []

        async def boom(p, **kw):
            raise RuntimeError("x")

        async def reply(r):
            replies.append(r)

        q = core.ReviewQueue(review_fn=boom)
        worker = asyncio.create_task(q.worker())
        p = _paper()
        q.submit(core.Job("u", p, reply))
        await q._queue.join()
        worker.cancel()
        assert replies[0].is_error and not p.parent.exists()
    asyncio.run(go())


def test_the_queue_runs_the_task_of_the_job_and_marks_the_result_with_it():
    async def go():
        asked, results = [], []

        async def fake_review(p, *, task, note, previous_review):
            asked.append(task)
            return core.ReviewResult("# Summary", 0.1, 3, False, "success")   # the fake names no task

        async def reply(r):
            results.append(r.task)

        q = core.ReviewQueue(review_fn=fake_review)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), reply, task="summarize"))
        q.submit(core.Job("u2", _paper(), reply))
        await q._queue.join()
        worker.cancel()
        assert asked == ["summarize", "review"] and results == ["summarize", "review"]
    asyncio.run(go())


def test_a_task_that_crashes_is_reported_under_its_own_name():
    async def go():
        results = []

        async def boom(p, **kw):
            raise RuntimeError("x")

        async def reply(r):
            results.append(r)

        q = core.ReviewQueue(review_fn=boom)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u", _paper(), reply, task="references"))
        await q._queue.join()
        worker.cancel()
        assert results[0].is_error and results[0].task == "references"
        assert results[0].text.startswith("The reference check did not finish")
    asyncio.run(go())


def _failed_job(review_fn):
    """The result a requester gets from a job that failed."""
    async def go():
        results = []

        async def reply(r):
            results.append(r)

        q = core.ReviewQueue(review_fn=review_fn)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u", _paper(), reply, label="tiny.zip"))
        await q._queue.join()
        worker.cancel()
        return results[0]
    return asyncio.run(go())


def test_a_crash_is_told_in_plain_words_and_its_cause_goes_to_the_log(capsys):
    async def boom(p, **kw):
        raise RuntimeError("the socket closed")

    result = _failed_job(boom)
    assert result.is_error and "something went wrong on my side" in result.text and "Try again" in result.text
    assert "RuntimeError" not in result.text and "socket" not in result.text
    logged = capsys.readouterr().out
    assert "review of tiny.zip failed" in logged and "RuntimeError: the socket closed" in logged


def test_why_a_task_failed_is_logged_and_never_posted(capsys):
    async def limited(p, **kw):
        return core.ReviewResult("The review did not finish because the model I work with stopped answering.",
                                 None, 1, True, "success", detail="subtype success; model error rate_limit: "
                                 "You've hit your limit \u00b7 resets 3am")

    result = _failed_job(limited)
    assert "hit your limit" not in result.text
    logged = capsys.readouterr().out
    assert "review of tiny.zip failed" in logged and "model error rate_limit" in logged


def test_a_task_that_ended_well_logs_nothing_about_a_failure(capsys):
    async def fine(p, **kw):
        return core.ReviewResult("# Review: P", 0.1, 3, False, "success")

    assert not _failed_job(fine).is_error and "failed" not in capsys.readouterr().out


class Held:
    """A review function that waits until `release` is set, so a second job can be queued behind it."""

    def __init__(self, result=None):
        self.release = asyncio.Event()
        self.result = result or core.ReviewResult("# Review", 0.1, 3, False, "success")

    async def __call__(self, p, **kw):
        await self.release.wait()
        return self.result


async def _no_reply(result):
    pass


def _run_one(review_fn, reply=_no_reply):
    """The states one job on an otherwise empty queue reports."""
    async def go():
        states = []
        q = core.ReviewQueue(review_fn=review_fn)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), reply), on_state=states.append)
        await q._queue.join()
        worker.cancel()
        return states
    return asyncio.run(go())


def test_a_job_with_nothing_ahead_reports_started_then_finished():
    review = Held()
    review.release.set()
    assert _run_one(review) == [core.STARTED, core.FINISHED]


def test_a_job_behind_another_reports_queued_until_it_starts():
    async def go():
        first, second = [], []
        review = Held()
        q = core.ReviewQueue(review_fn=review)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), _no_reply), on_state=first.append)
        await asyncio.sleep(0)                       # the worker takes the first job and is held in it
        q.submit(core.Job("u2", _paper(), _no_reply), on_state=second.append)
        assert first == [core.STARTED]
        assert second == [core.QUEUED], "the running job is ahead of the second one"
        review.release.set()
        await q._queue.join()
        worker.cancel()
        assert first == [core.STARTED, core.FINISHED]
        assert second == [core.QUEUED, core.STARTED, core.FINISHED]
    asyncio.run(go())


def test_a_job_whose_result_is_an_error_reports_failed():
    review = Held(core.ReviewResult("Stopped at the usage cap.", 0.1, 3, True, "error_max_turns"))
    review.release.set()
    assert _run_one(review) == [core.STARTED, core.FAILED]


def test_a_job_that_crashes_reports_failed():
    async def boom(p, **kw):
        raise RuntimeError("x")

    assert _run_one(boom) == [core.STARTED, core.FAILED]


def test_a_job_whose_result_could_not_be_posted_reports_failed():
    async def reply(result):
        raise RuntimeError("the chat platform refused")

    review = Held()
    review.release.set()
    assert _run_one(review, reply) == [core.STARTED, core.FAILED]


def test_the_final_state_is_reported_after_the_result_is_posted():
    async def go():
        order = []

        async def reply(result):
            order.append("posted")

        review = Held()
        review.release.set()
        q = core.ReviewQueue(review_fn=review)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), reply), on_state=order.append)
        await q._queue.join()
        worker.cancel()
        assert order == [core.STARTED, "posted", core.FINISHED]
    asyncio.run(go())


def test_a_refused_job_reports_nothing():
    async def go():
        states = []
        q = core.ReviewQueue(review_fn=Held(), maxsize=1)
        q.submit(core.Job("u1", _paper(), _no_reply))
        for requester in ("u1", "u2"):               # already queued, then the queue is full
            try:
                q.submit(core.Job(requester, _paper(), _no_reply), on_state=states.append)
                raise AssertionError("accepted")
            except (core.AlreadyQueued, core.QueueFull):
                pass
        assert states == []
    asyncio.run(go())


def test_a_state_callback_that_raises_does_not_stop_the_job():
    async def go():
        replies = []

        def broken(state):
            raise RuntimeError("x")

        async def reply(result):
            replies.append(result.text)

        review = Held()
        review.release.set()
        q = core.ReviewQueue(review_fn=review)
        worker = asyncio.create_task(q.worker())
        p = _paper()
        assert q.submit(core.Job("u1", p, reply), on_state=broken) == 0
        await q._queue.join()
        worker.cancel()
        assert replies == ["# Review"] and not p.parent.exists()
    asyncio.run(go())


# ---------- progress updates: the stages of a running task, and their limits ----------

class Clock:
    """Stands in for time.monotonic and for the event loop's call_later: time moves only when a
    test moves it, and `timers` holds what was asked to run later as [delay, function, cancelled]."""

    def __init__(self):
        self.now, self.timers = 1000.0, []

    def __call__(self):
        return self.now

    def later(self, delay, fn):
        timer = [delay, fn, False]
        self.timers.append(timer)

        class Handle:
            def cancel(self):
                timer[2] = True
        return Handle()


def _staged(clock, steps, hold=None):
    """A review function that reaches stages: steps are (seconds since the one before, stage).
    With hold (an asyncio.Event) it then waits for it, so a test can act while the task runs."""
    async def review(p, *, on_stage=None, **kw):
        for wait, stage in steps:
            clock.now += wait
            on_stage(stage)
        if hold:
            await hold.wait()
        return core.ReviewResult("# Review", 0.1, 3, False, "success")
    return review


def _updates(clock, steps, task="review"):
    """The progress updates of one job whose task goes through steps, and the result's text."""
    async def go():
        updates, results = [], []

        async def reply(result):
            results.append(result.text)

        q = core.ReviewQueue(review_fn=_staged(clock, steps), clock=clock, later=clock.later)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), reply, task=task), on_progress=updates.append)
        await q._queue.join()
        worker.cancel()
        return updates, results
    return asyncio.run(go())


READING, WRITING = core.Stage(core.stages.READING), core.Stage(core.stages.WRITING)


def checking(n=None):
    return core.Stage(core.stages.REFERENCES, n)


def test_the_quiet_period_is_a_minute_and_the_cap_is_four():
    assert (progress.QUIET_SECONDS, progress.MAX_UPDATES) == (60, 4)


def test_a_stage_reached_after_the_first_minute_is_a_progress_update_in_plain_words():
    updates, results = _updates(Clock(), [(61, READING), (200, checking(74)), (100, WRITING)])
    assert updates == ["Now reading the paper.", "Now checking 74 references.", "Now writing the review."]
    assert results == ["# Review"]


def test_the_progress_update_names_the_result_of_the_task_that_runs():
    updates, _ = _updates(Clock(), [(90, WRITING)], task="summarize")
    assert updates == ["Now writing the summary."]


def test_a_task_that_finishes_within_a_minute_gets_no_progress_update():
    clock = Clock()
    updates, results = _updates(clock, [(5, READING), (30, checking()), (24, WRITING)])
    assert updates == [] and results == ["# Review"]
    assert all(cancelled for _, _, cancelled in clock.timers)
    for _, fire, _ in clock.timers:         # even a timer that fires late says nothing once the task is over
        fire()
    assert updates == []


def test_a_task_still_at_an_early_stage_when_the_minute_is_over_says_so_then():
    async def go():
        clock, updates, hold = Clock(), [], asyncio.Event()
        q = core.ReviewQueue(review_fn=_staged(clock, [(10, READING), (20, checking(3))], hold), clock=clock,
                             later=clock.later)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), _no_reply), on_progress=updates.append)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert updates == [], "nothing in the first minute"
        assert [delay for delay, _, _ in clock.timers] == [50], "one timer, for the end of the minute"
        clock.now += 50
        clock.timers[0][1]()
        assert updates == ["Now checking 3 references."], "the stage the task is at, not the ones it passed"
        hold.set()
        await q._queue.join()
        worker.cancel()
        assert updates == ["Now checking 3 references."]
    asyncio.run(go())


def test_a_task_gets_at_most_four_progress_updates():
    updates, _ = _updates(Clock(), [(61, READING)] + [(30, checking(n)) for n in range(1, 7)])
    assert updates == ["Now reading the paper.", "Now checking 1 reference.", "Now checking 2 references.",
                       "Now checking 3 references."]


def test_each_task_has_its_own_minute_and_its_own_four():
    async def go():
        clock, first, second = Clock(), [], []
        steps = [(61, READING)] + [(30, checking(n)) for n in range(1, 7)]
        q = core.ReviewQueue(review_fn=_staged(clock, steps), clock=clock, later=clock.later)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), _no_reply), on_progress=first.append)
        q.submit(core.Job("u2", _paper(), _no_reply), on_progress=second.append)
        await q._queue.join()
        worker.cancel()
        assert len(first) == 4 and second == first, "the wait in the queue is not part of the run"
    asyncio.run(go())


def test_a_progress_callback_that_raises_does_not_stop_the_task():
    async def go():
        clock, states, results = Clock(), [], []

        def broken(text):
            raise RuntimeError("the chat platform refused")

        async def reply(result):
            results.append(result.text)

        q = core.ReviewQueue(review_fn=_staged(clock, [(61, READING), (61, WRITING)]), clock=clock,
                             later=clock.later)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), reply), on_state=states.append, on_progress=broken)
        await q._queue.join()
        worker.cancel()
        assert results == ["# Review"] and states == [core.STARTED, core.FINISHED]
    asyncio.run(go())


def test_a_job_without_a_progress_callback_runs_a_review_function_that_knows_no_stages():
    async def go():
        results = []

        async def review(p, *, task, note, previous_review):
            return core.ReviewResult("# Review", 0.1, 3, False, "success")

        async def reply(result):
            results.append(result.text)

        q = core.ReviewQueue(review_fn=review)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), reply))
        await q._queue.join()
        worker.cancel()
        assert results == ["# Review"]
    asyncio.run(go())


# ---------- where a requester's task stands ----------

def test_the_queue_says_where_a_requesters_task_stands():
    async def go():
        clock, hold = Clock(), asyncio.Event()
        q = core.ReviewQueue(review_fn=_staged(clock, [(20, READING), (70, checking(17))], hold),
                             clock=clock, later=clock.later)
        assert q.standing("u1") is None
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper("opera.pdf"), _no_reply, label="OPERA.pdf"), on_progress=lambda text: None)
        q.submit(core.Job("u2", _paper("b.pdf"), _no_reply, task="summarize", label="alice/paper"))
        q.submit(core.Job("u3", _paper("c.pdf"), _no_reply))
        assert q.standing("u1") == core.Standing("review", "OPERA.pdf", running=False, ahead=0)   # about to start
        await asyncio.sleep(0)                           # u1's task runs up to where it is held
        clock.now += 270
        assert q.standing("u1") == core.Standing("review", "OPERA.pdf", running=True, seconds=360.0,
                                                 stage=checking(17))
        assert q.standing("u2") == core.Standing("summarize", "alice/paper", running=False, ahead=1)
        assert q.standing("u3") == core.Standing("review", "c.pdf", running=False, ahead=2)    # named by its file
        assert q.standing("u4") is None
        hold.set()
        await q._queue.join()
        worker.cancel()
        assert [q.standing(u) for u in ("u1", "u2", "u3")] == [None, None, None]
    asyncio.run(go())


def test_the_stage_of_a_running_task_is_known_only_where_it_has_progress_updates():
    async def go():
        hold = asyncio.Event()

        async def review(p, *, task, note, previous_review):      # knows no stages
            await hold.wait()
            return core.ReviewResult("# Review", 0.1, 3, False, "success")

        clock = Clock()
        q = core.ReviewQueue(review_fn=review, clock=clock)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), _no_reply))
        await asyncio.sleep(0)
        clock.now += 30
        assert q.standing("u1") == core.Standing("review", "p.pdf", running=True, seconds=30.0, stage=None)
        hold.set()
        await q._queue.join()
        worker.cancel()
    asyncio.run(go())


def test_the_next_task_does_not_show_the_stage_of_the_one_before():
    async def go():
        clock, hold = Clock(), asyncio.Event()

        async def review(p, *, on_stage=None, **kw):
            if p.name == "a.pdf":
                on_stage(WRITING)
            else:
                await hold.wait()
            return core.ReviewResult("# Review", 0.1, 3, False, "success")

        q = core.ReviewQueue(review_fn=review, clock=clock, later=clock.later)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper("a.pdf"), _no_reply), on_progress=lambda text: None)
        q.submit(core.Job("u2", _paper("b.pdf"), _no_reply), on_progress=lambda text: None)
        for _ in range(5):
            await asyncio.sleep(0)
        assert q.standing("u2") == core.Standing("review", "b.pdf", running=True, seconds=0.0, stage=None)
        hold.set()
        await q._queue.join()
        worker.cancel()
    asyncio.run(go())


# ---------- stopping a job: really taken out, really ended, the paper's copy deleted ----------

class Runs:
    """A review function that notes each run (the note it was given) and waits until released;
    `cleaned` counts the runs that were ended from outside and got to clean up."""

    def __init__(self):
        self.release, self.started, self.notes, self.cleaned = asyncio.Event(), asyncio.Event(), [], 0

    async def __call__(self, p, *, note=None, **kw):
        self.notes.append(note)
        self.started.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cleaned += 1
            raise
        return core.ReviewResult(f"# Review ({note})", 0.1, 3, False, "success")


def _stopping(scene):
    """Run scene(q, review, posted, states) with a worker; states maps a requester to the states of its job."""
    async def go():
        review, posted, states = Runs(), [], {}
        q = core.ReviewQueue(review_fn=review)
        worker = asyncio.create_task(q.worker())

        def submit(requester, name="p.pdf", **given):
            async def reply(result):
                posted.append((requester, result.text))
            path = _paper(name)
            q.submit(core.Job(requester, path, reply, label=name, **given), on_state=states.setdefault(requester, []).append)
            return path
        try:
            await scene(q, review, posted, states, submit)
        finally:
            review.release.set()
            await asyncio.wait_for(q._queue.join(), 5)
            worker.cancel()
    asyncio.run(go())


def test_a_waiting_job_that_is_stopped_never_runs_and_its_paper_is_deleted():
    async def scene(q, review, posted, states, submit):
        submit("u1", "first.pdf")
        second = submit("u2", "second.pdf")
        await review.started.wait()
        stopped = await q.stop("u2")
        assert [(s.requester, s.label, s.task, s.was_running, s.ended) for s in stopped] == [
            ("u2", "second.pdf", "review", False, True)]
        assert not second.parent.exists() and q.standing("u2") is None
        assert states["u2"] == [core.QUEUED, core.STOPPED]
        review.release.set()
        await q._queue.join()
        assert posted == [("u1", "# Review (None)")] and len(review.notes) == 1      # the stopped job never ran
        submit("u2", "third.pdf")                                                   # and its requester may ask again
    _stopping(scene)


def test_a_running_job_that_is_stopped_is_ended_posts_nothing_and_its_paper_is_deleted():
    async def scene(q, review, posted, states, submit):
        paper = submit("u1")
        await review.started.wait()
        stopped = await q.stop("u1")
        assert [(s.label, s.was_running, s.ended) for s in stopped] == [("p.pdf", True, True)]
        assert review.cleaned == 1                       # the run itself was ended, not left to finish
        assert not paper.parent.exists() and q.standing("u1") is None
        assert posted == [] and states["u1"] == [core.STARTED, core.STOPPED]
        assert await q.stop("u1") == []                  # twice: there is nothing left to stop
        submit("u1", "next.pdf")                         # the worker lives on and takes the next job
        review.release.set()
        await q._queue.join()
        assert posted == [("u1", "# Review (None)")]
    _stopping(scene)


def test_a_job_whose_result_is_being_posted_is_not_stopped():
    async def scene(q, review, posted, states, submit):
        posting, go_on = asyncio.Event(), asyncio.Event()

        async def slow_reply(result):
            posting.set()
            await go_on.wait()
            posted.append(result.text)
        q.submit(core.Job("u1", _paper(), slow_reply, label="p.pdf"))
        review.release.set()
        await posting.wait()
        assert await q.stop("u1") == []                  # it has finished: nothing is claimed
        go_on.set()
        await q._queue.join()
        assert posted == ["# Review (None)"]
    _stopping(scene)


def test_only_the_job_of_the_one_named_is_stopped_and_an_owner_may_stop_any():
    async def scene(q, review, posted, states, submit):
        submit("u1", "one.pdf")
        submit("u2", "two.pdf")
        submit("u3", "three.pdf")
        await review.started.wait()
        assert await q.stop("u9") == [] and q.standing("u1").running
        stopped = await q.stop(None, by_other=True)       # an owner: the one that is running
        assert [(s.requester, s.label) for s in stopped] == [("u1", "one.pdf")]
        assert posted[0][0] == "u1" and "stopped" in posted[0][1] and states["u1"][-1] == core.FAILED
        stopped = await q.stop(None, everything=True, by_other=True)
        assert sorted(s.requester for s in stopped) == ["u2", "u3"]
        await q._queue.join()
        assert sorted(who for who, _ in posted) == ["u1", "u2", "u3"] and len(review.notes) <= 2
    _stopping(scene)


def test_a_running_job_starts_again_with_a_new_note_and_a_waiting_one_just_takes_it():
    async def scene(q, review, posted, states, submit):
        paper = submit("u1", note="everything")
        waiting = submit("u2", note="everything")
        await review.started.wait()
        review.started.clear()
        assert q.refocus("u1", "only the introduction") == core.Standing("review", "p.pdf", running=True)
        assert q.refocus("u2", "only the method", task="summarize") == core.Standing("summarize", "p.pdf", running=False, ahead=1)
        assert q.refocus("u9", "x") is None
        await review.started.wait()
        assert review.notes == ["everything", "only the introduction"] and review.cleaned == 1
        assert paper.exists() and waiting.exists()        # the same copy is used again
        assert states["u1"] == [core.STARTED]             # it is still the running job
        review.release.set()
        await q._queue.join()
        assert posted == [("u1", "# Review (only the introduction)"), ("u2", "# Review (only the method)")]
        assert not paper.parent.exists() and not waiting.parent.exists()
    _stopping(scene)


def test_a_stopped_job_frees_its_place_in_a_full_queue():
    async def go():
        q = core.ReviewQueue(review_fn=Held(), maxsize=1)
        q.submit(core.Job("u1", _paper(), _no_reply))
        assert await q.stop("u1")
        assert q.submit(core.Job("u2", _paper(), _no_reply)) == 0
    asyncio.run(go())


# ---------- review of 2026-12-25: a failed delete, a stopped run, the place of a job ----------

def _undeletable(monkeypatch, times=1):
    """Make the delete of an inbox folder fail `times` times, as Windows does for a file in use."""
    real, failed = core._rmtree, []

    def rmtree(path):
        if len(failed) < times:
            failed.append(path)
            raise PermissionError(13, "The process cannot access the file because it is being used", str(path))
        real(path)

    monkeypatch.setattr(core, "_rmtree", rmtree)
    return failed


def test_a_failed_delete_after_a_task_neither_kills_the_worker_nor_keeps_the_requester_busy(monkeypatch, capsys):
    async def go():
        posted, states = [], []

        async def review(paper, **given):
            return core.ReviewResult("# Review", 0.1, 3, False, "success")

        async def reply(result):
            posted.append(result.text)

        q = core.ReviewQueue(review_fn=review)
        worker = asyncio.create_task(q.worker())
        first = _paper()
        failed = _undeletable(monkeypatch)
        q.submit(core.Job("u1", first, reply), on_state=states.append)
        await asyncio.wait_for(q._queue.join(), 5)
        assert failed == [first.parent] and posted == ["# Review"] and states[-1] == core.FINISHED
        assert not worker.done()                                   # the worker lives
        assert q.standing("u1") is None and not q.has_jobs()       # and the requester is free again
        second = _paper()
        assert q.submit(core.Job("u1", second, reply)) == 0        # a new task is taken, and runs
        await asyncio.wait_for(q._queue.join(), 5)
        assert posted == ["# Review", "# Review"]
        assert not first.parent.exists() and not second.parent.exists()     # the copy was deleted at the next chance
        worker.cancel()
    asyncio.run(go())
    assert "could not delete" in capsys.readouterr().out


def test_a_failed_delete_of_a_waiting_job_still_takes_it_out(monkeypatch):
    async def go():
        q = core.ReviewQueue(review_fn=Held())
        q.submit(core.Job("u1", _paper(), _no_reply))
        waiting, states = _paper(), []
        q.submit(core.Job("u2", waiting, _no_reply), on_state=states.append)
        _undeletable(monkeypatch)
        stopped = await q.stop("u2")
        assert [(s.requester, s.was_running, s.ended) for s in stopped] == [("u2", False, True)]
        assert q.standing("u2") is None and states[-1] == core.STOPPED
        third = _paper()
        q.submit(core.Job("u2", third, _no_reply))                 # they can ask again
        await q.stop(None, everything=True)
        assert not waiting.parent.exists()                         # the old copy went with the next delete
        assert not third.parent.exists()
    asyncio.run(go())


def test_a_refused_job_whose_copy_cannot_be_deleted_is_still_refused_cleanly(monkeypatch):
    async def go():
        q = core.ReviewQueue(review_fn=Held())
        q.submit(core.Job("u1", _paper(), _no_reply))
        again = _paper()
        _undeletable(monkeypatch)
        with pytest.raises(core.AlreadyQueued):
            q.submit(core.Job("u1", again, _no_reply))
        await q.stop("u1")
        core.discard(again.parent)
        assert not again.parent.exists()
    asyncio.run(go())


@pytest.mark.parametrize("broken", ["state", "reply"])
def test_a_callback_that_raises_never_kills_the_worker(broken):
    async def go():
        async def review(paper, **given):
            return core.ReviewResult("# Review", 0.1, 3, False, "success")

        def bad_state(state):
            raise RuntimeError("state callback broke")

        async def bad_reply(result):
            raise RuntimeError("reply broke")

        q = core.ReviewQueue(review_fn=review)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), bad_reply if broken == "reply" else _no_reply),
                 on_state=bad_state if broken == "state" else None)
        await asyncio.wait_for(q._queue.join(), 5)
        assert not worker.done() and q.standing("u1") is None
        worker.cancel()
    asyncio.run(go())


def test_a_stopped_run_that_comes_back_with_a_result_is_still_stopped():
    """The run is told to end and answers with a failed result instead of ending (the SDK's own
    error while it is cancelled). The stop was confirmed, so nothing is posted."""
    async def go():
        posted, states, started = [], [], asyncio.Event()

        async def review(paper, **given):
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                return core.ReviewResult("The review did not finish because something went wrong.", None, 0, True,
                                         "exception")

        async def reply(result):
            posted.append(result.text)

        q = core.ReviewQueue(review_fn=review)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), reply), on_state=states.append)
        await started.wait()
        stopped = await q.stop("u1")
        assert [(s.was_running, s.ended) for s in stopped] == [(True, True)]
        assert posted == [] and states[-1] == core.STOPPED
        worker.cancel()
    asyncio.run(go())


def test_a_restarted_run_that_comes_back_with_a_result_is_still_run_again():
    async def go():
        posted, notes, release = [], [], asyncio.Event()

        async def review(paper, *, note=None, **given):
            notes.append(note)
            if len(notes) > 1:
                return core.ReviewResult(f"# Review ({note})", 0.1, 3, False, "success")
            try:
                await release.wait()
            except asyncio.CancelledError:
                pass
            return core.ReviewResult("something went wrong", None, 0, True, "exception")

        async def reply(result):
            posted.append(result.text)

        q = core.ReviewQueue(review_fn=review)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), reply, note="all of it"))
        await asyncio.sleep(0.01)
        assert q.refocus("u1", "only the method").running
        await asyncio.wait_for(q._queue.join(), 5)
        assert notes == ["all of it", "only the method"] and posted == ["# Review (only the method)"]
        worker.cancel()
    asyncio.run(go())


def test_a_job_behind_a_running_one_is_told_how_many_are_ahead():
    async def go():
        q = core.ReviewQueue(review_fn=Held())
        worker = asyncio.create_task(q.worker())
        assert q.submit(core.Job("u1", _paper(), _no_reply)) == 0
        await asyncio.sleep(0.01)                                   # u1's task runs
        assert q.submit(core.Job("u2", _paper(), _no_reply)) == 1   # never "starting now"
        assert q.submit(core.Job("u3", _paper(), _no_reply)) == 2
        assert q.standing("u2").ahead == 1 and q.standing("u3").ahead == 2
        await q.stop(None, everything=True)
        worker.cancel()
    asyncio.run(go())


def test_an_owners_stop_in_a_place_stops_only_the_jobs_of_that_place():
    async def go():
        q = core.ReviewQueue(review_fn=Held())
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), _no_reply, place="dm-1", label="a.pdf"))
        await asyncio.sleep(0.01)
        q.submit(core.Job("u2", _paper(), _no_reply, place="channel-9", label="b.pdf"))
        q.submit(core.Job("u3", _paper(), _no_reply, place="channel-9", label="c.pdf"))
        assert q.standing("u1").place == "dm-1" and q.standing("u2").place == "channel-9"
        assert await q.stop(None, place="nowhere", by_other=True) == []
        stopped = await q.stop(None, place="channel-9", by_other=True)
        assert [(s.requester, s.label, s.place) for s in stopped] == [("u2", "b.pdf", "channel-9"),
                                                                     ("u3", "c.pdf", "channel-9")]
        assert q.standing("u1").running                             # the task of another place goes on
        everything = await q.stop(None, everything=True, by_other=True)
        assert [s.requester for s in everything] == ["u1"]
        worker.cancel()
    asyncio.run(go())
