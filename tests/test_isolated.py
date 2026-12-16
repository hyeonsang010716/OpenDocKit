"""Conversion isolated in worker processes (`IsolatedConverter`): does one file's runaway time or memory, or the death of its
worker, end as a failure of that file only?"""

import asyncio
from contextlib import suppress
import json
import os
import signal
import sys
import time
import types

import pytest

from opendockit import (
    TOO_COMPLEX_MESSAGE,
    ConvertOptions,
    CorruptedDocumentError,
    DocumentTooLargeError,
    IsolatedConverter,
    convert,
    convert_file,
    convert_file_isolated,
    convert_isolated,
    isolated,
)
from tests import CONSOLE_PROBE, process_is_alive, run_without_a_console
from tests.timing import Fastest


# Every test here starts worker processes and waits on real timeouts: run serially (see `timing` in pyproject.toml).
pytestmark = [
    pytest.mark.timing,
    pytest.mark.no_rerun,  # a worker that ends wrongly once is a bug, not a slow runner: never run again
]


_SMALL_TEXT = "첫 줄\n\n둘째 문단입니다.\n".encode()
# A CSV (8MB) that takes around 3.5 seconds on this machine — comfortably longer than the 1-second time limit
_SLOW_CSV = ("가나다 라마바 사아자 1234,5678\n" * 200_000).encode()
_NO_LIMIT = ConvertOptions(max_chars=None)


def _worker_pids(converter: IsolatedConverter) -> list[int]:
    return [pid for pool in converter._pools for pid in (pool._processes or {})]


@pytest.fixture(scope="module")
def fresh_worker() -> float:
    """Seconds a small file takes in a worker that has to start for it: the fastest of a few (`tests.timing.Fastest`).

    A few milliseconds where the fork server is preloaded. On Windows each file starts a whole interpreter and imports
    this package — measured on Windows 11 at 0.7 s on Python 3.12 and 1.0 s on 3.14 when this was written, 0.2 s and
    0.3 s since the readers are imported on first use, more on a CI runner — and a bound of one second for "the next
    file is not kept waiting" then measured the start rather than the wait: the Windows 3.14 job failed it
    (Pinned by: TestIsolatedConverter::test_time_limit_kills_that_worker_and_the_next_file_converts).
    """
    async def measure() -> float:
        timer = Fastest()
        async with IsolatedConverter() as converter:
            for _ in timer:
                with timer:
                    await converter.convert(_SMALL_TEXT, "a.txt")
        return timer.seconds

    return asyncio.run(measure())


async def _wait_for_worker(converter: IsolatedConverter) -> list[int]:
    for _ in range(200):
        pids = _worker_pids(converter)
        if pids:
            return pids
        await asyncio.sleep(0.01)
    raise AssertionError("the worker did not start")


def _is_alive(pid: int) -> bool:
    """`process_is_alive`, and for a child of this process also reaped first: until `waitpid` collects it, a worker that
    has ended still has a pid that answers."""
    try:
        os.waitpid(pid, os.WNOHANG)
    except (ChildProcessError, AttributeError, OSError):   # not our child, already reaped, or no waitpid (Windows)
        pass
    return process_is_alive(pid)


def _hard_kill(pid: int) -> None:
    """End a process outright, so that nothing of its `finally` runs. On Windows every signal but the console ones is
    `TerminateProcess`, which is what SIGKILL is here."""
    os.kill(pid, signal.SIGKILL if os.name == "posix" else signal.SIGTERM)


@pytest.mark.skipif(os.name != "nt", reason="the handle wait is the Windows mechanism")
class TestWorkerLeavesWithItsServer:
    """How a worker decides its server is gone on Windows. The job object ends it too, but this is the part that works
    where no job could be made, so it has to be right on its own."""

    def test_a_pid_that_does_not_exist_is_read_as_gone(self):
        from opendockit import _windows

        assert _windows.wait_for_process(999_999) is True

    def test_a_server_that_cannot_be_waited_for_does_not_end_the_worker(self, monkeypatch):
        """A handle that cannot be opened for any reason but "no such process" says nothing about whether the server is
        alive. Read as "gone", it ended every worker the moment it started, and every document on that machine came back
        as "too large or too complex"."""
        from opendockit import isolated

        ended: list[int] = []
        monkeypatch.setattr(isolated._windows, "wait_for_process", lambda pid: False)
        monkeypatch.setattr(os, "_exit", lambda code: ended.append(code))

        isolated._leave_with_windows(12_345)

        assert ended == []

    def test_a_server_that_has_ended_ends_the_worker(self, monkeypatch):
        from opendockit import isolated

        ended: list[int] = []
        monkeypatch.setattr(isolated._windows, "wait_for_process", lambda pid: True)
        monkeypatch.setattr(os, "_exit", lambda code: ended.append(code))

        isolated._leave_with_windows(12_345)

        assert ended == [0]


