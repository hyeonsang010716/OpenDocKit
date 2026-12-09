"""The Haystack converter component (`opendockit.integrations.haystack`)."""

from dataclasses import replace
import os
from pathlib import Path

import pytest

from opendockit import ConvertOptions
from tests import builder


# Haystack reports the use of a pipeline to its makers unless it is told not to; a test run calls nobody
os.environ["HAYSTACK_TELEMETRY_ENABLED"] = "False"

try:   # the adapter raises ImportError with the install command; `importorskip` skips only on ModuleNotFoundError
    from opendockit.integrations import haystack as adapter
    from opendockit.integrations import langchain
except ImportError:
    pytest.skip("needs the haystack and langchain extras", allow_module_level=True)

from haystack import Pipeline
from haystack.dataclasses import ByteStream


@pytest.fixture
def logged(monkeypatch) -> list[str]:
    """The warnings the component logs, as they are written (Haystack's logger takes the fields of a message by name)."""
    lines: list[str] = []
    monkeypatch.setattr(adapter._LOG, "warning", lambda message, **fields: lines.append(message.format(**fields)))
    return lines


@pytest.fixture
def files(tmp_path: Path) -> dict[str, Path]:
    documents = {"book.xlsx": builder.xlsx_bytes(), "report.docx": builder.docx_bytes(), "paper.pdf": builder.pdf_bytes(pages=2)}
    for name, data in documents.items():
        (tmp_path / name).write_bytes(data)
    return {name: tmp_path / name for name in documents}


