"""Every test a decision row or a `Pinned by` comment names exists.

A decision row names the test that fails when the decision is undone, and the code site of a trade-off names it again
(AGENTS.md). A test renamed or moved to another file leaves the name pointing nowhere, and the next reader looking for
the reason of the code finds nothing; nothing failed when that happened (`odf.py` named a class in `test_odf.py` that
lives in `test_headings_in_boxes.py`). A name is `test_file.py`, `test_file.py::Name::name`, or `::name` after one of
those in the same reference, each name a class or a function defined in that file (Pinned by: this module).
"""

import ast
from functools import cache
from pathlib import Path
import re


_ROOT = Path(__file__).resolve().parent.parent
_TESTS = _ROOT / "tests"
# A file of the tests and the names after it, or a name after `::` that continues the file named before it
_REFERENCE = re.compile(r"(test_[a-z0-9_]+\.py)((?:::[A-Za-z_][A-Za-z_0-9]*)*)|(?<![A-Za-z_.])::([A-Za-z_][A-Za-z_0-9]*)")
# A test named without its file: a class or a function of the tests, and the names after it
_BARE = re.compile(r"(?<![\w.:])(Test[A-Za-z0-9_]*|test_[a-z0-9_]+)((?:::[A-Za-z_][A-Za-z_0-9]*)*)(?!\.py|\w)")
# What a `Pinned by` comment says, up to the parenthesis or the paragraph that ends it
_PINNED = re.compile(r"Pinned by:?(.*?)(?:\)|\n\s*\n|\"\"\"|$)", re.S)


@cache
def _names(file: str) -> frozenset[str] | None:
    """The classes and functions defined in a file of the tests, at any depth; None for a file that is not there."""
    path = _TESTS / file
    if not path.is_file():
        return None
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return frozenset(node.name for node in ast.walk(tree)
                     if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)))


@cache
def _all_names() -> frozenset[str]:
    return frozenset().union(*(_names(path.name) or () for path in _TESTS.glob("test_*.py")))


def _unresolved(text: str) -> list[str]:
    """The references of the text that name a file or a name that does not exist. A name given without its file must
    be defined in some file of the tests."""
    wrong = []
    current = None
    for match in _REFERENCE.finditer(text):
        file, path, continued = match.groups()
        if file:
            current = file
            names = _names(file)
            if names is None:
                wrong.append(file)
                continue
            wrong.extend(f"{file}::{part}" for part in path.split("::")[1:] if part not in names)
        elif current and _names(current) is not None and continued not in _names(current):
            wrong.append(f"{current}::{continued}")
    if "not in this repository" in text:  # a test run elsewhere (against a real vision model) is named, not checked
        return wrong
    for match in _BARE.finditer(text):
        parts = [match.group(1), *match.group(2).split("::")[1:]]
        if text.startswith("*", match.end()):  # `test_pptx_*`: the tests whose names start so
            if not any(name.startswith(parts[-1]) for name in _all_names()):
                wrong.append(f"{parts.pop()}*")
            else:
                parts.pop()
        wrong.extend(part for part in parts if part not in _all_names())
    return wrong


def _decision_references() -> dict[str, list[str]]:
    found = {}
    for path in sorted((_ROOT / "docs" / "decisions").glob("*.md")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            cells = line.split("|")
            if line.startswith("|") and len(cells) > 2 and (wrong := _unresolved(cells[-2])):
                found[f"docs/decisions/{path.name}:{number}"] = wrong
    return found


def _source_references() -> dict[str, list[str]]:
    found = {}
    for path in sorted((_ROOT / "src").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for match in _PINNED.finditer(text):
            # A comment carried over several lines: its marks are not part of the names
            said = re.sub(r"\n\s*#\s*", " ", match.group(1))
            if wrong := _unresolved(said):
                found[f"{path.relative_to(_ROOT).as_posix()}:{text.count(chr(10), 0, match.start()) + 1}"] = wrong
    return found


def test_every_test_a_decision_row_names_exists():
    assert _decision_references() == {}


def test_every_test_a_pinned_by_comment_names_exists():
    assert _source_references() == {}


def test_the_references_are_found():
    """The check reads what the rows and the comments say: a sample of each kind resolves, and a wrong one does not."""
    assert _unresolved("test_decision_pins.py::test_the_references_are_found") == []
    assert _unresolved("`test_decision_pins.py::test_every_test_a_decision_row_names_exists`, `::test_the_references_are_found`") == []
    assert _unresolved("test_decision_pins.py::NoSuchClass") == ["test_decision_pins.py::NoSuchClass"]
    assert _unresolved("test_no_such_file.py::TestA") == ["test_no_such_file.py"]
    assert _unresolved("test_decision_pins.py, ::no_such_test") == ["test_decision_pins.py::no_such_test"]
    assert _unresolved("same class, test_the_references_are_found") == []
    assert _unresolved("TestNoSuchClass::test_the_references_are_found") == ["TestNoSuchClass"]
    assert _unresolved("`test_the_references_*` in `test_decision_pins.py`") == []
    assert _unresolved("`test_no_such_prefix_*`") == ["test_no_such_prefix_*"]
    rows = sum(1 for path in (_ROOT / "docs" / "decisions").glob("*.md") for line in path.read_text(encoding="utf-8").splitlines()
               if line.startswith("|") and "test_" in line.split("|")[-2:][0])
    pins = sum(text.count("Pinned by") for text in (path.read_text(encoding="utf-8") for path in (_ROOT / "src").rglob("*.py")))
    assert rows > 500 and pins > 1000   # the check would pass on nothing if the paths or the format moved
