"""The `OpenDocKit` component of the Langflow extension (`opendockit.integrations.langflow`).

Langflow imports this file by its path and registers the component classes defined in it, so the class is defined here and
the file holds everything the component needs besides OpenDocKit and lfx. Langflow also runs this source again, for the
palette and from every saved flow, and then runs only its imports and definitions: the imports are plain, as in Langflow's
own components. A guard that raised its own ImportError was skipped, and the palette entry failed with "name
'BaseFileComponent' is not defined" (Pinned by: test_langflow.py::TestFromItsSource). It runs in Langflow 1.13 or later.
"""

import asyncio
import logging
from pathlib import Path

from lfx.base.data.base_file import BaseFileComponent
from lfx.base.data.storage_utils import read_file_bytes
from lfx.io import DropdownInput, Output
from lfx.schema.data import Data
from lfx.services.deps import get_settings_service
from lfx.utils.async_helpers import delegates_to, run_until_complete
from lfx.utils.file_path_security import LocalFileAccessError

from opendockit.converter import convert, read_limited
from opendockit.detect import SUPPORTED_EXTENSIONS
from opendockit.exceptions import ConversionError
from opendockit.integrations._documents import pieces, text_options
from opendockit.isolated import IsolatedConverter
from opendockit.models import ConversionResult, ConvertOptions


_LOG = logging.getLogger(__name__)

# What the Rows input offers, and the mode of the adapters' `pieces` each one is.
ONE_PER_FILE = "One per file"
ONE_PER_SECTION = "One per page, slide or sheet"
_MODES = {ONE_PER_FILE: "single", ONE_PER_SECTION: "sections"}

# Fixed sentences, as in the Dify plugin: the warnings that say why can quote the document, and an error never does. Nor
# does it name a path of the server: what the system says about a file it cannot read does.
NO_TEXT = ("No text could be extracted from this file. It may be empty, or hold only scanned pages or pictures, which need "
           "OCR.")
NOT_READ = "The file could not be read."
NO_WORKER = "No worker process could be started to convert the file."
NO_LIBRARY = "A library needed to read this format could not be loaded."

# The value of a key in a row whose document has none, by the type it has in the other rows of the run.
_EMPTY: dict[type, object] = {str: "", int: 0, float: 0.0, bool: False}


class OpenDocKitComponent(BaseFileComponent):
    """Convert the files given to Markdown, one file at a time, each in a worker process of its own.

    Every row has the Markdown as `text`, the `file_path` Langflow gave, and the metadata of the other adapters: `source`
    (the file name), `format`, what the document says about itself (`title`, `author`, `page_count`, ...), `warnings` and
    `exceeded` when there is something to say, and with one row per page, slide or sheet `section_kind`, `section_index`
    and `section_title`.
    """

    display_name = "OpenDocKit"
    description = (
        "Read documents as Markdown on this server, with no model and no outside service: PDF, Word, PowerPoint, Excel, "
        "Hangul (HWP, HWPX), OpenDocument, RTF, EPUB, HTML, mail and the old .doc, .ppt and .xls."
    )
    documentation = "https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#langflow"
    icon = "FileText"
    name = "OpenDocKit"

    # Every extension the converter reads. Picture files are not offered: without a vision model they hold no text
    # (Pinned by: test_langflow.py::TestTheExtension::test_picture_files_are_not_offered).
    VALID_EXTENSIONS = sorted(extension.removeprefix(".") for extension in SUPPORTED_EXTENSIONS)

    inputs = [
        *BaseFileComponent.get_base_inputs(),
        DropdownInput(
            name="rows",
            display_name="Rows",
            options=list(_MODES),
            value=ONE_PER_FILE,
            info=(
                "One row per file, or one per page, slide or sheet, with its number in the metadata for citations. A "
                "document without pages (Word, HWP, HTML) is one row either way."
            ),
        ),
    ]

    outputs = [
        Output(display_name="Raw Content", name="message", method="load_files_message"),
        *BaseFileComponent.get_base_outputs(),
    ]

    @delegates_to("aprocess_files")
    def process_files(self, file_list: list[BaseFileComponent.BaseFile]) -> list[BaseFileComponent.BaseFile]:
        return run_until_complete(self.aprocess_files(file_list))

    def _load_files_paths_cache_key(self) -> tuple:
        # A component that is run again keeps what it read for the same files; what it read depends on Rows too. Langflow's
        # key ends with a flag it leaves out where it looks for the same files, and Rows goes before it
        # (Pinned by: test_langflow.py::TestReading::test_changing_rows_reads_the_files_again).
        key = super()._load_files_paths_cache_key()
        return (*key[:-1], getattr(self, "rows", ONE_PER_FILE), key[-1])

    async def aprocess_files(self, file_list: list[BaseFileComponent.BaseFile]) -> list[BaseFileComponent.BaseFile]:
        # One worker process a file, made for this run and closed when its files are done, failed or not: a file built to
        # expand to gigabytes or to run for minutes ends its worker, not Langflow (Pinned by: test_langflow.py::TestWorkers).
        # Known accepted gap: Langflow shields file loading from the cancelling of a run (`aload_files_base`), so the
        # files of a cancelled run are still converted, as its own File component still reads them.
        mode = _MODES.get(getattr(self, "rows", ONE_PER_FILE), "single")
        converter = _new_converter()
        rows: list[Data] = []
        try:
            for file in file_list:
                rows.extend(await self._read(file, converter, mode))
        finally:
            if converter is not None:
                await converter.aclose()
        _same_keys(rows)
        return self.rollup_data(file_list, rows)

    async def _read(self, file: BaseFileComponent.BaseFile, converter: IsolatedConverter | None, mode: str) -> list[Data]:
        name = file.path.name
        options = text_options(name)
        # Every failure of one file is a fixed sentence after its name, and Silent Errors leaves that file out; anything
        # else is a bug, and is raised as it is (Pinned by: test_langflow.py::TestFailures).
        try:
            data = await self._content(file.path, options)
        except OSError:
            return self._failed(name, NOT_READ)
        try:
            result = await _convert(converter, data, name, options)
        except ConversionError as exc:
            return self._failed(name, str(exc))
        except OSError:
            return self._failed(name, NO_WORKER)
        except ImportError:
            return self._failed(name, NO_LIBRARY)
        rows = [Data(data={**metadata, "text": text, self.SERVER_FILE_PATH_FIELDNAME: str(file.path)})
                for text, metadata in pieces(result, name, mode)]
        if not rows:
            # An empty row breaks embedding calls, and no row would make a scan vanish without a word
            # (Pinned by: test_langflow.py::TestFailures::test_a_file_without_text_fails_with_a_fixed_sentence).
            return self._failed(name, NO_TEXT)
        if result.exceeded:
            self.log(f"{name}: only the first {options.max_chars:,} characters were read.")
        return rows

    async def _content(self, path: Path, options: ConvertOptions) -> bytes:
        # Langflow's file paths: a local file it has already checked (`_validate_and_resolve_paths`), or under S3 a storage
        # key, read through Langflow's storage as its own File component reads one. A local file is read only up to the size
        # limit, so that a file over it is refused without reading all of it (Pinned by: test_langflow.py::TestLangflowStillDecides,
        # TestFailures::test_a_file_over_the_size_limit_is_refused_without_being_read_whole).
        if get_settings_service().settings.storage_type == "s3":
            return await _from_storage(path)
        return await asyncio.to_thread(_read_local, path, options.max_file_bytes)

    def _failed(self, name: str, reason: str) -> list[Data]:
        message = f"{name}: {reason}"
        self.log(message)
        if not self.silent_errors:
            # Without what it was raised from: Langflow shows the trace of a failed component and logs it, and the error a file
            # failed with names its path, its bucket or its key (Pinned by: test_langflow.py::TestLangflowStillDecides::
            # test_a_storage_failure_is_a_fixed_sentence_and_silent_errors_skip_it).
            raise ValueError(message) from None
        return []