@pytest.mark.skipif(os.name != "nt", reason="the job object is the Windows mechanism")
class TestWorkerJob:
    """The job the workers of a converter are in. It lets a process of its own leave it when that process asks — the guard
    of a LibreOffice conversion, which must outlive a server killed outright — and the limits it is made for come first."""

    @staticmethod
    def _kernel(refuse_breakaway: bool):
        from opendockit import _windows

        class Kernel:
            """Records the limits each `SetInformationJobObject` is asked for, and refuses those that let processes go."""

            def __init__(self):
                self.asked: list[tuple[int, int]] = []

            def CreateJobObjectW(self, attributes, name):
                return 77

            def SetInformationJobObject(self, job, kind, information, size):
                limits = information._obj   # the structure `ctypes.byref` was given
                flags = limits.BasicLimitInformation.LimitFlags
                self.asked.append((flags, limits.ProcessMemoryLimit))
                return not (refuse_breakaway and flags & _windows._JOB_OBJECT_LIMIT_BREAKAWAY_OK)

            def CloseHandle(self, handle):
                raise AssertionError("a job that was made is not closed")

        return Kernel()

    def test_the_workers_job_lets_a_process_go_and_keeps_its_limits(self, monkeypatch):
        from opendockit import _windows, isolated

        kernel = self._kernel(refuse_breakaway=False)
        monkeypatch.setattr(_windows, "_kernel32", lambda: kernel)

        assert isolated._new_job(1024)[1] == 77
        (flags, limit), = kernel.asked
        assert flags & _windows._JOB_OBJECT_LIMIT_BREAKAWAY_OK
        assert flags & _windows._JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE and flags & _windows._JOB_OBJECT_LIMIT_PROCESS_MEMORY
        assert limit == 1024

    def test_the_memory_limit_stays_where_a_job_may_not_let_processes_go(self, monkeypatch):
        """Asked together, a refusal of the one would have cost the others: no job, and so no memory limit, for the sake of
        a folder that a server killed outright leaves behind."""
        from opendockit import _windows, isolated

        kernel = self._kernel(refuse_breakaway=True)
        monkeypatch.setattr(_windows, "_kernel32", lambda: kernel)

        assert isolated._new_job(1024)[1] == 77
        flags, limit = kernel.asked[-1]
        assert not flags & _windows._JOB_OBJECT_LIMIT_BREAKAWAY_OK
        assert flags & _windows._JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE and flags & _windows._JOB_OBJECT_LIMIT_PROCESS_MEMORY
        assert limit == 1024

    def test_the_job_libreoffice_is_put_into_lets_no_process_go(self, monkeypatch):
        from opendockit import _windows

        kernel = self._kernel(refuse_breakaway=False)
        monkeypatch.setattr(_windows, "_kernel32", lambda: kernel)

        assert _windows.job_for_children() == 77
        (flags, _), = kernel.asked
        assert not flags & _windows._JOB_OBJECT_LIMIT_BREAKAWAY_OK


