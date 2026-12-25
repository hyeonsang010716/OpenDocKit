"""`opendockit FOLDER -o RESULTS`: every document of a folder converted to a file of its own (docs/options.md, A folder).

Each file is converted in a worker process, so one that hangs or takes all memory is a failure of that file and not of the
run, and the next is converted. A result is written to a temporary file and then given its name: a run that is stopped
leaves no half of a result, which the next run would take for a finished one and leave as it is. The conversion of one
file (`cli.main`) does not go through here.
"""

from collections.abc import Awaitable, Callable, Iterator
import contextlib
from dataclasses import dataclass, field
import errno
import os
from pathlib import Path
import tempfile
import unicodedata

from opendockit import ConversionError, ConversionResult, ConvertOptions, IsolatedConverter
from opendockit._compat import sum
from opendockit.converter import read_file
from opendockit.detect import IMAGE_EXTENSIONS, SUPPORTED_EXTENSIONS, extension_of


if os.name == "nt":
    from opendockit import _windows
else:
    _windows = None

# Wider than the defaults of `IsolatedConverter`, which are for a server: here somebody waits for the files of their own
_TIMEOUT = 600.0
_MEMORY_LIMIT = 4 * 1024**3
# The results folder takes nothing more: the next file would be converted, and its pictures paid for, in vain
_NO_MORE = frozenset((errno.ENOSPC, errno.EROFS, errno.EDQUOT)) if hasattr(errno, "EDQUOT") else frozenset((errno.ENOSPC, errno.EROFS))
_JUNCTION = 0xA0000003   # IO_REPARSE_TAG_MOUNT_POINT, for `os.path.isjunction` of Python 3.12


@dataclass
class Run:
    """What became of the files so far."""

    converted: int = 0
    there: int = 0                                            # left as they are, without `--overwrite`
    passed_over: dict[str, int] = field(default_factory=dict)   # extension → files that are not converted
    failures: list[tuple[str, str]] = field(default_factory=list)
    incomplete: list[tuple[str, str]] = field(default_factory=list)   # results with something the model gave nothing for, and what
    cut: list[str] = field(default_factory=list)              # documents longer than the character limit
    results_inside: str | None = None                         # the results folder, when it was passed over in the walk
    unread_pictures: bool = False


class ResultsFolderFull(Exception):
    """The results folder takes nothing more."""


