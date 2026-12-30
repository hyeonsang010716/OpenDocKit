"""The measurements of `tests/timing.py` and the second chances `tests/conftest.py` gives a timing test."""

import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

from tests import conftest, test_isolated, timing
from tests.timing import Fastest, fastest


class _Clock:
    """The clock of `tests/timing.py` replaced by readings given in advance, its garbage collection recorded among them."""

    def __init__(self, monkeypatch, readings: list[float]) -> None:
        self.readings = list(readings)
        self.events: list[str] = []
        monkeypatch.setattr(timing, "_clock", self._read)
        monkeypatch.setattr(timing, "_collect", lambda: self.events.append("collect"))
        monkeypatch.setattr(timing, "_freeze", lambda: self.events.append("freeze"))
        monkeypatch.setattr(timing, "_unfreeze", lambda: self.events.append("unfreeze"))

    def _read(self) -> float:
        self.events.append("clock")
        return self.readings.pop(0)


class TestFastestOfAFewRuns:
    def test_the_fastest_run_is_taken(self, monkeypatch):
        _Clock(monkeypatch, [0.0, 5.0, 10.0, 11.0, 20.0, 23.0])  # runs of 5, 1 and 3 seconds
        calls = []

        assert fastest(lambda: calls.append(1)) == 1.0
        assert len(calls) == 3

    def test_number_of_runs_can_be_given(self, monkeypatch):
        _Clock(monkeypatch, [0.0, 4.0, 10.0, 12.0])
        calls = []

        assert fastest(lambda: calls.append(1), runs=2) == 2.0
        assert len(calls) == 2

    def test_garbage_is_collected_before_each_timed_block_not_inside_it(self, monkeypatch):
        clock = _Clock(monkeypatch, [0.0, 1.0, 2.0, 3.0, 4.0, 5.0])

        fastest(lambda: None)

        assert clock.events == ["collect", "freeze", "clock", "clock", "unfreeze"] * 3

    def test_the_heap_before_each_timed_block_is_frozen_for_it(self):
        """Python 3.14 looks through a share of the old objects at every collection: a run that allocated enough paid for the
        heap of the whole test session. The heap is frozen for the block and thawed after it, after a failed run too."""
        import gc

        frozen: list[int] = []
        timer = Fastest(runs=2)
        with pytest.raises(AssertionError):
            for _ in timer:
                with timer:
                    frozen.append(gc.get_freeze_count())
                    if len(frozen) == 2:
                        raise AssertionError

        assert all(count > 0 for count in frozen) and gc.get_freeze_count() == 0

    def test_input_made_anew_for_every_run_is_not_timed(self, monkeypatch):
        _Clock(monkeypatch, [0.0, 2.0, 10.0, 13.0, 20.0, 22.0])
        made = []
        timer = Fastest()
        for _ in timer:
            made.append(object())  # between the readings: not part of any run
            with timer:
                pass

        assert timer.seconds == 2.0 and len(made) == 3

    def test_failed_run_is_not_a_measurement_and_the_failure_goes_on(self, monkeypatch):
        _Clock(monkeypatch, [0.0, 0.1])
        timer = Fastest()

        with pytest.raises(AssertionError):
            for _ in timer:
                with timer:
                    raise AssertionError

        assert timer.seconds == float("inf")

    def test_timer_never_entered_fails_any_bound(self):
        timer = Fastest()
        for _ in timer:
            pass

        assert not timer.seconds < 1e300

    def test_at_least_one_run(self):
        with pytest.raises(ValueError, match="at least 1"):
            Fastest(0)

    @pytest.mark.timing
    def test_real_clock_measures_the_work(self):
        assert 0 < fastest(lambda: sum(range(10_000))) < 1


_INNER_TESTS = '''
from pathlib import Path

import pytest


def _run(name):
    path = Path(__file__).with_name(name)
    count = int(path.read_text()) + 1 if path.exists() else 1
    path.write_text(str(count))
    return count


@pytest.mark.timing
def test_timing_stalled_once():
    assert _run("stalled") > 1


@pytest.mark.timing
def test_timing_slow_every_time():
    _run("slow")
    assert False


@pytest.mark.timing
class TestTimingClass:
    def test_in_a_timing_class(self):
        assert _run("class") > 1


@pytest.mark.timing
@pytest.mark.no_rerun
def test_timing_race_fails_once():
    assert _run("race") > 1


def test_untimed_fails_once():
    assert _run("untimed") > 1
'''


