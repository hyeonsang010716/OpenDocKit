"""Command-line entry point for trying a conversion.

    opendockit <file> [--count | --json] [--describe | --transcribe] [--refine-tables] [--refine-headings] [--provider NAME] [--model NAME] [-o OUT]
    opendockit <folder> -o <folder for the results> [--overwrite] [--json] [...]
    opendockit --version

`--describe` has a vision model describe the images (this costs money): OpenAI's by default, Anthropic's or Google's with
`--provider anthropic` or `--provider gemini`. The key is read from the provider's environment variable (`OPENAI_API_KEY`,
`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`), and each needs its optional extra: `pip install "opendockit[openai]"`,
`"opendockit[anthropic]"` or `"opendockit[gemini]"`. `--transcribe` asks the same model for the text in the images only.
`--refine-tables` and `--refine-headings` have a vision model of the provider correct the tables and the headings of a PDF: one paid
call for each page with text, the same one for both.
"""

import argparse
import asyncio
from collections.abc import Callable
from dataclasses import asdict
import errno
import io
import json
import math
import os
from pathlib import Path
import sys
from typing import Any, TextIO

from opendockit import (
    ConversionError,
    ConversionResult,
    ConvertOptions,
    DocumentFormat,
    __version__,
    convert_file,
    describe_images,
    page_refiner,
    refine_pages,
)
from opendockit._compat import sum
from opendockit.converter import with_page_pictures
from opendockit.describe import PROVIDERS, image_describer
from opendockit.refine import REFINER_PROVIDERS


if os.name == "nt":
    from opendockit import _windows
else:
    _windows = None


