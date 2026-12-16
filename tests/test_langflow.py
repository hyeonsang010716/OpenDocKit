"""The Langflow extension (`opendockit.integrations.langflow`), loaded by Langflow's own discovery and loader.

Langflow holds MCP below 2.0 and the `mcp` extra needs 2.0 or later, so this file runs in an environment of its own:

    uv run --no-default-groups --group langflow pytest tests/test_langflow.py
"""

import asyncio
from dataclasses import replace
import json
import logging
from pathlib import Path
import traceback

import pytest

from tests import builder


pytest.importorskip("lfx", reason="needs Langflow (the `langflow` dependency group)")

from lfx.base.data.storage_utils import StorageServiceUnavailableError
from lfx.extension import discover_installed_extensions, load_extension
from lfx.services.deps import get_settings_service
from lfx.utils.file_path_security import LocalFileAccessError, StorageNamespaceError

import opendockit
from opendockit.integrations import langflow as extension


EXTENSION = Path(extension.__file__).parent
MODULE = EXTENSION / "components" / "opendockit" / "opendockit_document.py"


@pytest.fixture(scope="module")
def loaded():
    """The component as Langflow loads it: found among the installed distributions, imported by its file."""
    found, errors = discover_installed_extensions()
    assert errors == []
    ours = [discovered for discovered in found if discovered.extension_id == "opendockit"]
    assert len(ours) == 1
    result = load_extension(ours[0].extension_root, distribution="opendockit")
    assert result.errors == []
    return result


@pytest.fixture(scope="module")
def component(loaded):
    (only,) = loaded.components
    return only.klass


@pytest.fixture
def module(component):
    """The module Langflow imported the component from, to stand in for what it calls."""
    import sys

    return sys.modules[component.__module__]


@pytest.fixture
def local_files(monkeypatch):
    """Langflow 1.14 confines local reads to a signed-in user's or a flow's files; these tests run outside a flow."""
    monkeypatch.setattr(get_settings_service().settings, "restrict_local_file_access", False)


class _ClientError(Exception):
    """Stands in for botocore's ClientError, which Langflow's S3 storage raises as it is."""


def _file(folder: Path, name: str, data: bytes) -> str:
    path = folder / name
    path.write_bytes(data)
    return str(path)


def _rows(component, paths: list[str], **inputs) -> list[dict]:
    frame = component(path=paths, **inputs).load_files()
    return frame.to_dict("records")


def _pptx_with_one_slide_of_text() -> bytes:
    from io import BytesIO

    from pptx import Presentation

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Goals"
    slide.placeholders[1].text_frame.text = "Ship in April"
    presentation.slides.add_slide(presentation.slide_layouts[6])   # blank: no text and no title
    buffer = BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def _scanned_pdf() -> bytes:
    """One page that is a picture from edge to edge, with no text layer."""
    from io import BytesIO

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    pdf.drawImage(ImageReader(BytesIO(builder.png_bytes(600, 800, seed=21))), 0, 0, width=width, height=height)
    pdf.save()
    return buffer.getvalue()


class TestTheExtension:
    def test_langflow_finds_and_loads_the_component(self, loaded):
        """The `langflow.extensions` entry point and `extension.json` are all Langflow needs: one component, at @official."""
        (only,) = loaded.components
        assert (only.bundle, only.class_name, only.slot) == ("opendockit", "OpenDocKitComponent", "official")
        assert only.distribution == "opendockit"

    def test_the_manifest_passes_langflow_s_own_validator(self):
        from lfx.extension import validate_extension

        report = validate_extension(EXTENSION)
        assert report.ok, report

    def test_picture_files_are_not_offered(self, component):
        """Without a vision model a picture file holds no text."""
        assert {"pdf", "docx", "hwp", "hwpx", "doc", "ppt", "xls", "odt", "rtf", "epub", "eml"} <= set(component.VALID_EXTENSIONS)
        assert not {"png", "jpg", "jpeg", "tiff", "webp"} & set(component.VALID_EXTENSIONS)