class TestOpenDocKitConverter:
    def test_one_document_per_file_by_default(self, files):
        documents = adapter.OpenDocKitConverter().run(sources=[files["report.docx"], str(files["book.xlsx"])])["documents"]

        assert [document.meta["format"] for document in documents] == ["docx", "xlsx"]
        assert [document.meta["file_path"] for document in documents] == ["report.docx", "book.xlsx"]
        assert documents[0].content.startswith("# 1장 개요") and "## Sheet: " in documents[1].content

    def test_sections_mode_gives_the_same_pieces_as_the_other_loaders(self, files):
        """Same cut and same metadata as the LangChain loader, so an index built with either cites the same units."""
        documents = adapter.OpenDocKitConverter(mode="sections").run(sources=[files["book.xlsx"], files["paper.pdf"]])["documents"]
        expected = [document for name in ("book.xlsx", "paper.pdf")
                    for document in langchain.OpenDocKitLoader(files[name], mode="sections").load()]

        assert [document.content for document in documents] == [document.page_content for document in expected]
        assert [{key: value for key, value in document.meta.items() if key != "file_path"} for document in documents] == [
            {key: value for key, value in document.metadata.items() if key != "source"} for document in expected]

    def test_the_full_path_is_kept_only_when_asked(self, files):
        kept = adapter.OpenDocKitConverter(store_full_path=True).run(sources=[files["report.docx"]])["documents"][0]

        assert kept.meta["file_path"] == str(files["report.docx"])

    def test_a_byte_stream_is_named_by_its_meta_and_keeps_it(self):
        stream = ByteStream(builder.docx_bytes(), meta={"file_path": "/inbox/2026/report.docx", "team": "ops"})

        document = adapter.OpenDocKitConverter().run(sources=[stream])["documents"][0]

        assert document.meta["format"] == "docx" and document.meta["file_path"] == "report.docx" and document.meta["team"] == "ops"

    def test_a_byte_stream_without_a_name_is_read_by_its_content(self):
        document = adapter.OpenDocKitConverter().run(sources=[ByteStream(builder.xlsx_bytes())])["documents"][0]

        assert document.meta["format"] == "xlsx" and "file_path" not in document.meta

    def test_meta_is_one_mapping_for_all_or_one_for_each_source(self, files):
        sources = [files["report.docx"], files["book.xlsx"]]
        shared = adapter.OpenDocKitConverter().run(sources=sources, meta={"team": "ops"})["documents"]
        each = adapter.OpenDocKitConverter().run(sources=sources, meta=[{"team": "ops"}, {"team": "sales", "format": "sheet"}])["documents"]

        assert [document.meta["team"] for document in shared] == ["ops", "ops"]
        # what the caller gives is laid over what the conversion found
        assert [(document.meta["team"], document.meta["format"]) for document in each] == [("ops", "docx"), ("sales", "sheet")]

    def test_a_source_that_cannot_be_converted_is_left_out_with_a_warning(self, files, tmp_path, logged):
        """A damaged file and a missing one between two good ones: the pipeline that indexes a folder goes on, as with
        Haystack's own converters. The warning names the source and the kind of failure, never the content."""
        (tmp_path / "broken.docx").write_bytes(b"PK\x03\x04 secret words of the document")
        sources = [files["report.docx"], tmp_path / "broken.docx", tmp_path / "missing.pdf", files["book.xlsx"]]

        documents = adapter.OpenDocKitConverter().run(sources=sources)["documents"]

        assert [document.meta["format"] for document in documents] == ["docx", "xlsx"]
        assert len(logged) == 2 and "broken.docx" in logged[0] and "missing.pdf" in logged[1]
        assert "secret words" not in " ".join(logged)

    def test_a_file_over_the_size_limit_is_left_out(self, files, logged):
        options = ConvertOptions(max_file_bytes=10)

        documents = adapter.OpenDocKitConverter(options=options).run(sources=[files["report.docx"]])["documents"]

        assert not documents and "DocumentTooLargeError" in logged[0]

    def test_an_unknown_mode_is_refused(self):
        with pytest.raises(ValueError, match="mode must be"):
            adapter.OpenDocKitConverter(mode="pages")

    def test_a_pipeline_with_the_component_is_saved_and_loaded_with_its_options(self, files):
        pipeline = Pipeline()
        pipeline.add_component("converter", adapter.OpenDocKitConverter(mode="sections", options=ConvertOptions(max_chars=1000),
                                                                       store_full_path=True))

        loaded = Pipeline.loads(pipeline.dumps(), allowed_modules=["opendockit.integrations.haystack"])
        component = loaded.get_component("converter")

        assert (component.mode, component.store_full_path) == ("sections", True)
        assert component.options == replace(ConvertOptions(), max_chars=1000)
        assert len(loaded.run({"converter": {"sources": [files["book.xlsx"]]}})["converter"]["documents"]) >= 1

    def test_a_component_without_options_is_saved_and_loaded(self):
        component = adapter.OpenDocKitConverter.from_dict(adapter.OpenDocKitConverter().to_dict())

        assert component.options is None and component.mode == "single"

    def test_a_file_without_text_is_named_in_the_warning_that_it_was_left_out(self, tmp_path, monkeypatch):
        """Indexing a folder of scans: the log says which files gave nothing, as with the other loaders."""
        from opendockit.integrations import _documents

        lines: list[str] = []
        monkeypatch.setattr(_documents._LOG, "warning", lambda message, *fields: lines.append(message % fields))
        (tmp_path / "blank.pdf").write_bytes(builder.png_bytes(600, 800, seed=3))  # a picture, whatever its name says
        documents = adapter.OpenDocKitConverter().run(sources=[tmp_path / "blank.pdf"])["documents"]

        assert not documents and len(lines) == 1 and lines[0].startswith("blank.pdf gave no text and was left out")

    def test_what_is_no_source_is_left_out_like_a_file_that_cannot_be_read(self, files, logged):
        sources = [5, None, "a\x00b.txt", ByteStream("text, not bytes"), files["report.docx"]]

        documents = adapter.OpenDocKitConverter().run(sources=sources)["documents"]

        assert [document.meta["format"] for document in documents] == ["docx"] and len(logged) == 4

    def test_the_warning_for_a_stream_holds_none_of_its_bytes(self, logged):
        adapter.OpenDocKitConverter().run(sources=[ByteStream(b"PK\x03\x04 secret words", meta={"url": "https://example.org/a"})])

        assert logged == ["Could not convert a ByteStream. Skipping it. Error: CorruptedDocumentError"]

    def test_a_stream_without_a_name_is_read_as_its_mime_type_says(self):
        table = ByteStream(b"a,b\n1,2\n", mime_type="text/csv")
        page = ByteStream(b"<div><h2>Title</h2><p>text</p></div>", mime_type="text/html; charset=utf-8")
        plain = ByteStream(b"a,b\n1,2\n")

        documents = adapter.OpenDocKitConverter().run(sources=[table, page, plain])["documents"]

        assert [document.meta["format"] for document in documents] == ["csv", "html", "text"]
        assert documents[1].content.startswith("## Title") and all("file_path" not in document.meta for document in documents)

    def test_the_name_of_a_stream_says_what_it_is_and_its_options_are_used(self):
        stream = ByteStream(b"a,b\n1,2\n", meta={"file_path": "/inbox/table.csv"})

        document = adapter.OpenDocKitConverter(options=ConvertOptions(max_chars=None)).run(sources=[stream])["documents"][0]
        cut = adapter.OpenDocKitConverter(options=ConvertOptions(max_chars=1)).run(sources=[stream])["documents"]

        assert document.meta["format"] == "csv" and stream.meta == {"file_path": "/inbox/table.csv"}
        assert all(document.meta.get("exceeded") for document in cut)

    def test_the_meta_of_a_stream_goes_over_the_conversion_and_the_given_meta_over_both(self):
        stream = ByteStream(builder.docx_bytes(), meta={"file_path": "report.docx", "format": "from the stream", "team": "stream"})

        document = adapter.OpenDocKitConverter().run(sources=[stream], meta={"team": "given"})["documents"][0]

        assert (document.meta["format"], document.meta["team"]) == ("from the stream", "given")

    def test_a_path_is_read_by_the_converter_itself(self, files, monkeypatch):
        """Not read whole first: a file over the size limit is refused from its size."""
        read = []
        real = adapter.convert_file
        monkeypatch.setattr(adapter, "convert_file", lambda path, options: read.append(path) or real(path, options))
        monkeypatch.setattr(adapter, "convert", lambda *_: pytest.fail("a path is not read into memory by the adapter"))

        adapter.OpenDocKitConverter().run(sources=[files["report.docx"]])

        assert read == [files["report.docx"]]

    def test_options_of_another_type_are_refused_when_the_component_is_made(self):
        with pytest.raises(TypeError, match="options must be a ConvertOptions"):
            adapter.OpenDocKitConverter(options={"max_chars": 3})

    def test_only_the_options_that_were_changed_are_saved(self):
        saved = adapter.OpenDocKitConverter(options=ConvertOptions(max_chars=1000, keep_links=False)).to_dict()
        again = dict(saved)

        assert saved["init_parameters"]["options"] == {"max_chars": 1000, "keep_links": False}
        assert adapter.OpenDocKitConverter.from_dict(saved).options == ConvertOptions(max_chars=1000, keep_links=False)
        assert saved == again and isinstance(saved["init_parameters"]["options"], dict)  # the mapping given is left as it was

    def test_a_meta_list_of_another_length_than_the_sources_is_refused(self, files):
        with pytest.raises(ValueError, match="meta"):
            adapter.OpenDocKitConverter().run(sources=[files["report.docx"]], meta=[{}, {}])
