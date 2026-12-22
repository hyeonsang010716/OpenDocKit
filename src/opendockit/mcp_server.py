"""MCP server: lets an agent read local documents as Markdown.

    pip install "opendockit[mcp]"
    opendockit-mcp                       # stdio; any file the user running it can read
    opendockit-mcp --root ~/Documents    # only files under that folder (repeatable)

Two tools:

- `convert_document(path, sections=None, max_chars=100000, start=0)`: the Markdown of a file, or of some of its pages /
  slides / sheets (`sections="3"`, `"2-5"`); `start` reads on where a long answer was cut.
- `document_outline(path)`: format, size and the list of pages / slides / sheets, or of the headings of a document that has
  none of these, to decide what to ask for.

Conversion is offline (no vision model, nothing fetched); pictures stay `[Image]` placeholders.
"""

import argparse
import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
import errno
import hashlib
import os
from pathlib import Path
import re
import stat

from opendockit import __version__
from opendockit._compat import sum
from opendockit.converter import _size_text, read_limited, section_heading
from opendockit.exceptions import ConversionError, DocumentTooLargeError
from opendockit.extractors import IMPORT_FAILED_MESSAGE
from opendockit.integrations._documents import needs_decoding
from opendockit.isolated import IsolatedConverter
from opendockit.models import ConversionResult, ConvertOptions, Section, SectionKind
from opendockit.outline import with_paths


_NEEDS_SDK = 'The OpenDocKit MCP server needs the MCP SDK (2.0 or newer): pip install "opendockit[mcp]"'
try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations
except ImportError:  # the `opendockit-mcp` command exists in every install; without the extra it says what to install
    MCPServer = None

if os.name == "nt":
    from opendockit import _windows
else:
    _windows = None


__all__ = ["create_server", "main"]

# What one call returns at most unless the caller asks for more. An agent's context is the scarce thing: a 400-page PDF
# returned whole would fill it, and the outline tool exists so that the agent can ask for the part it needs
# (Pinned by: test_mcp_server.py::TestConvertDocument::test_long_document_is_cut_at_max_chars_with_a_note_saying_how_to_read_the_rest).
DEFAULT_MAX_CHARS = 100_000
ROOTS_VARIABLE = "OPENDOCKIT_MCP_ROOTS"
_RANGE = re.compile(r"\s*(\d{1,9})\s*(?:-\s*(\d{1,9})\s*)?\Z")
_INSTRUCTIONS = (
    "Converts local documents (PDF, DOCX, PPTX, XLSX, HWP/HWPX, ODT/ODS/ODP, RTF, EPUB, HTML, email, CSV, text) to Markdown, "
    "keeping tables, headings and lists. For a long document call document_outline first, then convert_document with "
    "`sections` to read the pages, slides or sheets you need, or with the `start` of a heading where there are none. An answer "
    "that was cut says which `start` reads on."
)
# What the SDK serves for every server, whether or not anything was registered for it.
_UNUSED_METHODS = ("prompts/list", "prompts/get", "resources/list", "resources/read", "resources/templates/list")
# The last conversions kept for the next call (`converted`): an agent reads a long document as document_outline and then
# convert_document by sections, and each call converted the whole file again. Bounded in count and in the characters all
# entries hold together, so the cache stays at tens of megabytes at most. Bounded per entry at a quarter of it, a book of
# 6.4 million characters read on by `start` was converted again (8 seconds) for each of its 65 parts
# (Pinned by: test_mcp_server.py::TestRepeatedCalls::test_the_kept_results_are_bounded_together).
_CACHE_ENTRIES = 4
_CACHE_MAX_CHARS = 16_000_000
_UNIT = {SectionKind.PAGE: "Page", SectionKind.SLIDE: "Slide", SectionKind.SHEET: "Sheet", SectionKind.DOCUMENT: "Document"}
# The most warnings an answer lists (`_warning_lines`); the rest are counted
_MAX_WARNINGS = 20


def _serve_tools_only(server: MCPServer) -> None:
    """Stop the server from announcing prompts and resources it does not have.

    The SDK answers `prompts/list` and `resources/list` on every server and therefore announces both capabilities. A
    client that trusts the announcement gives the agent tools for them — Hermes adds four per server — which can only
    ever return empty lists and cost the agent context in every request. The SDK has no switch for this, so the handlers
    are taken out of its table. That table is private: if a later SDK keeps it elsewhere the server announces prompts
    and resources again and still works, and the pinning test fails
    (Pinned by: test_mcp_server.py::TestCommandLine::test_server_announces_tools_and_nothing_it_does_not_have).
    """
    handlers = getattr(getattr(server, "_lowlevel_server", None), "_request_handlers", None)
    if isinstance(handlers, dict):
        for method in _UNUSED_METHODS:
            handlers.pop(method, None)


