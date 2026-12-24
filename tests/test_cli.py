"""Command-line tool (`opendockit`): character count, path errors, output encoding, describer cleanup. The standalone CLI takes the
OpenAI key from the `OPENAI_API_KEY` environment variable, so there is no configuration-file parsing to test."""

import asyncio
import io
import os
from pathlib import Path
import subprocess
import sys

import pytest

from opendockit.cli import _SWITCHES, main
from opendockit.describe import PROVIDERS
from tests import builder, file_at_length, held_open, kept_online, needs_openai_extra


def _start_with_a_pipe_already_closed(args, cwd, stream):
    """Start the CLI with `stream` ("stdout" or "stderr") sent to a pipe whose reader has gone, as after `| true`; the other
    stream is a pipe to read. The read end is closed before the process starts: closing it after starting the process raced
    the output, and on a slow Windows runner the version or the help was written in full first and the run ended with 0."""
    read, write = os.pipe()
    os.close(read)
    try:
        streams = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, stream: write}
        return subprocess.Popen([sys.executable, "-m", "opendockit", *args], cwd=cwd, **streams)
    finally:
        os.close(write)


class TestCount:
    def test_count_prints_only_the_number_of_characters(self, tmp_path, monkeypatch, capsys):
        """One file → character count. A frontend's upload limit uses this number."""
        path = tmp_path / "memo.txt"
        path.write_text("글자 수를 센다", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", str(path), "--count"])

        code = main()

        assert code == 0
        assert capsys.readouterr().out.strip() == "8"

    def test_count_marks_a_document_over_the_limit(self, tmp_path, monkeypatch, capsys):
        path = tmp_path / "long.txt"
        path.write_text("가" * 500_001, encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", str(path), "--count"])

        main()

        assert capsys.readouterr().out.strip() == "500001 exceeded"


def test_json_output_has_no_internal_fields(tmp_path, monkeypatch, capsys):
    """`--json` printed the internal assembly fields (placeholder key, etc.) as they were."""
    import json

    path = tmp_path / "memo.txt"
    path.write_text("본문", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["opendockit", str(path), "--json"])

    code = main()

    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["text"] == "본문"
    assert not {"marker_key", "base_warnings", "options", "fallbacks", "counted", "time_limited", "reached_sections"} & payload.keys()



class TestJsonSchema:
    """The keys of `--json` are those of its `schema_version` (docs/options.md, JSON output). The output was `asdict` of the
    result, so a field added to `ConversionResult` changed it with nothing to tell a reader. A key added here is documented
    there; one removed or renamed, or whose meaning or type changes, raises `JSON_SCHEMA_VERSION`."""

    _TOP = ["schema_version", "format", "text", "sections", "metadata", "warnings", "warning_codes", "warning_pages", "exceeded",
            "char_count", "images", "refined_table_pages", "refined_heading_pages"]
    _SECTION = {"kind", "index", "text", "title"}
    _IMAGE = {"id", "data", "mime_type", "width", "height", "kind", "section_kind", "section_index", "alt", "context",
              "description", "decorative", "failed", "tiles", "cut_short"}

    def test_the_keys_are_those_of_the_version(self, tmp_path, monkeypatch, capsys):
        import json

        from opendockit.cli import JSON_SCHEMA_VERSION

        path = tmp_path / "a.hwpx"
        path.write_bytes(builder.hwpx_with_images())
        monkeypatch.setattr("sys.argv", ["opendockit", str(path), "--json"])

        assert main() == 0
        payload = json.loads(capsys.readouterr().out)
        assert list(payload) == self._TOP
        assert payload["schema_version"] == JSON_SCHEMA_VERSION == 1
        assert payload["sections"] and all(set(section) == self._SECTION for section in payload["sections"])
        assert payload["images"] and all(set(image) == self._IMAGE for image in payload["images"])

    def test_the_pages_of_each_warning_are_all_there(self, tmp_path, monkeypatch, capsys):
        import json

        (tmp_path / "scan.pdf").write_bytes(builder.pdf_scanned_in_strips([[]] * 14, strips=1))
        monkeypatch.setattr("sys.argv", ["opendockit", str(tmp_path / "scan.pdf"), "--json", "--no-images"])

        assert main() == 0
        payload = json.loads(capsys.readouterr().out)
        pages = dict(zip(payload["warning_codes"], payload["warning_pages"], strict=True))
        assert pages["needs_ocr"] == list(range(1, 15))

    def test_the_documentation_names_the_keys_of_the_version(self):
        import re

        text = (Path(__file__).resolve().parent.parent / "docs" / "options.md").read_text(encoding="utf-8")
        table = text.split("### JSON output", 1)[1].split("\n## ", 1)[0]
        rows = {match.group(1): match.group(2) for match in re.finditer(r"^\| `(\w+)` \| (.*) \|$", table, re.MULTILINE)}

        def keys(row: str) -> set[str]:  # the names after the colon, without the values given in parentheses
            return set(re.findall(r"`(\w+)`", re.sub(r"\([^()]*\)", "", row.split(":", 1)[1])))

        assert list(rows) == self._TOP
        assert keys(rows["sections"]) == self._SECTION
        assert keys(rows["images"]) == self._IMAGE


def test_json_output_gives_the_code_of_each_warning_after_the_warnings(tmp_path, monkeypatch, capsys):
    import json

    path = tmp_path / "memo.pdf"
    path.write_text("plain words", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["opendockit", str(path), "--json"])

    assert main() == 0
    payload = json.loads(capsys.readouterr().out)
    keys = list(payload)
    assert keys[keys.index("warnings") + 1] == "warning_codes"
    assert payload["warning_codes"] == ["format_mismatch"] and len(payload["warnings"]) == 1

class TestHintForPictures:
    """After the warning that a file's pictures were not read, the command line says how to have them read."""

    def _run(self, tmp_path, monkeypatch, capsys, *flags: str, name: str = "a.png", data: bytes | None = None):
        path = tmp_path / name
        path.write_bytes(data or builder.png_bytes())
        monkeypatch.setattr("sys.argv", ["opendockit", str(path), *flags])
        assert main() == 0
        return capsys.readouterr()

    def test_it_names_the_flag_the_key_and_that_it_costs_money(self, tmp_path, monkeypatch, capsys):
        printed = self._run(tmp_path, monkeypatch, capsys)

        assert printed.out == "[Image]\n"
        warning, hint = printed.err.splitlines()
        assert warning.startswith("[warning] The file holds only pictures")
        assert hint.startswith("[hint] ") and all(word in hint for word in ("--transcribe", "OPENAI_API_KEY", "costs money"))

    def test_a_file_with_text_has_none(self, tmp_path, monkeypatch, capsys):
        assert self._run(tmp_path, monkeypatch, capsys, name="a.docx", data=builder.docx_with_images()).err == ""

    @pytest.mark.parametrize("flag", ["--json", "--count", "--no-images"])
    def test_it_is_for_a_person_reading_the_text(self, tmp_path, monkeypatch, capsys, flag):
        assert "[hint]" not in self._run(tmp_path, monkeypatch, capsys, flag).err


class TestFileErrors:
    """A path problem is reported with a one-line message and exit code 1 instead of a traceback."""

    @pytest.mark.parametrize("make", [lambda root: root / "없는 파일.pdf", lambda root: root], ids=["missing", "directory"])
    def test_unreadable_path_prints_a_message_and_exits_with_1(self, tmp_path, monkeypatch, capsys, make):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", str(make(tmp_path))])

        code = main()

        assert code == 1
        assert capsys.readouterr().err.startswith(("File not found: ", "Could not read the file "))

    @pytest.mark.skipif(os.name != "nt", reason="the 260-character limit of a path is Windows")
    def test_a_file_at_a_long_path_is_converted(self, tmp_path, monkeypatch, capsys):
        """A full path of 260 characters or more was 'File not found' on a Windows without LongPathsEnabled (the default),
        for a file that was there."""
        path = file_at_length(tmp_path, 320, builder.docx_bytes())
        monkeypatch.setattr("sys.argv", ["opendockit", str(path)])

        code = main()

        captured = capsys.readouterr()
        assert code == 0, captured.err
        assert "본문 첫 문단입니다." in captured.out

    @pytest.mark.skipif(os.name != "nt", reason="sharing modes that refuse a reader are Windows")
    def test_a_file_another_program_holds_open_says_so(self, tmp_path, monkeypatch, capsys):
        """An editor that holds its document open without sharing it is the likeliest reason a file cannot be read on
        Windows, and the message named a folder or a permission instead."""
        path = tmp_path / "열린 문서.docx"
        path.write_bytes(builder.docx_bytes())
        monkeypatch.setattr("sys.argv", ["opendockit", str(path)])

        with held_open(path):
            code = main()

        assert code == 1
        assert capsys.readouterr().err == (
            f"Could not read the file (another program has it open; close it there and try again): {path}\n")

    @pytest.mark.skipif(os.name != "nt", reason="sharing modes that refuse a reader are Windows")
    def test_a_folder_or_a_missing_permission_is_not_said_to_be_open_elsewhere(self, tmp_path, monkeypatch, capsys):
        """The C runtime reports a folder, a missing permission and a file held open alike (EACCES), so the open is asked
        again of Windows. A folder or a denied read must keep the sentence about a folder or a permission."""
        denied = tmp_path / "읽기 금지.docx"
        denied.write_bytes(builder.docx_bytes())
        user = f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}"
        subprocess.run(["icacls", str(denied), "/deny", f"{user}:(RD)"], check=True, capture_output=True)
        try:
            for path, hint in ((tmp_path, "[hint] Add -o FOLDER to convert every document of a folder, each to a file there.\n"),
                               (denied, "")):
                monkeypatch.setattr("sys.argv", ["opendockit", str(path)])

                code = main()

                assert code == 1
                assert capsys.readouterr().err == (
                    f"Could not read the file (it may be a directory, or permission may be missing): {path}\n{hint}")
        finally:
            subprocess.run(["icacls", str(denied), "/remove:d", user], check=True, capture_output=True)

    @pytest.mark.skipif(os.name != "nt", reason="a file kept online is made here with the Cloud Files API of Windows")
    def test_a_file_kept_online_that_cannot_be_downloaded_says_so(self, tmp_path, monkeypatch, capsys):
        """A file OneDrive keeps online, read while OneDrive is closed or offline. The C runtime reports the download that
        could not be made as EINVAL, and the message said the file might be a folder or lack a permission."""
        from opendockit import _windows

        with kept_online(tmp_path / "OneDrive", "분기 보고서.docx") as path:
            monkeypatch.setattr("sys.argv", ["opendockit", str(path)])

            code = main()

            assert code == 1
            assert capsys.readouterr().err == (
                "Could not read the file (a sync program such as OneDrive keeps it online and could not download it; "
                f"connect, or keep it on this device, and try again): {path}\n")
            assert _windows.kept_in_the_cloud(str(path))   # asking downloaded nothing

    @pytest.mark.skipif(os.name != "nt", reason="a file kept online is made here with the Cloud Files API of Windows")
    def test_a_denied_read_of_a_file_kept_online_is_a_permission(self, tmp_path, monkeypatch, capsys):
        with kept_online(tmp_path / "OneDrive", "읽기 금지.docx") as path:
            user = f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}"
            subprocess.run(["icacls", str(path), "/deny", f"{user}:(RD)"], check=True, capture_output=True)
            try:
                monkeypatch.setattr("sys.argv", ["opendockit", str(path)])

                code = main()

                assert code == 1
                assert capsys.readouterr().err == (
                    f"Could not read the file (it may be a directory, or permission may be missing): {path}\n")
            finally:
                subprocess.run(["icacls", str(path), "/remove:d", user], check=True, capture_output=True)

    @pytest.mark.skipif(os.name != "nt", reason="the attributes asked are Windows'")
    def test_a_file_whose_data_is_here_is_not_said_to_be_kept_online(self, tmp_path):
        from opendockit import _windows

        here = tmp_path / "here.docx"
        here.write_bytes(builder.docx_bytes())

        assert not _windows.kept_in_the_cloud(str(here))
        assert not _windows.kept_in_the_cloud(str(tmp_path / "missing.docx"))

    def test_reader_library_that_cannot_be_imported_prints_a_message(self, tmp_path, monkeypatch, capsys):
        """A reader library that cannot be imported on first use ended the command in a traceback."""
        from opendockit import extractors
        from opendockit.extractors import IMPORT_FAILED_MESSAGE
        from opendockit.models import DocumentFormat

        def broken(name: str):
            raise ModuleNotFoundError("No module named 'openpyxl.cell._writer'")

        # A fresh entry for the format, as in a process that has not converted one yet, whose reader cannot be imported
        monkeypatch.setattr(extractors, "import_module", broken)
        monkeypatch.setitem(extractors.EXTRACTORS, DocumentFormat.XLSX, extractors._on_first_use("spreadsheet", "extract_xlsx"))
        (tmp_path / "a.xlsx").write_bytes(builder.xlsx_bytes())
        monkeypatch.setattr("sys.argv", ["opendockit", str(tmp_path / "a.xlsx")])

        code = main()

        assert code == 1
        assert capsys.readouterr().err.strip() == IMPORT_FAILED_MESSAGE

    def test_file_over_the_size_limit_is_rejected_without_reading_it(self, tmp_path, monkeypatch, capsys):
        """The whole file was read into memory before the size check. The size is checked first from the file metadata."""

        path = tmp_path / "huge.pdf"
        with path.open("wb") as file:
            file.truncate(60 * 1024 * 1024)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", str(path)])
        monkeypatch.setattr(Path, "read_bytes", lambda self: pytest.fail("a file over the limit was read"))

        code = main()

        assert code == 1
        assert "The file is too large" in capsys.readouterr().err