def _outcomes(output: str) -> dict[str, int]:
    """The counts of the last line of a pytest run ('2 failed, 2 passed, 13 warnings, 4 rerun in 1.04s'), warnings left out:
    a plugin's deprecation warnings vary with the Python version."""
    counts = re.findall(r"(\d+) (failed|passed|rerun|error|errors|skipped)\b", output.strip().splitlines()[-1])
    return {name: int(number) for number, name in counts}


class TestTimingTestsAreRunAgain:
    """A failed timing test runs twice more and passes when one run does; one marked `no_rerun` and any other test get no second
    chance (`conftest.py`)."""

    @staticmethod
    def _run(tmp_path, *options: str, tests: str = _INNER_TESTS, max_reruns: int = 10) -> tuple[str, dict[str, int]]:
        """Runs `tests` in a pytest of its own with this suite's `conftest.py` (reruns without the delay, at most `max_reruns`):
        the summary line's counts and how many times each counter file was run."""
        source = Path(conftest.__file__).read_text(encoding="utf-8")
        for line, value in (("TIMING_RERUN_DELAY = 1.0\n", "TIMING_RERUN_DELAY = 0\n"),
                            ("TIMING_MAX_RERUNS = 10\n", f"TIMING_MAX_RERUNS = {max_reruns}\n")):
            assert source.count(line) == 1
            source = source.replace(line, value)
        (tmp_path / "conftest.py").write_text(source, encoding="utf-8")
        (tmp_path / "pytest.ini").write_text("[pytest]\nmarkers =\n    timing: measures time\n    no_rerun: checks a race\n",
                                            encoding="utf-8")
        (tmp_path / "test_inner.py").write_text(tests, encoding="utf-8")
        environment = {key: value for key, value in os.environ.items() if not key.startswith("PYTEST_")}
        run = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-p", "no:xdist", "--strict-markers",
                              "-q", *options, "test_inner.py"], cwd=tmp_path, env=environment, capture_output=True, text=True,
                             timeout=120)
        assert run.returncode == 1, run.stdout + run.stderr
        runs = {path.name: int(path.read_text()) for path in tmp_path.iterdir() if path.suffix == "" and path.is_file()}
        return run.stdout, runs | {"outcomes": _outcomes(run.stdout)}

    def test_reruns_in_a_real_pytest_run(self, tmp_path):
        output, runs = self._run(tmp_path)

        assert runs == {"stalled": 2, "slow": 3, "class": 2, "race": 1, "untimed": 1,
                        "outcomes": {"failed": 3, "passed": 2, "rerun": 4}}, output
        # the failure of an attempt that was run again is printed, also when a later attempt passed
        assert "test_timing_stalled_once" in output.split("rerun test summary info")[1].split("short test summary info")[0]
        assert "assert 1 > 1" in output.split("rerun test summary info")[1], output

    def test_with_the_plugin_switched_off_every_test_runs_once(self, tmp_path):
        """`--strict-markers` refused the whole run when the marker was added without the plugin that defines it."""
        output, runs = self._run(tmp_path, "-p", "no:rerunfailures")

        assert runs == {"stalled": 1, "slow": 1, "class": 1, "race": 1, "untimed": 1, "outcomes": {"failed": 5}}, output

    def test_reruns_stop_at_the_limit_for_the_session(self, tmp_path):
        """Code that became slow fails many timing tests: past the limit they fail on their first run, so the step does not triple."""
        tests = _INNER_TESTS.split("@pytest.mark.timing", 1)[0] + "".join(
            f"\n\n@pytest.mark.timing\ndef test_slow_{index}():\n    _run('slow{index}')\n    assert False\n" for index in range(6))

        output, runs = self._run(tmp_path, tests=tests, max_reruns=3)

        assert runs["outcomes"] == {"failed": 6, "rerun": 3}, output
        assert sum(runs[f"slow{index}"] for index in range(6)) == 6 + 3


class TestATestThatStandsStill:
    """A job of CI ended at its time limit in the middle of the timing tests and nothing said which one it was in."""

    @pytest.mark.timing
    def test_its_stack_is_printed(self, pytestconfig, tmp_path):
        assert float(pytestconfig.getini("faulthandler_timeout")) == 300
        (tmp_path / "pytest.ini").write_text("[pytest]\nfaulthandler_timeout = 1\n", encoding="utf-8")
        (tmp_path / "test_inner.py").write_text("import time\n\n\ndef test_stands_still():\n    time.sleep(2)\n", encoding="utf-8")
        environment = {key: value for key, value in os.environ.items() if not key.startswith("PYTEST_")}

        run = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "test_inner.py"], cwd=tmp_path,
                             env=environment, capture_output=True, text=True, timeout=120)

        assert run.returncode == 0, run.stdout + run.stderr   # it goes on
        assert "in test_stands_still" in run.stderr, run.stderr