def create_server(roots: list[Path] | None = None, default_max_chars: int = DEFAULT_MAX_CHARS) -> MCPServer:  # noqa: C901
    """The server with its two tools. `roots`, when given, are the only folders files may be read from; each must be an
    existing folder (`ValueError` otherwise)."""
    if MCPServer is None:
        raise ImportError(_NEEDS_SDK)
    # A root that is a file is refused here as well as on the command line: taken as a root, it allowed nothing at all and
    # every call failed with 'outside the folders', which hid the mistake
    # (Pinned by: test_mcp_server.py::TestWhichFilesMayBeRead::test_root_that_is_a_file_is_refused_by_create_server).
    resolved = [_local(root.expanduser()).resolve() for root in roots or []]
    allowed = [_identity(root) if root.is_dir() else None for root in resolved]
    if None in allowed:
        raise ValueError("Every root must be an existing folder.")
    shares = frozenset(share for root in resolved if (share := _network_share(str(root))))
    converter: IsolatedConverter | None = None
    sessions = 0

    # The SDK enters the lifespan once per connection, not once per server: every SSE client and every in-memory `Client`
    # has its own, and they may overlap. Closed when the first one ended and never made again, the converter refused every
    # file of the next session ('This IsolatedConverter is closed.'), and one SSE client leaving stopped another's
    # conversion. It is closed when the last session ends, and the next file makes a new one
    # (Pinned by: test_mcp_server.py::TestSessions).
    @asynccontextmanager
    async def lifespan(_: MCPServer) -> AsyncIterator[None]:
        nonlocal converter, sessions
        sessions += 1
        try:
            yield
        finally:
            sessions -= 1
            if sessions == 0 and converter is not None:
                closing, converter = converter, None
                await closing.aclose()

    server = MCPServer("opendockit", instructions=_INSTRUCTIONS, version=__version__, lifespan=lifespan)
    _serve_tools_only(server)

    # Content hash, file name and limit → the result of converting it, most recently used last.
    cache: OrderedDict[tuple[str, str, int | None], ConversionResult] = OrderedDict()

    async def converted(path: str, limit: int | None) -> ConversionResult:
        nonlocal converter
        _refuse_unchosen_network_path(path, shares)   # before anything touches the file system: see the function
        # In a thread, like the read below. Resolving a path is file-system work and can take as long as the file system
        # takes: a disconnected network drive, a sleeping disk, or — on Windows, where a path the caller chose may be a UNC
        # name — contacting a host that never answers. On the event loop that stops the whole server, and with it the
        # agent's session (Pinned by: test_mcp_server.py::TestWhichFilesMayBeRead::test_a_slow_path_check_does_not_stop_the_server).
        file = await asyncio.to_thread(_checked_path, path, allowed)
        # No answer holds a picture: they are only decoded where the placeholders need it
        # (Pinned by: test_mcp_server.py::TestConvertDocument::test_pictures_are_not_decoded)
        options = ConvertOptions(max_chars=limit, decode_images=needs_decoding(file.name))
        try:
            data, digest = await asyncio.to_thread(_read, file, options.max_file_bytes, allowed)
            # The few last results are kept by what the file holds (its SHA-256), not by its path and times: a file changed
            # in place is converted again even when its size and modification time stay the same, and reading and hashing is
            # far cheaper than converting (Pinned by: test_mcp_server.py::TestRepeatedCalls).
            key = (digest, file.name, limit)
            if key in cache:
                cache.move_to_end(key)
                return cache[key]
            if converter is None:
                # One worker process per file, ended after 2 minutes or 2 GB: a document that hangs or balloons must not
                # take the server, and the agent's session, with it.
                converter = IsolatedConverter(workers=1)
            result = await converter.convert(data, file.name, options)
        except ConversionError as error:
            raise ToolError(str(error)) from error
        except ImportError as error:
            # A reader library that cannot be imported (a broken installation), here or in the worker: a fixed sentence, where
            # the SDK answered only "Error executing tool" (Pinned by: test_mcp_server.py::TestConvertDocument::
            # test_a_reader_that_cannot_be_imported_is_a_fixed_sentence)
            raise ToolError(IMPORT_FAILED_MESSAGE) from error
        except OSError as error:   # no permission, a file removed meanwhile
            # The likeliest reason on Windows, and the one the user can act on: an editor holding the file open without
            # sharing it (Pinned by: test_mcp_server.py::TestFileHeldOpenByAnotherProgram::test_a_file_another_program_holds_open_says_so).
            # Asked in a thread, as the path and the read are: it opens the file again.
            if _windows is not None and await asyncio.to_thread(_windows.held_by_another_program, str(file)):
                raise ToolError("The file is open in another program, which does not let it be read. "
                                "Close it there and try again.") from error
            # A file OneDrive keeps online, read while it cannot download it; a denied read of one is a permission
            # (Pinned by: test_mcp_server.py::TestFileKeptOnline::test_a_file_kept_online_that_cannot_be_downloaded_says_so).
            if (_windows is not None and not isinstance(error, PermissionError)
                    and await asyncio.to_thread(_windows.kept_in_the_cloud, str(file))):
                raise ToolError("A sync program such as OneDrive keeps the file online and could not download it. "
                                "Connect, or keep it on this device, and try again.") from error
            raise ToolError("The file could not be read.") from error
        # A result a wall-clock limit cut short (the PDF time budget on a busy machine) is not kept: the next call may get the
        # full reading. A worker that ran out of time raises and is never kept either
        # (Pinned by: test_mcp_server.py::TestRepeatedCalls::test_result_cut_short_by_the_time_budget_is_not_kept).
        # The pictures are not needed for any answer (they stay placeholders), nor is the one section of a document without
        # pages, slides or sheets, which is its text again, so they are not kept.
        kept = replace(result, images=[], fallbacks={}, sections=_units(result))
        if not result.time_limited and _characters(kept) <= _CACHE_MAX_CHARS:
            cache[key] = kept
            while len(cache) > _CACHE_ENTRIES or sum(map(_characters, cache.values())) > _CACHE_MAX_CHARS:
                cache.popitem(last=False)
        return result

    # Both tools only read: clients use the hint to decide whether a call needs the user's confirmation. Each has a title for
    # the people who see a tool listed or asked about (the Anthropic Software Directory asks for title, readOnlyHint and
    # destructiveHint) (Pinned by: test_mcp_server.py::TestCommandLine::test_tools_are_described_for_the_agent).
    def reads_only(title: str) -> ToolAnnotations:
        return ToolAnnotations(title=title, read_only_hint=True, destructive_hint=False, idempotent_hint=True,
                               open_world_hint=False)

    @server.tool(title="Convert document to Markdown", structured_output=False,
                 annotations=reads_only("Convert document to Markdown"), description=(
        "Convert a local document to Markdown.\n\n"
        "path: the file to read (absolute, or relative to where the server was started).\n"
        'sections: which pages, slides or sheets to return, by their numbers in document_outline: "3" or "2-5". '
        "Leave out for the whole document.\n"
        f"max_chars: the most characters of the document to return (default {default_max_chars:,}). A longer text is cut "
        "there, and a note after it says so.\n"
        "start: the character to begin at (default 0), to read on where an answer was cut: the note gives the number. "
        "Keep path and sections the same."))
    async def convert_document(path: str, sections: str | int | None = None, max_chars: int = default_max_chars,
                               start: int = 0) -> str:
        if max_chars < 1:
            raise ToolError("max_chars must be at least 1.")
        if start < 0:
            raise ToolError("start must be 0 or more.")
        chosen = _parse_range(sections)
        # A range is cut out of the whole document, so the whole document has to be read; only the answer is limited. So is
        # what comes after the first answer.
        result = await converted(path, None if chosen or start else max_chars)
        if result.exceeded and not _units(result):
            # Only a document with pages, slides or sheets can be read by `sections`; another is read on by `start`, which
            # counts in the whole text. The text of a conversion that stopped is not always the beginning of it (a table cut
            # in its middle has other rows), so the first answer is taken from the whole text too, which the next call finds
            # in the cache. A document too much to convert whole keeps the answer it has
            # (Pinned by: test_mcp_server.py::TestReadingOn).
            with suppress(ToolError):
                result = await converted(path, None)
        if chosen:
            text, note = _selected(result, chosen, start, max_chars)
        elif not result.exceeded:
            text, note = _part(result.text, start, max_chars)
        elif _units(result):
            # A cut result keeps the units up to the cut, the first one at least.
            text, note = result.text, ("The document is longer than max_chars and was cut. Call document_outline and read it by "
                                       "`sections`, or raise max_chars.")
        else:
            text, note = result.text, ("The document is longer than max_chars and was cut. It is not divided into pages, slides "
                                       "or sheets: raise max_chars to read more.")
        warnings = _warning_lines([warning for warning, code in zip(result.warnings, result.warning_codes, strict=True) if code != "text_limit"])
        tail = [f"[{note}]"] if note else []
        if warnings:
            tail.append("Warnings:\n" + "\n".join(warnings))
        if not text.strip() and not tail:
            tail.append("[No text was extracted.]")
        return "\n\n".join(part for part in (text, *tail) if part)

    @server.tool(title="Outline a document", structured_output=False, annotations=reads_only("Outline a document"), description=(
        "Describe a local document without returning its text: format, title, size, and its pages, slides or sheets with "
        "their numbers, titles and lengths; for a document without these, its headings, each with its `start` and length. Use "
        "it to decide which `sections`, or which `start` and `max_chars`, to ask convert_document for.\n\n"
        "path: the file to read (absolute, or relative to where the server was started)."))
    async def document_outline(path: str) -> str:
        result = await converted(path, None)
        lines = [f"Format: {result.format.value}", f"Characters: {len(result.text):,}"]
        # What the document says about itself is its author's text: kept on one line, so that a title cannot pose as
        # another line of this outline (Pinned by: test_mcp_server.py::TestDocumentOutline::test_title_cannot_add_lines_to_the_outline).
        lines += [f"{key.replace('_', ' ').capitalize()}: {_one_line(value)}" for key, value in result.metadata.items()]
        units = _units(result)
        if units:
            lines.append("")
            lines += _outline_lines(units, default_max_chars)
        elif len(result.text) > default_max_chars:
            # Not 'returns it whole': a call without max_chars stops at the default (Pinned by: test_mcp_server.py::
            # TestDocumentOutline::test_document_without_units_longer_than_max_chars_is_not_said_to_be_returned_whole).
            lines.append("The document is not divided into pages, slides or sheets; convert_document returns its first "
                         f"{default_max_chars:,} characters, and the rest from `start`.")
        elif result.text.strip():
            lines.append("The document is not divided into pages, slides or sheets; convert_document returns it whole.")
        else:
            lines.append("No text was extracted.")
        if not units:
            # In a thread: the blocks of a text of 2 million characters take 0.2 seconds to find
            headings = await asyncio.to_thread(_heading_lines, result, default_max_chars)
            if headings:
                lines += ["", "Headings (to read one, call convert_document with its `start`, and its characters as `max_chars`):", *headings]
        if result.warnings:
            lines += ["", "Warnings:", *_warning_lines(result.warnings)]
        return "\n".join(lines)

    return server


