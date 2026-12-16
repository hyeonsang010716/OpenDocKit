"""`opendockit FOLDER -o RESULTS`: every document of a folder to a file of its own, whatever becomes of the others."""

import json
import os
from pathlib import Path

import pytest

from opendockit import ConvertOptions, DocumentTooLargeError, _cli_folder, cli, convert
from tests import builder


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
        code, _ = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out", "--json", "--max-chars", "5")

        payload = json.loads((tmp_path / "out" / "보고서.docx.json").read_text(encoding="utf-8"))
        assert code == 0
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
        assert "Could not write the result" in lines[-1]
        assert _files(out) == {"하위/공고.hwpx.md", "하위/deep/note.txt.md"}

    def test_two_names_that_are_one_for_the_system(self, folder, tmp_path, monkeypatch, capsys):
        """A folder that tells `A.txt` from `a.txt`, and one for the results that does not."""
        run = _cli_folder.Run()
        (tmp_path / "one.txt").write_text("1", encoding="utf-8")
        (tmp_path / "ONE.txt").write_text("2", encoding="utf-8")
        real = os.path.lexists
        written = []
        monkeypatch.setattr(_cli_folder.Folder, "_documents", lambda self, run: iter([Path("one.txt"), Path("ONE.txt")]))
        monkeypatch.setattr(_cli_folder.os.path, "lexists", lambda path: bool(written) or real(path))
        monkeypatch.setattr(_cli_folder, "_write_whole", lambda target, text: written.append(target))
        code, lines = _run(monkeypatch, capsys, tmp_path, "-o", tmp_path / "out", "--overwrite")

        assert code == 1 and len(written) == 1 and "ONE.txt: Another file" in lines[-1]
        assert run.converted == 0

    @pytest.mark.skipif(os.name == "nt", reason="the permissions of POSIX")
    def test_the_results_have_the_permissions_of_any_new_file(self, folder, tmp_path, monkeypatch, capsys):
        (tmp_path / "new").touch()
        _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")

        assert (tmp_path / "out" / "보고서.docx.md").stat().st_mode == (tmp_path / "new").stat().st_mode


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

    def test_pictures_are_converted_when_a_model_describes_them(self, folder, tmp_path, monkeypatch, capsys):
        class Describer:
            asked = 0

            def check(self):
                pass

            async def describe(self, image, context=None):
                Describer.asked += 1
                return "a red square"

            async def aclose(self):
                pass

        (folder / "photo.png").write_bytes(builder.png_bytes(400, 300))
        monkeypatch.setattr(cli, "image_describer", lambda *_, **__: Describer())
        code, _ = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out", "--describe")

        assert code == 0 and Describer.asked
        assert "a red square" in (tmp_path / "out" / "photo.png.md").read_text(encoding="utf-8")


class TestArguments:
    def test_the_folder_itself_is_not_for_the_results(self, folder, monkeypatch, capsys):
        before = _files(folder)
        code, lines = _run(monkeypatch, capsys, folder, "-o", folder / "하위" / "..")

        assert code == 1 and "a folder of their own" in lines[-1]
        assert _files(folder) == before

    def test_results_where_a_file_is(self, folder, tmp_path, monkeypatch, capsys):
        (tmp_path / "out").write_text("mine", encoding="utf-8")
        code, lines = _run(monkeypatch, capsys, folder, "-o", tmp_path / "out")

        assert code == 1 and "Could not make the folder" in lines[-1]
        assert (tmp_path / "out").read_text(encoding="utf-8") == "mine"

    def test_a_folder_without_one_for_the_results(self, folder, monkeypatch, capsys):
        code, lines = _run(monkeypatch, capsys, folder)

        assert code == 1
        assert lines[0].startswith("Could not read the file (it may be a directory") and lines[1].startswith("[hint] Add -o FOLDER")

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