def main() -> int:
    if sys.stderr is None:
        # File descriptor 2 is closed (`2>&-`): `print(file=None)` and argparse's usage errors wrote to standard output, so
        # 'File not found', the warnings and `usage: …` went into the output. Every message, a traceback too, now goes nowhere
        # (Pinned by: test_cli.py::TestArguments::test_messages_go_nowhere_when_standard_error_is_closed).
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # open for the life of the process
    _write_output_as_utf8_lines()
    parser = argparse.ArgumentParser(description="Convert a document to Markdown ready for LLM input.", add_help=False)
    parser.add_argument("-h", "--help", action=_Help, nargs=0, help="show this help message and exit")
    parser.add_argument("path", help="the document, or a folder to convert every document of (with -o)")
    # Given both, only --count was honored and --json was silently ignored
    # (Pinned by: test_cli.py::TestArguments::test_count_and_json_cannot_be_used_together).
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="print JSON that includes the sections, metadata, warnings and image list")
    output.add_argument("--count", action="store_true",
                        help="print only the character count instead of the text ('exceeded' when over the limit). "
                             "Add --describe to also count the text inside pictures")
    parser.add_argument("--describe", action="store_true",
                        help="describe the images with a vision model and fill the descriptions into the text")
    parser.add_argument("--transcribe", action="store_true",
                        help="as --describe, but only the text in the images is read: no summary and no account of a "
                             "picture without text")
    parser.add_argument("--refine-tables", action="store_true",
                        help="have a vision model correct the tables of a PDF by the pictures of its pages. One paid call for each page "
                             "with text; the words stay the document's, only their place in a table changes")
    parser.add_argument("--refine-headings", action="store_true",
                        help="have a vision model choose the headings of a PDF and their levels by the pictures of its pages; no word "
                             "changes. The same call as --refine-tables when both are given, and one more for the document")
    parser.add_argument("--refine-pages", type=_pages, default=None, metavar="PAGES",
                        help="the only pages --refine-tables and --refine-headings ask about, as 3 or 2,5-8 (default: every page with text)")
    parser.add_argument("--provider", choices=sorted(PROVIDERS), default="openai",
                        help="whose vision model --describe, --refine-tables and --refine-headings call (default openai)")
    parser.add_argument("--model", default=None,
                        help="model to use for --describe, --refine-tables and --refine-headings (default: " + "; ".join(
                            f"{what} {', '.join(f'{model} for {name}' for name, (_, model) in sorted(providers.items()))}"
                            for what, providers in (("--describe", PROVIDERS), ("--refine-tables and --refine-headings", REFINER_PROVIDERS))) + ")")
    parser.add_argument("-o", "--output", metavar="FILE",
                        help="write the output to FILE instead of standard output, as UTF-8 with LF line ends whatever the "
                             "shell (Windows PowerShell 5.1 re-encodes what a program prints). For a folder, the folder for "
                             "the results: report.hwp becomes report.hwp.md there")
    parser.add_argument("--overwrite", action="store_true",
                        help="with a folder: also convert what already has a result, and replace it")
    _add_conversion_options(parser)
    # As `opendockit-mcp` and `opendockit-open-webui` have it; the bug report form asks for the version
    # (Pinned by: test_cli.py::TestArguments::test_version_is_printed_without_a_file).
    parser.add_argument("--version", action=_Version, nargs=0, help="show program's version number and exit")
    try:
        args = parser.parse_args()
    finally:
        _flush_errors()   # argparse's usage error: it ignores a failed write, and the message was flushed only at exit

    args.describe = args.describe or args.transcribe   # --transcribe alone is enough
    if args.refine_pages is not None and not _refined(args):
        try:
            parser.error("argument --refine-pages: is for --refine-tables and --refine-headings")
        finally:
            _flush_errors()
    options = _conversion_options(args)
    if _refined(args):
        options = with_page_pictures(options)
    path = Path(args.path)
    target = Path(args.output) if args.output is not None else None
    # An empty argument (an unset variable of a script) names no folder; `Path("")` would be the current one
    # (Pinned by: test_cli_folder.py::TestArguments::test_an_empty_argument_is_not_the_current_folder)
    if target is not None and args.path and os.path.isdir(_openable(path)):
        return _convert_folder(path, target, args, options, parser)
    if args.overwrite:
        # A file given with -o is always replaced, as before the option
        try:
            parser.error("argument --overwrite: is for a folder, with -o")
        finally:
            _flush_errors()
    if target is not None and _same_file(path, target):
        # Checked before converting: the output would replace the document it was made from
        # (Pinned by: test_cli.py::TestOutputFile::test_the_document_itself_is_never_the_output).
        try:
            parser.error("argument -o/--output: names the document being converted, which it would replace")
        finally:
            _flush_errors()
    if target is not None and (args.describe or _refined(args)):
        # --describe, --refine-tables and --refine-headings call a vision model that is paid for by the call, and the file is written only
        # after it: a FILE that cannot be written for certain is said before converting, as the write would say it, and
        # nothing is touched
        # (Pinned by: test_cli.py::TestOutputFile::test_with_describe_a_file_that_cannot_be_written_is_said_before_converting).
        reason = _certainly_unwritable(target)
        if reason is not None:
            _error(f"Could not write the output file ({reason}): {target}")
            return 1
    describer, refiner = _describer(args), _refiner(args)
    sent = False
    try:
        # convert_file refuses a regular file over the limit from its size before reading it, and reads anything else (a
        # pipe, /dev/stdin) only up to the limit, so a file over the limit is never read whole.
        result = convert_file(path, options)
        if (describer is not None and result.images) or (refiner is not None and result.page_pictures):
            sent = any(page.data and (args.refine_pages is None or page.section_index in args.refine_pages)
                       for page in result.page_pictures)
            result = asyncio.run(_ask_models(result, describer, refiner, _refined(args), args.refine_pages))
    except ConversionError as exc:
        _error(f"[{exc.code}] {exc}")
        return 1
    except ImportError as exc:
        # A reader library that cannot be imported (`extractors.load`): its fixed sentence, not a traceback (Pinned by:
        # test_cli.py::TestFileErrors::test_reader_library_that_cannot_be_imported_prints_a_message)
        _error(str(exc))
        return 1
    except _ModelUnavailable as exc:
        _error(f"Cannot use {exc}")
        return 1
    except FileNotFoundError:
        _error(f"File not found: {path}")
        return 1
    except OSError as error:
        _error(f"{_unreadable(path, error)}: {path}")
        if os.path.isdir(_openable(path)):
            _error("[hint] Add -o FOLDER to convert every document of a folder, each to a file there.")
        return 1

    if refiner is not None:
        for line in _refined_lines(result, sent, _refined(args)):
            _error(line)
    if target is not None:
        return _write_file(target, lambda stream: _print_result(result, args, stream))
    return _write(lambda: _print_result(result, args))


