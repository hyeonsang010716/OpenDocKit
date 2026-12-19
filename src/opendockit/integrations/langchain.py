"""LangChain document loader and blob parser.

    pip install "opendockit[langchain]"

    from opendockit.integrations.langchain import OpenDocKitLoader

    docs = OpenDocKitLoader("report.hwp").load()                         # one Document for the file
    docs = OpenDocKitLoader(["a.pdf", "b.xlsx"], mode="sections").load()   # one per page / slide / sheet
    docs = OpenDocKitLoader("report.hwp", mode="chunks").load()          # cut for search, ready to embed

`OpenDocKitParser` does the same for a `Blob`, for use with `GenericLoader` and other blob loaders, and `to_documents` for a
result converted another way (pictures described or tables corrected by a vision model, `IsolatedConverter`).
"""

from collections.abc import Callable, Iterator, Sequence
import os
from pathlib import Path

from opendockit.converter import convert, convert_file, read_limited
from opendockit.integrations._documents import Mode, check_mode, pieces, text_options
from opendockit.models import ConversionResult, ConvertOptions


try:
    from langchain_core.document_loaders import BaseBlobParser, BaseLoader, Blob
    from langchain_core.documents import Document
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError('OpenDocKit\'s LangChain integration needs langchain-core: pip install "opendockit[langchain]"') from exc


__all__ = ["OpenDocKitLoader", "OpenDocKitParser", "to_documents"]


def to_documents(result: ConversionResult, source: str | os.PathLike[str] | None = None, *, mode: Mode = "single",
                 max_length: int | None = None, length: Callable[[str], int] | None = None) -> list[Document]:
    """The `Document`s `OpenDocKitLoader` gives, from a result converted another way: by `aconvert` with a describer or a
    refiner, which the loader does not call (they are paid calls), or by `IsolatedConverter`. `source` is the `source` of the
    metadata; the modes and the metadata are the loader's.

        result = await aconvert(data, "report.pdf", refiner=OpenAIRefiner())
        docs = to_documents(result, "report.pdf", mode="chunks")
    """
    check_mode(mode, max_length, length)
    return [Document(page_content=text, metadata=metadata)
            for text, metadata in pieces(result, None if source is None else str(source), mode, max_length, length)]


class OpenDocKitLoader(BaseLoader):
    """Load files as Markdown `Document`s.

    `mode="single"` (the default) gives one Document per file; `mode="sections"` one per page, slide or sheet, with
    `section_kind`, `section_index` and `section_title` in the metadata (for citations such as "page 3"). Formats without
    physical units — DOCX, HWP, HTML — are one Document in `single` and `sections` mode.

    `mode="chunks"` gives the pieces of `ConversionResult.chunks`, ready to embed: at most `max_length` (1,000) characters, or
    whatever `length` counts, each under its headings and a piece of a table with its header. Their metadata has `headings`,
    `start` and `end` besides the page, slide or sheet. Do not split them again.

    The metadata also has `source`, `format`, what the document says about itself (`title`, `author`, `page_count`, …),
    `warnings` (one line each) when the converter raised any, and `exceeded` when `options.max_chars` stopped the conversion
    (also logged). Without `options` a file is read up to 10,000,000 characters and its pictures are not decoded.
    A file that cannot be converted raises the `opendockit.ConversionError` that `convert_file` raises.
    """

    def __init__(self, file_path: str | os.PathLike[str] | Sequence[str | os.PathLike[str]], *,
                 mode: Mode = "single", options: ConvertOptions | None = None,
                 max_length: int | None = None, length: Callable[[str], int] | None = None) -> None:
        check_mode(mode, max_length, length)
        single = isinstance(file_path, (str, os.PathLike))
        self.file_paths = [Path(file_path)] if single else [Path(path) for path in file_path]
        self.mode = mode
        self.options = options
        self.max_length = max_length
        self.length = length

    def lazy_load(self) -> Iterator[Document]:
        for path in self.file_paths:
            result = convert_file(path, self.options or text_options(path.name))
            yield from to_documents(result, path, mode=self.mode, max_length=self.max_length, length=self.length)


class OpenDocKitParser(BaseBlobParser):
    """Parse a `Blob` into Markdown `Document`s; see `OpenDocKitLoader` for the modes and the metadata.

    The format is detected from the content; the blob's path, when it has one, is only a hint and the `source`.
    """

    def __init__(self, *, mode: Mode = "single", options: ConvertOptions | None = None,
                 max_length: int | None = None, length: Callable[[str], int] | None = None) -> None:
        check_mode(mode, max_length, length)
        self.mode = mode
        self.options = options
        self.max_length = max_length
        self.length = length

    def lazy_parse(self, blob: Blob) -> Iterator[Document]:
        source = blob.source
        name = Path(str(blob.path)).name if blob.path else None
        options = self.options or text_options(name)
        if blob.data is not None:   # already in memory (bytes, or text that `as_bytes` encodes)
            data = blob.as_bytes()
        else:
            # A blob backed by a file is read only up to `max_file_bytes`: `as_bytes()` read it whole before the size limit
            # refused it (Pinned by: test_integrations.py::TestLangChainLoader::test_parser_reads_a_blob_only_up_to_the_size_limit).
            with blob.as_bytes_io() as stream:
                data = read_limited(stream, options.max_file_bytes)
        result = convert(data, name, options)
        for text, metadata in pieces(result, source, self.mode, self.max_length, self.length):
            yield Document(page_content=text, metadata={**blob.metadata, **metadata})