class TestIsolatedConverter:
    def test_result_is_the_same_as_converting_in_the_server_process(self):
        async def scenario():
            async with IsolatedConverter() as converter:
                return await converter.convert(_SMALL_TEXT, "a.txt")

        result = asyncio.run(scenario())

        assert result.text == convert(_SMALL_TEXT, "a.txt").text

    def test_ordinary_conversion_failure_comes_back_as_the_same_error(self):
        async def scenario():
            async with IsolatedConverter() as converter:
                await converter.convert(b"", "a.txt")

        with pytest.raises(CorruptedDocumentError, match="The file is empty"):
            asyncio.run(scenario())

    def test_oversized_or_empty_input_is_refused_before_a_worker_starts(self):
        """An upload over `max_file_bytes` was pickled into a worker (copied through a pipe and again there) only to be
        refused by the first check of `convert`. It is refused in the server process with the same error; so is an empty file."""
        submitted = []

        async def scenario(data):
            async with IsolatedConverter() as converter:
                for pool in converter._pools:
                    original = pool.submit
                    pool.submit = lambda *args, _original=original, **kwargs: submitted.append(args) or _original(*args, **kwargs)
                await converter.convert(data, "a.txt", ConvertOptions(max_file_bytes=1024))

        with pytest.raises(DocumentTooLargeError, match=r"^The file is too large \(maximum 1KB\)\.$"):
            asyncio.run(scenario(b"a" * 4096))
        with pytest.raises(CorruptedDocumentError, match="^The file is empty.$"):
            asyncio.run(scenario(b""))
        assert submitted == []

    def test_wrong_argument_is_a_type_error_before_reaching_a_worker(self):
        async def scenario():
            async with IsolatedConverter() as converter:
                await converter.convert("a.txt")

        with pytest.raises(TypeError, match="convert_file"):
            asyncio.run(scenario())

    def test_time_limit_kills_that_worker_and_the_next_file_converts(self, fresh_worker):
        """`asyncio.wait_for` alone only stopped the waiting; the worker kept running (docs/server.md). The time limit and
        the bound on the next file are one second on top of what a worker takes to start here, which the time limit counts:
        the next file needs a fresh worker too, and on Windows that start alone is about a second."""
        limit = 1.0 + fresh_worker

        async def scenario():
            async with IsolatedConverter(timeout=limit) as converter:
                task = asyncio.create_task(converter.convert(_SLOW_CSV, "a.csv", _NO_LIMIT))
                pids = await _wait_for_worker(converter)
                with pytest.raises(DocumentTooLargeError) as caught:
                    await task
                await asyncio.sleep(0.1)
                started = time.perf_counter()
                result = await converter.convert(_SMALL_TEXT, "a.txt")
                return caught.value, pids, result, time.perf_counter() - started

        error, pids, result, elapsed = asyncio.run(scenario())

        assert str(error) == TOO_COMPLEX_MESSAGE
        assert not any(_is_alive(pid) for pid in pids)
        assert "둘째 문단" in result.text
        assert elapsed < limit

    def test_worker_that_dies_ends_only_that_file(self):
        """When memory runs short a C extension kills the whole process instead of raising. The server reports only that file as
        failed and accepts the next one."""
        async def scenario():
            async with IsolatedConverter() as converter:
                task = asyncio.create_task(converter.convert(_SLOW_CSV, "a.csv", _NO_LIMIT))
                for pid in await _wait_for_worker(converter):
                    _hard_kill(pid)
                with pytest.raises(DocumentTooLargeError):
                    await task
                return await converter.convert(_SMALL_TEXT, "a.txt")

        result = asyncio.run(scenario())

        assert "둘째 문단" in result.text

    def test_worker_that_dies_before_it_reads_its_file_does_not_hang_the_close(self):
        """A worker killed while its file is still on the way left `aclose()` waiting for ever.

        The file travels to the worker on a queue whose feeder thread writes it into a pipe. A worker that dies before
        draining that pipe leaves the feeder blocked in a write that closing the handles does not cancel on Windows, and the
        pool's manager thread joins that feeder while it breaks the pool — so the pool never finished breaking and the close
        never returned. Seen on Windows, where a spawned worker took 0.66 s to be ready and a large file was still in flight;
        the queue's join is cancelled when the pool is built.
        """
        async def scenario():
            async with IsolatedConverter() as converter:
                task = asyncio.create_task(converter.convert(_SLOW_CSV, "a.csv", _NO_LIMIT))
                for pid in await _wait_for_worker(converter):   # as soon as it exists: before it has read the file
                    _hard_kill(pid)
                with pytest.raises(DocumentTooLargeError):
                    await task
                return await converter.convert(_SMALL_TEXT, "a.txt")

        result = asyncio.run(asyncio.wait_for(scenario(), 60))

        assert "둘째 문단" in result.text

    def test_cancelled_request_stops_its_worker(self, fresh_worker):
        """If the worker kept running after the request was dropped, the next file queued up behind it. Bounded at one
        second on top of a worker's start, which the next file pays for as well."""
        async def scenario():
            async with IsolatedConverter() as converter:
                task = asyncio.create_task(converter.convert(_SLOW_CSV, "a.csv", _NO_LIMIT))
                pids = await _wait_for_worker(converter)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                await asyncio.sleep(0.1)
                started = time.perf_counter()
                await converter.convert(_SMALL_TEXT, "a.txt")
                return pids, time.perf_counter() - started

        pids, elapsed = asyncio.run(scenario())

        assert not any(_is_alive(pid) for pid in pids)
        assert elapsed < 1.0 + fresh_worker

    def test_each_file_gets_a_fresh_worker(self):
        """Each file gets a new worker so that memory grown by a large document does not linger in the worker."""
        async def scenario():
            async with IsolatedConverter() as converter:
                first = asyncio.create_task(converter.convert(_SLOW_CSV, "a.csv", _NO_LIMIT))
                first_pids = await _wait_for_worker(converter)
                await first
                second = asyncio.create_task(converter.convert(_SLOW_CSV, "a.csv", _NO_LIMIT))
                await asyncio.sleep(0.2)
                second_pids = _worker_pids(converter)
                await second
                return first_pids, second_pids

        first_pids, second_pids = asyncio.run(scenario())

        assert second_pids
        assert not set(first_pids) & set(second_pids)

    def test_stopping_workers_waits_for_the_pool_manager_thread(self):
        """Stopping with `shutdown(wait=False)` set `_processes` to None while the manager thread was replacing a finished worker,
        and that thread died with a TypeError (a traceback in the server log, 3 times per run of the 15 tests)."""
        async def scenario():
            converter = IsolatedConverter()
            await converter.convert(_SMALL_TEXT, "a.txt")
            manager = converter._pools[0]._executor_manager_thread
            await converter.aclose()
            return manager

        manager = asyncio.run(scenario())

        assert not manager.is_alive()

    @pytest.mark.skipif(os.name != "posix", reason="the result queue has a write lock only on POSIX")
    def test_stopping_does_not_wait_for_a_worker_blocked_on_the_result_queue(self):
        """A worker killed between writing its result and releasing the result queue's write lock leaves that lock held. A
        replacement worker the first kill missed (the manager thread starts one whenever a worker exits) then blocks on the
        lock while announcing its exit, and `aclose()` waited for it forever — seen as a hung test run in a Linux container
        under load. The lock is taken here to stand for the killed worker, and the first kill is made to miss the worker.

        Windows cannot reach this: `multiprocessing` gives the result queue no write lock there, because a write that fits
        in the pipe buffer is atomic."""
        async def scenario():
            converter = IsolatedConverter()
            await converter.convert(_SMALL_TEXT, "a.txt")
            pool = converter._pools[0]
            await asyncio.sleep(0.3)  # the replacement worker is up and waiting for a call
            manager = pool._executor_manager_thread
            pool._result_queue._wlock.acquire()
            for process in pool._processes.values():
                kill, calls = process.kill, []
                process.kill = lambda kill=kill, calls=calls: (calls.append(1), kill() if len(calls) > 1 else None)[1]
            started = time.perf_counter()
            await asyncio.wait_for(converter.aclose(), 20)
            return time.perf_counter() - started, manager

        elapsed, manager = asyncio.run(scenario())

        assert elapsed < 10 and not manager.is_alive()

    @pytest.mark.skipif(os.name != "posix", reason="the fork server and the pid watch are the POSIX mechanism")
    def test_worker_does_not_outlive_a_server_that_was_killed(self, tmp_path):
        """A server process converts one file and is then killed outright (SIGKILL: no `finally`, no `aclose`) while its worker
        idles. The idle worker waited on its queue for ever, and it holds the pipes that keep multiprocessing's fork server
        and resource tracker alive: three processes stayed behind for every server that died. The worker now watches for
        its server and leaves, and the other two follow."""
        import subprocess

        script = ("import asyncio, os, signal\n"
                  "import multiprocessing.forkserver as forkserver\n"
                  "from opendockit import IsolatedConverter\n"
                  "async def main():\n"
                  "    converter = IsolatedConverter(workers=1)\n"
                  "    await converter.convert(b'hello', 'a.txt')\n"
                  "    print(forkserver._forkserver._forkserver_pid, flush=True)\n"
                  "    await asyncio.sleep(0.5)\n"
                  "    os.kill(os.getpid(), signal.SIGKILL)\n"
                  "if __name__ == '__main__':\n"
                  "    asyncio.run(main())\n")
        output = tmp_path / "pid.txt"   # a file, not a pipe: the orphans would hold a pipe open and the test would hang on it
        with output.open("w") as stdout:
            subprocess.run([sys.executable, "-c", script], stdout=stdout, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, check=False)
        helper = int(output.read_text().split()[0])

        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                os.kill(helper, 0)
            except ProcessLookupError:
                return
            time.sleep(0.2)
        os.kill(helper, signal.SIGKILL)   # do not leave it behind when the test fails
        pytest.fail("the fork server of a killed server process was still running after 15 seconds")

    @pytest.mark.skipif(os.name != "nt", reason="the job object is the Windows mechanism")
    def test_worker_does_not_outlive_a_server_that_was_killed_windows(self, tmp_path):
        """The same promise as above, kept by the job object instead of a pid watch.

        Windows has no fork server, and `os.kill(pid, 0)` cannot be used to ask whether the server is still there, so the
        worker is put into a job the server holds the only handle to. A server killed outright closes that handle by dying,
        and the kernel ends the idle worker with it — no thread of ours has to notice.
        """
        import subprocess

        script = ("import asyncio, os, signal\n"
                  "from opendockit import IsolatedConverter\n"
                  "async def main():\n"
                  "    converter = IsolatedConverter(workers=1)\n"
                  "    await converter.convert(b'hello', 'a.txt')\n"
                  "    pids = []\n"
                  "    for _ in range(500):\n"   # `max_tasks_per_child=1`: wait for the worker that idles on the next file
                  "        pids = [pid for pool in converter._pools for pid in (pool._processes or {})]\n"
                  "        if pids:\n"
                  "            break\n"
                  "        await asyncio.sleep(0.01)\n"
                  "    print(pids[0], flush=True)\n"
                  "    await asyncio.sleep(0.5)\n"
                  "    os.kill(os.getpid(), signal.SIGTERM)\n"   # TerminateProcess: no `finally`, no `aclose`
                  "if __name__ == '__main__':\n"
                  "    asyncio.run(main())\n")
        output = tmp_path / "pid.txt"   # a file, not a pipe: the orphan would hold a pipe open and the test would hang on it
        with output.open("w") as stdout:
            subprocess.run([sys.executable, "-c", script], stdout=stdout, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, check=False)
        worker = int(output.read_text().split()[0])

        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if not _is_alive(worker):
                return
            time.sleep(0.2)
        _hard_kill(worker)   # do not leave it behind when the test fails
        pytest.fail("the worker of a killed server process was still running after 15 seconds")

    @pytest.mark.skipif(os.name != "nt", reason="a console window is Windows'")
    def test_a_server_without_a_console_starts_its_workers_without_a_window(self, tmp_path):
        """A server without a console (started with DETACHED_PROCESS by the program that runs it) gave every worker a console
        of its own, and with it a window on the user's desktop: one for every file, since every file has a worker of its
        own. The workers of such a server are started with CREATE_NO_WINDOW and get a console without a window. A
        server with a console is not asked: its workers share it, as before. The probe runs in the converter's own pool,
        so it is a worker as the converter starts it: with its job and its watch on the server."""
        # The probe is a module of its own: a worker does not run the main module of its program, and finds the probe by its
        # name on the program's path (`isolated._popen_without_the_main`)
        (tmp_path / "console_probe.py").write_text(CONSOLE_PROBE, encoding="utf-8")
        script = tmp_path / "server.py"
        script.write_text((
            "import asyncio, json, sys\n"
            "from console_probe import console_state\n"
            "from opendockit import IsolatedConverter\n"
            "async def main(report):\n"
            "    async with IsolatedConverter(workers=1) as converter:\n"
            "        text = (await converter.convert('첫 줄'.encode(), 'a.txt')).text\n"
            "        workers = [await asyncio.wrap_future(converter._pools[0].submit(console_state)) for _ in range(2)]\n"
            "    with open(report, 'w', encoding='utf-8') as stream:\n"
            "        json.dump({'server': console_state(), 'text': text, 'workers': workers}, stream)\n"
            "if __name__ == '__main__':\n"
            "    asyncio.run(main(sys.argv[1]))\n"), encoding="utf-8")
        report = tmp_path / "report.json"

        ran = run_without_a_console([str(script), str(report)], timeout=120)

        assert ran.returncode == 0, "the server script failed"
        assert json.loads(report.read_text(encoding="utf-8")) == {
            "server": {"console": False, "window": False}, "text": "첫 줄",
            "workers": [{"console": True, "window": False}, {"console": True, "window": False}]}

    def test_closed_converter_refuses_new_files(self):
        async def scenario():
            converter = IsolatedConverter()
            await converter.aclose()
            await converter.convert(_SMALL_TEXT, "a.txt")

        with pytest.raises(RuntimeError, match="closed"):
            asyncio.run(scenario())

    @pytest.mark.parametrize(("field", "value"), [("workers", 0), ("workers", 1.5), ("memory_limit", 0), ("timeout", 0),
                                                  ("timeout", float("nan")), ("timeout", True)])
    def test_meaningless_limits_are_rejected(self, field, value):
        with pytest.raises(ValueError, match=field):
            IsolatedConverter(**{field: value})

    @pytest.mark.skipif(sys.platform not in ("linux", "win32", "darwin"),
                        reason="a memory limit is enforced by RLIMIT_AS on Linux, a job object on Windows and a watch on macOS")
    def test_memory_limit_ends_that_file_only(self):
        """When a worker uses more memory than the limit, only that file ends as "too large or too complex"."""
        async def scenario():
            async with IsolatedConverter(memory_limit=64 * 1024**2) as converter:
                with pytest.raises(DocumentTooLargeError):
                    await converter.convert(_SLOW_CSV, "a.csv", _NO_LIMIT)
            async with IsolatedConverter() as converter:
                return await converter.convert(_SMALL_TEXT, "a.txt")

        result = asyncio.run(scenario())

        assert "둘째 문단" in result.text


