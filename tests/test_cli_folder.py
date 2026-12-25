"""`opendockit FOLDER -o RESULTS`: every document of a folder to a file of its own, whatever becomes of the others."""

import errno
import json
import os
from pathlib import Path

import pytest

from opendockit import ConvertOptions, DocumentTooLargeError, _cli_folder, cli, convert
from tests import builder, kept_online


@pytest.fixture
def folder(tmp_path) -> Path:
    source = tmp_path / "문서"
    (source / "하위" / "deep").mkdir(parents=True)
    (source / "보고서.docx").write_bytes(builder.docx_bytes())
    (source / "하위" / "공고.hwpx").write_bytes(builder.hwpx_bytes())
    (source / "하위" / "deep" / "note.txt").write_text("메모\n", encoding="utf-8")
    return source


def _run(monkeypatch, capsys, *arguments) -> tuple[int, list[str]]:
    monkeypatch.setattr("sys.argv", ["opendockit", *map(str, arguments)])
    code = cli.main()
    captured = capsys.readouterr()
    assert captured.out == ""   # the results are files, and the rest is for a person
    return code, captured.err.splitlines()


def _files(root: Path) -> set[str]:
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if not path.is_dir()}


class TestResults:
    def test_each_file_gives_what_it_gives_alone(self, folder, tmp_path, monkeypatch, capsys):
        code, lines = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")

        assert code == 0 and lines[-1] == "Converted: 3. Failed: 0."
        assert _files(tmp_path / "out") == {"보고서.docx.md", "하위/공고.hwpx.md", "하위/deep/note.txt.md"}
        for name in _files(folder):
            monkeypatch.setattr("sys.argv", ["opendockit", str(folder / name)])
            assert cli.main() == 0
            assert (tmp_path / "out" / f"{name}.md").read_bytes().decode() == capsys.readouterr().out

    def test_options_and_json(self, folder, tmp_path, monkeypatch, capsys):
        code, lines = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out", "--json", "--max-chars", "5")

        payload = json.loads((tmp_path / "out" / "보고서.docx.json").read_text(encoding="utf-8"))
        assert code == 0
        assert sum(line.startswith("[cut] ") for line in lines) == 2 and "보고서.docx" in "".join(lines[-2:])   # note.txt is shorter
        assert payload["text"] == convert(builder.docx_bytes(), "a.docx", ConvertOptions(max_chars=5)).text and payload["exceeded"]

    def test_a_file_that_fails_does_not_stop_the_others(self, folder, tmp_path, monkeypatch, capsys):
        (folder / "a broken.docx").write_bytes(b"PK\x03\x04 not a real package")
        (folder / "b empty.pdf").write_bytes(b"")
        code, lines = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")

        assert code == 1
        assert "Converted: 3. Failed: 2." in lines
        assert [line.split(":")[0] for line in lines[-2:]] == ["[failed] a broken.docx", "[failed] b empty.pdf"]
        assert len(_files(tmp_path / "out")) == 3

    def test_a_worker_that_is_ended_fails_its_file_only(self, folder, tmp_path, monkeypatch, capsys):
        """A file that hangs or takes all memory."""
        real = _cli_folder.IsolatedConverter.convert

        async def ended(self, data, filename=None, options=None, **more):
            if filename == "note.txt":
                raise DocumentTooLargeError("The document is too large or too complex.")
            return await real(self, data, filename, options, **more)

        monkeypatch.setattr(_cli_folder.IsolatedConverter, "convert", ended)
        code, lines = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")

        assert code == 1 and "Converted: 2. Failed: 1." in lines
        assert "note.txt" in lines[-1]

    def test_a_reader_that_cannot_be_imported_fails_its_files_only(self, folder, tmp_path, monkeypatch, capsys):
        real = _cli_folder.IsolatedConverter.convert

        async def broken(self, data, filename=None, options=None, **more):
            if filename == "note.txt":
                raise ImportError("A library is missing.")
            return await real(self, data, filename, options, **more)

        monkeypatch.setattr(_cli_folder.IsolatedConverter, "convert", broken)
        code, lines = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")

        assert code == 1 and "Converted: 2. Failed: 1." in lines and lines[-1].endswith("note.txt: A library is missing.")

    def test_half_a_character_is_written_as_a_question_mark(self, tmp_path):
        """As standard output and `-o FILE` do; UTF-8 has no form for it."""
        assert _cli_folder._write_whole(str(tmp_path / "a.md"), "a\ud800b", replace=False)
        assert (tmp_path / "a.md").read_bytes() == b"a?b"

    def test_what_is_there_stays_unless_told(self, folder, tmp_path, monkeypatch, capsys):
        out = tmp_path / "out"
        out.mkdir()
        (out / "보고서.docx.md").write_text("edited by hand", encoding="utf-8")

        code, lines = _run(monkeypatch, capsys, folder, "-o", out)
        assert code == 0 and "Converted: 2. Failed: 0." in lines
        assert "Already there and left as they are: 1 (add --overwrite to convert them again)." in lines
        assert (out / "보고서.docx.md").read_text(encoding="utf-8") == "edited by hand"

        code, lines = _run(monkeypatch, capsys, folder, "-o", out, "--overwrite")
        assert code == 0 and lines[-1] == "Converted: 3. Failed: 0."
        assert (out / "보고서.docx.md").read_text(encoding="utf-8").startswith("# 1장 개요")

    def test_the_documents_are_never_changed(self, folder, tmp_path, monkeypatch, capsys):
        before = {name: (folder / name).read_bytes() for name in _files(folder)}
        for _ in range(2):
            _run(monkeypatch, capsys, folder, "-o", folder / "out", "--overwrite")

        assert {name: (folder / name).read_bytes() for name in _files(folder) if not name.startswith("out/")} == before
        assert _files(folder / "out") == {f"{name}.md" for name in before}   # the results are not converted again

    def test_a_run_that_is_stopped_leaves_no_half_of_a_result(self, folder, tmp_path, monkeypatch, capsys):
        """The next run would leave it as it is, as a result that is there."""
        out = tmp_path / "out"
        monkeypatch.setattr(_cli_folder.os, "replace", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
        code, lines = _run(monkeypatch, capsys, folder, "-o", out)

        assert code == 130 and "Stopped." in lines and lines[-1] == "Converted: 0. Failed: 0."
        assert _files(out) == set()

    def test_a_result_that_cannot_be_written_is_a_failure_of_its_file(self, folder, tmp_path, monkeypatch, capsys):
        out = tmp_path / "out"
        (out / "보고서.docx.md").mkdir(parents=True)
        code, lines = _run(monkeypatch, capsys, folder, "-o", out, "--overwrite")

        assert code == 1 and "Converted: 2. Failed: 1." in lines
        assert "A folder has the name of its result." in lines[-1]
        assert _files(out) == {"하위/공고.hwpx.md", "하위/deep/note.txt.md"}

    @pytest.mark.parametrize("one_file", [False, True], ids=["two files", "one file"])
    def test_two_names_that_differ_in_case(self, tmp_path, monkeypatch, capsys, one_file):
        """Two results on Linux, which a second run with `--overwrite` makes again, and one on most Macs and Windows, where the
        second would take the place of the first. What the file system says is stood in for, so both run everywhere."""
        source = tmp_path / "in"
        for folder, content in (("a", "first"), ("b", "second")):
            (source / folder).mkdir(parents=True)
            (source / folder / "x.txt").write_text(content, encoding="utf-8")
        monkeypatch.setattr(_cli_folder, "_folded", lambda name: name.name)   # a/x.txt and b/x.txt: one folded name
        if one_file:
            monkeypatch.setattr(_cli_folder, "_is", lambda one, other: os.path.basename(one) == os.path.basename(other) == "x.txt.md")
        for _ in range(2):
            code, lines = _run(monkeypatch, capsys, source, "-o", tmp_path / "out", "--overwrite")
            if one_file:
                assert code == 1 and "Converted: 1. Failed: 1." in lines and "Another document has the same name" in lines[-1]
            else:
                assert code == 0 and lines[-1] == "Converted: 2. Failed: 0."

    @pytest.mark.parametrize("name", ["A.txt", "\u1112\u1161\u11ab.txt"], ids=["case", "decomposed"])
    def test_names_are_compared_without_case_and_composed(self, name):
        assert _cli_folder._folded(Path(name)) == _cli_folder._folded(Path({"A.txt": "a.TXT"}.get(name, "\ud55c.txt")))

    def test_a_file_that_appears_during_the_conversion_is_kept(self, folder, tmp_path, monkeypatch, capsys):
        out = tmp_path / "out"
        real = _cli_folder.IsolatedConverter.convert

        async def meanwhile(self, data, filename=None, options=None, **more):
            result = await real(self, data, filename, options, **more)
            (out / "보고서.docx.md").write_text("mine", encoding="utf-8")
            return result

        monkeypatch.setattr(_cli_folder.IsolatedConverter, "convert", meanwhile)
        code, lines = _run(monkeypatch, capsys, folder, "-o", out)

        assert code == 1 and "appeared meanwhile, and is kept" in lines[-1]
        assert (out / "보고서.docx.md").read_text(encoding="utf-8") == "mine"

    def test_a_full_disk_ends_the_run_with_what_was_done(self, folder, tmp_path, monkeypatch, capsys):
        def full(*_, **__):
            raise OSError(errno.ENOSPC, "full")

        monkeypatch.setattr(_cli_folder, "_write_whole", full)
        code, lines = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")

        assert code == 1 and "Converted: 0. Failed: 1." in lines
        assert "Stopped: nothing more can be written in the folder for the results." in lines

    def test_warnings_and_the_hint_are_said(self, tmp_path, monkeypatch, capsys):
        (tmp_path / "in").mkdir()
        (tmp_path / "in" / "scan.pdf").write_bytes(builder.pdf_scanned_in_strips([[]], strips=1))
        code, lines = _run(monkeypatch, capsys, tmp_path / "in", "-o", tmp_path / "out")

        assert code == 0 and any(line.startswith("[warning] ") for line in lines)
        assert lines[-1].startswith("[hint] Add --transcribe") and "Add --overwrite too" in lines[-1]

    def test_the_limits_of_one_file(self, folder, tmp_path, monkeypatch, capsys):
        asked = {}
        real = _cli_folder.IsolatedConverter.__init__
        monkeypatch.setattr(_cli_folder.IsolatedConverter, "__init__", lambda self, **given: (asked.update(given), real(self, **given))[1])
        _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")

        assert asked == {"timeout": 600.0, "memory_limit": 4 * 1024**3}

    @pytest.mark.skipif(os.name == "nt", reason="the permissions of POSIX")
    def test_the_results_have_the_permissions_of_any_new_file(self, folder, tmp_path, monkeypatch, capsys):
        (tmp_path / "new").touch()
        _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")

        assert (tmp_path / "out" / "보고서.docx.md").stat().st_mode == (tmp_path / "new").stat().st_mode


@pytest.mark.skipif(os.name != "nt", reason="elsewhere a file that is open is replaced all the same")
class TestResultAnotherProgramHasOpen:
    """A result is written to a file of its own and then given its name, so that no half of a result is ever there. Windows
    refuses that while another program has the result open, also one that lets others read and write the file, as nearly
    every program does: only one that lets others delete it would not be in the way."""

    def test_the_run_says_that_it_is_open_and_keeps_it(self, folder, tmp_path, monkeypatch, capsys):
        """The run said the result might be a directory or lack a permission."""
        out = tmp_path / "out"
        assert _run(monkeypatch, capsys, folder, "-o", out)[0] == 0
        held = out / "보고서.docx.md"
        before = held.read_bytes()

        with open(held, encoding="utf-8"):   # as a viewer holds it: others may read and write it, and not replace it
            code, lines = _run(monkeypatch, capsys, folder, "-o", out, "--overwrite")

        assert code == 1 and "Converted: 2. Failed: 1." in lines
        assert lines[-1] == ("[failed] 보고서.docx: Could not write the result (another program has it open; close it there "
                             "and try again).")
        assert held.read_bytes() == before
        assert _files(out) == {"보고서.docx.md", "하위/공고.hwpx.md", "하위/deep/note.txt.md"}   # and no file of the attempt

        code, lines = _run(monkeypatch, capsys, folder, "-o", out, "--overwrite")   # closed there: it is written

        assert code == 0 and "Converted: 3. Failed: 0." in lines

    def test_a_file_is_held_against_replacing_by_a_program_that_lets_others_write_it(self, tmp_path):
        """Asked whether the file can be written, Windows says yes of such a holder, which is why the run blamed a
        permission: what is asked now is whether it can be replaced."""
        from opendockit import _windows

        path = tmp_path / "result.md"
        path.write_text("result\n", encoding="utf-8")

        assert not _windows.held_by_another_program(str(path), for_replacing=True)
        with open(path, encoding="utf-8"):
            assert _windows.held_by_another_program(str(path), for_replacing=True)
            assert not _windows.held_by_another_program(str(path), for_writing=True)
        assert not _windows.held_by_another_program(str(path), for_replacing=True)
        assert not _windows.held_by_another_program(str(tmp_path / "missing.md"), for_replacing=True)

    def test_a_result_that_may_not_be_written_is_still_a_permission(self, folder, tmp_path, monkeypatch, capsys):
        """A read-only result is not open anywhere: the sentence about a permission stays."""
        out = tmp_path / "out"
        assert _run(monkeypatch, capsys, folder, "-o", out)[0] == 0
        fixed = out / "보고서.docx.md"
        fixed.chmod(0o444)
        try:
            code, lines = _run(monkeypatch, capsys, folder, "-o", out, "--overwrite")
        finally:
            fixed.chmod(0o666)

        assert code == 1
        assert lines[-1] == ("[failed] 보고서.docx: Could not write the result (it may be a directory, or permission may be "
                             "missing).")

    def test_a_result_that_may_not_be_written_and_is_open_elsewhere_is_said_to_be_open(self, folder, tmp_path, monkeypatch,
                                                                                         capsys):
        """Both stand in the way of replacing it, and Windows lets a file that may not be written be opened for the right
        to delete it, so it is the program that has it open that is found. Closed there, it is a permission."""
        out = tmp_path / "out"
        assert _run(monkeypatch, capsys, folder, "-o", out)[0] == 0
        fixed = out / "보고서.docx.md"
        before = fixed.read_bytes()
        fixed.chmod(0o444)
        try:
            with open(fixed, encoding="utf-8"):
                code, lines = _run(monkeypatch, capsys, folder, "-o", out, "--overwrite")
        finally:
            fixed.chmod(0o666)

        assert code == 1
        assert lines[-1] == ("[failed] 보고서.docx: Could not write the result (another program has it open; close it there "
                             "and try again).")
        assert fixed.read_bytes() == before


class TestWhatIsConverted:
    def test_other_kinds_are_counted_and_hidden_files_are_not_looked_at(self, folder, tmp_path, monkeypatch, capsys):
        for name in ("a.zip", "b.ZIP", "LICENSE", "photo.png", ".hidden.docx", "~$보고서.docx"):
            (folder / name).write_bytes(b"x")
        (folder / ".git").mkdir()
        (folder / ".git" / "a.txt").write_text("x", encoding="utf-8")
        code, lines = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")

        assert code == 0 and "Converted: 3. Failed: 0." in lines
        assert lines[-1] == "Not converted, as their kind is not: 4 (.zip: 2, .png: 1, no extension: 1)."

    @pytest.mark.skipif(os.name == "nt", reason="links and pipes of POSIX")
    def test_links_and_pipes(self, folder, tmp_path, monkeypatch, capsys):
        (tmp_path / "elsewhere").mkdir()
        (tmp_path / "elsewhere" / "other.txt").write_text("other", encoding="utf-8")
        (folder / "linked folder").symlink_to(tmp_path / "elsewhere")
        (folder / "loop").symlink_to(folder)
        (folder / "linked.txt").symlink_to(tmp_path / "elsewhere" / "other.txt")
        (folder / "nowhere.docx").symlink_to(tmp_path / "missing.docx")
        os.mkfifo(folder / "pipe.txt")
        code, lines = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")

        assert code == 1 and "Converted: 4. Failed: 1." in lines
        assert lines[-1].startswith("[failed] nowhere.docx: Could not read the file")
        assert (tmp_path / "out" / "linked.txt.md").read_text(encoding="utf-8") == "other\n"

    @pytest.mark.skipif(os.name != "nt", reason="a file kept online is made here with the Cloud Files API of Windows")
    def test_a_file_kept_online_that_cannot_be_downloaded(self, tmp_path, monkeypatch, capsys):
        """A folder OneDrive keeps, converted while OneDrive is closed: the documents that are here are converted, and one
        it keeps online is said to be so."""
        with kept_online(tmp_path / "OneDrive", "online.docx") as path:
            (path.parent / "here.docx").write_bytes(builder.docx_bytes())

            code, lines = _run(monkeypatch, capsys, path.parent, "-o", tmp_path / "out")

        assert code == 1 and "Converted: 1. Failed: 1." in lines
        assert lines[-1] == ("[failed] online.docx: Could not read the file (a sync program such as OneDrive keeps it online "
                             "and could not download it; connect, or keep it on this device, and try again)")
        assert _files(tmp_path / "out") == {"here.docx.md"}

    def test_the_folder_for_the_results_is_named_when_it_is_passed_over(self, folder, monkeypatch, capsys):
        """It may hold documents of its own."""
        code, lines = _run(monkeypatch, capsys, folder, "-o", folder / "하위")

        assert code == 0 and "Converted: 1. Failed: 0." in lines
        assert lines[-1] == "Not looked at, as it is the folder for the results: 하위"

    @pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="permissions do not hold here")
    def test_a_folder_that_cannot_be_read_is_a_failure(self, folder, tmp_path, monkeypatch, capsys):
        (folder / "하위").chmod(0)
        try:
            code, lines = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")
        finally:
            (folder / "하위").chmod(0o755)

        assert code == 1 and lines[-1] == "[failed] 하위: Could not read the folder."