def _new_converter() -> IsolatedConverter | None:
    # As in the Dify plugin: a runtime that cannot make a worker pool at all converts in a thread of Langflow, without the
    # worker's limits. A worker that fails to start later fails its file
    # (Pinned by: test_langflow.py::TestWorkers::test_a_runtime_that_cannot_make_a_worker_pool_still_converts).
    try:
        return IsolatedConverter(workers=1)
    except (OSError, NotImplementedError):
        _LOG.warning("No worker pool could be made; files are converted in the Langflow process, without limits.")
        return None


async def _convert(converter: IsolatedConverter | None, data: bytes, name: str, options: ConvertOptions) -> ConversionResult:
    if converter is None:
        return await asyncio.to_thread(convert, data, name, options)
    return await converter.convert(data, name, options)


def _same_keys(rows: list[Data]) -> None:
    """Give every row of a run the keys of all of them. Langflow makes the Files table of the rows, where a key a row lacks
    was NaN, and an integer beside it a float: a run of a DOCX and a PPTX gave the slides `title` NaN and `section_index`
    1.0, which JSON cannot hold. A row gets the empty value of the type the key has elsewhere (`_EMPTY`)
    (Pinned by: test_langflow.py::TestReading::test_rows_of_different_documents_have_the_same_keys)."""
    empty: dict[str, object] = {}
    for row in rows:
        for key, value in row.data.items():
            empty.setdefault(key, _EMPTY.get(type(value), ""))
    for row in rows:
        for key, value in empty.items():
            row.data.setdefault(key, value)


async def _from_storage(path: Path) -> bytes:
    """The file under a storage key, or an `OSError` that says only that it could not be read.

    Langflow's storage raises more than `OSError`: a `ValueError` for a key it cannot parse, a `RuntimeError` when no storage
    service is there, and the S3 client's own errors (a denied or unreachable bucket) as they are. Their messages name the
    bucket, the key or the server, and they went past Silent Errors and into the run's error. Each is a file that could not
    be read, and only the name of the error is logged. A path Langflow refuses (`LocalFileAccessError`) is its own decision
    and is raised as it is, and so is an error of code calling code wrongly (`TypeError`, `AttributeError`, `NameError`): a
    `read_file_bytes` that changed would otherwise leave out every file under Silent Errors without a word
    (Pinned by: test_langflow.py::TestLangflowStillDecides::test_a_storage_failure_is_a_fixed_sentence_and_silent_errors_skip_it,
    test_a_storage_key_langflow_refuses_is_not_skipped, test_a_fault_of_the_code_reading_the_storage_is_raised).
    """
    try:
        return await read_file_bytes(str(path))
    except (LocalFileAccessError, OSError, TypeError, AttributeError, NameError):
        raise
    except Exception as exc:   # any other failure of the storage is a file that could not be read
        _LOG.warning("Langflow's storage could not read %s (%s).", path.name, type(exc).__name__)
        raise OSError("The storage could not read the file.") from exc


def _read_local(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        return read_limited(stream, limit)