# How a checked file is opened (`_read`): never through a symbolic link (the name was resolved already, so a link there now
# was put in after the check), and without waiting on a FIFO put in place of the file — the regular-file check comes after
# the open, on what was opened. Where a flag does not exist (Windows) it is 0, and binary mode is asked for there.
_OPEN_FLAGS = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
               | getattr(os, "O_BINARY", 0))
# How the folders on the way to it are opened (`_opened_under_a_root`): as folders, and never through a link either. For
# searching only where the system can (`O_SEARCH` on macOS, `O_PATH` on Linux): opened for reading, a folder that may be
# passed through but not listed (`chmod 711`, a shared home folder) refused every file under it, which its name reads
# (Pinned by: test_mcp_server.py::TestWhichFilesMayBeRead::test_file_under_a_folder_that_cannot_be_listed_is_read).
# Where Python offers neither flag (a Python 3.12 built without `O_SEARCH` on macOS) a folder is opened for reading, and one that
# may only be passed through still refuses the files under it, as before.
_SEARCH_ONLY = getattr(os, "O_SEARCH", 0) or getattr(os, "O_PATH", 0)
_FOLDER_FLAGS = ((_SEARCH_ONLY or os.O_RDONLY) | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_CLOEXEC", 0))
# Whether a name can be opened relative to an open folder (`openat`): Linux and macOS, not Windows.
_OPENS_FROM_FOLDER = os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY")
# What opening a symbolic link without following it fails with: ELOOP, or ENOTDIR when a folder was asked for (Linux).
_LINK_ERRORS = (errno.ELOOP, errno.ENOTDIR, errno.EMLINK)


def _read(file: Path, limit: int, allowed: Sequence[tuple[int, int] | None]) -> tuple[bytes, str]:
    """The content of the regular file `_checked_path` returned and its SHA-256, refused from its size when over `limit` and
    otherwise read only up to one byte past it, so a file that grows meanwhile is refused by `convert` instead of being read
    whole. Run in a thread: hashing 50 MB takes tens of milliseconds, which would stall the event loop.

    The file is opened once and everything is decided on that descriptor, which is closed on every refusal (a folder put
    in place of the file was opened and never closed: one descriptor lost per call
    — Pinned by: test_mcp_server.py::TestFileSwappedAfterTheCheck::test_no_descriptor_is_left_open_by_a_refusal). It must be
    a regular file, and with `allowed` roots (empty: no restriction) it must have been reached from one of them
    (`_opened_under_a_root`). Checked by
    name and then opened by name again, the file could be swapped in between — for a link out of the allowed folders, or a
    FIFO that blocks the read for ever; and with only the last name guarded, so could any folder above it
    (Pinned by: test_mcp_server.py::TestFileSwappedAfterTheCheck).
    """
    walked = bool(allowed) and _OPENS_FROM_FOLDER
    descriptor = _opened_under_a_root(file, allowed) if walked else _opened_by_name(file)
    try:
        status = os.fstat(descriptor)
        if not stat.S_ISREG(status.st_mode) or (allowed and not walked and not _still_under_a_root(file, status, allowed)):
            raise ToolError("No file at that path.")
        if status.st_size > limit:
            raise DocumentTooLargeError(f"The file is too large (maximum {_size_text(limit)}).")
        stream = os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise
    with stream:
        data = read_limited(stream, limit, size_hint=status.st_size)
    return data, hashlib.sha256(data).hexdigest()


def _opened_by_name(file: Path) -> int:
    """A descriptor of `file`, opened by its whole name without following a link in the last place."""
    try:
        return os.open(file, _OPEN_FLAGS)
    except OSError as error:
        if not file.is_symlink():
            raise
        raise ToolError("No file at that path.") from error


def _opened_under_a_root(file: Path, allowed: Sequence[tuple[int, int] | None]) -> int:
    """A descriptor of `file`, reached from an allowed folder one name at a time, each opened relative to the folder
    before it and none through a symbolic link.

    Nothing between the check and the open can then lead out of the root: the root is the folder that was opened (its
    device and inode are compared on the descriptor), and a folder below it that was swapped for a link is refused where
    it is met. `O_NOFOLLOW` on the whole name guards only the last name: a parent folder replaced after the check by a
    link to a folder outside was followed, and comparing the opened file with the name again went through the same link
    (Pinned by: test_mcp_server.py::TestFileSwappedAfterTheCheck::test_parent_folder_swapped_for_a_link_is_refused).
    Known accepted gap: a hard link inside a root to a file outside it is that file under another name, and is read.
    """
    for root in file.parents:
        if _identity(root) not in allowed:
            continue
        folder = os.open(root, _FOLDER_FLAGS & ~os.O_NOFOLLOW)   # the root itself was resolved when the server started
        try:
            opened = os.fstat(folder)
            if (opened.st_dev, opened.st_ino) not in allowed:
                continue
            *folders, name = file.relative_to(root).parts
            for part in folders:
                below = os.open(part, _FOLDER_FLAGS, dir_fd=folder)
                os.close(folder)
                folder = below
            return os.open(name, _OPEN_FLAGS, dir_fd=folder)
        except OSError as error:
            if error.errno not in _LINK_ERRORS:
                raise
            raise ToolError("No file at that path.") from error
        finally:
            os.close(folder)
    raise ToolError("The file is outside the folders this server may read.")


def _still_under_a_root(file: Path, opened: os.stat_result, allowed: Sequence[tuple[int, int] | None]) -> bool:
    """Where a name cannot be opened relative to a folder (Windows): whether the file that was opened is the one its real
    path names now, and that path is under an allowed folder. Deliberate: this narrows the time in which a folder can be
    swapped, it does not close it — the names are looked up again after the open."""
    try:
        real = Path(os.path.realpath(file))
        status = os.stat(real, follow_symlinks=False)
    except OSError:
        return False
    return ((status.st_dev, status.st_ino) == (opened.st_dev, opened.st_ino)
            and any(identity in allowed for identity in map(_identity, real.parents) if identity))


def _identity(folder: Path) -> tuple[int, int] | None:
    """What a folder is to the file system (device, inode), or None when it cannot be looked at."""
    try:
        status = folder.stat()
    except OSError:
        return None
    return status.st_dev, status.st_ino


# What a Windows path names when it is not an ordinary local path, read from its text alone (`_network_share`).
_LOCAL_LONG_PATH = re.compile(r"\\\\\?\\[a-zA-Z]:\Z")      # `\\?\C:`: a local path written past the 260-character limit
_LONG_UNC_PREFIX = re.compile(r"\\\\\?\\UNC\\", re.IGNORECASE)   # `\\?\UNC\host\share`: a share written the long way
_DEVICE_PREFIX = re.compile(r"\\\\[.?]\\")                  # `\\.\pipe`, `\\.\C:`, `\\?\GLOBALROOT`: the device namespace
_DEVICE = "device"
# `\??\`: the NT form of `\\?\`. Win32 hands a path with it to the kernel unchanged, so `\??\UNC\host\share` reaches the host
# like `\\?\UNC\host\share` does, while `splitdrive` sees no drive in it at all. Python 3.12 counts it as absolute and resolves
# it as written; 3.13 and later join it to the current folder first. Read as the `\\?\` form it stands for (Pinned by:
# test_mcp_server.py::TestWhichFilesMayBeRead::test_a_network_path_is_refused_before_the_host_is_contacted).
_NT_PREFIX = "\\??\\"


def _network_share(path: str) -> str | None:
    """On Windows, the share a path is on (`\\\\host\\share`, lowercase), `_DEVICE` for a device path, and None for a local
    one. Read from the text only — nothing is looked up. Always None elsewhere: on POSIX `//host` is a local name."""
    if os.name != "nt":
        return None
    path = path.replace("/", "\\")
    if path.startswith(_NT_PREFIX):
        path = "\\\\?\\" + path[len(_NT_PREFIX):]
    drive = os.path.splitdrive(path)[0]
    if not drive.startswith("\\\\") or _LOCAL_LONG_PATH.match(drive):
        return None
    if _LONG_UNC_PREFIX.match(drive):
        drive = "\\\\" + drive[len("\\\\?\\UNC\\"):]
    elif _DEVICE_PREFIX.match(drive):
        return _DEVICE
    return drive.lower()


def _refuse_unchosen_network_path(path: str, shares: frozenset[str]) -> None:
    """Refuse a path on a network share no root is on, and any device path, before anything is looked up (Windows).

    Looking up `\\\\host\\share\\file` is a connection to that host, and Windows signs in to it with the user's credentials
    (NTLM) — whatever the answer and whatever this server decides afterwards. The roots were checked only after the path had
    been resolved, so a path an agent was talked into by a document it read sent the user's hash to the host it named while
    being refused as "outside the folders" (Pinned by:
    test_mcp_server.py::TestWhichFilesMayBeRead::test_a_network_path_is_refused_before_the_host_is_contacted). So a share is
    read only when the operator named it as a root, and without roots too: "any file the user can read" means this machine's
    files; a share to be read is given as `--root \\\\host\\share`. A device path (`\\\\.\\`, `\\\\?\\GLOBALROOT`) names no
    document at all. Known accepted gap: a symbolic link inside a root that points at a share is followed when the path is
    resolved — making one takes a privilege, and write access to the root.
    """
    share = _network_share(path)
    if share == _DEVICE:
        raise ToolError("path must name a file.")
    if share is not None and share not in shares:
        raise ToolError("Files on a network share are read only when the share is given as a root (--root).")


def _local(path: Path) -> Path:
    """`path`, or on Windows its long form when its full path is too long to be looked at as it is (`_windows.openable`).

    In its ordinary form such a path is "not there" on every machine without LongPathsEnabled (the default): a document
    deep in a synchronised folder with long names was "No file at that path.", and a root that long "not a folder"
    (Pinned by: test_mcp_server.py::TestFilesAtALongPath). The long form is still checked against the roots by what the
    folders are, as every path is.
    """
    return Path(_windows.openable(str(path))) if _windows is not None else path


def _checked_path(path: str, allowed: list[tuple[int, int] | None]) -> Path:
    """The real file behind `path`.

    Symbolic links are followed before the folders are checked, so a link inside an allowed folder cannot lead out of it
    (Pinned by: test_mcp_server.py::TestWhichFilesMayBeRead::test_symbolic_link_inside_a_root_cannot_lead_out_of_it).
    A folder is recognised by what it is, not by how its name is spelled: on macOS `~/documents` and `~/Documents` are one
    folder, and so are a Korean name typed composed and the same name as the file system lists it, decomposed. Compared as
    text, the paths an agent got from a directory listing were refused
    (Pinned by: TestWhichFilesMayBeRead::test_root_is_recognised_whatever_the_spelling_of_its_name).
    """
    if not path or "\x00" in path:
        raise ToolError("path must name a file.")
    try:
        file = _local(Path(path).expanduser()).resolve()
        if allowed and not any(identity in allowed for identity in map(_identity, file.parents) if identity):
            raise ToolError("The file is outside the folders this server may read.")
        exists = file.is_file()
    except (OSError, RuntimeError, ValueError) as error:   # a name too long for the system, a loop of links
        raise ToolError("No file at that path.") from error
    if not exists:
        raise ToolError("No file at that path.")
    return file


def _units(result: ConversionResult) -> list[Section]:
    return [section for section in result.sections if section.kind is not SectionKind.DOCUMENT]


def _characters(result: ConversionResult) -> int:
    """The characters a kept result holds: its text, and that of its sections with the templates they were made from."""
    return len(result.text) + sum(len(section.text) + (0 if section.template is section.text else len(section.template))
                                  for section in result.sections)


def _one_line(text: str, limit: int = 300) -> str:
    """Text from the document (a title, a sheet name inside a warning) on one line of bounded length."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit - 1].rstrip() + "…"


def _numbers(indexes: list[int]) -> str:
    """`1-3, 5` for [1, 2, 3, 5]."""
    runs: list[list[int]] = []
    for index in indexes:
        if runs and index == runs[-1][1] + 1:
            runs[-1][1] = index
        else:
            runs.append([index, index])
    shown = [str(first) if first == last else f"{first}-{last}" for first, last in runs[:20]]
    return ", ".join(shown) + (", …" if len(runs) > 20 else "")


def _parse_range(sections: str | int | None) -> tuple[int, int] | None:
    if isinstance(sections, int) and not isinstance(sections, bool):   # an agent passing the page number as a number
        sections = str(sections)
    if sections is None or not isinstance(sections, str) or not sections.strip():
        if sections is None or isinstance(sections, str):
            return None
        raise ToolError('sections must be a number or a range counted from 1, such as "3" or "2-5".')
    match = _RANGE.match(sections)
    if match is None:
        raise ToolError('sections must be a number or a range counted from 1, such as "3" or "2-5".')
    first = int(match.group(1))
    last = int(match.group(2)) if match.group(2) else first
    if first < 1 or last < first:
        raise ToolError('sections must be a number or a range counted from 1, such as "3" or "2-5".')
    return first, last


def _part(text: str, start: int, max_chars: int) -> tuple[str, str]:
    """`max_chars` characters of `text` from `start` on, and a note that says where to read on, or that nothing is there. The
    parts put together are the text: none is trimmed."""
    if start and start >= len(text):
        return "", f"Nothing is left at start={start}: the text has {len(text):,} characters."
    end = start + max_chars
    if end >= len(text):
        return text[start:], ""
    return text[start:end], (f"Cut at max_chars: these are the characters {start:,} to {end:,} of {len(text):,}. "
                             f"Call again with start={end} to read on.")


def _selected(result: ConversionResult, chosen: tuple[int, int], start: int, max_chars: int) -> tuple[str, str]:
    """The text of the chosen pages / slides / sheets and a note when something has to be said about the choice."""
    units = _units(result)
    if not units:
        if not result.text.strip():
            return "", ""
        text, note = _part(result.text, start, max_chars)
        return text, "The document is not divided into pages, slides or sheets" + (f". {note}" if note else "; this is all of it."
                                                                                   if not start else ".")
    first, last = chosen
    picked = [section for section in units if first <= section.index <= last]
    if not picked:
        # The numbers that exist, not their count: a workbook whose first sheet is hidden has a sheet 2 and no sheet 1.
        return "", (f"Nothing is in the range asked for. The {_UNIT[units[0].kind].lower()}s of this document are numbered "
                    f"{_numbers([section.index for section in units])}.")
    return _part("\n\n".join(_section_text(section) for section in picked), start, max_chars)


def _section_text(section: Section) -> str:
    heading = section_heading(section) or f"<!-- Page {section.index} -->"
    return f"{heading}\n\n{section.text}" if section.text else heading


def _outline_line(section: Section) -> str:
    title = f' "{_one_line(section.title, 120)}"' if section.title else ""
    return f"{_UNIT[section.kind]} {section.index}{title}: {len(section.text):,} characters"


def _outline_lines(units: list[Section], room: int) -> list[str]:
    """A line per page, slide or sheet, as many as fit in `room` characters (the server's `--max-chars`); the units past it are
    counted on one line with their numbers. Listed whole, a workbook of 3,000 sheets gave an outline of 173,000 characters
    whatever the server's limit (Pinned by: test_mcp_server.py::TestDocumentOutline::test_outline_of_many_units_stays_within_max_chars)."""
    lines: list[str] = []
    used = 0
    for count, section in enumerate(units):
        line = _outline_line(section)
        used += len(line) + 1
        if used > room and lines:
            rest = units[count:]
            # "1 more sheets" when one was left (Pinned by: test_mcp_server.py::TestDocumentOutline::test_one_unit_left_is_named_singular)
            kind = _UNIT[rest[0].kind].lower() + ("s" if len(rest) > 1 else "")
            lines.append(f"… and {len(rest):,} more {kind} ({_numbers([unit.index for unit in rest])}), "
                         f"not listed here: convert_document reads {'them' if len(rest) > 1 else 'it'} by `sections`.")
            break
        lines.append(line)
    return lines


def _heading_lines(result: ConversionResult, room: int) -> list[str]:
    """A line per heading of a document without pages, slides or sheets (HWP, DOCX, EPUB, …), under the heading it stands under:
    where it begins, the characters up to the next block that does not stand under it (`outline.with_paths`: a message of a
    mailbox holds its headings whatever their levels, a heading in a quotation ends with it), and its title. As many as fit in
    `room`, the rest counted, as the units are (`_outline_lines`). Nothing for fewer than two: one title over the whole text
    leaves nothing to choose.

    The outline said only that such a document is not divided, so an agent that looked for one place in a report of 150,000
    characters read it from its start (Pinned by: test_mcp_server.py::TestHeadingsOfTheOutline)."""
    headings: list[list] = []   # where it begins, where it ends, how many headings it stands under, its title
    open_headings: list[list] = []
    for block, above in with_paths(result):
        while len(open_headings) > len(above):   # this block does not stand under it
            open_headings.pop()[1] = block.start
        if block.kind == "heading":
            headings.append([block.start, len(result.text), len(above), block.title])
            open_headings.append(headings[-1])
    if len(headings) < 2:
        return []
    lines: list[str] = []
    used = 0
    for place, (start, end, depth, title) in enumerate(headings):
        # The title last: it is the author's text, and could hold a start and a length of its own
        line = f"{'  ' * depth}start={start}, {end - start:,} characters: {_one_line(title, 120)}"
        used += len(line) + 1
        if used > room and lines:
            rest = len(headings) - place
            lines.append(f"… and {rest:,} more heading{'s' if rest > 1 else ''} from start={start} on, not listed here.")
            break
        lines.append(line)
    return lines


def _warning_lines(warnings: list[str]) -> list[str]:
    """`- warning` lines, at most `_MAX_WARNINGS`, the rest counted on one line. Listed whole, a workbook of 400 hidden sheets
    put 25,000 characters of warnings under a 200-character answer, on every call
    (Pinned by: test_mcp_server.py::TestConvertDocument::test_warnings_of_an_answer_are_bounded)."""
    lines = [f"- {_one_line(warning)}" for warning in warnings[:_MAX_WARNINGS]]
    if len(warnings) > _MAX_WARNINGS:
        left = len(warnings) - _MAX_WARNINGS
        lines.append(f"- … and {left:,} more warning{'s' if left > 1 else ''}.")
    return lines


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="opendockit-mcp", description="MCP server that converts local documents to Markdown.")
    parser.add_argument("--root", action="append", default=[], metavar="DIR",
                        help=f"only read files under this folder (repeatable; also the {ROOTS_VARIABLE} environment variable, "
                             "separated like PATH). Without it, any file the user running the server can read.")
    parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS, metavar="N",
                        help="default limit on the characters one call returns (default: %(default)s)")
    parser.add_argument("--version", action="version", version=f"opendockit-mcp {__version__}")
    args = parser.parse_args(argv)
    if MCPServer is None:
        parser.exit(1, _NEEDS_SDK + "\n")
    if args.max_chars < 1:
        parser.error("--max-chars must be at least 1")
    named = [root.strip() for root in args.root]
    if ROOTS_VARIABLE in os.environ:
        named += [part.strip() for part in os.environ[ROOTS_VARIABLE].split(os.pathsep)]
    # A root that is empty is a mistake, not "no restriction": `--root "$DOCS"` with DOCS unset must not open everything,
    # and must not quietly mean the current folder (Pinned by: test_mcp_server.py::TestCommandLine::test_empty_root_is_an_error).
    if any(not root for root in named):
        parser.error(f"--root and {ROOTS_VARIABLE} must name folders; an empty value was given")
    roots = [Path(root) for root in named]
    missing = [str(root) for root in roots if not _local(root.expanduser()).is_dir()]
    if missing:
        parser.error(f"not a folder: {', '.join(missing)}")
    create_server(roots, args.max_chars).run("stdio")


if __name__ == "__main__":
    main()