def _unreadable(path: Path, error: OSError) -> str:
    if _windows is not None and _windows.held_by_another_program(str(path)):
        # The likeliest reason on Windows, which the generic sentence left out: another program holds the file open
        # without sharing it (Pinned by: test_cli.py::TestFileErrors::test_a_file_another_program_holds_open_says_so).
        return "Could not read the file (another program has it open; close it there and try again)"
    if _windows is not None and not isinstance(error, PermissionError) and _windows.kept_in_the_cloud(str(path)):
        # A file OneDrive keeps online, read while it cannot download it, was said to be a folder or to lack a permission.
        # A denied read of such a file keeps that sentence: it is a permission
        # (Pinned by: test_cli.py::TestFileErrors::test_a_file_kept_online_that_cannot_be_downloaded_says_so).
        return ("Could not read the file (a sync program such as OneDrive keeps it online and could not download it; "
                "connect, or keep it on this device, and try again)")
    return "Could not read the file (it may be a directory, or permission may be missing)"


def _convert_folder(source: Path, target: Path, args: argparse.Namespace, options: ConvertOptions | None,
                    parser: argparse.ArgumentParser) -> int:
    """Convert every document of `source` into `target` (`_cli_folder`); 0 when none failed."""
    from opendockit._cli_folder import Folder, ResultsFolderFull, Run, check_writable, summary

    if args.count:
        try:
            parser.error("argument --count: is for one file")
        finally:
            _flush_errors()
    if not args.output:
        _error("The folder for the results has no name (-o).")
        return 1
    if _same_file(source, target):
        # The results would be taken for documents by the next run
        # (Pinned by: test_cli_folder.py::TestArguments::test_the_folder_itself_is_not_for_the_results)
        _error(f"The results need a folder of their own, not the one being converted: {target}")
        return 1
    try:
        check_writable(target)   # before anything is converted, or a model is paid
    except OSError:
        _error(f"Could not write in the folder for the results (a file may have its name, or permission may be missing): {target}")
        return 1

    def body(result: ConversionResult) -> str:
        if not args.json:
            return f"{result.text}\n"
        buffer = io.StringIO()
        _print_result(result, args, buffer)
        return buffer.getvalue()

    run = Run()
    folder = Folder(source=source, target=target, suffix=".json" if args.json else ".md", overwrite=args.overwrite, options=options,
                    ask=((lambda result: _ask_models(result, _describer(args), _refiner(args), _refined(args), args.refine_pages))
                         if args.describe or _refined(args) else None), pictures=args.describe, body=body,
                    lists_warnings=not args.json, say=_error, unreadable=_unreadable,
                    unwritable=lambda path: f"Could not write the result ({_why_unwritable(path, replaced=True)}).")

    try:
        asyncio.run(_check_models(_describer(args), _refiner(args)))   # before the first file, not at the first picture
    except _ModelUnavailable as exc:
        _error(f"Cannot use {exc}")
        return 1

    code = 0
    try:
        asyncio.run(folder.convert(run))
    except _ModelUnavailable as exc:
        _error(f"Cannot use {exc}")
        code = 1
    except ResultsFolderFull:
        _error("Stopped: nothing more can be written in the folder for the results.")
        code = 1
    except KeyboardInterrupt:
        _error("Stopped.")
        code = 130
    finally:   # also when the program itself fails: what was done before is known
        for line in summary(run):
            _error(line)
    if run.unread_pictures and not args.describe:
        _error(f"{_READ_PICTURES_HINT} Add --overwrite too: the results are there now.")
    return code or (1 if run.failures or run.incomplete else 0)