class TestWorkerThatDiedWhileIdle:
    """A worker ended from outside while it waited for a file (the out-of-memory killer, an operator) failed the next
    file as too large or too complex, though nothing had looked at it; the file after that one was converted."""

    @staticmethod
    async def _end_idle_workers(converter: IsolatedConverter) -> None:
        """End the waiting worker of every pool (each has converted a file). The one that converted it is on its way out, and
        ended then it is replaced as ever and breaks nothing: whichever worker is there is ended until the pool is broken."""
        for pool in converter._pools:
            for _ in range(1000):
                if pool._broken:
                    break
                for pid in list(pool._processes or ()):
                    with suppress(ProcessLookupError, PermissionError):   # gone already (Windows: on its way out)
                        _hard_kill(pid)
                await asyncio.sleep(0.01)
            assert pool._broken, "the pool did not notice that its worker was gone"

    @pytest.mark.parametrize("workers", [1, 2])
    def test_the_next_file_is_converted(self, workers):
        async def scenario():
            async with IsolatedConverter(workers=workers) as converter:
                await asyncio.gather(*(converter.convert(_SMALL_TEXT, "a.txt") for _ in range(workers)))
                await self._end_idle_workers(converter)
                # Every slot once, and once more on the workers that took the place of the dead ones
                return [await asyncio.gather(*(converter.convert(_SMALL_TEXT, "a.txt") for _ in range(workers)))
                        for _ in range(2)]

        for results in asyncio.run(scenario()):
            assert ["둘째 문단" in result.text for result in results] == [True] * workers

    def test_a_file_whose_worker_dies_is_not_given_to_another(self, monkeypatch):
        """It may be what ended the worker: tried again, a file that takes a worker down would take two."""
        given = []
        hand_over = IsolatedConverter._hand_over

        async def scenario():
            async with IsolatedConverter() as converter:
                replaced = []
                replace = converter._replace
                monkeypatch.setattr(converter, "_replace", lambda slot: (replaced.append(slot), replace(slot)))
                task = asyncio.ensure_future(converter.convert(_SLOW_CSV, "a.csv", _NO_LIMIT))
                for pid in await _wait_for_worker(converter):
                    _hard_kill(pid)
                with pytest.raises(DocumentTooLargeError):
                    await task
                return replaced

        monkeypatch.setattr(IsolatedConverter, "_hand_over",
                            lambda self, *args: (given.append(args[0]), hand_over(self, *args))[1])
        assert asyncio.run(scenario()) == [0]   # the dead pool, replaced for the next file
        assert given == [0]

    def test_a_converter_closed_meanwhile_still_refuses(self):
        async def scenario():
            converter = IsolatedConverter()
            await converter.convert(_SMALL_TEXT, "a.txt")
            await self._end_idle_workers(converter)
            await converter.aclose()
            await converter.convert(_SMALL_TEXT, "a.txt")

        with pytest.raises(RuntimeError, match="closed"):
            asyncio.run(scenario())