class TestFromItsSource:
    """Langflow does not use the imported class alone. It builds the palette entry from the class's source, and a saved
    flow keeps that source in its node and runs it again: only the imports, the import guards that fall back to a value,
    and the definitions of the file are run then (`lfx.custom.validate.prepare_global_scope`). A guard that raised its own
    ImportError was skipped, and the palette entry failed with "name 'BaseFileComponent' is not defined"."""

    def test_langflow_builds_the_palette_entry(self, loaded):
        from lfx.custom.utils import create_component_template

        (only,) = loaded.components
        template, _ = create_component_template(component_extractor=only.klass(), module_name=only.module_name)

        assert template["display_name"] == "OpenDocKit"
        assert {"path", "rows", "silent_errors"} <= set(template["template"])
        assert [output["name"] for output in template["outputs"]] == ["message", "dataframe"]

    @pytest.mark.usefixtures("local_files")
    def test_a_saved_flow_runs_the_component_from_its_source(self, tmp_path):
        from lfx.custom.eval import eval_custom_component_code

        rebuilt = eval_custom_component_code(MODULE.read_text(encoding="utf-8"), class_name="OpenDocKitComponent")

        rows = _rows(rebuilt, [_file(tmp_path, "notice.hwpx", builder.hwpx_bytes())])

        assert "| 일정 | 3월 |" in rows[0]["text"]


@pytest.mark.usefixtures("local_files")
class TestReading:
    def test_one_row_per_file(self, component, tmp_path):
        paths = [_file(tmp_path, "report.docx", builder.docx_bytes()), _file(tmp_path, "notice.hwpx", builder.hwpx_bytes())]

        rows = _rows(component, paths)

        assert [row["source"] for row in rows] == ["report.docx", "notice.hwpx"]
        assert [row["format"] for row in rows] == ["docx", "hwpx"]
        assert rows[0]["file_path"] == paths[0]
        assert rows[0]["text"] == opendockit.convert(builder.docx_bytes(), "report.docx").text
        assert "| 일정 | 3월 |" in rows[1]["text"]

    def test_one_row_per_slide_with_its_number(self, component, tmp_path):
        """A slide with neither text nor title gives no row, as in the other adapters."""
        path = _file(tmp_path, "plan.pptx", _pptx_with_one_slide_of_text())

        rows = _rows(component, [path], rows="One per page, slide or sheet")

        assert [(row["section_kind"], row["section_index"], row["section_title"]) for row in rows] == [("slide", 1, "Goals")]
        assert rows[0]["text"].startswith("## Slide 1: Goals")

    def test_raw_content_joins_the_files(self, component, tmp_path):
        paths = [_file(tmp_path, "report.docx", builder.docx_bytes()), _file(tmp_path, "notice.hwpx", builder.hwpx_bytes())]

        message = component(path=paths).load_files_message()

        assert message.text == "\n\n".join(_rows(component, paths)[index]["text"] for index in range(2))

    def test_metadata_values_are_plain_scalars(self, component, tmp_path):
        """Vector stores reject lists and nested values in metadata."""
        rows = _rows(component, [_file(tmp_path, "plan.pptx", builder.pptx_bytes())], rows="One per page, slide or sheet")

        for row in rows:
            assert all(isinstance(value, (str, int, float, bool)) for value in row.values()), row

    def test_rows_of_different_documents_have_the_same_keys(self, component, tmp_path):
        """Langflow makes the Files table of the rows: a key one row lacked was NaN there, and an integer beside it a float,
        which JSON cannot hold and a store that wants JSON refuses. A key a document has no value for is empty."""
        paths = [_file(tmp_path, "report.docx", builder.docx_bytes()), _file(tmp_path, "plan.pptx", builder.pptx_bytes()),
                 _file(tmp_path, "notice.hwpx", builder.hwpx_bytes())]

        rows = component(path=paths, rows="One per page, slide or sheet").load_files().to_data_list()

        keys = {frozenset(row.data) for row in rows}
        assert len(keys) == 1
        json.dumps([row.data for row in rows], allow_nan=False)
        by_source = {}
        for row in rows:
            by_source.setdefault(row.data["source"], []).append(row.data)
        assert [row["section_index"] for row in by_source["plan.pptx"]] == [1, 2, 3]
        assert all(type(row.data["section_index"]) is int for row in rows)
        assert by_source["report.docx"][0]["section_index"] == 0
        assert by_source["report.docx"][0]["section_kind"] == ""

    def test_changing_rows_reads_the_files_again(self, component, tmp_path):
        """A component run again keeps what it read for the same files; what it read depends on Rows too."""
        instance = component(path=[_file(tmp_path, "plan.pptx", builder.pptx_bytes())])
        assert len(instance.load_files()) == 1

        instance.rows = "One per page, slide or sheet"

        assert len(instance.load_files()) == 3