# The version of the shape of the `--json` output (docs/options.md, JSON output). Raised when a key is removed or renamed, or
# when what a key holds changes its meaning or type; a new key may be added within a version, and a reader ignores keys it
# does not know. The output was `asdict` of the result, so a field added to `ConversionResult` changed it with nothing to
# tell a reader; the keys of this version are pinned (Pinned by: test_cli.py::TestJsonSchema).
JSON_SCHEMA_VERSION = 1

# A limit left off the command line, told from 'none' given on it (no limit)
_NOT_GIVEN = object()
# The switches of `ConvertOptions` the command line sets: flag, field, the value the flag gives, and its help. Only
# these: the others bound what the library is given by a program (sizes, pictures for the model).
_SWITCHES = (
    ("--no-images", "extract_images", False, "leave the pictures out: no [Image] placeholders and nothing to describe"),
    ("--no-page-markers", "page_markers", False, "leave out the <!-- Page N --> markers between the pages of the text"),
    ("--no-links", "keep_links", False, "write the text of a link without its address"),
    ("--no-emphasis", "keep_emphasis", False, "write bold and italic text without ** and *"),
    ("--highlights", "keep_highlights", True, "write highlighted text as <mark>...</mark> and red text as <mark class=\"red\">...</mark>"),
    ("--headers-footers", "include_headers_footers", True,
     "also convert the headers and footers of Word, Hangul and OpenDocument documents"),
    ("--hidden-sheets", "include_hidden_sheets", True, "also convert the hidden sheets of a workbook"),
    ("--preserve-empty-cells", "preserve_empty_cells", True, "keep empty rows and columns in HWP and HWPX form tables"),
    ("--no-speaker-notes", "include_speaker_notes", False, "leave out the speaker notes of slides"),
    ("--no-footnotes", "include_footnotes", False, "leave out footnotes and endnotes"),
    ("--keep-repeated-page-lines", "remove_repeated_page_lines", False,
     "keep the header, footer and page-number lines a PDF repeats on its pages"),
)


def _add_conversion_options(parser: argparse.ArgumentParser) -> None:
    """The options of the conversion, as `ConvertOptions` names them (docs/options.md); without them a conversion is the
    library's default, as before they existed."""
    group = parser.add_argument_group("conversion options")
    group.add_argument("--max-chars", type=_limit(0), default=_NOT_GIVEN, metavar="N",
                       help="stop at N characters ('exceeded'); 'none' converts to the end (default 500000)")
    group.add_argument("--max-pages", type=_limit(1), default=_NOT_GIVEN, metavar="N",
                       help="convert only the first N pages of a PDF")
    group.add_argument("--pdf-time-budget", type=_limit(0, float), default=_NOT_GIVEN, metavar="SECONDS",
                       help="seconds of PDF layout analysis before the remaining pages are read as plain text; 'none' for "
                            "no limit (default 60)")
    for flag, field, _, text in _SWITCHES:
        group.add_argument(flag, action="store_true", dest=field, help=text)


