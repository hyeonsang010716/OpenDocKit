"""Haystack converter component.

    pip install "opendockit[haystack]"

    from haystack import Pipeline
    from opendockit.integrations.haystack import OpenDocKitConverter

    converter = OpenDocKitConverter(mode="sections")
    documents = converter.run(sources=["report.hwp", "book.xlsx"])["documents"]

    pipeline = Pipeline()
    pipeline.add_component("converter", OpenDocKitConverter())
"""

from dataclasses import asdict
import mimetypes
import os
from pathlib import Path
from typing import Any

from opendockit.converter import convert, convert_file
from opendockit.exceptions import ConversionError
from opendockit.integrations._documents import Mode, check_mode, pieces
from opendockit.models import ConvertOptions


try:
    from haystack import Document, component, default_from_dict, default_to_dict, logging
    from haystack.components.converters.utils import normalize_metadata
    from haystack.dataclasses import ByteStream
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError('OpenDocKit\'s Haystack integration needs haystack-ai: pip install "opendockit[haystack]"') from exc


__all__ = ["OpenDocKitConverter"]

_LOG = logging.getLogger(__name__)


@component
class OpenDocKitConverter:
    """Convert files to Markdown `Document`s.

    `sources` are paths or `ByteStream`s. `mode="single"` (the default) gives one Document per file; `mode="sections"`
    one per page, slide or sheet, with `section_kind`, `section_index` and `section_title` in its `meta`. Formats without
    physical units are one Document in either mode. The `meta` also has `file_path` (the name of the file, or its full
    path with `store_full_path=True`), `format`, the document's own `title` / `author` / counts, `warnings` and
    `exceeded` (see `opendockit.integrations.langchain.OpenDocKitLoader`); the `meta` of a `ByteStream` and the `meta`
    given to `run` are merged over it, the latter last.

    A source that cannot be read or converted is left out with a logged warning, as Haystack's own converters do: one
    damaged file does not stop the pipeline that indexes a folder. The warning names the source and the kind of
    failure, not the content of the file. A `ByteStream` without a name is read by its content, with its `mime_type`
    as the hint a file name would give (a page fetched from the web as `text/html`, a table as `text/csv`)
    (Pinned by: test_haystack.py::TestOpenDocKitConverter).
    """

    def __init__(self, *, mode: Mode = "single", options: ConvertOptions | None = None, store_full_path: bool = False) -> None:
        check_mode(mode)
        if options is not None and not isinstance(options, ConvertOptions):
            raise TypeError("options must be a ConvertOptions.")
        self.mode = mode
        self.options = options
        self.store_full_path = store_full_path

    def to_dict(self) -> dict[str, Any]:
        """The component for a saved pipeline: the options as a mapping of the fields that were set to something else
        than their default, so that a pipeline saved by one release keeps the defaults of the release that loads it."""
        options = None
        if self.options is not None:
            defaults = asdict(ConvertOptions())
            options = {name: value for name, value in asdict(self.options).items() if value != defaults.get(name)}
        return default_to_dict(self, mode=self.mode, options=options, store_full_path=self.store_full_path)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OpenDocKitConverter":
        parameters = data.get("init_parameters") or {}
        if isinstance(parameters.get("options"), dict):
            data = {**data, "init_parameters": {**parameters, "options": ConvertOptions(**parameters["options"])}}
        return default_from_dict(cls, data)

    @component.output_types(documents=list[Document])
    def run(self, sources: list[str | Path | ByteStream],
            meta: dict[str, Any] | list[dict[str, Any]] | None = None) -> dict[str, list[Document]]:
        """`meta` is one mapping for every Document, or one for each source."""
        documents: list[Document] = []
        for source, given in zip(sources, normalize_metadata(meta, sources_count=len(sources)), strict=True):
            own: dict[str, Any] = {}
            shown: str | None = None  # the name the source goes by: in the meta, and in a warning
            try:
                if isinstance(source, ByteStream):
                    own = dict(source.meta)
                    path = own.get("file_path")
                    if isinstance(path, str | os.PathLike) and str(path):
                        shown = str(path) if self.store_full_path else os.path.basename(str(path))
                    result = convert(source.data, os.path.basename(str(path)) if shown else _name_for(source.mime_type), self.options)
                else:
                    shown = str(source) if self.store_full_path else os.path.basename(str(source))
                    # read by the converter itself: a file over the size limit is refused before it is read
                    result = convert_file(Path(source), self.options)
            except (ConversionError, OSError, TypeError, ValueError) as exc:
                # TypeError, ValueError: what is no source at all (a number, a path with a NUL in it, a stream of text)
                _LOG.warning("Could not convert {source}. Skipping it. Error: {error}",
                             source=shown or ("a ByteStream" if isinstance(source, ByteStream) else type(source).__name__),
                             error=type(exc).__name__)
                continue
            if shown:
                own["file_path"] = shown
            # the name goes to `pieces` for the warning it logs about a file that gave no text, not into the meta
            for text, metadata in pieces(result, shown, self.mode):
                metadata.pop("source", None)
                documents.append(Document(content=text, meta={**metadata, **own, **given}))
        return {"documents": documents}


def _name_for(mime_type: str | None) -> str | None:
    """A file name that says what a nameless stream of this type is, for the formats told by a name and not by their
    bytes (CSV, HTML, Markdown). None when the type says nothing."""
    if not isinstance(mime_type, str):
        return None
    extension = mimetypes.guess_extension(mime_type.split(";", 1)[0].strip().lower())
    return f"stream{extension}" if extension else None