class TestConvertIsolated:
    """`convert_isolated` and `convert_file_isolated`: the isolated conversion for a program without an event loop."""

    def test_result_is_the_same_as_converting_in_this_process(self, tmp_path):
        path = tmp_path / "rows.csv"
        path.write_bytes("이름,값\n가,1\n".encode())

        assert convert_isolated(_SMALL_TEXT, "a.txt").text == convert(_SMALL_TEXT, "a.txt").text
        assert convert_file_isolated(path).text == convert_file(path).text  # the name says CSV, as for `convert_file`

    def test_ordinary_failure_is_the_same_error(self):
        with pytest.raises(CorruptedDocumentError, match="The file is empty"):
            convert_isolated(b"", "a.txt")

    def test_time_limit_ends_the_worker_with_the_same_error(self, fresh_worker):
        limit = 1.0 + fresh_worker
        started = time.perf_counter()

        with pytest.raises(DocumentTooLargeError) as caught:
            convert_isolated(_SLOW_CSV, "a.csv", _NO_LIMIT, timeout=limit)

        assert str(caught.value) == TOO_COMPLEX_MESSAGE
        assert time.perf_counter() - started < limit + 5  # the limit and the stop of the worker, not the whole conversion

    def test_a_file_over_the_size_limit_is_refused_before_a_worker_starts(self, tmp_path, monkeypatch):
        path = tmp_path / "big.txt"
        path.write_bytes(b"a" * 4096)
        monkeypatch.setattr(isolated, "IsolatedConverter", lambda **_: pytest.fail("no worker may start"))

        with pytest.raises(DocumentTooLargeError, match=r"^The file is too large \(maximum 1KB\)\.$"):
            convert_file_isolated(path, ConvertOptions(max_file_bytes=1024))

    def test_in_a_running_event_loop_it_refuses_rather_than_blocking_it(self, monkeypatch):
        monkeypatch.setattr(isolated, "IsolatedConverter", lambda **_: pytest.fail("no worker may start"))

        async def scenario():
            convert_isolated(_SMALL_TEXT, "a.txt")

        with pytest.raises(RuntimeError, match="await IsolatedConverter.convert"):
            asyncio.run(scenario())

    def test_calls_from_several_threads_at_once_each_convert_their_file(self):
        from concurrent.futures import ThreadPoolExecutor

        texts = [f"문서 {number} 본문입니다.\n".encode() for number in range(6)]
        with ThreadPoolExecutor(max_workers=3) as threads:
            results = list(threads.map(lambda data: convert_isolated(data, "a.txt").text, texts))

        assert results == [convert(data, "a.txt").text for data in texts]


