"""`opendockit._compat`: what differs between the supported versions of Python, made the same."""

import ast
import builtins
import math
import os
from pathlib import Path
import random
import sys

import pytest

from opendockit import _compat


SOURCE = Path(__file__).parent.parent / "src" / "opendockit"


def _same(a: object, b: object) -> bool:
    """Equal and of one type; for floats bit for bit, a NaN equal to a NaN and -0.0 not equal to 0.0."""
    if isinstance(a, float) and isinstance(b, float):
        return (math.isnan(a) and math.isnan(b)) or (a == b and math.copysign(1, a) == math.copysign(1, b))
    return type(a) is type(b) and a == b


class TestSum:
    @pytest.mark.parametrize(("numbers", "start", "total"), [
        ([0.1] * 10, 0, 1.0),                   # 0.9999999999999999 added one by one, as 3.11 adds them
        ([1e16, 1.0, -1e16], 0, 1.0),           # 0.0 one by one
        ([0.1, 0.2, 0.3], 0, 0.6),              # 0.6000000000000001 one by one
        ([1e308, 1e308, -1e308], 0, math.inf),  # the compensation is not added to a sum that overflowed
        ([-0.0, -0.0], -0.0, -0.0),             # the sign of a negative zero is kept
        ([0.5, 2, True, 0.25], 0, 3.75),        # ints among the floats are added as doubles
        ([1, 2, 3], 0, 6),                      # ints stay ints
        ([2 ** 70, 0.5], 0, 2.0 ** 70 + 0.5),   # an int past a C long is added as `+` adds it
    ])
    def test_floats_add_up_as_from_python_3_12_on_every_version(self, numbers, start, total):
        assert _same(_compat.sum_as_from_3_12(numbers, start), total)
        assert _same(_compat.sum(numbers, start), total)

    @pytest.mark.skipif(sys.version_info < (3, 12), reason="the reference is the built-in sum of Python 3.12 and later")
    def test_it_is_the_built_in_sum_of_3_12_and_3_13(self):
        """Measured against the built-in on random floats, ints and bools, the extremes among them; 3.14 adds an int among
        floats with the compensation too, so it is compared there on floats alone."""
        rng = random.Random(312)
        mixed = sys.version_info < (3, 14)

        def number() -> object:
            pick = rng.random()
            if pick < 0.6 or not mixed:
                return rng.choice([rng.uniform(-1e3, 1e3) * 10 ** rng.randint(-8, 8), rng.uniform(-1, 1), 0.1, -0.0, 1e16,
                                   -1e16, 1e308, math.inf, -math.inf, math.nan, 5e-324])
            return rng.choice([rng.randint(-10 ** 6, 10 ** 6), True, False, 2 ** 31, -2 ** 31 - 1, 2 ** 63, 10 ** 30])

        for _ in range(20_000):
            numbers = [number() for _ in range(rng.randint(0, 12))]
            start = rng.choice([0, 0.0, -0.0, 5, 1.5] + ([2 ** 63] if mixed else []))
            assert _same(_compat.sum_as_from_3_12(numbers, start), builtins.sum(numbers, start)), (numbers, start)

    @pytest.mark.skipif(sys.version_info >= (3, 14), reason="3.14 adds an int among floats with the compensation too")
    @pytest.mark.skipif(sys.version_info < (3, 12), reason="the reference is the built-in sum of Python 3.12 and later")
    def test_long_runs_of_ints_handed_to_the_built_in_end_where_3_12_leaves_them(self):
        """Ints are added by the built-in in runs; a run stops where a float comes or a step could leave the bounds 3.12
        keeps ints in, so what follows is added as 3.12 adds it. Lists that change kind at every place across the runs."""
        rng = random.Random(3_12)
        edges = [2 ** 31 - 1, 2 ** 31, -2 ** 31 - 1, 2 ** 62, 2 ** 63 - 1, -2 ** 63, 2 ** 63, sys.maxsize, 10 ** 30]
        kinds = {
            "int": lambda: rng.choice([rng.randint(-1000, 1000), rng.randint(-10 ** 12, 10 ** 12), rng.choice(edges), True]),
            "float": lambda: rng.choice([rng.uniform(-1e3, 1e3) * 10 ** rng.randint(-8, 8), 0.1, -0.0, 1e16, math.inf]),
        }
        for _ in range(1_000):
            length = rng.choice([255, 256, 257, 767, 768, 769, 2_000])
            change = rng.randint(0, length)
            first, then = rng.choice([("int", "int"), ("int", "float"), ("float", "int")])
            numbers = [kinds[first if index < change else then]() for index in range(length)]
            start = rng.choice([0, 5, 2 ** 62, sys.maxsize, 0.0, True])
            assert _same(_compat.sum_as_from_3_12(numbers, start), builtins.sum(numbers, start)), (first, then, change, start)

    def test_an_int_of_another_class_counts_by_its_value(self):
        """As 3.12 reads an int among floats in C: by its value, whatever its class makes of `float()` or comparisons."""
        class Loud(int):
            def __float__(self) -> float:
                return 100.0

            def __le__(self, other: object) -> bool:
                return False

        assert _same(_compat.sum_as_from_3_12([0.5, Loud(1)]), 1.5)

    @pytest.mark.skipif(sys.version_info < (3, 12), reason="on 3.11 it is the port")
    def test_from_3_12_it_is_the_built_in_itself(self):
        assert _compat.sum is builtins.sum

    def test_pdfplumber_snaps_rules_to_the_average_of_3_12(self):
        """pdfplumber averages the places of rules it snaps together with `sum`: ten at 0.1 meet at 0.1 on every Python, where
        3.11's own sum put them at 0.09999999999999999."""
        from pdfplumber.utils import geometry

        from opendockit.extractors import _pdf_pdfminer  # noqa: F401 - puts the sum of 3.12 in place on 3.11

        rules = [{"x0": 0.1, "x1": 0.1, "top": 0.0, "bottom": 10.0, "orientation": "v"} for _ in range(10)]
        assert {rule["x0"] for rule in geometry.snap_objects(rules, "x0", 1)} == {0.1}

    def test_what_is_not_a_number_is_added_as_the_built_in_adds_it(self):
        assert _compat.sum_as_from_3_12([[1], [2]], []) == [1, 2]
        assert _compat.sum_as_from_3_12([0.5, 1.5, complex(0, 1)]) == complex(2, 1)
        with pytest.raises(TypeError, match="can't sum strings"):
            _compat.sum_as_from_3_12(["a"], "")

    def test_every_module_that_adds_numbers_takes_sum_from_here(self):
        """A module that calls `sum` without the import would add floats one by one on 3.11 and give another text."""
        missing = []
        for path in sorted(SOURCE.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            calls = any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sum"
                        for node in ast.walk(tree))
            imported = any(isinstance(node, ast.ImportFrom) and node.module == "opendockit._compat"
                           and any(alias.name == "sum" for alias in node.names) for node in tree.body)
            if calls and not imported and path.name != "_compat.py":
                missing.append(path.relative_to(SOURCE).as_posix())
        assert not missing, f"call sum without `from opendockit._compat import sum`: {missing}"