@pytest.mark.usefixtures("local_files")
class TestFailures:
    def test_a_file_without_text_fails_with_a_fixed_sentence(self, component, module, tmp_path):
        """No row would make the file vanish from a knowledge base without a word; an empty one breaks embedding calls."""
        path = _file(tmp_path, "scan.pdf", _scanned_pdf())

        with pytest.raises(ValueError) as raised:
            _rows(component, [path])

        assert str(raised.value) == f"scan.pdf: {module.NO_TEXT}"

    def test_a_damaged_file_fails_with_the_converter_s_message(self, component, tmp_path):
        path = _file(tmp_path, "broken.docx", builder.docx_bytes()[:400])

        with pytest.raises(ValueError) as raised:
            _rows(component, [path])

        message = str(raised.value)
        assert message.startswith("broken.docx: ")
        with pytest.raises(opendockit.ConversionError) as converter:
            opendockit.convert(builder.docx_bytes()[:400], "broken.docx")
        assert message == f"broken.docx: {converter.value}"

    def test_a_file_that_cannot_be_read_fails_without_naming_its_path(self, component, module, tmp_path, monkeypatch):
        """What the system says of a file it cannot read names its path on the server."""
        def denied(path, limit):
            raise PermissionError(13, "Permission denied", str(path))

        monkeypatch.setattr(module, "_read_local", denied)

        with pytest.raises(ValueError) as raised:
            asyncio.run(component(path=[_file(tmp_path, "notice.hwpx", builder.hwpx_bytes())]).aload_files())

        assert str(raised.value) == f"notice.hwpx: {module.NOT_READ}"
        assert str(tmp_path) not in "".join(traceback.format_exception(raised.value))

    def test_with_silent_errors_a_file_that_cannot_be_read_is_left_out(self, component, module, tmp_path, monkeypatch):
        read = module._read_local

        def denied_for_one(path, limit):
            if path.name == "locked.hwpx":
                raise PermissionError(13, "Permission denied", str(path))
            return read(path, limit)

        monkeypatch.setattr(module, "_read_local", denied_for_one)
        paths = [_file(tmp_path, "locked.hwpx", builder.hwpx_bytes()), _file(tmp_path, "notice.hwpx", builder.hwpx_bytes())]

        rows = _rows(component, paths, silent_errors=True)

        assert [row["source"] for row in rows] == ["notice.hwpx"]

    def test_a_worker_that_cannot_start_fails_its_file_with_a_fixed_sentence(self, component, module, tmp_path, monkeypatch):
        """A machine short of memory or processes: the file fails, and is not converted in Langflow without limits."""
        class ShortOfMemory(module.IsolatedConverter):
            async def convert(self, *_, **__):
                raise OSError(12, "Cannot allocate memory")

        monkeypatch.setattr(module, "IsolatedConverter", ShortOfMemory)

        with pytest.raises(ValueError) as raised:
            _rows(component, [_file(tmp_path, "notice.hwpx", builder.hwpx_bytes())])

        assert str(raised.value) == f"notice.hwpx: {module.NO_WORKER}"

    def test_a_bug_is_raised_as_it_is_even_with_silent_errors(self, component, module, tmp_path, monkeypatch):
        """Silent Errors leaves out a file that cannot be converted, not a fault of the component."""
        class Broken(module.IsolatedConverter):
            async def convert(self, *_, **__):
                raise TypeError("a bug")

        monkeypatch.setattr(module, "IsolatedConverter", Broken)

        with pytest.raises(TypeError, match="a bug"):
            _rows(component, [_file(tmp_path, "notice.hwpx", builder.hwpx_bytes())], silent_errors=True)

    def test_silent_errors_skip_the_file_and_keep_the_others(self, component, tmp_path):
        paths = [_file(tmp_path, "scan.pdf", _scanned_pdf()), _file(tmp_path, "notice.hwpx", builder.hwpx_bytes())]

        rows = _rows(component, paths, silent_errors=True)

        assert [row["source"] for row in rows] == ["notice.hwpx"]

    def test_a_file_over_the_size_limit_is_refused_without_being_read_whole(self, component, module, tmp_path, monkeypatch):
        limit = 4096
        real = module.text_options

        def small(name):
            return replace(real(name), max_file_bytes=limit)

        monkeypatch.setattr(module, "text_options", small)
        sizes: list[int] = []
        read_limited = module.read_limited

        def counted(stream, cap, **kwargs):
            data = read_limited(stream, cap, **kwargs)
            sizes.append(len(data))
            return data

        monkeypatch.setattr(module, "read_limited", counted)
        path = _file(tmp_path, "big.txt", b"word " * 100_000)

        with pytest.raises(ValueError, match="^big.txt: "):
            _rows(component, [path])

        assert sizes == [limit + 1]

    def test_a_document_cut_at_the_limit_is_logged(self, component, module, tmp_path, monkeypatch):
        real = module.text_options

        def short(name):
            return replace(real(name), max_chars=1000)

        monkeypatch.setattr(module, "text_options", short)
        logged: list[str] = []
        monkeypatch.setattr(component, "log", lambda self, message, *_, **__: logged.append(message))
        path = _file(tmp_path, "long.txt", ("word " * 2000).encode())

        rows = _rows(component, [path])

        assert rows[0]["exceeded"] is True
        assert logged == ["long.txt: only the first 1,000 characters were read."]