@dataclass
class Folder:
    """The folder to convert and how. `ask` has the vision models correct the tables and, with
    `pictures`, describe the pictures; `body` is what is written of a result; `say` prints a
    line for the person; `unreadable` and `unwritable` say why a file could not be read or written."""

    source: Path
    target: Path
    suffix: str
    overwrite: bool
    options: ConvertOptions | None
    ask: Callable[[ConversionResult], Awaitable[ConversionResult]] | None
    pictures: bool
    body: Callable[[ConversionResult], str]
    lists_warnings: bool
    say: Callable[[str], None]
    unreadable: Callable[[Path, OSError], str]
    unwritable: Callable[[Path], str]

    def __post_init__(self) -> None:
        self._results: dict[str, list[str]] = {}   # the results of this run by their folded names
        self._safe: dict[str, bool] = {}           # folder of results → whether it is outside the documents
        self._target_inside = _inside(_system(self.target), _system(self.source))

    async def convert(self, run: Run) -> None:
        documents = list(self._documents(run))
        converter = IsolatedConverter(timeout=_TIMEOUT, memory_limit=_MEMORY_LIMIT)
        try:
            for number, name in enumerate(documents, start=1):
                target = _below(self.target, f"{name}{self.suffix}")
                reason = self._refused(name, target)
                if reason:
                    self._fail(run, name, reason)
                    continue
                if os.path.lexists(target) and not self.overwrite:
                    run.there += 1
                else:
                    self.say(f"[{number}/{len(documents)}] {name}")
                    if not await self._convert_one(converter, name, target, run):
                        continue
                self._results.setdefault(_folded(name), []).append(target)
        finally:
            await converter.aclose()

    def _refused(self, name: Path, target: str) -> str | None:
        """Why the result may not be written at `target`, before anything is converted."""
        parent = os.path.dirname(target)
        if parent not in self._safe:
            # A results folder above the documents, or a link in it, can lead back among them, where a document can have the
            # name of a result (Pinned by: test_cli_folder.py::TestDocumentsAreSafe)
            self._safe[parent] = (not _inside(parent, _system(self.source))
                                  or (self._target_inside and _inside(parent, _system(self.target))))
        if not self._safe[parent]:
            return "Its result would be written among the documents. Choose another folder for the results."
        if os.path.isdir(target):
            return "A folder has the name of its result."
        # Two names that differ in case only can be one name in the folder of the results, and not on Linux: the files are asked
        # (Pinned by: test_cli_folder.py::TestResults::test_two_names_that_differ_in_case)
        if any(_is(target, other) for other in self._results.get(_folded(name), ())):
            return "Another document has the same name for the system, and its result is kept."
        return None

    async def _convert_one(self, converter: IsolatedConverter, name: Path, target: str, run: Run) -> bool:
        source = Path(_below(self.source, name))
        try:
            data, _ = read_file(source, self.options)
        except ConversionError as exc:
            return self._fail(run, name, f"[{exc.code}] {exc}")
        except OSError as error:
            return self._fail(run, name, self.unreadable(source, error))
        try:
            result = await converter.convert(data, name.name, self.options)
        except ConversionError as exc:
            return self._fail(run, name, f"[{exc.code}] {exc}")
        except ImportError as exc:   # a reader library that cannot be imported: a fixed sentence
            return self._fail(run, name, str(exc))
        except OSError:
            return self._fail(run, name, "The process that converts it could not be started.")
        if self.ask is not None and (result.page_pictures or (self.pictures and result.images)):
            pages = sum(1 for page in result.page_pictures if page.data)
            result = await self.ask(result)
            if (reason := self._unanswered(run, name, pages, result)) is not None:
                return self._fail(run, name, reason)
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if not _write_whole(target, self.body(result), replace=self.overwrite):
                return self._fail(run, name, "A file with the name of its result appeared meanwhile, and is kept.")
        except OSError as exc:
            self._fail(run, name, self.unwritable(Path(target)))
            if exc.errno in _NO_MORE:
                raise ResultsFolderFull from exc
            return False
        run.converted += 1
        if result.exceeded:
            run.cut.append(str(name))
        if self.lists_warnings:
            for warning in result.warnings:
                self.say(f"[warning] {warning}")
        run.unread_pictures |= bool(result.images) and "needs_ocr" in result.warning_codes
        return True

    def _unanswered(self, run: Run, name: Path, pages: int, result: ConversionResult) -> str | None:
        """Why nothing is written for a file of which no call was answered: written, it would stay, as the next run leaves a
        result that is there as it is (Pinned by: test_cli_folder.py::TestDescribing::test_a_file_whose_calls_all_fail_has_no_result).
        What was answered is paid for, so one answer is enough to write it, and what is missing is said
        (Pinned by: test_tables.py::TestCommandLine::test_a_folder_keeps_what_was_answered).
        `pages`: the pages that could be asked about. One that could not be drawn is no failed call."""
        refined = pages - sum(1 for page in result.page_pictures if page.data)
        unrefined = sum(1 for page in result.page_pictures if page.failed and page.data)
        undescribed = sum(1 for image in result.images if image.failed) if self.pictures else 0
        described = len(result.images) - undescribed if self.pictures else 0
        if (unrefined or undescribed) and not refined and not described:
            what = "page" if not undescribed else "picture" if not unrefined else "page and picture"
            return f"The vision model call failed for every {what}, so no result was written."
        if unrefined:
            run.incomplete.append((str(name), f"{unrefined} page(s)"))
        if result.heading_levels_missing:
            run.incomplete.append((str(name), "the levels of the headings"))
        if undescribed:
            run.incomplete.append((str(name), f"{undescribed} picture(s)"))
        return None

    def _fail(self, run: Run, name: Path, reason: str) -> bool:
        run.failures.append((str(name), reason))
        self.say(f"[failed] {name}: {reason}")
        return False

    def _documents(self, run: Run) -> Iterator[Path]:
        """The files to convert, as paths below the folder, in the order of their names. Links to folders are not followed, and
        hidden files and those Office and Windows keep for themselves (`~$report.docx`, `desktop.ini`) are not looked at.
        Pictures are converted only when a model describes them: nothing else of them would be text."""
        wanted = SUPPORTED_EXTENSIONS | IMAGE_EXTENSIONS if self.pictures else SUPPORTED_EXTENSIONS
        top, results = _system(self.source), _system(self.target)

        def unreadable(error: OSError) -> None:
            self._fail(run, Path(os.path.relpath(error.filename or top, top)), "Could not read the folder.")

        for folder, folders, files in os.walk(top, onerror=unreadable):
            kept = []
            for name in sorted(folders):
                path = os.path.join(folder, name)
                if _is(path, results):
                    run.results_inside = os.path.relpath(path, top)
                elif not name.startswith(".") and not _is_junction(path):
                    kept.append(name)
            folders[:] = kept
            for name in sorted(files):
                if name.startswith((".", "~$")) or name.lower() == "desktop.ini":
                    continue
                extension = extension_of(name)
                path = os.path.join(folder, name)
                # A pipe would be waited on for ever. A link that leads nowhere is tried, and fails as a file that cannot be read
                special = os.path.exists(path) and not os.path.isfile(path)
                if extension in wanted and not special:
                    yield Path(os.path.relpath(path, top))
                else:
                    kind = "no file" if special else extension or "no extension"
                    run.passed_over[kind] = run.passed_over.get(kind, 0) + 1