class TestWhatCIMeasures:
    """A pull request runs the timing tests on macOS under one Python; those of processes and threads run in every job."""

    _WORKFLOW = Path(__file__).parent.parent / ".github/workflows/ci.yml"

    def _selected(self, event: str, system: str, python: str) -> str:
        """The marker expression of the timing step, its condition read as GitHub reads it: `a && b || c`."""
        found = re.findall(r'-m "\$\{\{ (.+?) \}\}"', self._WORKFLOW.read_text(encoding="utf-8"))
        assert len(found) == 1
        expression = found[0].replace("&&", "and").replace("||", "or")
        for name, value in (("github.event_name", event), ("matrix.os", system), ("matrix.python", python)):
            assert name in expression
            expression = expression.replace(name, repr(value))
        return eval(expression, {"__builtins__": {}})

    @pytest.mark.parametrize("python", ["3.11", "3.12", "3.13", "3.14"])
    @pytest.mark.parametrize("system", ["ubuntu-latest", "macos-latest", "windows-latest"])
    def test_only_macos_on_a_pull_request_runs_fewer(self, system, python):
        fewer = system == "macos-latest" and python != "3.14"

        assert self._selected("pull_request", system, python) == ("timing and no_rerun" if fewer else "timing")
        assert self._selected("push", system, python) == "timing"

    def test_every_timing_test_of_the_workers_runs_in_each_job(self):
        """The marker decides what macOS runs, so a test of `IsolatedConverter` without it would be left out there."""
        assert {"timing", "no_rerun"} <= {mark.name for mark in test_isolated.pytestmark}


class TestFullSpeed:
    """`run_at_full_speed` of `tests/conftest.py`: the processes of a run ask Windows not to put them on the efficiency cores
    of a hybrid CPU, where the bounds in seconds of the timing tests do not hold."""

    @staticmethod
    def _throttling() -> tuple[int, int]:
        import ctypes
        from ctypes import wintypes

        class PowerThrottling(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.GetProcessInformation.restype = wintypes.BOOL
        kernel32.GetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        state = PowerThrottling(conftest.POWER_THROTTLING_VERSION, 0, 0)
        if not kernel32.GetProcessInformation(kernel32.GetCurrentProcess(), conftest.PROCESS_POWER_THROTTLING,
                                              ctypes.byref(state), ctypes.sizeof(state)):
            pytest.skip("this Windows does not say how a process is throttled")
        return state.ControlMask, state.StateMask

    @pytest.mark.skipif(sys.platform != "win32", reason="EcoQoS is Windows'")
    def test_this_run_is_out_of_ecoqos(self):
        control, state = self._throttling()

        assert control & conftest.EXECUTION_SPEED
        assert not state & conftest.EXECUTION_SPEED

    @pytest.mark.skipif(sys.platform != "win32", reason="EcoQoS is Windows'")
    def test_a_process_it_starts_is_left_to_windows(self):
        """Nothing is inherited: LibreOffice and the workers of `IsolatedConverter` are placed as they are for a user."""
        script = ("import sys; sys.path.insert(0, sys.argv[1])\n"
                  "from tests.test_timing import TestFullSpeed\n"
                  "print(TestFullSpeed._throttling())\n")
        done = subprocess.run([sys.executable, "-c", script, str(Path(__file__).parent.parent)], capture_output=True,
                              text=True, timeout=60, check=False)

        assert done.returncode == 0, done.stderr
        assert done.stdout.strip() == "(0, 0)"

    def test_nothing_is_done_outside_windows(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")

        assert conftest.run_at_full_speed() is False

    def test_a_windows_without_the_call_is_left_as_it_is(self, monkeypatch):
        import ctypes

        def no_kernel(*args, **kwargs):
            raise OSError("no kernel32")

        monkeypatch.setattr(sys, "platform", "win32")
        monkeypatch.setattr(ctypes, "WinDLL", no_kernel, raising=False)

        assert conftest.run_at_full_speed() is False