def test_describe_closes_the_describer_before_the_event_loop_ends(tmp_path, monkeypatch, capsys):
    """The CLI finishes in a single asyncio.run. The HTTP client the describer created is closed before the loop ends."""
    from tests import builder

    closed = []

    class FakeDescriber:
        def __init__(self, model_name):
            pass

        async def describe(self, image):
            return "막대 차트"

        def check(self):
            pass

        async def aclose(self):
            closed.append(asyncio.get_running_loop())

    path = tmp_path / "a.png"
    path.write_bytes(builder.png_bytes())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["opendockit", str(path), "--describe"])
    monkeypatch.setitem(PROVIDERS, "openai", (FakeDescriber, "a-model"))

    code = main()

    assert code == 0
    assert capsys.readouterr().out.strip() == "> [Image] 막대 차트"
    assert len(closed) == 1


class TestDescribeSetup:
    """`--describe` without the `openai` extra or an API key printed only "could not be described" and exited with 0, because
    the library reports every failed call as a warning on that image. The CLI now builds the model first and says why."""

    def _run(self, tmp_path, monkeypatch, capsys):
        path = tmp_path / "a.png"
        path.write_bytes(builder.png_bytes())
        monkeypatch.setattr("sys.argv", ["opendockit", str(path), "--describe"])
        code = main()
        return code, capsys.readouterr()

    @needs_openai_extra
    def test_missing_api_key_is_reported_and_exits_with_1(self, tmp_path, monkeypatch, capsys):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.delenv("OPENAI_ADMIN_KEY", raising=False)

        code, output = self._run(tmp_path, monkeypatch, capsys)

        assert code == 1
        assert output.err.startswith("Cannot use --describe: ") and "OPENAI_API_KEY" in output.err
        assert output.out == ""

    def test_missing_extra_is_reported_with_the_install_hint(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setitem(sys.modules, "langchain_openai", None)  # importing it now raises ImportError

        code, output = self._run(tmp_path, monkeypatch, capsys)

        assert code == 1
        assert output.err.strip() == 'Cannot use --describe: OpenAIImageDescriber needs the optional vision dependencies: ' \
                                     'pip install "opendockit[openai]"'


class TestArguments:
    def test_count_and_json_cannot_be_used_together(self, tmp_path, monkeypatch, capsys):
        """Given both, only --count was honored and --json was silently ignored."""
        path = tmp_path / "memo.txt"
        path.write_text("본문", encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["opendockit", str(path), "--count", "--json"])

        with pytest.raises(SystemExit) as exited:
            main()

        assert exited.value.code == 2
        assert "--json" in capsys.readouterr().err

    @pytest.mark.parametrize("flags", [[], ["--json"], ["--count"]], ids=["text", "json", "count"])
    def test_output_has_lf_line_ends_on_every_platform(self, tmp_path, flags):
        """Python writes a text stream with the line end of the platform: on Windows every line of a redirected or piped
        output ended in CR LF, so the same document gave other bytes than on Linux and macOS. Read here through a pipe, as a
        redirect or another program reads it: the bytes are the conversion's own text, with LF line ends, everywhere."""
        import json
        import subprocess
        import sys

        from opendockit import convert_file

        path = tmp_path / "보고서.md"
        path.write_text("# 제목\n\n첫 문단입니다.\n\n- 항목 하나\n- 항목 둘\n", encoding="utf-8")

        process = subprocess.run([sys.executable, "-m", "opendockit", path.name, *flags], cwd=tmp_path, capture_output=True,
                                 timeout=60)

        assert process.returncode == 0, process.stderr
        assert b"\r" not in process.stdout
        if not flags:
            assert process.stdout == (convert_file(path).text + "\n").encode("utf-8")
        elif flags == ["--json"]:
            assert json.loads(process.stdout)["text"] == convert_file(path).text

    def test_messages_and_help_have_lf_line_ends_on_every_platform(self, tmp_path):
        """Standard error goes the same way, so that `2>&1` does not mix two line ends; so does the help, which is several
        lines."""
        import subprocess
        import sys

        missing = subprocess.run([sys.executable, "-m", "opendockit", "없는 파일.md"], cwd=tmp_path, capture_output=True,
                                 timeout=60)
        shown = subprocess.run([sys.executable, "-m", "opendockit", "--help"], cwd=tmp_path, capture_output=True, timeout=60)

        assert missing.stderr == "File not found: 없는 파일.md\n".encode()
        assert shown.returncode == 0
        assert shown.stdout.count(b"\n") > 5
        assert b"\r" not in shown.stdout

    @pytest.mark.parametrize("flag", [None, "--json"], ids=["text", "json"])
    def test_output_is_written_as_utf8_even_when_stdout_is_not(self, tmp_path, monkeypatch, flag):
        """Under `PYTHONIOENCODING=ascii` or a Windows redirect (cp949), Korean output ended in a UnicodeEncodeError traceback."""
        path = tmp_path / "memo.txt"
        path.write_text("한글 본문 ①", encoding="utf-8")
        buffer = io.BytesIO()
        monkeypatch.setattr("sys.stdout", io.TextIOWrapper(buffer, encoding="ascii"))
        monkeypatch.setattr("sys.argv", ["opendockit", str(path), *([flag] if flag else [])])

        code = main()

        import sys

        sys.stdout.flush()
        assert code == 0
        assert "한글 본문 ①" in buffer.getvalue().decode("utf-8")

    def test_closed_pipe_ends_quietly(self, tmp_path):
        """When the reader closed first, as with `| head`, a BrokenPipeError traceback was dumped on the terminal."""
        import subprocess
        import sys

        path = tmp_path / "long.txt"
        path.write_text("가나다라마바사\n" * 100_000, encoding="utf-8")
        process = subprocess.Popen([sys.executable, "-m", "opendockit", str(path)], cwd=tmp_path,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        process.stdout.read(10)
        process.stdout.close()
        stderr = process.stderr.read().decode()
        process.wait(timeout=30)

        assert "Traceback" not in stderr and "BrokenPipeError" not in stderr


    @pytest.mark.parametrize("flags", [[], ["--json"], ["--count"]])
    def test_closed_pipe_ends_quietly_after_a_short_output(self, tmp_path, flags):
        """Output smaller than the output buffer reached a closed pipe only at exit, outside the handler, and ended with
        'Exception ignored … BrokenPipeError' and exit code 120."""
        path = tmp_path / "short.txt"
        path.write_text("짧은 문서\n", encoding="utf-8")
        process = _start_with_a_pipe_already_closed([str(path), *flags], tmp_path, "stdout")

        stderr = process.stderr.read().decode()
        code = process.wait(timeout=30)

        assert stderr == ""
        assert code == 1

    @pytest.mark.skipif(sys.platform == "win32", reason="closes file descriptor 1 in the child before it starts")
    @pytest.mark.parametrize("args", [["short.txt"], ["short.txt", "--count"], ["short.txt", "--json"], ["long.txt"], ["--version"]])
    def test_closed_standard_output_ends_quietly(self, tmp_path, args):
        """With file descriptor 1 closed (`opendockit file >&-`, pythonw, a detached service) Python sets sys.stdout to None,
        and the flush after the output ended in an AttributeError traceback. Nothing can be written: exit code 1, as for a
        closed pipe."""
        import os
        import subprocess

        (tmp_path / "short.txt").write_text("짧은 문서\n", encoding="utf-8")
        (tmp_path / "long.txt").write_text("가나다라마바사\n" * 100_000, encoding="utf-8")
        process = subprocess.run([sys.executable, "-m", "opendockit", *args], cwd=tmp_path, stderr=subprocess.PIPE,
                                 preexec_fn=lambda: os.close(1), timeout=60)

        assert process.stderr.decode() == ""
        assert process.returncode == 1

    @pytest.mark.parametrize("flag", ["--version", "--help", "-h"])
    def test_version_and_help_to_a_closed_pipe_end_quietly(self, tmp_path, flag):
        """argparse's version and help actions exited before the output was flushed, so `opendockit --version | true` and
        `opendockit --help | true` ended with 'Exception ignored … BrokenPipeError' and exit code 120."""
        process = _start_with_a_pipe_already_closed([flag], tmp_path, "stdout")

        stderr = process.stderr.read().decode()
        code = process.wait(timeout=30)

        assert stderr == ""
        assert code == 1

    @pytest.mark.skipif(sys.platform == "win32", reason="closes file descriptor 2 in the child before it starts")
    @pytest.mark.parametrize(("args", "code"), [(["missing.txt"], 1), (["a.png", "--count"], 0), (["--bogus", "a.png"], 2), ([], 2),
                                                (["a.png", "--count", "--json"], 2)],
                             ids=["error", "warning", "unknown option", "no path", "conflicting options"])
    def test_messages_go_nowhere_when_standard_error_is_closed(self, tmp_path, args, code):
        """With file descriptor 2 closed sys.stderr is None, and `print(file=None)` writes to standard output, as argparse's
        usage errors do: 'File not found', the warnings and `usage: …` went into the output. Usage errors keep exit code 2."""
        import os
        import subprocess

        (tmp_path / "a.png").write_bytes(builder.png_bytes())
        process = subprocess.run([sys.executable, "-m", "opendockit", *args], cwd=tmp_path, stdout=subprocess.PIPE,
                                 preexec_fn=lambda: os.close(2), timeout=60)

        output = process.stdout.decode()
        assert (output == "") if code else output.strip().isdigit()
        assert process.returncode == code

    @pytest.mark.parametrize(("args", "code", "output"), [(["missing.txt"], 1, ""), (["a.png", "--count"], 0, "7"),
                                                          (["blank.pdf"], 0, ""), (["--bogus", "a.png"], 2, "")],
                             ids=["error", "warning with --count", "warning", "usage error"])
    def test_messages_to_a_closed_pipe_end_quietly(self, tmp_path, args, code, output):
        """With standard error sent to a pipe whose reader has gone (`2>&1 | true`), a message for a missing file ended in a
        BrokenPipeError traceback, and a warning or a usage error failed again at exit with 'Exception ignored' and exit code
        120. The messages go nowhere; the output and the exit code are those of the run."""
        (tmp_path / "a.png").write_bytes(builder.png_bytes())
        (tmp_path / "blank.pdf").write_text("  \n \n", encoding="utf-8")   # two warnings: not a PDF, and no text
        process = _start_with_a_pipe_already_closed(args, tmp_path, "stderr")

        written = process.stdout.read().decode()
        assert process.wait(timeout=60) == code
        assert written.strip() == output

    def test_help_is_printed_as_before(self, capsys, monkeypatch):
        from opendockit import cli

        monkeypatch.setattr("sys.argv", ["opendockit", "--help"])
        with pytest.raises(SystemExit) as exit_info:
            cli.main()

        assert exit_info.value.code == 0
        out = capsys.readouterr().out
        assert out.startswith("usage: opendockit [-h] [--json | --count]") and "  -h, --help  " in out

    def test_version_is_printed_without_a_file(self, capsys, monkeypatch):
        """The other two commands print their version; this one wanted a file first."""
        from opendockit import __version__, cli

        monkeypatch.setattr("sys.argv", ["opendockit", "--version"])
        with pytest.raises(SystemExit) as exit_info:
            cli.main()

        assert exit_info.value.code == 0
        assert capsys.readouterr().out == f"opendockit {__version__}\n"

def test_json_output_summarizes_picture_tiles_like_picture_data(tmp_path, monkeypatch, capsys):
    """The tiles of a very tall picture (`tiles`) came out in `--json` as raw bytes (repr) and the output went over 1MB. Like `data`,
    only their size is written."""
    import json

    from tests import builder

    path = tmp_path / "tall.png"
    path.write_bytes(builder.png_bytes(700, 7000))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["opendockit", str(path), "--json"])

    code = main()

    image = json.loads(capsys.readouterr().out)["images"][0]
    assert code == 0
    assert len(image["tiles"]) >= 2
    assert all(tile.startswith("<") and tile.endswith(" bytes>") for tile in image["tiles"])


class TestOutputFile:
    """`-o FILE` writes what standard output would have got, byte for byte, as UTF-8 with LF line ends, whatever the shell.
    Windows PowerShell 5.1 does not keep a program's bytes: it decodes them with the console's code page and writes them
    again, so under cp949, the Korean default, the Korean text of `> report.md` came out garbled."""

    @pytest.mark.parametrize("flags", [[], ["--json"], ["--count"]], ids=["text", "json", "count"])
    def test_the_file_holds_what_standard_output_would_get(self, tmp_path, flags):
        """Read the two ways from a process of its own, so that the bytes standard output gets are the real ones."""
        (tmp_path / "보고서.pdf").write_bytes(builder.docx_bytes())   # a DOCX named as a PDF, for a warning
        command = [sys.executable, "-m", "opendockit", "보고서.pdf", *flags]

        printed = subprocess.run(command, cwd=tmp_path, capture_output=True, timeout=60)
        written = subprocess.run([*command, "-o", "결과.md"], cwd=tmp_path, capture_output=True, timeout=60)

        content = (tmp_path / "결과.md").read_bytes()
        assert printed.returncode == written.returncode == 0, written.stderr
        assert content == printed.stdout
        assert b"\r" not in content and not content.startswith(b"\xef\xbb\xbf")
        assert written.stdout == b""
        assert written.stderr == printed.stderr
        if "--json" not in flags:   # JSON carries the warnings inside it
            assert b"[warning] The file extension (.pdf) does not match" in written.stderr

    def test_a_file_of_that_name_is_replaced_whole(self, tmp_path, monkeypatch):
        (tmp_path / "a.txt").write_text("짧은 문서\n", encoding="utf-8")
        (tmp_path / "out.md").write_text("이전에 있던 훨씬 더 긴 내용입니다.\n" * 50, encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", "a.txt", "--output", "out.md"])

        code = main()

        assert code == 0
        assert (tmp_path / "out.md").read_text(encoding="utf-8") == "짧은 문서\n"

    @pytest.mark.parametrize("document", ["깨진.docx", "없는 파일.docx"], ids=["corrupted", "missing"])
    def test_a_conversion_that_fails_leaves_the_file_as_it_was(self, tmp_path, monkeypatch, capsys, document):
        """`>` empties its file before the program runs; the file is opened here only once the output is ready."""
        (tmp_path / "깨진.docx").write_bytes(b"PK\x03\x04" + b"\x00" * 64)
        (tmp_path / "out.md").write_text("이전 내용\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", document, "-o", "out.md"])

        code = main()

        assert code == 1
        assert capsys.readouterr().err
        assert (tmp_path / "out.md").read_text(encoding="utf-8") == "이전 내용\n"

    def test_the_document_itself_is_never_the_output(self, tmp_path, monkeypatch, capsys):
        """`opendockit notes.md -o notes.md` would replace the document with its own conversion: refused before converting,
        however the same file is spelled."""
        document = tmp_path / "메모.md"
        document.write_text("# 제목\n\n원본 문서입니다.\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        spellings = ["메모.md", "./메모.md", str(document)] + (["메모.MD"] if os.name == "nt" else [])
        for spelling in spellings:
            monkeypatch.setattr("sys.argv", ["opendockit", "메모.md", "-o", spelling])

            with pytest.raises(SystemExit) as stopped:
                main()

            assert stopped.value.code == 2
            assert "argument -o/--output: names the document being converted" in capsys.readouterr().err
            assert document.read_text(encoding="utf-8") == "# 제목\n\n원본 문서입니다.\n"

    @pytest.mark.parametrize("where", ["missing folder", "folder"])
    def test_a_file_that_cannot_be_written_is_said_why(self, tmp_path, monkeypatch, capsys, where):
        (tmp_path / "a.txt").write_text("본문\n", encoding="utf-8")
        target = tmp_path / "없는 폴더" / "out.md" if where == "missing folder" else tmp_path
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", "a.txt", "-o", str(target)])

        code = main()

        reason = "its folder does not exist" if where == "missing folder" else "it may be a directory, or permission may be missing"
        assert code == 1
        assert capsys.readouterr().err == f"Could not write the output file ({reason}): {target}\n"

    @pytest.mark.skipif(os.name != "nt", reason="the 260-character limit of a path is Windows")
    def test_a_file_at_a_long_path_is_written(self, tmp_path, monkeypatch):
        target = file_at_length(tmp_path, 320, b"old", suffix=".md")
        (tmp_path / "a.txt").write_text("긴 경로의 결과\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", "a.txt", "-o", str(target)])

        code = main()

        assert code == 0
        with open("\\\\?\\" + str(target), encoding="utf-8") as handle:
            assert handle.read() == "긴 경로의 결과\n"

    @pytest.mark.skipif(os.name != "nt", reason="sharing modes that refuse a writer are Windows")
    @pytest.mark.parametrize("sharing_reads", [False, True], ids=["no sharing", "reads shared"])
    def test_a_file_another_program_holds_open_says_so(self, tmp_path, monkeypatch, capsys, sharing_reads):
        """An editor that has the file open commonly lets others read it and not write it, so the check asks for writing."""
        (tmp_path / "a.txt").write_text("본문\n", encoding="utf-8")
        target = tmp_path / "out.md"
        target.write_text("이전 내용\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", "a.txt", "-o", str(target)])

        with held_open(target, sharing_reads=sharing_reads):
            code = main()

        assert code == 1
        assert capsys.readouterr().err == (
            f"Could not write the output file (another program has it open; close it there and try again): {target}\n")
        assert target.read_text(encoding="utf-8") == "이전 내용\n"

    @pytest.mark.skipif(os.name != "nt", reason="sharing modes that refuse a writer are Windows")
    def test_a_file_that_may_not_be_written_and_is_read_elsewhere_is_a_permission(self, tmp_path, monkeypatch, capsys):
        """`-o FILE` writes the file where it is, and a program that reads it and lets others write it is not in the way of
        that: such a program only stands in the way of replacing the file, as the folder mode writes a result. Asked about
        replacing, a read-only output that a viewer has open would be said to be open in another program."""
        (tmp_path / "a.txt").write_text("본문\n", encoding="utf-8")
        target = tmp_path / "out.md"
        target.write_text("이전 내용\n", encoding="utf-8")
        target.chmod(0o444)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", "a.txt", "-o", str(target)])
        try:
            with open(target, encoding="utf-8"):   # as a viewer holds it: others may read and write it
                code = main()
        finally:
            target.chmod(0o666)

        assert code == 1
        assert capsys.readouterr().err == (
            f"Could not write the output file (it may be a directory, or permission may be missing): {target}\n")
        assert target.read_text(encoding="utf-8") == "이전 내용\n"

    @staticmethod
    def _counting_describer(calls):
        class CountingDescriber:
            def __init__(self, model_name):
                pass

            def check(self):
                pass

            async def describe(self, image):
                calls.append(image)
                return "막대 차트"

            async def aclose(self):
                pass

        return CountingDescriber

    @pytest.mark.parametrize("where", ["missing folder", "folder"])
    def test_with_describe_a_file_that_cannot_be_written_is_said_before_converting(self, tmp_path, monkeypatch, capsys,
                                                                                   where):
        """--describe calls a vision model that is paid for by the call, and the file is written after it: a FILE that
        cannot be written for certain is said first, in the same words as without --describe, and no image is described."""
        calls = []
        (tmp_path / "a.png").write_bytes(builder.png_bytes())
        target = tmp_path / "없는 폴더" / "out.md" if where == "missing folder" else tmp_path
        monkeypatch.chdir(tmp_path)
        monkeypatch.setitem(PROVIDERS, "openai", (self._counting_describer(calls), "a-model"))
        monkeypatch.setattr("sys.argv", ["opendockit", "a.png", "--describe", "-o", str(target)])

        code = main()

        reason = "its folder does not exist" if where == "missing folder" else "it may be a directory, or permission may be missing"
        assert code == 1
        assert capsys.readouterr().err == f"Could not write the output file ({reason}): {target}\n"
        assert calls == []
        assert not (tmp_path / "없는 폴더").exists()

    def test_with_describe_a_file_that_can_be_written_gets_the_descriptions(self, tmp_path, monkeypatch, capsys):
        """The check before converting stops nothing it should not: a new file and a file of that name are both written."""
        calls = []
        (tmp_path / "a.png").write_bytes(builder.png_bytes())
        (tmp_path / "old.md").write_text("이전 내용\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setitem(PROVIDERS, "openai", (self._counting_describer(calls), "a-model"))
        for name in ["new.md", "old.md"]:
            monkeypatch.setattr("sys.argv", ["opendockit", "a.png", "--describe", "-o", name])

            code = main()

            assert code == 0
            assert (tmp_path / name).read_text(encoding="utf-8") == "> [Image] 막대 차트\n"
            assert capsys.readouterr().out == ""
        assert len(calls) == 2

    def test_without_describe_the_document_is_still_read_first(self, tmp_path, monkeypatch, capsys):
        """Only --describe checks the file first: without it a missing document is said before a missing folder, as before."""
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", "없는 파일.docx", "-o", str(tmp_path / "없는 폴더" / "out.md")])

        code = main()

        assert code == 1
        assert capsys.readouterr().err == "File not found: 없는 파일.docx\n"


class TestConversionOptions:
    """The options of `ConvertOptions` set on the command line (`--max-chars`, `--no-images`, …). Without any, the
    conversion is the library's default, as before they existed."""

    @staticmethod
    def _options_of(arguments, tmp_path, monkeypatch):
        """The options `convert_file` is given for `arguments`."""
        import opendockit.cli as cli

        path = tmp_path / "memo.txt"
        path.write_text("본문", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        given = []
        original = cli.convert_file
        monkeypatch.setattr(cli, "convert_file", lambda target, options=None: given.append(options) or original(target, options))
        monkeypatch.setattr("sys.argv", ["opendockit", str(path), *arguments])
        assert main() == 0
        return given[0]

    def test_without_options_the_library_default_is_used(self, tmp_path, monkeypatch):
        assert self._options_of([], tmp_path, monkeypatch) is None

    @pytest.mark.parametrize(("flag", "field", "value"), [switch[:3] for switch in _SWITCHES])
    def test_each_switch_sets_its_option_and_only_it(self, flag, field, value, tmp_path, monkeypatch):
        from opendockit import ConvertOptions

        options = self._options_of([flag], tmp_path, monkeypatch)

        assert getattr(options, field) is value
        assert getattr(ConvertOptions(), field) is not value
        assert ConvertOptions(**{field: value}) == options

    @pytest.mark.parametrize(("arguments", "expected"), [
        (["--max-chars", "1000"], {"max_chars": 1000}),
        (["--max-chars=none"], {"max_chars": None}),
        (["--max-pages", "3"], {"max_pages": 3}),
        (["--pdf-time-budget", "2.5"], {"pdf_time_budget": 2.5}),
        (["--pdf-time-budget", "None"], {"pdf_time_budget": None}),
        (["--max-chars", "0", "--no-images", "--no-links"], {"max_chars": 0, "extract_images": False, "keep_links": False}),
    ])
    def test_limits_are_numbers_or_none(self, arguments, expected, tmp_path, monkeypatch):
        from opendockit import ConvertOptions

        assert self._options_of(arguments, tmp_path, monkeypatch) == ConvertOptions(**expected)

    @pytest.mark.parametrize("arguments", [
        ["--max-chars", "-1"], ["--max-chars", "many"], ["--max-chars", "2.5"], ["--max-pages", "0"],
        ["--pdf-time-budget", "-1"], ["--pdf-time-budget", "nan"], ["--pdf-time-budget", "inf"],
        ["--pdf-time-budget", "1e400"], ["--pdf-time-budget", "Infinity"],
    ])
    def test_a_limit_out_of_range_is_a_usage_error(self, arguments, tmp_path, monkeypatch, capsys):
        path = tmp_path / "memo.txt"
        path.write_text("본문", encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["opendockit", str(path), *arguments])

        with pytest.raises(SystemExit) as stopped:
            main()

        assert stopped.value.code == 2
        assert "Traceback" not in capsys.readouterr().err

    def test_the_character_limit_given_stops_the_conversion(self, tmp_path, monkeypatch, capsys):
        path = tmp_path / "long.txt"
        path.write_text("가" * 20, encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", str(path), "--count", "--max-chars", "10"])
        main()
        assert capsys.readouterr().out.strip() == "20 exceeded"

    def test_no_limit_given_converts_past_the_default_limit(self, tmp_path, monkeypatch, capsys):
        path = tmp_path / "long.txt"
        path.write_text("가" * 500_001, encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", str(path), "--count", "--max-chars", "none"])
        main()
        assert capsys.readouterr().out.strip() == "500001"

    def test_without_links_the_address_is_left_out(self, tmp_path, monkeypatch, capsys):
        path = tmp_path / "page.html"
        path.write_text('<p>See <a href="https://example.com/a">the site</a>.</p>', encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", str(path), "--no-links"])
        main()
        out = capsys.readouterr().out
        assert "the site" in out
        assert "example.com" not in out