def _limit(minimum: int, kind: type = int) -> Callable[[str], int | float | None]:
    """The parser of a limit given on the command line: a number of at least `minimum`, or 'none' for no limit."""
    def parse(text: str) -> int | float | None:
        if text.strip().lower() == "none":
            return None
        try:
            value = kind(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
        if not value >= minimum:  # NaN too
            raise argparse.ArgumentTypeError(f"must be at least {minimum}: {text!r}")
        if value == math.inf:  # `ConvertOptions` takes finite numbers: the word for no limit is 'none'
            raise argparse.ArgumentTypeError(f"must be a finite number, or 'none' for no limit: {text!r}")
        return value
    return parse


def _pages(text: str) -> frozenset[int]:
    """The pages of `--refine-pages`: numbers and ranges with commas between them."""
    pages: set[int] = set()
    for part in text.split(","):
        first, dash, last = (value.strip() for value in part.partition("-"))
        last = last if dash else first
        if not (first.isascii() and first.isdigit() and last.isascii() and last.isdigit()) or not 1 <= int(first) <= int(last) <= 1_000_000:
            raise argparse.ArgumentTypeError(f"not pages, as 3 or 2,5-8: {text!r}")
        pages.update(range(int(first), int(last) + 1))
    return frozenset(pages)


def _conversion_options(args: argparse.Namespace) -> ConvertOptions | None:
    """The `ConvertOptions` the arguments ask for; None (the library's default) when they ask for none."""
    given: dict[str, object] = {field: value for flag, field, value, _ in _SWITCHES if getattr(args, field)}
    given.update((name, getattr(args, name)) for name in ("max_chars", "max_pages", "pdf_time_budget")
                 if getattr(args, name) is not _NOT_GIVEN)
    return ConvertOptions(**given) if given else None


def _openable(path: Path) -> str:
    """`path` as the file system is asked for it: its long form on Windows when it is too long as it is."""
    return _windows.openable(str(path)) if _windows is not None else str(path)


def _same_file(document: Path, target: Path) -> bool:
    """Whether `target` is the document itself, by what the files are rather than how their names are spelled (a second
    name, another case, a link). False when either cannot be looked at: the conversion or the write reports that."""
    try:
        return os.path.samefile(_openable(document), _openable(target))
    except (OSError, ValueError):
        return False


# Why the output file could not be written, as `_write_file` and `_certainly_unwritable` both say it.
_FOLDER_MISSING = "its folder does not exist"
_NOT_WRITABLE = "it may be a directory, or permission may be missing"


def _certainly_unwritable(target: Path) -> str | None:
    """Why the write of `target` will fail, when that is certain without opening it: the file is a folder, or its folder
    does not exist; in the words the write would use. None otherwise, a permission or a file held open among them: the
    write finds those, and only it can say them for sure. Nothing is created or changed."""
    try:
        if os.path.isdir(_openable(target)):
            return _NOT_WRITABLE
        os.stat(_openable(target.parent))
    except FileNotFoundError:
        return _FOLDER_MISSING
    except (OSError, ValueError):
        pass
    return None


def _write_file(target: Path, print_output: Callable[[TextIO], None]) -> int:
    """Write the output to `target`: what standard output would have got, byte for byte, as UTF-8 with LF line ends.

    A redirect is the shell's to make, and Windows PowerShell 5.1 does not keep a program's bytes: it decodes them with the
    console's code page and writes them again, so under cp949, the Korean default, the Korean text of `> report.md` came
    out garbled (docs/limitations.md). The file is written by this program instead. It is opened only once the output is
    ready, so a conversion that fails leaves a file of that name as it was, where `>` empties it first; and it is written
    in place, as `>` writes it, so a link still leads to its target and the file keeps its permissions
    (Pinned by: test_cli.py::TestOutputFile). The warnings go to standard error as without the option.
    """
    buffer = io.StringIO()
    print_output(buffer)
    try:
        with open(_openable(target), "w", encoding="utf-8", errors="replace", newline="\n") as stream:
            stream.write(buffer.getvalue())
    except FileNotFoundError:
        _error(f"Could not write the output file ({_FOLDER_MISSING}): {target}")
        return 1
    except OSError:
        _error(f"Could not write the output file ({_why_unwritable(target)}): {target}")
        return 1
    return 0


def _why_unwritable(target: Path, *, replaced: bool = False) -> str:
    """Why `target` could not be written. `replaced`: it was to be replaced by a file written beside it, as the folder mode
    writes a result, which Windows refuses also while a program that lets others write the file has it open
    (Pinned by: test_cli_folder.py::TestResultAnotherProgramHasOpen)."""
    if _windows is not None and (_windows.held_by_another_program(str(target), for_writing=True)
                                 or (replaced and _windows.held_by_another_program(str(target), for_replacing=True))):
        return "another program has it open; close it there and try again"
    return _NOT_WRITABLE


def _write(print_output: Callable[[], None]) -> int:
    """Print the output and flush it; 0, or 1 when it could not reach its reader."""
    if sys.stdout is None:
        # Python sets sys.stdout to None when file descriptor 1 is closed (`>&-`, pythonw, a detached service): the flush
        # below failed with an AttributeError traceback. Nothing can be written, so it ends with exit code 1, as for a
        # closed pipe (Pinned by: test_cli.py::TestArguments::test_closed_standard_output_ends_quietly).
        return 1
    try:
        print_output()
        # Flushed here: output smaller than the buffer reached the closed pipe only at exit, outside this block, and ended
        # with an 'Exception ignored' message and exit code 120
        # (Pinned by: test_cli.py::TestArguments::test_closed_pipe_ends_quietly_after_a_short_output).
        sys.stdout.flush()
    except OSError as error:
        # The reader closed first, as with `| head`. Finish without dumping a traceback. Point standard output at /dev/null so
        # the error does not fire again at exit while flushing the remaining output buffer
        # (the SIGPIPE advice in the Python docs, Pinned by: test_cli.py::TestArguments::test_closed_pipe_ends_quietly).
        # Windows reports a closed pipe as EINVAL, not as a BrokenPipeError: a short output there ended in an OSError
        # traceback (Pinned by: test_cli.py::TestArguments::test_closed_pipe_ends_quietly_after_a_short_output).
        if not _reader_gone(error):
            raise
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
    return 0


def _reader_gone(error: OSError) -> bool:
    """Whether a write failed because the reader of the pipe has gone. Windows reports a closed pipe as EINVAL, not as a
    BrokenPipeError."""
    return isinstance(error, BrokenPipeError) or (sys.platform == "win32" and error.errno == errno.EINVAL)


def _error(message: str) -> None:
    """A message or warning on standard error (a null device when it is closed, `main`, or when its reader has gone,
    `_flush_errors`)."""
    try:
        print(message, file=sys.stderr)
    except OSError as error:
        if not _reader_gone(error):
            raise
    _flush_errors()


def _flush_errors() -> None:
    """Flush standard error; when its reader has gone, point it at the null device, as `_write` does with standard output.

    With standard error sent to a pipe that was closed (`2>&1 | true`, a log reader that died) a warning or a message raised
    BrokenPipeError: a message for a missing file ended in a traceback, and a warning, or argparse's usage error (which
    ignores a failed write), stayed in the buffer and failed again at exit with 'Exception ignored … BrokenPipeError' and
    exit code 120. The messages now go nowhere and the exit code is the one the run would have had: the reader of the
    messages has gone, not the reader of the output
    (Pinned by: test_cli.py::TestArguments::test_messages_to_a_closed_pipe_end_quietly).
    """
    try:
        sys.stderr.flush()
    except OSError as error:
        if not _reader_gone(error):
            raise
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stderr.fileno())
        except (OSError, ValueError):   # a stream without a file descriptor of its own
            sys.stderr = open(os.devnull, "w", encoding="utf-8")  # open for the life of the process