class TestTheOldestPython:
    """The oldest Python allowed is 3.11.5: up to 3.11.4 the `re` module read a possessive quantifier or an atomic group
    otherwise than later releases (core.md)."""

    def test_possessive_patterns_match_as_from_3_11_5(self):
        from opendockit import detect
        from opendockit.extractors import csv_text

        # A number of JSON has digits after its point: up to 3.11.4 '-9.' was taken whole
        assert detect._JSON_TOKENS.match("-9.").group(0) == "-9"
        # The cells of a record stop at a quote that opens no cell: up to 3.11.4 the match ran past it to the line's end
        quoting = csv_text._Quoting(",", '"', False)
        assert quoting._fields.match('둘째 줄, 쉼표",10,"넘침, 내용\n').group(0) == '둘째 줄, 쉼표",10,'

    def test_the_oldest_python_is_the_same_in_every_place_it_is_named(self):
        root = Path(__file__).parent.parent
        for project in ("pyproject.toml", "packages/opendockit-mcp/pyproject.toml", "packages/opendockit-xlsx-core/pyproject.toml"):
            assert 'requires-python = ">=3.11.5"' in (root / project).read_text(encoding="utf-8"), project
        workflow = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        assert "uv sync --python 3.11.5 --resolution lowest-direct" in workflow
        assert sys.version_info >= (3, 11, 5)


