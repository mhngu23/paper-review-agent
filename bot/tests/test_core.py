import asyncio
import sys
from pathlib import Path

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
