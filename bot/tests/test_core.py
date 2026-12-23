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
