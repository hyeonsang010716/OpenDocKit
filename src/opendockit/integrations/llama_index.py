"""LlamaIndex reader.

    pip install "opendockit[llamaindex]"

    from llama_index.core import SimpleDirectoryReader
    from opendockit.integrations.llama_index import OpenDocKitReader

    reader = OpenDocKitReader(mode="sections")
    docs = reader.load_data("report.hwp")
    docs = SimpleDirectoryReader("inbox", file_extractor=dict.fromkeys([".hwp", ".hwpx", ".pdf", ".xlsx"], reader)).load_data()

`to_documents` gives the same Documents for a result converted another way (pictures described or tables corrected by a
vision model, `IsolatedConverter`).
"""

from collections.abc import Callable, Iterable
import os
from pathlib import Path
from typing import Any

from opendockit.converter import convert, convert_file, read_limited
from opendockit.integrations._documents import Mode, check_mode, pieces, text_options
from opendockit.models import ConversionResult, ConvertOptions


try:
    from llama_index.core.readers.base import BaseReader
    from llama_index.core.schema import Document
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError('OpenDocKit\'s LlamaIndex integration needs llama-index-core: pip install "opendockit[llamaindex]"') from exc


__all__ = ["OpenDocKitReader", "to_documents"]

# Metadata kept off the text LlamaIndex embeds and puts in front of every node it sends to the LLM. The warnings are a line
# per warning: a workbook with 80 hidden sheets had 5,269 characters of them in every node, and `SentenceSplitter` refused
# the document ('Metadata length (1132) is longer than chunk size (1024)'); they are about the conversion, not the content,
# and so is `exceeded`. The path is kept for the LLM, which cites it, and off the embedding: it is the same folder names in
# every node and says nothing of what the node holds; nor does the date of the last change (`modified`). The headings of a
# chunk are in its text already, and its place in the document (`start`, `end`) is for a program. Format, title, page and
# section stay in both
# (Pinned by: test_integrations.py::TestLlamaIndexReader::test_warnings_and_the_path_are_kept_out_of_the_text_that_is_embedded).
_NOT_FOR_THE_LLM = ("warnings", "exceeded", "headings", "start", "end")
_NOT_EMBEDDED = (*_NOT_FOR_THE_LLM, "source", "modified")


def to_documents(result: ConversionResult, source: str | os.PathLike[str] | None = None, *, mode: Mode = "single",
                 max_length: int | None = None, length: Callable[[str], int] | None = None,
                 extra_info: dict[str, Any] | None = None) -> list[Document]:
    """The `Document`s `OpenDocKitReader` gives, from a result converted another way: by `aconvert` with a describer or a
    refiner, which the reader does not call (they are paid calls), or by `IsolatedConverter`. `source` is the `source` of the
    metadata and `extra_info` is merged over it; the modes and the metadata are the reader's.

        result = await aconvert(data, "report.pdf", refiner=OpenAIRefiner())
        docs = to_documents(result, "report.pdf", mode="chunks")
    """
    check_mode(mode, max_length, length)
    return [Document(text=text, metadata={**metadata, **(extra_info or {})},
                     excluded_embed_metadata_keys=list(_NOT_EMBEDDED), excluded_llm_metadata_keys=list(_NOT_FOR_THE_LLM))
            for text, metadata in pieces(result, None if source is None else str(source), mode, max_length, length)]


class OpenDocKitReader(BaseReader):
    """Read a file as Markdown `Document`s.

    `mode="single"` (the default) gives one Document per file; `mode="sections"` one per page, slide or sheet, with
    `section_kind`, `section_index` and `section_title` in the metadata. Formats without physical units are one Document in
    either mode. `mode="chunks"` gives the pieces of `ConversionResult.chunks`, ready to embed: at most `max_length` (1,000)
    characters, or whatever `length` counts, each under its headings and a piece of a table with its header. Their metadata
    has `headings`, `start` and `end` besides the page, slide or sheet, and they are not to be split again.

    The metadata also has `source`, `format`, the document's own `title` / `author` / counts, `warnings` and `exceeded` (see
    `opendockit.integrations.langchain.OpenDocKitLoader`); `extra_info` is merged over it, as
    `SimpleDirectoryReader` expects. `warnings`, `exceeded`, `headings`, `start` and `end` are left out of the text that is
    embedded and sent to the LLM, and `source` out of the embedded text. Without `options` a file is read up to 10,000,000 characters and its
    pictures are not decoded. A file that cannot be converted raises `opendockit.ConversionError`.
    """

    def __init__(self, *, mode: Mode = "single", options: ConvertOptions | None = None,
                 max_length: int | None = None, length: Callable[[str], int] | None = None) -> None:
        check_mode(mode, max_length, length)
        self.mode = mode
        self.options = options
        self.max_length = max_length
        self.length = length

    def lazy_load_data(self, file: str | os.PathLike[str], extra_info: dict[str, Any] | None = None, *, fs: Any = None,
                       **_: Any) -> Iterable[Document]:
        """`fs` is the fsspec file system `SimpleDirectoryReader` passes on when it was given one: the file is then read
        through it (a bucket, an archive, memory) instead of from the local disk. It is read only up to `max_file_bytes`: read
        whole, a file over the limit was held in memory before it was refused
        (Pinned by: test_integrations.py::TestLlamaIndexReader::test_file_from_a_file_system_is_read_only_up_to_the_size_limit)."""
        path = Path(file)
        options = self.options or text_options(path.name)
        if fs is None:
            result = convert_file(path, options)
        else:
            with fs.open(str(file), "rb") as stream:
                data = read_limited(stream, options.max_file_bytes)
            result = convert(data, path.name, options)
        yield from to_documents(result, str(file), mode=self.mode, max_length=self.max_length, length=self.length,
                                extra_info=extra_info)

    def load_data(self, file: str | os.PathLike[str], extra_info: dict[str, Any] | None = None, *, fs: Any = None,
                  **_: Any) -> list[Document]:
        return list(self.lazy_load_data(file, extra_info, fs=fs))