class TestWhich:
    """`which` never gives a program of the current folder that PATH does not name (Windows): `shutil.which` looks there
    first by default, and also where PATH has an empty entry or is not set. Windows is simulated by the module's flag and
    a stand-in for `shutil.which`, on every system; `TestWhichOnWindows` asks the `shutil.which` of this Python."""

    @staticmethod
    def _program(folder, name="soffice.EXE"):
        program = folder / name
        program.write_bytes(b"")
        program.chmod(0o755)
        return str(program)

    @pytest.fixture(params=[False, True], ids=["by default", "NoDefaultCurrentDirectoryInExePath set"])
    def windows(self, request, monkeypatch, tmp_path):
        """Windows with one folder on PATH, where `shutil.which` finds the program in the current folder."""
        folder = tmp_path / "bin"
        folder.mkdir()
        monkeypatch.setattr(_compat, "_WINDOWS", True)
        monkeypatch.setenv("PATH", str(folder))
        monkeypatch.setenv("PATHEXT", ".EXE")
        if request.param:
            monkeypatch.setenv("NoDefaultCurrentDirectoryInExePath", "1")
        else:
            monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
        monkeypatch.setattr(_compat.shutil, "which", lambda name: os.path.join(os.curdir, name + ".EXE"))
        return folder

    def test_a_program_in_the_current_folder_is_passed_over_for_the_one_on_path(self, windows):
        on_path = self._program(windows)

        assert _compat.which("soffice") == on_path

    def test_nothing_is_found_where_the_program_is_only_in_the_current_folder(self, windows):
        """It was started as LibreOffice, for every .doc and .ppt, where Windows was not told otherwise: the default."""
        assert _compat.which("soffice") is None

    def test_a_program_found_for_an_empty_entry_of_path_is_passed_over(self, windows, monkeypatch):
        """A PATH that ends in `;` has an empty entry, which is the current folder to `shutil.which`: it gives the bare
        name of a program there, also where Windows was told not to look in the current folder."""
        monkeypatch.setenv("PATH", str(windows) + os.pathsep)
        monkeypatch.setattr(_compat.shutil, "which", lambda name: name + ".EXE")

        assert _compat.which("soffice") is None
        on_path = self._program(windows)
        assert _compat.which("soffice") == on_path

    @pytest.mark.parametrize("found", [os.path.join(os.curdir, "soffice.EXE"), os.path.join("C:\\bin", "soffice.EXE")],
                             ids=["the current folder", "the other folder of os.defpath"])
    def test_without_path_no_folder_is_searched(self, windows, monkeypatch, found):
        """Without PATH `shutil.which` searches `os.defpath`, on Windows `.;C:\\bin`: the current folder, and one any user
        of the machine can create."""
        self._program(windows)
        monkeypatch.delenv("PATH")
        monkeypatch.setattr(_compat.shutil, "which", lambda name: found)

        assert _compat.which("soffice") is None

    def test_what_shutil_found_in_a_folder_of_path_is_given_as_it_is(self, windows, monkeypatch):
        found = os.path.join(str(windows), "elsewhere", "soffice.COM")
        monkeypatch.setattr(_compat.shutil, "which", lambda name: found)

        assert _compat.which("soffice") == found

    def test_the_current_folder_is_searched_where_path_names_it(self, windows, monkeypatch, tmp_path):
        """PATH is the choice of whoever runs the process: a `.` in it is the current folder, asked for."""
        here = tmp_path / "here"
        here.mkdir()
        self._program(here)
        monkeypatch.chdir(here)
        monkeypatch.setenv("PATH", os.pathsep.join((str(windows), os.curdir)))

        assert _compat.which("soffice") == os.path.join(os.curdir, "soffice.EXE")

    def test_a_name_with_its_extension_is_tried_as_it_is(self, windows):
        self._program(windows, "soffice.EXE.EXE")
        named = self._program(windows, "soffice.EXE")

        assert _compat.which("soffice.EXE") == named

    def test_a_folder_named_as_the_program_is_passed_over_for_the_next_folder_of_path(self, windows, monkeypatch, tmp_path):
        (windows / "soffice.EXE").mkdir()
        later = tmp_path / "later"
        later.mkdir()
        monkeypatch.setenv("PATH", os.pathsep.join((str(windows), "", str(later))))
        program = self._program(later)

        assert _compat.which("soffice") == program

    def test_elsewhere_it_is_shutil_which(self, monkeypatch):
        monkeypatch.setattr(_compat, "_WINDOWS", False)
        monkeypatch.setattr(_compat.shutil, "which", lambda name: os.path.join(os.curdir, name))

        assert _compat.which("soffice") == os.path.join(os.curdir, "soffice")

    def test_the_flag_is_windows(self):
        assert _compat._WINDOWS is (sys.platform == "win32")


@pytest.mark.skipif(sys.platform != "win32", reason="only on Windows does `shutil.which` look in a folder PATH does not name")
class TestWhichOnWindows:
    """The same with the `shutil.which` of this Python and real files: a `soffice.exe` in the current folder, in each of the
    three situations in which `shutil.which` finds it there (measured with 3.11.15, 3.12.3 and 3.13.14)."""

    @pytest.fixture(params=["by default", "PATH ends in ;", "no PATH"])
    def situation(self, request, monkeypatch, tmp_path):
        """The current folder holds `soffice.exe` and `libreoffice.exe`; PATH names one other folder, which is returned."""
        here, on_path = tmp_path / "here", tmp_path / "on path"
        here.mkdir()
        on_path.mkdir()
        for name in ("soffice.exe", "libreoffice.exe"):
            (here / name).write_bytes(b"")
        monkeypatch.chdir(here)
        monkeypatch.delenv("PATHEXT", raising=False)
        if request.param == "by default":
            monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
            monkeypatch.setenv("PATH", str(on_path))
        else:   # found in the current folder though Windows is told not to look there
            monkeypatch.setenv("NoDefaultCurrentDirectoryInExePath", "1")
            if request.param == "PATH ends in ;":
                monkeypatch.setenv("PATH", str(on_path) + ";")
            else:
                monkeypatch.delenv("PATH", raising=False)
        return request.param, on_path

    def test_a_program_of_the_current_folder_is_not_found(self, situation):
        assert _compat.which("soffice") is None
        assert _compat.which("libreoffice") is None

    def test_the_program_in_a_folder_of_path_is_found(self, situation):
        name, on_path = situation
        (on_path / "soffice.exe").write_bytes(b"")

        found = _compat.which("soffice")

        if name == "no PATH":
            assert found is None
        else:
            assert found is not None and os.path.isabs(found)
            assert os.path.normcase(found) == os.path.normcase(str(on_path / "soffice.exe"))
