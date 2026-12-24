import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402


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
        assert results[0].text.startswith("The reference check failed")
    asyncio.run(go())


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


def test_a_job_with_nothing_ahead_reports_submitted_started_finished():
    review = Held()
    review.release.set()
    assert _run_one(review) == [core.SUBMITTED, core.STARTED, core.FINISHED]


def test_a_job_behind_another_reports_queued_until_it_starts():
    async def go():
        first, second = [], []
        review = Held()
        q = core.ReviewQueue(review_fn=review)
        worker = asyncio.create_task(q.worker())
        q.submit(core.Job("u1", _paper(), _no_reply), on_state=first.append)
        await asyncio.sleep(0)                       # the worker takes the first job and is held in it
        q.submit(core.Job("u2", _paper(), _no_reply), on_state=second.append)
        assert first == [core.SUBMITTED, core.STARTED]
        assert second == [core.SUBMITTED, core.QUEUED], "the running job is ahead of the second one"
        review.release.set()
        await q._queue.join()
        worker.cancel()
        assert first == [core.SUBMITTED, core.STARTED, core.FINISHED]
        assert second == [core.SUBMITTED, core.QUEUED, core.STARTED, core.FINISHED]
    asyncio.run(go())


def test_a_job_whose_result_is_an_error_reports_failed():
    review = Held(core.ReviewResult("Stopped at the usage cap.", 0.1, 3, True, "error_max_turns"))
    review.release.set()
    assert _run_one(review) == [core.SUBMITTED, core.STARTED, core.FAILED]


def test_a_job_that_crashes_reports_failed():
    async def boom(p, **kw):
        raise RuntimeError("x")

    assert _run_one(boom) == [core.SUBMITTED, core.STARTED, core.FAILED]


def test_a_job_whose_result_could_not_be_posted_reports_failed():
    async def reply(result):
        raise RuntimeError("the chat platform refused")

    review = Held()
    review.release.set()
    assert _run_one(review, reply) == [core.SUBMITTED, core.STARTED, core.FAILED]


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
        assert order == [core.SUBMITTED, core.STARTED, "posted", core.FINISHED]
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
