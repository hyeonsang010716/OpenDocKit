"""What the source distribution holds (pyproject.toml, `[tool.hatch.build.targets.sdist]`): the tests and every file of the
repository they read, so that the suite runs from the unpacked source. CI builds it and runs the suite there (the `build`
job); this checks, in every run of the suite, that each path it names is still there — a file the tests read that was
renamed dropped out of the source distribution with no error, and its tests failed only where a packager ran them."""
from pathlib import Path
import tomllib


_ROOT = Path(__file__).resolve().parent.parent


def _sdist() -> dict:
    return tomllib.loads((_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["hatch"]["build"]["targets"]["sdist"]


def test_every_path_the_source_distribution_includes_is_in_the_repository():
    missing = [path for path in _sdist()["include"] if not (_ROOT / path.lstrip("/")).exists()]

    assert missing == []


def test_the_scorecard_scripts_and_the_files_their_tests_read_are_included():
    include = set(_sdist()["include"])

    assert {"/tests", "/evals", "/benchmarks/fresh_truth.py", "/benchmarks/score_fresh.py",
            "/benchmarks/results/fresh-round.json", "/examples/run_examples.py", "/README.ko.md", "/README.zh-CN.md",
            "/.github/workflows/ci.yml"} <= include