@pytest.mark.usefixtures("local_files")
class TestWorkers:
    def test_each_run_converts_in_a_worker_and_closes_it(self, component, module, tmp_path, monkeypatch):
        """A file built to expand to gigabytes, or to run for minutes, ends only its worker, not Langflow."""
        made = []

        class Recording(module.IsolatedConverter):
            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                self.files: list[str] = []
                self.closed = False
                made.append(self)

            async def convert(self, data, filename=None, options=None, **kwargs):
                self.files.append(filename)
                return await super().convert(data, filename, options, **kwargs)

            async def aclose(self):
                self.closed = True
                await super().aclose()

        def here(*_):
            raise AssertionError("converted in the Langflow process")

        monkeypatch.setattr(module, "IsolatedConverter", Recording)
        monkeypatch.setattr(module, "convert", here)
        paths = [_file(tmp_path, "report.docx", builder.docx_bytes()), _file(tmp_path, "notice.hwpx", builder.hwpx_bytes())]

        _rows(component, paths)

        assert [(converter.files, converter.closed) for converter in made] == [(["report.docx", "notice.hwpx"], True)]

    def test_the_worker_is_closed_when_a_file_fails(self, component, module, tmp_path, monkeypatch):
        closed = []

        class Recording(module.IsolatedConverter):
            async def aclose(self):
                closed.append(True)
                await super().aclose()

        monkeypatch.setattr(module, "IsolatedConverter", Recording)

        with pytest.raises(ValueError):
            _rows(component, [_file(tmp_path, "scan.pdf", _scanned_pdf())])

        assert closed == [True]

    def test_a_runtime_that_cannot_make_a_worker_pool_still_converts(self, component, module, tmp_path, monkeypatch, caplog):
        class NoPools:
            def __init__(self, **_):
                raise OSError(38, "Function not implemented")

        monkeypatch.setattr(module, "IsolatedConverter", NoPools)

        with caplog.at_level(logging.WARNING):
            rows = _rows(component, [_file(tmp_path, "notice.hwpx", builder.hwpx_bytes())])

        assert "| 일정 | 3월 |" in rows[0]["text"]
        assert "without limits" in caplog.text

    def test_langflow_awaits_the_conversion_on_its_event_loop(self, component, tmp_path):
        """`process_files` is marked as the wrapper of `aprocess_files`: Langflow awaits the coroutine instead of running the
        wrapper in a thread, where it would start an event loop of its own for every run."""
        from lfx.utils.async_helpers import async_delegate_target

        instance = component(path=[_file(tmp_path, "notice.hwpx", builder.hwpx_bytes())])

        assert async_delegate_target(instance, "process_files") == instance.aprocess_files
        frame = asyncio.run(instance.aload_files())
        assert "| 일정 | 3월 |" in frame.to_dict("records")[0]["text"]