@pytest.mark.skipif(os.name != "posix", reason="the resource module is POSIX")
class TestMemoryWatchOnMacos:
    """macOS accepts no RLIMIT_AS: the worker watches the most memory it has held (`isolated._watch_memory`)."""

    def test_worker_on_macos_ends_once_it_has_held_more_than_the_limit(self, monkeypatch):
        held = iter([10, 20, 101])
        monkeypatch.setattr(isolated, "_most_memory_held", lambda: next(held))
        monkeypatch.setattr(isolated, "_MEMORY_WATCH_SECONDS", 0)
        monkeypatch.setattr(isolated.os, "_exit", lambda code: (_ for _ in ()).throw(SystemExit(code)))

        with pytest.raises(SystemExit) as ended:
            isolated._watch_memory(100)

        assert ended.value.code == 1

    @pytest.mark.skipif(sys.platform != "darwin", reason="proc_pid_rusage is macOS'")
    def test_memory_the_system_compressed_counts(self):
        """The largest physical footprint counts pages the system compressed, which the resident size leaves out."""
        import resource

        before = isolated._most_memory_held()
        held = bytearray(200 * 1024**2)
        held[::4096] = b"x" * len(held[::4096])

        assert isolated._most_memory_held() >= before
        assert isolated._most_memory_held() >= resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        assert isolated._most_memory_held() >= 200 * 1024**2
        del held

    def test_resident_size_is_the_measure_where_the_footprint_cannot_be_asked_for(self, monkeypatch):
        monkeypatch.setattr(isolated, "_libproc", lambda: None)
        monkeypatch.setattr(isolated.resource, "getrusage", lambda who: types.SimpleNamespace(ru_maxrss=1234))

        assert isolated._most_memory_held() == 1234

    def test_watch_starts_only_where_the_limit_is_refused_on_macos(self, monkeypatch):
        started = []
        monkeypatch.setattr(isolated.threading, "Thread", lambda **kwargs: types.SimpleNamespace(start=lambda: started.append(kwargs)))

        def refuse(*args):
            raise ValueError("not allowed")

        monkeypatch.setattr(isolated.resource, "setrlimit", refuse)
        for platform, expected in (("darwin", 1), ("linux", 0), ("freebsd14", 0)):
            started.clear()
            monkeypatch.setattr(isolated.sys, "platform", platform)
            isolated._limit_memory(100)
            assert len(started) == expected, platform
        monkeypatch.setattr(isolated.resource, "setrlimit", lambda *args: None)
        monkeypatch.setattr(isolated.sys, "platform", "darwin")
        started.clear()
        isolated._limit_memory(100)
        isolated._limit_memory(None)
        assert started == []


# A forkserver asked for a worker by a client that has connected and not yet sent its request: what a busy server process
# looks like to it. Prints whether the forkserver died meanwhile.
_FORKSERVER_PROBE = """
import sys
if sys.argv[1] == "patched":
    from gevent import monkey
    monkey.patch_all()
import os, socket, time
import multiprocessing.forkserver as forkserver

forkserver.ensure_running()
server = forkserver._forkserver
client = socket.socket(socket.AF_UNIX)
client.connect(server._forkserver_address)
deadline = time.monotonic() + float(sys.argv[2])
died = False
while not died and time.monotonic() < deadline:
    time.sleep(0.05)
    died = os.waitpid(server._forkserver_pid, os.WNOHANG)[0] != 0
print("died" if died else "alive", flush=True)
os._exit(0)
"""