def summary(run: Run) -> list[str]:
    """What the run came to, the failures named again: they are far up among the lines of a long run."""
    lines = [f"Converted: {run.converted}. Failed: {len(run.failures)}."]
    if run.there:
        lines.append(f"Already there and left as they are: {run.there} (add --overwrite to convert them again).")
    if run.passed_over:
        kinds = sorted(run.passed_over.items(), key=lambda kind: (-kind[1], kind[0]))
        more = f", and {len(kinds) - 10} other kind(s)" if len(kinds) > 10 else ""
        lines.append(f"Not converted, as their kind is not: {sum(run.passed_over.values())} "
                     f"({', '.join(f'{kind}: {count}' for kind, count in kinds[:10])}{more}).")
    if run.results_inside:
        lines.append(f"Not looked at, as it is the folder for the results: {run.results_inside}")
    lines.extend(f"[cut] {name}: longer than the character limit. Add --max-chars none --overwrite to convert all of it."
                 for name in run.cut)
    lines.extend(f"[incomplete] {name}: the vision model call failed for {what}. Add --overwrite to convert it again."
                 for name, what in run.incomplete)
    lines.extend(f"[failed] {name}: {reason}" for name, reason in run.failures)
    return lines


def check_writable(target: Path) -> None:
    """Make the folder for the results and write a file in it, removed at once; an `OSError` when that cannot be done."""
    os.makedirs(_system(target), exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".od-", dir=_system(target))
    os.close(descriptor)
    os.unlink(temporary)


def _system(path: Path) -> str:
    """`path` as the system is asked for it: the full path, as the folder of a bare name is "" otherwise, and on Windows always
    the long form, as the names below it can be of any length. A `..` stays: after a link it is not the folder before it."""
    if _windows is not None:
        return _windows.long_path(str(path))
    return str(path) if path.is_absolute() else os.path.join(os.getcwd(), path)


def _below(folder: Path, name: object) -> str:
    """The file `name`, a path below `folder` as the folder lists it, as the system is asked for it.

    The name is joined to the folder as the system takes the folder, not to the folder as it was typed. Windows takes the
    spaces and periods from the end of a path, so `"out "` is the folder `out`; in `"out \\a.md"` the space is no longer at
    the end and stays, and the long form is taken as it is written. The files of a folder typed with a space at its end
    were so looked for, and the results written, in another folder, whose name really ends in the space: the documents
    could not be read, and the results were where the command line does not find them by that name, beside an empty `out`
    (Pinned by: test_cli_folder.py::TestFolderNamedWithASpaceAtItsEnd)."""
    return os.path.join(_system(folder), name)


def _folded(name: Path) -> str:
    return unicodedata.normalize("NFC", str(name)).casefold()


def _is(one: str, other: str) -> bool:
    try:
        return os.path.samefile(one, other)
    except OSError:
        return False


def _inside(path: str, folder: str) -> bool:
    """Whether `path`, which need not be there yet, is `folder` or below it, links followed."""
    path = os.path.realpath(path)
    while True:
        if _is(path, folder):
            return True
        above = os.path.dirname(path)
        if above == path:
            return False
        path = above


def _is_junction(path: str) -> bool:
    """A folder that is another one under Windows; `os.walk` follows these up to Python 3.11."""
    try:
        return getattr(os.lstat(path), "st_reparse_tag", 0) == _JUNCTION
    except OSError:
        return False


def _write_whole(target: str, text: str, *, replace: bool) -> bool:
    """Write `text` as the whole of `target`, or leave what is there as it was. False when there is a file that was not there
    before the conversion and is not to be replaced."""
    descriptor, temporary = tempfile.mkstemp(prefix=".od-", dir=os.path.dirname(target))
    try:
        with open(descriptor, "w", encoding="utf-8", errors="replace", newline="\n") as stream:
            stream.write(text)
        os.chmod(temporary, 0o666 & ~_umask())   # `mkstemp` makes a file for its owner alone
        if not replace and os.path.lexists(target):
            os.unlink(temporary)
            return False
        os.replace(temporary, target)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):   # stopped just after it got its name
            os.unlink(temporary)
        raise
    return True


def _umask() -> int:
    mask = os.umask(0)
    os.umask(mask)
    return mask