class TestLangflowStillDecides:
    def test_a_restricted_server_refuses_a_local_path_outside_a_flow(self, component, tmp_path, monkeypatch):
        """Which files may be read is Langflow's to check (`_validate_and_resolve_paths`), before the component sees one."""
        monkeypatch.setattr(get_settings_service().settings, "restrict_local_file_access", True)

        with pytest.raises(LocalFileAccessError):
            _rows(component, [_file(tmp_path, "notice.hwpx", builder.hwpx_bytes())])

    @pytest.fixture
    def s3(self, module, monkeypatch):
        """S3 storage, with the storage keys Langflow resolved taken as they are given."""
        monkeypatch.setattr(get_settings_service().settings, "storage_type", "s3")
        monkeypatch.setattr(module.OpenDocKitComponent, "_validate_and_resolve_paths",
                            lambda self: [self.BaseFile(module.Data(data={"file_path": key}), Path(key)) for key in self.path])

    @pytest.mark.usefixtures("s3")
    def test_under_s3_the_file_is_read_through_langflow_s_storage(self, component, module, monkeypatch):
        asked: list[str] = []

        async def from_storage(key: str) -> bytes:
            asked.append(key)
            return builder.hwpx_bytes()

        monkeypatch.setattr(module, "read_file_bytes", from_storage)

        rows = _rows(component, ["flow-1/notice.hwpx"])

        assert asked == ["flow-1/notice.hwpx"]
        assert rows[0]["source"] == "notice.hwpx"

    @pytest.mark.usefixtures("s3")
    @pytest.mark.parametrize("failure", [
        ValueError("Invalid S3 path format: /srv/langflow/flow-1/locked.hwpx. Expected 'flow_id/filename'"),
        StorageServiceUnavailableError("Storage service is not available at s3://acme-private/"),
        FileNotFoundError(2, "No such file", "acme-private/flow-1/locked.hwpx"),
        _ClientError("An error occurred (AccessDenied) when calling the GetObject operation: acme-private/flow-1/locked.hwpx"),
    ], ids=["key-not-parsed", "no-storage-service", "not-found", "s3-client-error"])
    def test_a_storage_failure_is_a_fixed_sentence_and_silent_errors_skip_it(self, component, module, monkeypatch, caplog, failure):
        """Langflow's storage raises its errors, and the S3 client's, as they are: they name the bucket and the key."""
        async def from_storage(key: str) -> bytes:
            if key.endswith("locked.hwpx"):
                raise failure
            return builder.hwpx_bytes()

        monkeypatch.setattr(module, "read_file_bytes", from_storage)

        with caplog.at_level(logging.WARNING), pytest.raises(ValueError) as raised:
            asyncio.run(component(path=["flow-1/locked.hwpx"]).aload_files())   # as Langflow runs it

        assert str(raised.value) == f"locked.hwpx: {module.NOT_READ}"
        # Langflow shows the trace of a failed component and logs it: nothing it was raised from may name the bucket or key
        trace = "".join(traceback.format_exception(raised.value))
        assert [word for word in ("acme-private", "/srv/") if word in trace + caplog.text] == []

        rows = _rows(component, ["flow-1/locked.hwpx", "flow-1/notice.hwpx"], silent_errors=True)
        assert [row["source"] for row in rows] == ["notice.hwpx"]

    @pytest.mark.usefixtures("s3")
    def test_a_fault_of_the_code_reading_the_storage_is_raised(self, component, module, monkeypatch):
        """A `read_file_bytes` called wrongly would otherwise leave out every file under Silent Errors without a word."""
        async def changed(key: str, encoding: str) -> bytes:
            return b""

        monkeypatch.setattr(module, "read_file_bytes", changed)

        with pytest.raises(TypeError):
            _rows(component, ["flow-1/notice.hwpx"], silent_errors=True)

    @pytest.mark.usefixtures("s3")
    def test_a_storage_key_langflow_refuses_is_not_skipped(self, component, module, monkeypatch):
        """A key outside the caller's namespace is Langflow's refusal, raised even with Silent Errors."""
        async def refused(key: str) -> bytes:
            raise StorageNamespaceError("outside the namespace")

        monkeypatch.setattr(module, "read_file_bytes", refused)

        with pytest.raises(StorageNamespaceError):
            _rows(component, ["flow-2/notice.hwpx"], silent_errors=True)