@pytest.mark.skipif(os.name != "posix", reason="the forkserver is the POSIX start method")
class TestStartMethod:
    """gevent and eventlet make every socket non-blocking, the forkserver's listening socket too, and on macOS and the BSDs a
    socket accepted from it is non-blocking as well. The forkserver then read a request that had not arrived yet, got
    BlockingIOError and died: two Dify requests at once on macOS lost one conversion in 2 runs of 100 under load. There, and
    only there, workers are spawned."""

    @staticmethod
    def _run(script: str, *args: str) -> str:
        import subprocess

        finished = subprocess.run([sys.executable, "-B", "-c", script, *args], capture_output=True, text=True, timeout=60,
                                  check=True, stdin=subprocess.DEVNULL)
        return finished.stdout.split()[-1]

    @pytest.mark.parametrize("sockets", ["patched", "plain"])
    def test_why_the_forkserver_is_not_used_with_patched_sockets(self, sockets):
        """The reason itself, on this system: with gevent's sockets the forkserver dies on macOS and lives on Linux, and with
        plain sockets it lives everywhere. Should a Python read the request in a way that survives, this fails and says that
        spawning is no longer needed there."""
        pytest.importorskip("gevent")
        dies = sockets == "patched" and sys.platform != "linux"

        # Long enough for a loaded runner to reach the forkserver's accept; a forkserver that lives is waited on to the end.
        state = self._run(_FORKSERVER_PROBE, sockets, "15" if dies else "2")

        assert state == ("died" if dies else "alive")

    @pytest.mark.parametrize("sockets", ["patched", "plain"])
    def test_workers_are_spawned_where_patched_sockets_would_kill_the_forkserver(self, sockets):
        """With real gevent: spawn on macOS once its sockets are patched, the forkserver otherwise and always on Linux."""
        pytest.importorskip("gevent")
        script = ("import sys\n"
                  "if sys.argv[1] == 'patched':\n"
                  "    from gevent import monkey\n"
                  "    monkey.patch_all()\n"
                  "from opendockit import isolated\n"
                  "print(isolated._worker_context().get_start_method(), flush=True)\n")

        method = self._run(script, sockets)

        assert method == ("spawn" if sockets == "patched" and sys.platform != "linux" else "forkserver")

    @pytest.mark.parametrize(("platform", "blocking", "expected"), [
        ("darwin", False, "spawn"),
        ("freebsd14", False, "spawn"),
        ("darwin", True, "forkserver"),
        ("linux", False, "forkserver"),
    ])
    def test_the_choice_follows_the_socket_and_the_system(self, monkeypatch, platform, blocking, expected):
        """Asked of the socket, not of gevent: a library that keeps its sockets blocking leaves the forkserver in place, and on
        Linux no socket is made to ask."""
        import socket

        from opendockit import isolated

        made = []

        class Patched(socket.socket):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                made.append(self)
                os.set_blocking(self.fileno(), blocking)

        monkeypatch.setattr(socket, "socket", Patched)
        monkeypatch.setattr(sys, "platform", platform)

        method = isolated._worker_context().get_start_method()

        assert method == expected
        assert len(made) == (0 if platform == "linux" else 1)
        assert all(probe.fileno() == -1 for probe in made)   # closed again


_PRELOAD_SCRIPT = """
import json, multiprocessing, sys, threading
{imports}
from opendockit import isolated

if __name__ == "__main__":
    methods = multiprocessing.get_all_start_methods()
    context = isolated._worker_context()
    import multiprocessing.forkserver as forkserver
    print(json.dumps({{"preload": forkserver._forkserver._preload_modules if "forkserver" in methods else None,
                      "method": context.get_start_method(), "threads": threading.active_count()}}))
"""


class TestOwnServersPreloaded:
    """A worker runs the script its server was started from once more, and that script imports the server's module. With
    only the package preloaded into the forkserver, every worker of `opendockit-mcp` imported the MCP SDK again: 0.2 s for
    each file, where a worker of the library alone starts in a few ms. The package's own servers are preloaded with it
    when they are what runs (`isolated._own_servers_running`)."""

    @staticmethod
    def _state(imports: str) -> dict:
        import subprocess

        finished = subprocess.run([sys.executable, "-B", "-c", _PRELOAD_SCRIPT.format(imports=imports)], capture_output=True,
                                  text=True, timeout=120, check=True, stdin=subprocess.DEVNULL)
        return json.loads(finished.stdout.strip().splitlines()[-1])

    @pytest.mark.parametrize("module", ["opendockit.mcp_server", "opendockit.open_webui"])
    def test_a_server_of_the_package_that_was_imported_is_preloaded_and_starts_no_thread(self, module):
        """Preloaded, the module is imported by the forkserver, which forks every worker: an import that left a thread
        running there would be a lock a worker can wait on for ever. Without its extra the module imports all the same
        (the command says what to install), so this holds in every install."""
        state = self._state(f"import {module}")

        assert state["threads"] == 1
        if state["method"] == "forkserver":
            assert state["preload"] == ["opendockit", "opendockit.extractors.all", module]

    def test_a_program_that_imported_no_server_preloads_the_package_alone(self):
        state = self._state("import opendockit")

        if state["method"] == "forkserver":
            assert state["preload"] == ["opendockit", "opendockit.extractors.all"]

    def test_a_server_run_as_the_main_module_is_named(self, monkeypatch):
        """`python -m opendockit.mcp_server`: the module is `__main__` there and not under its own name."""
        main = types.ModuleType("__main__")
        main.__spec__ = types.SimpleNamespace(name="opendockit.open_webui")
        monkeypatch.setitem(sys.modules, "__main__", main)
        monkeypatch.delitem(sys.modules, "opendockit.open_webui", raising=False)
        monkeypatch.delitem(sys.modules, "opendockit.mcp_server", raising=False)

        assert isolated._own_servers_running() == ["opendockit.open_webui"]

    def test_the_main_module_of_another_program_is_not_preloaded(self, monkeypatch):
        """What another program starts when it is imported (a thread, a client) would be forked with every worker."""
        main = types.ModuleType("__main__")
        main.__spec__ = types.SimpleNamespace(name="host.app")
        monkeypatch.setitem(sys.modules, "__main__", main)
        monkeypatch.delitem(sys.modules, "opendockit.open_webui", raising=False)
        monkeypatch.delitem(sys.modules, "opendockit.mcp_server", raising=False)

        assert isolated._own_servers_running() == []