class _Help(argparse.Action):
    """`--help` printed through `_write`, as `--version` is: argparse's own help action exits before anything is flushed, so
    `opendockit --help | true` ended with 'Exception ignored … BrokenPipeError' and exit code 120
    (Pinned by: test_cli.py::TestArguments::test_version_and_help_to_a_closed_pipe_end_quietly)."""

    def __call__(self, parser, namespace, values, option_string=None):
        parser.exit(_write(parser.print_help))


class _Version(argparse.Action):
    """`--version` printed through `_write`: argparse's own version action exits before anything is flushed, so
    `opendockit --version | true` ended with 'Exception ignored … BrokenPipeError' and exit code 120
    (Pinned by: test_cli.py::TestArguments::test_version_and_help_to_a_closed_pipe_end_quietly)."""

    def __call__(self, parser, namespace, values, option_string=None):
        parser.exit(_write(lambda: print(f"opendockit {__version__}")))


def _write_output_as_utf8_lines() -> None:
    """Write standard output and error as UTF-8, with LF line ends on every platform.

    Under `PYTHONIOENCODING=ascii` or a Windows redirect (cp949), Korean text ended in a UnicodeEncodeError traceback
    (Pinned by: test_cli.py::TestArguments::test_output_is_written_as_utf8_even_when_stdout_is_not). Python writes a text
    stream with the line end of the platform, so on Windows every line of a redirected or piped output ended in CR LF: the
    same document gave other bytes than on Linux and macOS, and a Markdown file for a model carried a CR on every line. The
    text of a conversion has LF line ends, and the output now keeps them; error goes the same way, so that `2>&1` does not
    mix the two (Pinned by: test_cli.py::TestArguments::test_output_has_lf_line_ends_on_every_platform). A console shows
    the two alike. A stream that cannot be reconfigured is left as it is.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace", newline="\n")
        except (ValueError, OSError):  # a closed stream, or one that cannot be reconfigured
            pass


def _print_result(result: ConversionResult, args: argparse.Namespace, out: TextIO | None = None) -> None:
    """Print the output to `out`, standard output when it is None, and the warnings to standard error."""
    if args.count:
        print(f"{result.char_count}{' exceeded' if result.exceeded else ''}", file=out)
        if result.images and not args.describe:
            _error(f"[warning] The text in {len(result.images)} picture(s) was not counted. Add --describe to include it.")
        for warning in result.warnings:
            _error(f"[warning] {warning}")
    elif args.json:
        payload = asdict(result)
        for key in ("base_warnings", "options", "fallbacks", "counted", "marker_key", "time_limited", "reached_sections", "warning_pages",
                    "page_pictures", "headings_stated", "heading_levels_missing",
                    "heading_pages_answered"):
            payload.pop(key)
        ordered: dict[str, Any] = {"schema_version": JSON_SCHEMA_VERSION}
        for name, item in payload.items():
            ordered[name] = item
            if name == "warnings":
                ordered["warning_codes"] = result.warning_codes  # the code of each warning (docs/options.md, Warning codes)
                ordered["warning_pages"] = [list(detail.pages) for detail in result.warning_details]
        payload = ordered
        for section in payload["sections"]:
            section.pop("template")
        for image in payload["images"]:
            # Picture bytes are written as their size only. So are the tiles of a very tall picture (`tiles`) — they came out as
            # a repr and the output went over 1MB
            # (Pinned by: test_cli.py::test_json_output_summarizes_picture_tiles_like_picture_data).
            image["data"] = f"<{len(image['data'])} bytes>"
            image["tiles"] = [f"<{len(tile)} bytes>" for tile in image["tiles"]]
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str), file=out)
    else:
        print(result.text, file=out)
        for warning in result.warnings:
            _error(f"[warning] {warning}")
        if result.images and not args.describe and "needs_ocr" in result.warning_codes:
            # The warning says what is missing, and nothing said how to get it (Pinned by: test_cli.py::TestHintForPictures)
            _error(_READ_PICTURES_HINT)


# What to do about pictures nobody read, after the warning that says so.
_READ_PICTURES_HINT = ("[hint] Add --transcribe to have a vision model read the text in the pictures. It calls OpenAI with your "
                       "OPENAI_API_KEY, which costs money; --provider anthropic or gemini calls theirs.")


class _ModelUnavailable(Exception):
    """A vision model could not be set up (missing extra, missing API key): the option that asked for it, and why."""


def _describer(args: argparse.Namespace) -> Any:
    """What `--describe` or `--transcribe` asks the pictures of; None without them."""
    if not args.describe:
        return None
    describer = image_describer(args.provider, model_name=args.model, **({"transcribe": True} if args.transcribe else {}))
    describer.option = "--transcribe" if args.transcribe else "--describe"
    return describer


def _refined(args: argparse.Namespace) -> tuple[str, ...]:
    """What a vision model is to correct."""
    return tuple(name for name, asked in (("tables", args.refine_tables), ("headings", args.refine_headings)) if asked)


def _refiner(args: argparse.Namespace) -> Any:
    """What `--refine-tables` and `--refine-headings` ask; None without them."""
    if not _refined(args):
        return None
    refiner = page_refiner(args.provider, model_name=args.model)
    refiner.option = " ".join(f"--refine-{name}" for name in _refined(args))
    return refiner


def _check(model: Any) -> None:
    try:
        model.check()
    except Exception as exc:
        raise _ModelUnavailable(f"{model.option}: {exc}") from exc


async def _check_models(*models: Any) -> None:
    for model in models:
        if model is not None:
            try:
                _check(model)
            finally:
                await model.aclose()


async def _ask_models(result: ConversionResult, describer: Any, refiner: Any, refined: tuple[str, ...],
                      pages: frozenset[int] | None) -> ConversionResult:
    """Have the pages corrected and then the images described, as far as asked for and as there are any.

    Each model is built first: without the provider's extra or an API key every image would otherwise just come back as
    "could not be described" with exit code 0 (Pinned by: test_cli.py::TestDescribeSetup), and both before the first call, which is
    paid. The HTTP client a model made in this loop is closed before the loop ends.
    """
    describer = describer if result.images else None
    refiner = refiner if result.page_pictures else None
    try:
        for model in (refiner, describer):
            if model is not None:
                _check(model)
        if refiner is not None:
            result = await refine_pages(result, refiner, what=refined, pages=pages)
        if describer is not None:
            result = await describe_images(result, describer)
        return result
    finally:
        for model in (refiner, describer):
            if model is not None:
                await model.aclose()


def _refined_lines(result: ConversionResult, sent: bool, refined: tuple[str, ...]) -> list[str]:
    """What came of `--refine-tables` and `--refine-headings`: nobody can see in the text what the model changed."""
    names = f"[{' and '.join(refined)}]"
    if result.format is not DocumentFormat.PDF:
        return [f"{names} {' and '.join(f'--refine-{name}' for name in refined)} {'are' if len(refined) > 1 else 'is'} for PDFs: "
                "nothing of this document was sent."]
    lines = []
    kept = "headings" in refined and result.headings_stated
    if kept:
        lines = ["[headings] Kept: the bookmarks of this PDF name every heading found in it."]
        if refined == ("headings",):
            return lines
    if not sent:
        return [*lines, f"{names} No page was sent: none of those asked for has text and could be drawn, or the text is over the limit."]
    for name, what, pages in (("tables", "No table was corrected.", result.refined_table_pages),
                              ("headings", "No heading was changed.", result.refined_heading_pages)):
        if name in refined and not (name == "headings" and kept):
            lines.append(f"[{name}] " + (f"Corrected by the vision model on page(s) {', '.join(map(str, pages))}." if pages else what))
    failed = sum(1 for page in result.page_pictures if page.failed and page.data)
    if failed:
        lines[-1] += f" The call failed for {failed} page(s)."
    return lines


if __name__ == "__main__":
    sys.exit(main())