class TestDocumentsAreSafe:
    """A document can have the name of a result, and `--overwrite` replaces what has it."""

    @pytest.mark.parametrize("flags", [[], ["--overwrite"]], ids=["plain", "overwrite"])
    def test_results_above_the_documents(self, tmp_path, monkeypatch, capsys, flags):
        """`x/x/a.txt` converted from `x` into the folder above it would be written as `x/a.txt.md`."""
        (tmp_path / "x" / "x").mkdir(parents=True)
        (tmp_path / "x" / "x" / "a.txt").write_text("doc", encoding="utf-8")
        (tmp_path / "x" / "a.txt.md").write_text("notes", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        code, lines = _run(monkeypatch, capsys, "x", "-o", ".", *flags)

        assert code == 1 and "would be written among the documents" in lines[-1]
        assert _files(tmp_path / "x") == {"x/a.txt", "a.txt.md"}
        assert (tmp_path / "x" / "a.txt.md").read_text(encoding="utf-8") == "notes"
        assert (tmp_path / "a.txt.md.md").exists()   # the others are converted

    @pytest.mark.skipif(os.name == "nt", reason="links need a permission there")
    @pytest.mark.parametrize("inside", [False, True])
    def test_a_link_back_to_the_documents(self, tmp_path, monkeypatch, capsys, inside):
        source = tmp_path / "src"
        (source / "sub").mkdir(parents=True)
        (source / "sub" / "a.txt").write_text("doc", encoding="utf-8")
        (source / "sub" / "a.txt.md").write_text("notes", encoding="utf-8")
        out = (source if inside else tmp_path) / "out"
        out.mkdir()
        (out / "sub").symlink_to(source / "sub")
        code, lines = _run(monkeypatch, capsys, source, "-o", out, "--overwrite")

        assert code == 1 and "Converted: 0. Failed: 2." in lines
        assert _files(source / "sub") == {"a.txt", "a.txt.md"}
        assert (source / "sub" / "a.txt.md").read_text(encoding="utf-8") == "notes"


    @pytest.mark.skipif(os.name == "nt", reason="there a `..` is taken away before the system sees it")
    def test_the_folder_above_a_link(self, tmp_path, monkeypatch, capsys):
        (tmp_path / "far" / "docs").mkdir(parents=True)
        (tmp_path / "far" / "b.txt").write_text("b", encoding="utf-8")
        (tmp_path / "link").symlink_to(tmp_path / "far" / "docs")
        monkeypatch.chdir(tmp_path)
        code, _ = _run(monkeypatch, capsys, "link/..", "-o", "out")

        assert code == 0 and _files(tmp_path / "out") == {"b.txt.md"}


class _Describer:
    """Answers for a picture as many times as `answers` says, then fails."""

    asked = 0
    answers = 99

    def check(self):
        pass

    async def describe(self, image, context=None):
        type(self).asked += 1
        if type(self).asked > type(self).answers:
            raise RuntimeError("no quota")
        return "a red square"

    async def aclose(self):
        pass


class TestDescribing:
    @pytest.fixture(autouse=True)
    def _model(self, monkeypatch):
        monkeypatch.setattr(_Describer, "asked", 0)
        monkeypatch.setattr(_Describer, "answers", 99)
        monkeypatch.setattr(cli, "image_describer", lambda *_, **__: _Describer())

    def test_pictures_are_converted_when_a_model_describes_them(self, folder, tmp_path, monkeypatch, capsys):
        (folder / "photo.png").write_bytes(builder.png_bytes(400, 300))
        code, _ = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out", "--describe")

        assert code == 0 and _Describer.asked
        assert "a red square" in (tmp_path / "out" / "photo.png.md").read_text(encoding="utf-8")

    def test_a_file_whose_calls_all_fail_has_no_result(self, tmp_path, monkeypatch, capsys):
        """A result without a word of its pictures stayed, and the next run left it as it was."""
        (tmp_path / "in").mkdir()
        (tmp_path / "in" / "photo.png").write_bytes(builder.png_bytes(400, 300))
        monkeypatch.setattr(_Describer, "answers", 0)
        code, lines = _run(monkeypatch, capsys, tmp_path / "in", "-o", tmp_path / "out", "--describe")
        assert code == 1 and "The vision model call failed for every picture" in lines[-1]
        assert _files(tmp_path / "out") == set()

        monkeypatch.setattr(_Describer, "answers", 99)
        code, lines = _run(monkeypatch, capsys, tmp_path / "in", "-o", tmp_path / "out", "--describe")
        assert code == 0 and "Converted: 1. Failed: 0." in lines

    def test_a_file_some_of_whose_calls_fail_is_named(self, tmp_path, monkeypatch, capsys):
        (tmp_path / "in").mkdir()
        (tmp_path / "in" / "two.pdf").write_bytes(builder.pdf_scanned_in_strips([[]] * 2, strips=1))
        monkeypatch.setattr(_Describer, "answers", 1)
        code, lines = _run(monkeypatch, capsys, tmp_path / "in", "-o", tmp_path / "out", "--describe")

        assert code == 1 and "Converted: 1. Failed: 0." in lines
        assert lines[-1].startswith("[incomplete] two.pdf: the vision model call failed for 1 picture(s).")

    def test_no_model_is_called_for_a_folder_that_cannot_be_written(self, tmp_path, monkeypatch, capsys):
        (tmp_path / "in").mkdir()
        (tmp_path / "in" / "photo.png").write_bytes(builder.png_bytes(400, 300))
        (tmp_path / "out").write_text("a file", encoding="utf-8")
        code, _ = _run(monkeypatch, capsys, tmp_path / "in", "-o", tmp_path / "out", "--describe")

        assert code == 1 and _Describer.asked == 0


class TestArguments:
    def test_the_folder_itself_is_not_for_the_results(self, folder, monkeypatch, capsys):
        before = _files(folder)
        code, lines = _run(monkeypatch, capsys, folder, "-o", folder / "하위" / "..")

        assert code == 1 and "a folder of their own" in lines[-1]
        assert _files(folder) == before

    def test_results_where_a_file_is(self, folder, tmp_path, monkeypatch, capsys):
        (tmp_path / "out").write_text("mine", encoding="utf-8")
        code, lines = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")

        assert code == 1 and "Could not write in the folder for the results" in lines[-1]
        assert (tmp_path / "out").read_text(encoding="utf-8") == "mine"

    @pytest.mark.parametrize("arguments", [["", "-o", "out"], ["FOLDER", "-o", ""]], ids=["documents", "results"])
    def test_an_empty_argument_is_not_the_current_folder(self, folder, tmp_path, monkeypatch, capsys, arguments):
        """An unset variable of a script converted everything below the current folder."""
        monkeypatch.chdir(tmp_path)
        before = _files(tmp_path)
        code, _ = _run(monkeypatch, capsys, *(argument.replace("FOLDER", str(folder)) for argument in arguments))

        assert code == 1 and _files(tmp_path) == before

    def test_a_folder_without_one_for_the_results(self, folder, monkeypatch, capsys):
        code, lines = _run(monkeypatch, capsys, folder)

        assert code == 1
        assert lines == [f"Could not read the file (it may be a directory, or permission may be missing): {folder}",
                         "[hint] Add -o FOLDER to convert every document of a folder, each to a file there."]

    @pytest.mark.parametrize("arguments", [["FOLDER", "-o", "out", "--count"], ["FOLDER/보고서.docx", "--overwrite"]])
    def test_what_does_not_go_together(self, folder, tmp_path, monkeypatch, capsys, arguments):
        monkeypatch.chdir(tmp_path)
        with pytest.raises(SystemExit) as ended:
            _run(monkeypatch, capsys, *(argument.replace("FOLDER", str(folder)) for argument in arguments))

        assert ended.value.code == 2
        assert not (tmp_path / "out").exists()

    def test_a_model_that_cannot_be_called_is_said_before_the_first_file(self, folder, tmp_path, monkeypatch, capsys):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.chdir(tmp_path)
        code, lines = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out", "--describe")

        assert code == 1 and lines[-1].startswith("Cannot use --describe: ")
        assert _files(tmp_path / "out") == set()


class TestFolderNamedWithASpaceAtItsEnd:
    """Windows takes the spaces and periods from the end of a path, so `"docs "` names the folder `docs`. The paths of the
    files below were made from the name as it was typed, in the long form, which Windows takes as it is written: they led
    into a folder whose name really ends in a space, which is another folder, and one the command line does not find by
    that name."""

    _RESULTS = {"보고서.docx.md", "하위/공고.hwpx.md", "하위/deep/note.txt.md"}

    @pytest.mark.skipif(os.name != "nt", reason="only Windows takes a space or a period from the end of a path")
    @pytest.mark.parametrize("end", [" ", ".", ". "], ids=["space", "period", "period and space"])
    def test_the_folder_of_the_documents(self, folder, tmp_path, monkeypatch, capsys, end):
        """Every file was reported as one that cannot be read."""
        code, lines = _run(monkeypatch, capsys, str(folder) + end, "-o", tmp_path / "out")

        assert code == 0 and "Converted: 3. Failed: 0." in lines
        assert _files(tmp_path / "out") == self._RESULTS

    @pytest.mark.skipif(os.name != "nt", reason="only Windows takes a space or a period from the end of a path")
    @pytest.mark.parametrize("end", [" ", ".", ". "], ids=["space", "period", "period and space"])
    def test_the_folder_for_the_results(self, folder, tmp_path, monkeypatch, capsys, end):
        """The run said `Converted`, the folder Windows opens stayed empty, and the results were in a second folder beside
        it whose name ended in the space."""
        code, lines = _run(monkeypatch, capsys, folder, "-o", str(tmp_path / "out") + end)

        assert code == 0 and "Converted: 3. Failed: 0." in lines
        assert sorted(os.listdir(tmp_path)) == sorted(["out", folder.name])
        assert _files(tmp_path / "out") == self._RESULTS

    @pytest.mark.skipif(os.name == "nt", reason="elsewhere a name may end in a space, and names another folder")
    def test_elsewhere_a_name_that_ends_in_a_space_is_that_folder(self, folder, tmp_path, monkeypatch, capsys):
        code, lines = _run(monkeypatch, capsys, folder, "-o", str(tmp_path / "out "))

        assert code == 0 and "Converted: 3. Failed: 0." in lines
        assert sorted(os.listdir(tmp_path)) == sorted(["out ", folder.name])
        assert _files(tmp_path / "out ") == self._RESULTS