# A host program: its main module imports a module of its own (`host_marker`, which notes the process that imported it),
# defines a ConvertOptions of its own, and converts three files through the worker processes.
_HOST_MARKER = """
import os
with open(os.environ["HOST_MARKER_LOG"], "a", encoding="utf-8") as log:
    log.write(f"{os.getpid()}\\n")
"""

_HOST_MAIN = """
import asyncio, dataclasses, enum, json, os, sys
import host_marker
from opendockit import ConvertOptions, IsolatedConverter, isolated


@dataclasses.dataclass(frozen=True)
class HostOptions(ConvertOptions):
    pass


class Limit(enum.IntEnum):
    SMALL = 100


class Name(str):
    pass


async def run():
    if os.environ.get("HOST_SPAWN"):
        isolated._forkserver_can_die = lambda: True   # what gevent on macOS makes it: every worker spawned
    # Values of classes only this module defines: the options, a limit, the name
    asked = [("a.txt", HostOptions(max_chars=100)), ("a.txt", ConvertOptions(max_chars=Limit.SMALL)), (Name("a.txt"), None)]
    async with IsolatedConverter(workers=1) as converter:
        texts = [(await converter.convert(f"file {index}".encode(), name, options)).text
                 for index, (name, options) in enumerate(asked)]
        return texts, isolated._worker_context().get_start_method()


if __name__ == "__main__":
    texts, method = asyncio.run(run())
    print(json.dumps({"texts": texts, "method": method, "pid": os.getpid()}))
"""


class TestTheHostsMainModuleStaysWithTheHost:
    """A worker needs the package and the file, never the program that asked for it. Started as multiprocessing starts a
    process, every worker ran the main module of its host once more: under `langflow run`, the script Langflow's Docker
    image starts, each worker imported Langflow before the worker's memory limit was set, and 8 sample files took 10.65 s
    where they take 0.31 s. The workers are prepared without the main module (`_popen_without_the_main`)."""

    @staticmethod
    def _host(tmp_path, *, as_module: bool, spawn: bool) -> tuple[dict, list[str]]:
        import subprocess

        (tmp_path / "host_marker.py").write_text(_HOST_MARKER, encoding="utf-8")
        (tmp_path / "hostapp.py").write_text(_HOST_MAIN, encoding="utf-8")
        log = tmp_path / "imports.log"
        env = {**os.environ, "HOST_MARKER_LOG": str(log), "PYTHONPATH": os.pathsep.join([str(tmp_path), *sys.path])}
        env.pop("HOST_SPAWN", None)
        if spawn:
            env["HOST_SPAWN"] = "1"
        command = [sys.executable, "-B", *(["-m", "hostapp"] if as_module else [str(tmp_path / "hostapp.py")])]
        finished = subprocess.run(command, capture_output=True, text=True, timeout=180, cwd=tmp_path, env=env,
                                  stdin=subprocess.DEVNULL)
        assert finished.returncode == 0, finished.stderr[-3000:]
        return json.loads(finished.stdout.strip().splitlines()[-1]), log.read_text(encoding="utf-8").split()

    @pytest.mark.parametrize("as_module", [False, True], ids=["script", "module"])
    @pytest.mark.parametrize("spawn", [False, True], ids=["default", "spawned"])
    def test_a_worker_does_not_run_the_host_s_main_module(self, tmp_path, as_module, spawn):
        result, importers = self._host(tmp_path, as_module=as_module, spawn=spawn)

        assert result["texts"] == ["file 0", "file 1", "file 2"]
        if spawn:
            assert result["method"] == "spawn"
        assert importers == [str(result["pid"])]

    def test_values_of_classes_the_host_s_main_module_defines(self):
        """The worker cannot find a class of a main module it does not run: a `str` subclass as the name, an `IntEnum` as a
        limit and a subclass of `ConvertOptions` killed it, and the file was reported too large. They go as plain values;
        what is plain already goes as it is."""
        import enum

        class Limit(enum.IntEnum):
            SMALL = 100

        class Name(str):
            pass

        options = ConvertOptions(max_chars=Limit.SMALL)
        name, plain = isolated._plain(Name("a.txt"), options)

        assert (type(name), name) == (str, "a.txt")
        assert type(plain) is ConvertOptions and type(plain.max_chars) is int and plain == ConvertOptions(max_chars=100)
        same = ConvertOptions(max_chars=100)
        assert isolated._plain("a.txt", same)[1] is same

    def test_every_python_prepares_its_workers_without_the_main_module(self):
        """Where CPython's code is not shaped as expected the workers silently run the main module again: every Python
        the suite runs on must take the rebuilt one."""
        context = isolated._worker_context()

        assert type(context).__module__ == "opendockit.isolated", type(context)

    @pytest.mark.skipif(os.name != "nt", reason="the windowless workers of a server without a console are Windows'")
    def test_the_windowless_workers_are_prepared_without_the_main_module(self):
        popen = isolated._windowless_popen()

        assert isinstance(popen.__init__.__globals__["spawn"], isolated._SpawnWithoutTheMain)
        assert isinstance(popen.__init__.__globals__["_winapi"], isolated._WithoutAWindow)
