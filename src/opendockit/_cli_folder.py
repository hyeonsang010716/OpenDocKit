"""`opendockit FOLDER -o RESULTS`: every document of a folder converted to a file of its own (docs/options.md, A folder).

Each file is converted in a worker process, so one that hangs or takes all memory is a failure of that file and not of the
run, and the next is converted. A result is written to a temporary file and then given its name: a run that is stopped
leaves no half of a result, which the next run would take for a finished one and leave as it is. The conversion of one
file (`cli.main`) does not go through here.
"""

from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
import os
from pathlib import Path
import tempfile
import unicodedata

from opendockit import ConversionError, ConversionResult, ConvertOptions, IsolatedConverter
from opendockit._compat import sum
from opendockit.converter import read_file
from opendockit.detect import IMAGE_EXTENSIONS, SUPPORTED_EXTENSIONS, extension_of


# Wider than the defaults of `IsolatedConverter`, which are for a server: here somebody waits for the files of their own
_TIMEOUT = 600.0
_MEMORY_LIMIT = 4 * 1024**3


@dataclass
class Run:
    """What became of the files so far."""

    converted: int = 0
    there: int = 0                                            # left as they are, without `--overwrite`
    passed_over: dict[str, int] = field(default_factory=dict)   # extension → files that are not converted
    failures: list[tuple[str, str]] = field(default_factory=list)
    unread_pictures: bool = False


@dataclass(frozen=True)
class Folder:
    """The folder to convert and how. `describe` fills in the pictures; `body` is what is written of a result; `say` prints a
    line for the person; `unreadable` says why a file could not be read and `openable` is its name for the system."""

    source: Path
    target: Path
    suffix: str
    overwrite: bool
    options: ConvertOptions | None
    describe: Callable[[ConversionResult], Awaitable[ConversionResult]] | None
    body: Callable[[ConversionResult], str]
    lists_warnings: bool
    say: Callable[[str], None]
    unreadable: Callable[[Path], str]
    openable: Callable[[Path], str]

    async def convert(self, run: Run) -> None:
        documents = list(self._documents(run))
        written: set[str] = set()
        converter = IsolatedConverter(timeout=_TIMEOUT, memory_limit=_MEMORY_LIMIT)
        try:
            for number, name in enumerate(documents, start=1):
                target = self.target / f"{name}{self.suffix}"
                there = os.path.lexists(self.openable(target))
                # Two names that differ in case only can be one name in the folder of the results
                # (Pinned by: test_cli_folder.py::TestResults::test_two_names_that_are_one_for_the_system)
                key = unicodedata.normalize("NFC", str(name)).casefold()
                if there and key in written:
                    self._fail(run, name, "Another file of this run has the same name for the system, and its result is kept.")
                    continue
                if there and not self.overwrite:
                    run.there += 1
                    continue
                self.say(f"[{number}/{len(documents)}] {name}")
                if await self._convert_one(converter, name, target, run):
                    run.converted += 1
                    written.add(key)
        finally:
            await converter.aclose()

    async def _convert_one(self, converter: IsolatedConverter, name: Path, target: Path, run: Run) -> bool:
        source = self.source / name
        try:
            data, _ = read_file(source, self.options)
            result = await converter.convert(data, name.name, self.options)
        except ConversionError as exc:
            return self._fail(run, name, f"[{exc.code}] {exc}")
        except ImportError as exc:   # a reader library that cannot be imported: a fixed sentence
            return self._fail(run, name, str(exc))
        except OSError:
            return self._fail(run, name, self.unreadable(source))
        if self.describe is not None and result.images:
            result = await self.describe(result)
        try:
            os.makedirs(self.openable(target.parent), exist_ok=True)
            _write_whole(self.openable(target), self.body(result))
        except OSError:
            return self._fail(run, name, "Could not write the result (its name may be too long, or permission or space may be missing).")
        if self.lists_warnings:
            for warning in result.warnings:
                self.say(f"[warning] {warning}")
        run.unread_pictures |= bool(result.images) and "needs_ocr" in result.warning_codes
        return True

    def _fail(self, run: Run, name: Path, reason: str) -> bool:
        run.failures.append((str(name), reason))
        self.say(f"[failed] {name}: {reason}")
        return False

    def _documents(self, run: Run) -> Iterator[Path]:
        """The files to convert, as paths below the folder, in the order of their names. Links to folders are not followed, and
        hidden files and the lock files of Office (`~$report.docx`) are not looked at. Pictures are converted only when a
        model describes them: nothing else of them would be text."""
        wanted = SUPPORTED_EXTENSIONS | IMAGE_EXTENSIONS if self.describe is not None else SUPPORTED_EXTENSIONS

        def unreadable(error: OSError) -> None:
            self._fail(run, Path(os.path.relpath(error.filename or "", self.openable(self.source))), "Could not read the folder.")

        top = self.openable(self.source)
        for folder, folders, files in os.walk(top, onerror=unreadable):
            folders[:] = sorted(name for name in folders if not name.startswith(".")
                                and not _is(os.path.join(folder, name), self.openable(self.target)))
            for name in sorted(files):
                if name.startswith((".", "~$")):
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
    lines.extend(f"[failed] {name}: {reason}" for name, reason in run.failures)
    return lines


def _is(one: str, other: str) -> bool:
    try:
        return os.path.samefile(one, other)
    except OSError:
        return False


def _write_whole(target: str, text: str) -> None:
    """Write `text` as the whole of `target`, or leave what is there as it was."""
    descriptor, temporary = tempfile.mkstemp(prefix=".opendockit-", suffix=".part", dir=os.path.dirname(target))
    try:
        with open(descriptor, "w", encoding="utf-8", errors="replace", newline="\n") as stream:
            stream.write(text)
        os.chmod(temporary, 0o666 & ~_umask())   # `mkstemp` makes a file for its owner alone
        os.replace(temporary, target)
    except BaseException:
        os.unlink(temporary)
        raise


def _umask() -> int:
    mask = os.umask(0)
    os.umask(mask)
    return mask
