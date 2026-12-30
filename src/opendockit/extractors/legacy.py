"""Word and PowerPoint 97-2003 (.doc, .ppt), read through an installed LibreOffice.

When LibreOffice is installed, it is run headless to convert the file to DOCX / PPTX inside a private temporary
directory, and the result goes through the ordinary DOCX / PPTX extractors. When it is not installed, the file is read
by the readers in Python (`_doc_binary`, `_ppt_binary`), and rejected with advice only when they cannot read it.
Nothing else in the library depends on LibreOffice.
The decisions are in docs/decisions/legacy-office.md.
"""

from bisect import bisect_right
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from functools import lru_cache
from io import BytesIO
import os
from pathlib import Path
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

from opendockit._compat import which
from opendockit.exceptions import (
    ConversionError,
    CorruptedDocumentError,
    DocumentTooLargeError,
    EncryptedDocumentError,
    UnsupportedFormatError,
)
from opendockit.extractors._converted import read_as_converted
from opendockit.extractors._doc_binary import (
    MERGED,
    MERGED_ABOVE,
    MERGED_DOWN_FIRST,
    MERGED_FIRST,
    DocFormatError,
    DocList,
    DocTable,
    doc_blocks,
    read_doc,
    read_word6,
    table_stream_name,
)
from opendockit.extractors._doc_pictures import PicturePlace
from opendockit.extractors._encoding import decode_text, decoding_warnings
from opendockit.extractors._inline import (
    merge_emphasis_marks,
    plain_inline,
    resolve_inline,
    resolve_scripts,
    resolve_strikes,
)
from opendockit.extractors._lists import DOCX_NUMBER_SHAPES, Numbering, NumberLevel, cell_level_mark, list_item_prefix
from opendockit.extractors._notation import omitted_rows_warning
from opendockit.extractors._officeart import InflateBudget, PictureStream
from opendockit.extractors._ole import OleFile, OleStreams
from opendockit.extractors._package import fits_uncompressed
from opendockit.extractors._ppt_binary import LEVEL_MARK, PptFormatError, read_ppt
from opendockit.extractors._properties import ole_summary
from opendockit.extractors.docx import _HEADING_MAX_CHARS, extract_docx
from opendockit.extractors.pptx import extract_pptx
from opendockit.markdown import TableGrid, escape_block_marks, join_blocks, render_table
from opendockit.models import ConvertOptions, Extraction, Section, SectionKind


if os.name == "nt":
    import winreg

    from opendockit import _windows
else:
    winreg = None
    _windows = None


# Path of the LibreOffice program to use. An empty value switches the bridge off (no subprocess is ever started).
SOFFICE_ENVIRONMENT_VARIABLE = "OPENDOCKIT_SOFFICE"

# Time limit of one LibreOffice run, in seconds. A cold start with a fresh profile takes 1-5 seconds and an ordinary document
# well under a second more, so this is generous. It is kept below the default `IsolatedConverter` timeout (120 s): there the
# worker is killed outright when its own limit passes, which would leave LibreOffice running with nobody to stop it
# (Pinned by: test_legacy.py::TestRunner::test_time_limit_is_finite_and_below_the_isolated_converter_default).
CONVERSION_TIMEOUT = 60.0

_NOT_INSTALLED = ("Legacy {name} (.{extension}) documents need LibreOffice to be converted. Install LibreOffice "
                  "(https://www.libreoffice.org, or `brew install --cask libreoffice` / `apt install libreoffice` / "
                  "`winget install TheDocumentFoundation.LibreOffice`), or save the file as {modern} and upload it again.")
_TIMED_OUT = "The document took too long to convert with LibreOffice. It is too large or too complex."
_NO_OUTPUT = "LibreOffice could not convert the document. The file may be corrupted."
_NOT_STARTED = "LibreOffice could not be started to convert the document."
_NO_SCRATCH = ("The temporary files for the LibreOffice conversion could not be written or read. "
               "Check the free space and permissions of the temporary folder.")
_ENCRYPTED = "The document is password-protected. Please remove the password and upload it again."
_TOO_LARGE = "The document becomes too large when decompressed."
CONVERTED_WARNING = "The document was converted with LibreOffice before reading, so layout details may differ from the original."

_PROGRAM_NAMES = ("soffice", "libreoffice")
_MACOS_PROGRAM = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
_LINUX_PROGRAMS = ("/usr/lib/libreoffice/program/soffice", "/usr/lib64/libreoffice/program/soffice", "/opt/libreoffice/program/soffice")
# Whether the places above are looked in: not on Windows, where a path that starts with `/` is a path of the current
# drive. `C:\` lets every user of the machine add folders, so `\usr\lib\libreoffice\program\soffice` was a place any of them
# could put a program in, and it was looked in before Program Files: measured on Windows 11 (a drive letter pointed at a
# scratch folder that held a stand-in there), that program was started as LibreOffice
# (Pinned by: test_legacy.py::TestLookup::test_the_places_of_other_systems_are_not_looked_in_on_windows).
_ON_WINDOWS = os.name == "nt"
_WINDOWS_FOLDER_VARIABLES = ("PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432")
# Where Windows itself records the folders, read when the environment does not name them. A process cannot count on its
# environment: an MCP client starts its servers with a short list of variables, and the one of the official SDK has no
# PROGRAMFILES, so a LibreOffice installed in the default place was "not installed" for the MCP server — and only there
# (Pinned by: test_legacy.py::TestLookup::test_windows_install_is_found_without_the_program_files_variables,
# TestRealLibreOffice::test_found_with_the_environment_an_mcp_client_passes). The installer records its own `program`
# folder as the default value of `UNO\InstallPath`, which also finds an install outside Program Files.
_WINDOWS_INSTALL_KEY = r"SOFTWARE\LibreOffice\UNO\InstallPath"
_WINDOWS_FOLDERS_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion"
_WINDOWS_FOLDER_VALUES = ("ProgramFilesDir", "ProgramFilesDir (x86)", "ProgramW6432Dir")

# Neutral names inside the temporary directory. The user's file name never reaches a command line or the file system.
_INPUT_STEM = "input"
_PROFILE_FOLDER = "profile"
_OUTPUT_FOLDER = "out"

# Settings written into the private profile before LibreOffice starts: macros off at the highest level LibreOffice offers,
# links not updated, and every HTTP(S) request sent to a proxy that does not exist (the discard port of this machine). With
# the default profile a picture linked by URL was fetched while converting (a request to an address chosen by the document);
# with only the link settings LibreOffice still sent OPTIONS and HEAD requests to it
# (Pinned by: test_legacy.py::TestRealLibreOffice::test_linked_picture_is_not_fetched_from_the_network).
# See docs/decisions/legacy-office.md for what this does and does not guarantee.
_PROFILE_SETTINGS = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema"\
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse">\
<value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse">\
<value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse">\
<value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="FirstRun" oor:op="fuse"><value>false</value></prop></item>
<item oor:path="/org.openoffice.Inet/Settings"><prop oor:name="ooInetProxyType" oor:op="fuse"><value>1</value></prop></item>
<item oor:path="/org.openoffice.Inet/Settings"><prop oor:name="ooInetHTTPProxyName" oor:op="fuse"><value>127.0.0.1</value></prop></item>
<item oor:path="/org.openoffice.Inet/Settings"><prop oor:name="ooInetHTTPProxyPort" oor:op="fuse"><value>9</value></prop></item>
<item oor:path="/org.openoffice.Inet/Settings"><prop oor:name="ooInetHTTPSProxyName" oor:op="fuse"><value>127.0.0.1</value></prop></item>
<item oor:path="/org.openoffice.Inet/Settings"><prop oor:name="ooInetHTTPSProxyPort" oor:op="fuse"><value>9</value></prop></item>
<item oor:path="/org.openoffice.Inet/Settings"><prop oor:name="ooInetNoProxy" oor:op="fuse"><value></value></prop></item>
</oor:items>
"""

# Word: the `fEncrypted` bit of the FIB — bit 8 of the 16-bit flags at offset 10 of the `WordDocument` stream ([MS-DOC] 2.5.2).
_FIB_FLAGS_OFFSET = 10
_FIB_ENCRYPTED = 0x0100
# PowerPoint: `headerToken` of the CurrentUserAtom, at offset 12 of the `Current User` stream ([MS-PPT] 2.3.2).
_CURRENT_USER_TOKEN_OFFSET = 12
_CURRENT_USER_ENCRYPTED_TOKEN = 0xF3D1C4DF


# The document was read without LibreOffice, by the reader in Python (`extract_doc_natively`)
NATIVE_WARNING = ("The Word 97-2003 document was read without LibreOffice: its text, tables, headings, notes, text boxes "
                  "and pictures are kept; headers and footers are not. Install LibreOffice to "
                  "read the rest.")


# A Word 6.0 / 95 document read the same way (`_doc_binary.read_word6`)
NATIVE_WORD6_WARNING = ("The Word 6.0 / 95 document was read without LibreOffice: its text is kept; its pictures, tables, headings, "
                        "notes, headers and footers are not. Install LibreOffice to read the rest.")


# The presentation was read without LibreOffice, by the reader in Python (`extract_ppt_natively`)
NATIVE_PPT_WARNING = ("The PowerPoint 97-2003 presentation was read without LibreOffice: the text, titles, tables, "
                      "pictures and speaker notes of its slides are kept, with bold, italic, raised and lowered characters; charts "
                      "are not. Install LibreOffice to "
                      "read the rest.")


# A PowerPoint 95 presentation read without LibreOffice from its `Text_Content` stream (`extract_ppt_natively`)
NATIVE_PPT95_WARNING = ("The PowerPoint 95 presentation was read without LibreOffice: its text is kept in the order "
                        "of its slides; where one slide ends and the next begins is not, nor are pictures, tables and "
                        "formatting. Install LibreOffice to read the rest.")

# The copy of itself as PowerPoint 97 that a presentation saved as "PowerPoint 97-2003 & 95" holds
_PPT_DUAL_STORAGE = "PP97_DUALSTORAGE/"
# The text of a PowerPoint 95 presentation as PowerPoint wrote it for other programs to read
_PPT95_TEXT = "Text_Content"
_PPT95_TEXT_MIN = 4096
# The record type of the CurrentUserAtom of PowerPoint 97 and later ([MS-PPT] 2.3.2)
_CURRENT_USER_RECORD = 0x0FF6
_PPT95_NOT_TEXT = re.compile(r"[\x00-\x08\x0c\x0e-\x1f]")
# A temporary mark of how characters are written, in a text of the reader in Python (`_inline`)
_PPT_MARK = re.compile(r"[\x02-\x06\x0e-\x14\x16-\x18]")
_PPT_LINE_END = re.compile("[\n\x0b]")


class ConversionTimeout(Exception):
    """LibreOffice did not finish within `CONVERSION_TIMEOUT`. Raised by the runner; never leaves this module."""


class ProgramNotStarted(Exception):
    """The LibreOffice program could not be started (the `OSError` of `subprocess.Popen` is its cause). Raised by the
    runner; never leaves this module."""


def extract_doc(data: bytes, options: ConvertOptions) -> Extraction:
    if find_soffice() is None and not _is_encrypted_doc(data):
        return _with_summary(extract_doc_natively(data, options), data)
    return _extract_through_libreoffice(data, options, name="Word", extension="doc", target="docx",
                                        output_filter="MS Word 2007 XML", encrypted=_is_encrypted_doc, extract=extract_docx)


def extract_ppt(data: bytes, options: ConvertOptions) -> Extraction:
    if find_soffice() is None and not _is_encrypted_ppt(data):
        return _with_summary(extract_ppt_natively(data, options), data)
    return _extract_through_libreoffice(data, options, name="PowerPoint", extension="ppt", target="pptx",
                                        output_filter="Impress MS PowerPoint 2007 XML", encrypted=_is_encrypted_ppt,
                                        extract=extract_pptx)


def _extract_through_libreoffice(data: bytes, options: ConvertOptions, *, name: str, extension: str, target: str, output_filter: str,
                                 encrypted: Callable[[bytes], bool],
                                 extract: Callable[[bytes, ConvertOptions], Extraction]) -> Extraction:
    # The password check comes first: it needs no LibreOffice, so the advice is the same on every machine, and LibreOffice
    # is never started on a file it could only fail on
    # (Pinned by: test_legacy.py::TestEncryption::test_password_is_reported_even_without_libreoffice).
    if encrypted(data):
        raise EncryptedDocumentError(_ENCRYPTED)

    program = find_soffice()
    if program is None:
        raise UnsupportedFormatError(_NOT_INSTALLED.format(name=name, extension=extension, modern=target.upper()))

    try:
        converted = _run_soffice(program, data, extension, target, output_filter, options.max_uncompressed_bytes)
    except ConversionTimeout as exc:
        raise DocumentTooLargeError(_TIMED_OUT) from exc
    except ProgramNotStarted as exc:
        # The program disappeared or may not be executed. The cached lookup is dropped so a repaired install is found again.
        reset_soffice_cache()
        raise UnsupportedFormatError(_NOT_STARTED) from exc.__cause__
    except OSError as exc:
        # The temporary folder could not be made, written or read (a full disk, a read-only temporary folder). Taken with the
        # start of the program, it was 'LibreOffice could not be started' and dropped the lookup of a program that was fine
        # (Pinned by: test_legacy.py::TestRunner::test_temporary_folder_that_cannot_be_written_is_not_a_program_that_cannot_be_started).
        raise ConversionError(_NO_SCRATCH) from exc
    if not converted:
        raise CorruptedDocumentError(_NO_OUTPUT)

    _guard_converted_zip(converted, options)
    # Read as a package LibreOffice wrote: its date and time fields hold the moment of this conversion, and are left out, so
    # that a file gives the same text on every run (`_converted`; Pinned by: test_legacy.py::TestClockFields)
    with read_as_converted():
        extraction = extract(converted, options)
    extraction.warnings.append(CONVERTED_WARNING)
    return _with_summary(extraction, data)


def _with_summary(extraction: Extraction, data: bytes) -> Extraction:
    """With what the document's own summary information says of it: the title and the author where the copy LibreOffice wrote
    gives none (there is no copy without LibreOffice), and the last change always, because the copy has the moment of its
    writing where the document states none (Pinned by: test_document_dates.py::TestBinaryOffice)."""
    extraction.metadata.pop("modified", None)
    extraction.metadata = {**ole_summary(data), **extraction.metadata}
    return extraction


def find_soffice() -> str | None:
    """Path of the LibreOffice program, or None when there is none (or the bridge is switched off).

    `OPENDOCKIT_SOFFICE` wins when it is set: its value is the program to run, and nothing else is searched — a wrong path
    means "not available", not "fall back to whatever is installed"; an empty value switches the bridge off. The variable is
    read on every call, the search of the machine is cached (`reset_soffice_cache`).
    """
    override = os.environ.get(SOFFICE_ENVIRONMENT_VARIABLE)
    if override is not None:
        override = override.strip()
        return override if override and os.path.isfile(override) else None
    return _installed_soffice()


def reset_soffice_cache() -> None:
    """Forget where LibreOffice was found (after installing it in a running process; in tests)."""
    _installed_soffice.cache_clear()


@lru_cache(maxsize=1)
def _installed_soffice() -> str | None:
    for name in _PROGRAM_NAMES:
        found = which(name)   # on Windows never a program of the current folder that PATH does not name (`_compat.which`)
        if found:
            return found
    candidates = [] if _ON_WINDOWS else [_MACOS_PROGRAM, *_LINUX_PROGRAMS]
    for variable in _WINDOWS_FOLDER_VARIABLES:
        folder = os.environ.get(variable)
        if folder:
            candidates.append(os.path.join(folder, "LibreOffice", "program", "soffice.exe"))
    installed, program_folders = _windows_registry_folders()
    candidates += [os.path.join(folder, "soffice.exe") for folder in installed]
    candidates += [os.path.join(folder, "LibreOffice", "program", "soffice.exe") for folder in program_folders]
    return next((candidate for candidate in candidates if os.path.isfile(candidate)), None)


def _windows_registry_folders() -> tuple[list[str], list[str]]:
    """The `program` folders LibreOffice's installer recorded, and the Program Files folders, from the registry (Windows).

    Both views of the machine key are read, so a 32-bit LibreOffice is found from a 64-bit Python and the other way round,
    and the user's own key for an install made for one user. Empty elsewhere, and wherever the registry cannot be read.
    """
    if winreg is None:
        return [], []
    views = (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY)
    installed = [_registry_text(hive, _WINDOWS_INSTALL_KEY, "", view)
                 for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER) for view in views]
    folders = [_registry_text(winreg.HKEY_LOCAL_MACHINE, _WINDOWS_FOLDERS_KEY, name, winreg.KEY_WOW64_64KEY)
               for name in _WINDOWS_FOLDER_VALUES]
    return list(dict.fromkeys(filter(None, installed))), list(dict.fromkeys(filter(None, folders)))


def _registry_text(hive: int, key: str, name: str, view: int) -> str | None:
    """A text value of the registry (`""` is a key's default value), with its variables expanded; None without one."""
    try:
        with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as opened:
            value, kind = winreg.QueryValueEx(opened, name)
    except OSError:
        return None
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    return winreg.ExpandEnvironmentStrings(value) if kind == winreg.REG_EXPAND_SZ else value


def _soffice_command(program: str, source: Path, profile: Path, out_dir: Path, target: str, output_filter: str) -> list[str]:
    """The argument list of one conversion. Every value is ours: fixed options, and paths inside the temporary directory."""
    return [
        program,
        f"-env:UserInstallation={profile.as_uri()}",  # private profile: no clash with other conversions or a desktop LibreOffice
        "--headless", "--invisible", "--norestore", "--nolockcheck", "--nodefault", "--nofirststartwizard", "--nologo",
        "--convert-to", f"{target}:{output_filter}",
        "--outdir", str(out_dir),
        str(source),
    ]


def _run_soffice(program: str, data: bytes, extension: str, target: str, output_filter: str, max_output_bytes: int) -> bytes | None:
    """Convert `data` with LibreOffice and return the converted file, or None when LibreOffice wrote none.

    Raises `ConversionTimeout` when the time limit passes, `ProgramNotStarted` when the program cannot be started and `OSError`
    when the temporary directory cannot be made, written or read. Everything happens inside one temporary directory that is
    removed on every path.
    """
    with _scratch_folder() as folder:
        root = Path(folder).resolve()
        source = root / f"{_INPUT_STEM}.{extension}"
        source.write_bytes(data)
        profile = root / _PROFILE_FOLDER
        (profile / "user").mkdir(parents=True)
        (profile / "user" / "registrymodifications.xcu").write_text(_PROFILE_SETTINGS, encoding="utf-8")
        out_dir = root / _OUTPUT_FOLDER
        out_dir.mkdir()

        _run(_soffice_command(program, source, profile, out_dir, target, output_filter), root)

        output = out_dir / f"{_INPUT_STEM}.{target}"
        try:
            size = output.stat().st_size
        except OSError:
            return None
        if size == 0:
            return None
        # The result is read into memory, so its size on disk is checked first. A ZIP is never larger than its content plus
        # a small overhead, so anything over the uncompressed limit would be rejected by the ZIP check anyway.
        if size > max_output_bytes:
            raise DocumentTooLargeError(_TOO_LARGE)
        return output.read_bytes()


@contextmanager
def _scratch_folder() -> Iterator[str]:
    """The private temporary folder of one conversion, removed afterwards on every path.

    On Windows it is removed through its long form (`\\\\?\\C:\\…`) and tried again for a moment. LibreOffice fills its
    profile with paths of 140 characters and more below the folder, which it writes through the long form itself, so under
    a temporary folder of a hundred characters (a service account, a nested `TMP`) they passed the 260-character limit of
    ordinary paths: the removal failed on every conversion and `ignore_cleanup_errors` hid it — a folder left behind per
    document (Pinned by: test_legacy.py::TestRealLibreOffice::test_no_folder_is_left_under_a_long_temporary_path).

    It holds the uploaded document, so only this user may open it. POSIX has that from the mode `mkdtemp` gives, and Windows
    from Python 3.12.4 on. Before 3.12.4 (and on 3.11) the folder took the permissions of the temporary folder above it, which a TEMP
    shared with others lets them read (CVE-2024-4030): there it is made as 3.12.4 makes it (`private_temporary_folder`)
    (Pinned by: test_legacy.py::TestScratchFolderAccess::test_only_this_user_may_open_the_folder_windows).
    """
    if os.name != "nt":
        with tempfile.TemporaryDirectory(prefix="opendockit-", ignore_cleanup_errors=True) as folder:
            yield folder
        return
    folder = _windows.private_temporary_folder("opendockit-")
    try:
        yield folder
    finally:
        _remove_folder(folder, _REMOVE_SECONDS)


# How long the removal of a conversion's folder is tried (Windows): LibreOffice has been ended by then (`end_job`), so this
# only covers a file a scanner opened behind it.
_REMOVE_SECONDS = 2.0
# How long the processes of a LibreOffice run may take to end once their job is ended. Ending one is asynchronous, and the
# folder cannot be removed while one still holds a file of it or has it as its current directory.
_END_SECONDS = 10.0


def _remove_folder(folder: str, seconds: float) -> None:
    """Remove a folder and everything in it, through its long form, trying again for up to `seconds` (Windows)."""
    target = _windows.long_path(folder)
    deadline = time.monotonic() + seconds
    while True:
        shutil.rmtree(target, ignore_errors=True)
        if not os.path.lexists(target) or time.monotonic() >= deadline:
            return
        time.sleep(0.05)


def _run(command: list[str], working_folder: Path) -> None:
    """Run the command to its end or to the time limit. Its exit code and output are not used: LibreOffice exits with 0 on a
    file it could not read, so the only signal is whether the output file exists."""
    # `soffice` is a launcher (a shell script on Linux and Homebrew, `soffice.exe` starting `soffice.bin` on Windows), so the
    # real program is a grandchild. On POSIX it gets its own process group, and the whole group is killed on timeout; killing
    # only the launcher left `soffice.bin` running (Pinned by: test_legacy.py::TestRunner::test_timeout_kills_the_whole_process_group).
    own_group = os.name == "posix"
    guard = _start_guard(working_folder) if own_group else _start_windows_guard(working_folder)
    # On Windows a job object ends LibreOffice in place of the process group: our death closes its handle and the kernel
    # ends the launcher and the `soffice.bin` it started with us, so a worker killed on its time limit — where no `finally`
    # of ours runs — leaves no program behind, and the guard above removes the folder
    # (Pinned by: test_legacy.py::TestRunner::test_killing_the_converting_process_leaves_no_launcher_child_and_no_folder_windows).
    job = _windows.job_for_children() if _windows is not None else None
    process = None
    try:
        try:
            # CREATE_NO_WINDOW, as for the guard and taskkill: with LibreOffice's folder on PATH, `soffice` is `soffice.com`,
            # a console program, and started from a process without a console (pythonw, a program started detached) it
            # opened a window for every document (Pinned by: test_legacy.py::TestRunner::
            # test_a_console_launcher_opens_no_window_from_a_process_without_a_console). `soffice.exe` is not changed by it.
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       cwd=working_folder, start_new_session=own_group, shell=False,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            raise ProgramNotStarted from exc
        if guard is not None and own_group:   # the Windows guard watches this process, so there is nothing to tell it
            _tell_guard(guard, process.pid)
        if job is not None:
            # Known accepted gap: the launcher is put in after it started, so a `soffice.bin` it managed to start in those
            # microseconds is outside the job. `taskkill /T` below still ends that one on the normal path.
            _windows.add_process(job, process.pid)
        process.wait(timeout=CONVERSION_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise ConversionTimeout from exc
    finally:
        # Also after a normal exit of the launcher and on any other exception (KeyboardInterrupt): nothing of ours stays behind.
        if process is not None:
            _kill(process, own_group)
        if guard is not None:
            _stop_guard(guard)
        if job is not None:
            # Waited for, not only closed: a `soffice.bin` killed on the time limit was still going down when the folder was
            # removed, so the removal failed on its files and the folder stayed
            # (Pinned by: test_legacy.py::TestRealLibreOffice::test_no_folder_is_left_after_the_time_limit).
            _windows.end_job(job, _END_SECONDS)
            _windows.close_job(job)


# What the guard process runs. It waits for its standard input to close, which happens when the process that started the
# conversion is gone, then kills the process group named on the first line and removes the folder given as its argument.
# "Gone" is seen two ways: the pipe closes, or the guard has a new parent. The second is needed when the converting process had
# forked meanwhile — the fork holds a copy of the pipe, and the guard used to wait for that process to end as well.
# The parent is watched only when it is the process named in the arguments: started through a wrapper that is not replaced
# by the interpreter, the guard has another parent from the start and relies on the pipe alone.
_GUARD = (
    "import os, select, shutil, signal, sys\n"
    "parent, fd, said = os.getppid(), sys.stdin.fileno(), b''\n"
    "watch = str(parent) == sys.argv[2]\n"
    "while not watch or os.getppid() == parent:\n"
    "    if select.select([fd], [], [], 1.0)[0]:\n"
    "        piece = os.read(fd, 64)\n"
    "        if not piece:\n"
    "            break\n"
    "        said += piece\n"
    "group = said.split(b'\\n')[0].strip()\n"
    "try:\n"
    "    os.killpg(int(group), signal.SIGKILL) if group else None\n"
    "except (OSError, ValueError):\n"
    "    pass\n"
    "shutil.rmtree(sys.argv[1], ignore_errors=True)\n"
)
_PYTHON_PROGRAM = re.compile(r"(?:python|pypy)[\w.-]*\Z", re.IGNORECASE)

# What the Windows guard runs. It waits on a handle to the process that started it — no pipe and no polling — and removes
# the folder once that process is gone. The job object ends LibreOffice itself, so the folder is all this has to remove.
#
# The removal is tried again until it works, for `_WINDOWS_GUARD_SECONDS`. Windows refuses to remove a folder that is a
# running process's current directory, and LibreOffice is started with the folder as its own (`cwd=working_folder`): the
# kernel ends it when the job's handle closes, but it does so after the process this guard waits on has already gone, so a
# single attempt removes nothing and `ignore_errors` hides that it removed nothing
# (Pinned by: test_legacy.py::TestRunner::test_the_windows_guard_removes_a_folder_still_held_as_a_current_directory).
_WINDOWS_GUARD_SECONDS = 30.0
_WINDOWS_GUARD = (
    "import ctypes, os, shutil, sys, time\n"
    "from ctypes import wintypes\n"
    "library = ctypes.WinDLL('kernel32', use_last_error=True)\n"
    "library.OpenProcess.restype = wintypes.HANDLE\n"
    "library.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]\n"
    "library.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]\n"
    "handle = library.OpenProcess(0x00100000, False, int(sys.argv[2]))\n"   # SYNCHRONIZE
    "if handle:\n"
    "    library.WaitForSingleObject(handle, 0xFFFFFFFF)\n"
    # Only "no such process" (87) means the converting process is gone. Any other refusal says nothing about it, and
    # removing the folder then would take the document away from a conversion that is still running.
    "elif ctypes.get_last_error() != 87:\n"
    "    sys.exit(0)\n"
    "deadline = time.monotonic() + float(sys.argv[3])\n"
    "while True:\n"
    "    shutil.rmtree(sys.argv[1], ignore_errors=True)\n"
    "    if not os.path.exists(sys.argv[1]) or time.monotonic() >= deadline:\n"
    "        break\n"
    "    time.sleep(0.1)\n"
)


def _start_windows_guard(folder: Path) -> subprocess.Popen | None:
    """Start the process that removes the folder if this one is killed outright (Windows).

    The job object ends LibreOffice when this process dies, but nothing removed the folder holding the uploaded document —
    the user's own file, left on disk. This does what the POSIX guard does, the Windows way: a bare Python process waiting
    on a handle to this one. It is killed in the `finally` of `_run`, so on the ordinary path it never acts.

    It covers what the POSIX guard covers — a worker ended on its time limit, on a cancelled request and at shutdown
    (Pinned by: test_legacy.py::TestRunner::test_killing_the_converting_process_leaves_no_launcher_child_and_no_folder_windows)
    — and a server killed outright. Started as a child of this process, the guard was in the job of `IsolatedConverter`'s
    workers, which the kernel ends whole when the server dies: the guard went with the worker and the folder stayed, the
    uploaded document in it. It is started out of that job (CREATE_BREAKAWAY_FROM_JOB, which the job lets it ask for,
    `_windows.open_job`), and so outlives the server and removes the folder
    (Pinned by: test_legacy.py::TestRunner::test_a_server_killed_outright_leaves_no_folder_windows). It stays in any job
    above that one, which it leaves only where that job lets it too.

    A job that lets no process go refuses the start (a host can run its programs in one, and `convert` can be called
    outside `IsolatedConverter`): the guard is then started as before, in that job
    (Pinned by: test_legacy.py::TestRunner::test_the_windows_guard_is_started_where_its_job_lets_no_process_go).
    Outside a job the flag changes nothing.
    """
    program = sys.executable or ""
    if getattr(sys, "frozen", False) or not _PYTHON_PROGRAM.match(os.path.basename(program)):
        return None
    try:
        attempts = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_BREAKAWAY_FROM_JOB, subprocess.CREATE_NO_WINDOW)
    except AttributeError:
        return None
    for flags in attempts:
        try:
            # CREATE_NO_WINDOW: a bare `python.exe` would flash a console window on every conversion.
            # The long form of the folder: the profile below it passes 260 characters under a long temporary path.
            return subprocess.Popen([program, "-I", "-S", "-c", _WINDOWS_GUARD, _windows.long_path(str(folder)),
                                     str(os.getpid()), str(_WINDOWS_GUARD_SECONDS)],
                                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=flags, shell=False)
        except (OSError, ValueError, AttributeError):
            continue
    return None


def _start_guard(folder: Path) -> subprocess.Popen | None:
    """Start the process that cleans up if this one is killed outright (POSIX).

    `IsolatedConverter` ends a worker with SIGKILL on its time limit, when the request is cancelled and on shutdown. No
    `finally` runs then, so LibreOffice kept running without a parent and the folder with the uploaded file stayed on disk —
    for good when the document made LibreOffice hang (Pinned by:
    test_legacy.py::TestRunner::test_killing_the_converting_process_leaves_no_launcher_child_and_no_folder). The guard is a
    bare Python process in its own session holding a pipe from this process; it does nothing until the pipe closes. Without
    an interpreter to start (a frozen application, an embedded Python) there is no guard and the conversion goes on as before."""
    # Only a real interpreter is started: in a frozen application or an embedding host (uWSGI) `sys.executable` is the
    # application itself, and `-c` would start a second copy of it
    # (Pinned by: test_legacy.py::TestRunner::test_guard_is_started_only_with_a_python_interpreter).
    program = sys.executable or ""
    if getattr(sys, "frozen", False) or not _PYTHON_PROGRAM.match(os.path.basename(program)):
        return None
    try:
        return subprocess.Popen([program, "-I", "-S", "-c", _GUARD, str(folder), str(os.getpid())], stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, shell=False)
    except OSError:
        return None


def _tell_guard(guard: subprocess.Popen, group: int) -> None:
    try:
        guard.stdin.write(f"{group}\n".encode("ascii"))
        guard.stdin.flush()
    except OSError:
        pass


def _stop_guard(guard: subprocess.Popen) -> None:
    """End the guard before its pipe closes, so that it does nothing: this process has cleaned up itself."""
    guard.kill()
    try:
        guard.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    try:
        guard.stdin.close()
    except OSError:
        pass


def _kill(process: subprocess.Popen, own_group: bool) -> None:
    if own_group:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    elif process.poll() is None:
        # Windows: `taskkill /T` ends the launcher together with the `soffice.bin` it started. CREATE_NO_WINDOW, as for the
        # guard: started from a process without a console (pythonw, a service, an app's MCP server) a console program
        # opens a window of its own. The taskkill of the system folder, by its full path: by its bare name, Windows starts
        # one found in the current folder first (Pinned by: test_legacy.py::TestRunner::
        # test_the_taskkill_of_windows_ends_the_launcher_whatever_the_current_folder_holds_windows).
        taskkill = _windows.system_program("taskkill.exe") if _windows is not None else "taskkill"
        try:
            subprocess.run([taskkill, "/T", "/F", "/PID", str(process.pid)], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            pass
    if process.poll() is None:
        process.kill()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _guard_converted_zip(data: bytes, options: ConvertOptions) -> None:
    """Zip-bomb defense for the converted file: the same check as `converter._guard_zip` (both use `_package.fits_uncompressed`),
    which ran on DOC / PPT detection and so never saw this ZIP. Called here because extractors do not import the converter
    (dependency direction, core.md)."""
    try:
        fits = fits_uncompressed(data, options.max_uncompressed_bytes)
    except zipfile.BadZipFile as exc:
        raise CorruptedDocumentError(_NO_OUTPUT) from exc
    if not fits:
        raise DocumentTooLargeError(_TOO_LARGE)


def _stream_head(data: bytes, wanted: str, size: int) -> bytes | None:
    """The first `size` bytes of the OLE stream with that name (case-insensitive, as in detection), or None without one."""
    try:
        with OleFile(BytesIO(data)) as ole:
            streams = OleStreams(ole, len(data))  # a stream is read no further than the size of the file
            for entry in ole.listdir(streams=True, storages=False):
                if "/".join(entry).lower() == wanted:
                    return streams.read("/".join(entry))[:size]
    except Exception:  # noqa: BLE001 - a damaged container is not "encrypted"; LibreOffice decides whether it can be read
        return None
    return None


def _is_encrypted_doc(data: bytes) -> bool:
    head = _stream_head(data, "worddocument", _FIB_FLAGS_OFFSET + 2)
    if head is None or len(head) < _FIB_FLAGS_OFFSET + 2:
        return False
    return bool(int.from_bytes(head[_FIB_FLAGS_OFFSET:_FIB_FLAGS_OFFSET + 2], "little") & _FIB_ENCRYPTED)


def _is_encrypted_ppt(data: bytes) -> bool:
    """An encrypted presentation says so in the `Current User` stream (header token 0xF3D1C4DF instead of 0xE391C05F), and
    usually replaces its summary streams with one `EncryptedSummary` stream. Either sign is enough."""
    if _stream_head(data, "encryptedsummary", 1) is not None:
        return True
    head = _stream_head(data, "current user", _CURRENT_USER_TOKEN_OFFSET + 4)
    if head is None or len(head) < _CURRENT_USER_TOKEN_OFFSET + 4:
        return False
    return int.from_bytes(head[_CURRENT_USER_TOKEN_OFFSET:_CURRENT_USER_TOKEN_OFFSET + 4], "little") == _CURRENT_USER_ENCRYPTED_TOKEN


class _DocNumbers:
    """The numbers of the list items of a `.doc` in the order of its paragraphs, counted as DOCX counts them
    (`docx._DocxRenderer._numbering`): the lists of one definition count on together, and a list that starts some of
    its levels again does so when it first appears."""

    def __init__(self, lists: list[DocList | None]) -> None:
        self._lists = lists
        self._numberings: dict[int, Numbering] = {}
        self._base_starts: dict[int, list[int]] = {}
        self._levels: dict[int, list[NumberLevel]] = {}  # of the lists that have appeared

    def next(self, item: tuple[int, int]) -> tuple[str | None, int] | None:
        """(the number of the next item of the list at its level, None for a bullet and '' for a level without a
        number; the level) — or None when the list is not there."""
        index, level = item
        listed = self._lists[index] if index < len(self._lists) else None
        if listed is None:
            return None
        level = min(level, len(listed.levels) - 1)  # (a list of one level: Word shows its items at any level alike)
        numbering = self._numberings.get(listed.definition)
        levels = self._levels.get(index)
        if levels is None:
            levels = [NumberLevel(one.text, DOCX_NUMBER_SHAPES.get(one.number_format, "DIGIT"), one.start, one.legal,
                                  one.restart_after) for one in listed.levels]
            if numbering is None:
                numbering = self._numberings[listed.definition] = Numbering(levels, mark="\x00")
                self._base_starts[listed.definition] = [one.start for one in levels]
            # the look of each level is the list's own; its start the definition's, or the one the list sets
            starts = dict(listed.starts)
            base = self._base_starts[listed.definition]
            levels = self._levels[index] = [replace(own, start=starts.get(place, base[place] if place < len(base) else own.start))
                                            for place, own in enumerate(levels)]
            for restarted in [key for key in numbering.counters if starts and key >= min(starts)]:
                del numbering.counters[restarted]
        numbering.levels = levels
        number = numbering.advance(level)
        return (None if listed.levels[level].number_format == "bullet" else number), level


# A number Markdown reads as the mark of an item (`_lists.list_item_prefix`)
_MARKDOWN_NUMBER = re.compile(r"[0-9]+\.")


# Two edges of cells this near (in twentieths of a point: three points, a millimetre) are one edge of the table
_DOC_EDGE_TOLERANCE = 60


def _doc_table(table: DocTable, options: ConvertOptions, extraction: Extraction) -> str:
    """A table of a `.doc` drawn: as its rows of cells when no cell is merged and no table stands in a cell, and else
    on a grid, each cell over the columns and rows it covers (`_doc_cells`) and a table inside a cell handed to the
    grid of the table around it, as DOCX hands it (`TableGrid.embed`): it was the lines of that cell, one cell of it a
    line. A table a grid would not draw whole is drawn as its rows: no text of a cell is lost to the drawing."""
    if table.nested:
        table = _doc_table_without_boxes(table)
    cells = _doc_cells(table)
    if cells is None and not table.nested:
        return render_table(table.rows)
    grids: list[TableGrid] = []
    drawn = _doc_grid(table, cells, grids).render(room=options.max_chars)
    # (a table past what a grid may hold is cut at its foot: its rows are all written instead)
    return render_table(_doc_rows_of_text(table)) if any(grid.omitted_rows() for grid in grids) else drawn


_DocParts = tuple["str | DocTable", ...]


def _doc_table_without_boxes(table: DocTable) -> DocTable:
    """A table with each table of one column in a cell of a table of several columns — at any depth — as the paragraphs
    of that cell: such a table is a box around them, the grid would write it as their lines too, and a cell of lines
    alone leaves the table around it the Markdown table it was. A table in the one cell of a box stays a table: the
    grid writes it as a block of its own."""
    wide = any(len(row) > 1 for row in table.rows)

    def lines(parts: _DocParts) -> _DocParts:
        found: list[str | DocTable] = []
        for part in parts:
            if isinstance(part, str):
                found.append(part)
            elif not wide or any(len(row) > 1 for row in part.rows):
                found.append(_doc_table_without_boxes(part) if part.nested else part)
            else:
                found += [line for row in part.rows for cell in row for line in lines(_doc_parts(cell))]
        return tuple(found)

    rows: list[list[str | _DocParts]] = []
    nested = False
    for row in table.rows:
        cells: list[str | _DocParts] = []
        for cell in row:
            if not isinstance(cell, str):
                cell = lines(cell)
                if all(isinstance(part, str) for part in cell):
                    cell = "\n".join(part for part in cell if part)
                else:
                    nested = True
            cells.append(cell)
        rows.append(cells)
    return DocTable(rows, table.cells, nested)


def _doc_grid(table: DocTable, cells: "list[tuple[int, int, _DocParts, int, int]] | None", grids: list[TableGrid]) -> TableGrid:
    """The grid of a table, the tables in its cells on grids of their own that it holds; `grids` gets every one."""
    grid = TableGrid()
    grids.append(grid)
    if cells is None:  # (no cell is merged: each cell under the one above it)
        cells = [(number, column, (cell,) if isinstance(cell, str) else cell, 1, 1)
                 for number, row in enumerate(table.rows) for column, cell in enumerate(row)]
    for number, column, parts, rows, columns in cells:
        text = "\n".join(filter(None, (part if isinstance(part, str) else grid.embed(_doc_grid(part, _doc_cells(part), grids))
                                       for part in parts)))
        grid.place(number, column, text, row_span=rows, col_span=columns)
    return grid


def _doc_rows_of_text(table: DocTable) -> list[list[str]]:
    """The rows of a table with a table inside a cell as the lines of that cell, one cell of it a line."""
    def text(cell: "str | _DocParts") -> str:
        if isinstance(cell, str):
            return cell
        return "\n".join(filter(None, (part if isinstance(part, str)
                                       else "\n".join(filter(None, (text(inner) for row in part.rows for inner in row)))
                                       for part in cell)))
    return [[text(cell) for cell in row] for row in table.rows]


def _doc_cells(table: DocTable) -> "list[tuple[int, int, _DocParts, int, int]] | None":
    """Where the cells of a table stand when some are merged — (row, column, the parts of the cell, rows covered,
    columns covered) — and None when none is: the table is its rows of cells. The columns of the table are the edges
    of the cells of all its rows (a cell that passes an edge of another row covers two columns: Word merges cells along
    a row by making one wide cell), and a cell merged with the one above (`MERGED_ABOVE`) is part of the nearest cell
    above that begins at its edge and is not one itself. A table with a row that does not say what its cells are is
    its rows, and so is one with a cell of no width."""
    if any(cells is None for cells in table.cells):
        return None
    widest = max(len(row) for row in table.rows)
    same_columns = _rows_of_the_same_columns(table, widest)
    if same_columns and all(len(row) == widest for row in table.rows):
        return None
    # Edges near each other are one edge of the table, drawn a little apart in two rows — unless they are the two edges
    # of a cell, however narrow
    narrow = {(left, right) for cells in table.cells for left, right in zip(cells.edges, cells.edges[1:], strict=False)
              if right - left <= _DOC_EDGE_TOLERANCE}
    firsts: list[int] = []  # the leftmost edge of each group of edges that are one
    group: list[int] = []
    for value in sorted({edge for cells in table.cells for edge in cells.edges}):
        if not group or value - group[0] > _DOC_EDGE_TOLERANCE or any((member, value) in narrow for member in group):
            firsts.append(value)
            group = []
        group.append(value)
    placed: list[list[tuple[int, int, int, _DocParts]]] = []  # of each row: (column, columns covered, merges, parts)
    merged = False
    for row, cells in zip(table.rows, table.cells, strict=True):
        line: list[tuple[int, int, int, _DocParts]] = []
        if same_columns:  # each cell under the one above it, and the one cell of a row over them all
            placed.append([(index, 1, 0, _doc_parts(cell)) for index, cell in enumerate(row)] if len(row) > 1
                          else [(0, widest, 0, _doc_parts(row[0]))])
            merged = True
            continue
        for index, cell in enumerate(row):
            first = bisect_right(firsts, cells.edges[index]) - 1
            last = bisect_right(firsts, cells.edges[index + 1]) - 1
            if last <= first:
                return None  # a cell of no width: it would stand on the column of the next one
            merges = cells.merges[index]
            if merges & MERGED and line and not merges & MERGED_FIRST:
                # a cell merged into the one before it: that one reaches to its end, and holds what it holds
                column, _, before, held_before = line[-1]
                line[-1] = (column, last - column, before, held_before + _doc_parts(cell))
                merged = True
                continue
            merged = merged or last - first > 1 or bool(merges & MERGED_ABOVE)
            line.append((first, last - first, merges, _doc_parts(cell)))
        placed.append(line)
    if not merged:
        return None
    # column → the row and the width of the cell that cells below it are merged with. A cell is tied to the one above
    # only when it is as wide: tied at another width, the span went down over the cell beside it (as in DOCX)
    open_above: dict[int, tuple[int, int]] = {}
    spans: dict[tuple[int, int], int] = {}
    held: dict[tuple[int, int], _DocParts] = {}  # what a cell holds, with what the cells merged with it from below hold
    for number, line in enumerate(placed):
        starts = {column for column, *_ in line}
        for column, columns, merges, parts in line:
            above = open_above.get(column)
            if merges & MERGED_ABOVE and not merges & MERGED_DOWN_FIRST and above is not None and above[1] == columns:
                spans[above[0], column] += 1
                held[above[0], column] += parts
            else:
                open_above[column] = (number, columns)
                spans[number, column] = 1
                held[number, column] = parts
        for column in [column for column in open_above if column not in starts]:
            del open_above[column]
    return [(number, column, held[number, column], spans[number, column], columns)
            for number, line in enumerate(placed) for column, columns, _, _ in line if (number, column) in spans]


def _doc_parts(cell: "str | _DocParts") -> _DocParts:
    """A cell as its parts: its text if it has any, or its paragraphs and tables."""
    return ((cell,) if cell else ()) if isinstance(cell, str) else cell


def _rows_of_the_same_columns(table: DocTable, widest: int) -> bool:
    """Whether the rows of a table (each with its cells defined) are the same columns: no cell is merged, every row has
    as many cells or one cell as wide as the table, and every edge of a row lies between the edges before and after it
    of all the rows. Such rows are drawn a little apart — by 60 to 450 twentieths of a point in real tables, more than
    any distance two edges of one row are sure to keep — and their cells stand under each other all the same."""
    if widest < 2 or any(len(cells.merges) not in (1, widest) or any(cells.merges) for cells in table.cells):
        return False
    whole = [cells.edges for cells in table.cells if len(cells.merges) == widest]
    least = [min(edges[index] for edges in whole) for index in range(widest + 1)]
    most = [max(edges[index] for edges in whole) for index in range(widest + 1)]
    if any(least[index + 1] <= most[index] for index in range(widest)):
        return False
    return all(cells.edges[0] < least[1] and cells.edges[1] > most[widest - 1] for cells in table.cells if len(cells.merges) == 1)


# The temporary marks of strike-through and scripts (`_inline`), which the length of a heading does not count
_STRIKE_AND_SCRIPT_MARKS = dict.fromkeys(range(0x02, 0x07))


def extract_doc_natively(data: bytes, options: ConvertOptions) -> Extraction:
    """A Word 97-2003 or Word 6.0 / 95 document read in Python (`_doc_binary`), for a machine without LibreOffice: its
    text, paragraphs, tables, headings by the built-in heading styles, notes and text boxes, and one warning that names
    what is not read (headers and footers). A file it cannot read gets the advice given
    before it existed: install LibreOffice, or save the file as DOCX (Pinned by: test_legacy_native.py)."""
    try:
        with OleFile(BytesIO(data)) as ole:
            streams = OleStreams(ole, len(data))
            word = streams.read("WordDocument")
            data_stream = b""
            if word[:2] == b"\xdc\xa5":
                content = read_word6(word)
            else:
                if streams.exists("Data"):
                    data_stream = streams.read("Data")
                content = read_doc(word, streams.read(table_stream_name(word)), data_stream,
                                   links=options.keep_links, emphasis=options.keep_emphasis,
                                   pictures=options.extract_images)
    except (OSError, DocFormatError, struct.error, ValueError) as exc:
        # what the reader in Python cannot read, LibreOffice may: the advice is the one given before it existed
        raise UnsupportedFormatError(_NOT_INSTALLED.format(name="Word", extension="doc", modern="DOCX")) from exc
    # the document's own text may start a line with '#', '>' or '-': it is text, as in every other format (`escape_block_marks`)
    # The text comes with the temporary marks of its links and of how its characters are written (`_doc_binary.
    # _shown_text`), resolved here in the order DOCX resolves them (`_docx_runs`)
    def inline(text: str, emphasis: bool = True) -> str:
        if text.isprintable():  # no mark in it: most paragraphs
            return text
        return resolve_inline(resolve_scripts(resolve_strikes(merge_emphasis_marks(text))), emphasis=emphasis)

    # Each paragraph by itself, before the paragraphs of a cell are joined: bold over the whole of one is how it is
    # styled, not an emphasis inside its cell (`resolve_inline`)
    numbers = _DocNumbers(content.lists)
    # The marks of a document are no longer than its stream (a hundredth of it at most in 254 public documents): a
    # number text of 255 levels, each a number of ten digits, on 100,000 paragraphs of two bytes was a text of 230 MB
    # from streams of 2.7 MB
    # (Pinned by: test_legacy_native.py::TestHostileLists::test_the_marks_are_no_more_than_the_stream_allows)
    marks_left = len(word)
    # the text as read, with its marks, of the titles by their look
    typed = {place: paragraph.text for place, paragraph in enumerate(content.paragraphs) if paragraph.title}
    for paragraph in content.paragraphs:
        # every item counts, also one of no text
        number = numbers.next(paragraph.item) if paragraph.item is not None and marks_left >= 0 else None
        heading = False
        if paragraph.level and not paragraph.in_table:  # (a cell is no heading: `doc_blocks`)
            # as in DOCX: a heading-styled paragraph that breaks its line or runs past a title's length is body text;
            # a heading is not emphasized. Its length is that of its text, without its address and its marks
            title = inline(paragraph.text, False).strip()
            shown = plain_inline(paragraph.text).translate(_STRIKE_AND_SCRIPT_MARKS).strip()
            if not title or "\n" in title or len(shown) > _HEADING_MAX_CHARS:
                paragraph.level = 0
            else:
                paragraph.text = title
                heading = True
        if not heading:
            # what the text of a paragraph opens with is text ('1. ', '- ', '#'), the mark of a list item before it is not
            text = inline(paragraph.text)
            paragraph.text = text if paragraph.in_table else escape_block_marks(text.strip())
        if number is None or not paragraph.text.strip():
            continue
        bullet, depth = number
        if bullet is None:
            mark = "" if heading else (cell_level_mark(depth) if paragraph.in_table else "  " * depth) + "- "
        elif not bullet:
            continue
        else:
            # the number text is the document's too: one that opens with '#' or '>' is no heading and no quote
            if not paragraph.in_table and not _MARKDOWN_NUMBER.fullmatch(bullet):
                bullet = escape_block_marks(f"{bullet} .")[:-2]
            # its number is written before a heading as before any paragraph (`# 1. Scope`, as DOCX writes it)
            mark = (f"{bullet} " if heading else f"{cell_level_mark(depth)}{bullet} " if paragraph.in_table
                    else list_item_prefix(bullet, depth))
        marks_left -= len(mark)
        if marks_left >= 0:  # (the first mark that does not fit is the end of the marks, and of the counting)
            paragraph.mark = mark
    _headings_by_look(content.paragraphs, typed, inline)
    blocks = []
    extraction = Extraction()
    shown = _doc_pictures(data_stream, word, extraction, options)
    for paragraph in content.paragraphs:
        if paragraph.pictures:
            paragraph.shown_pictures = shown(paragraph.pictures)
    for block in doc_blocks(content.paragraphs):
        if isinstance(block, tuple):
            level, text = block
            blocks.append(f"{'#' * level} {text}" if level else text)
        else:
            blocks.append(_doc_table(block, options, extraction))
    for text, pictures in content.boxes:
        blocks += (escape_block_marks(inline(text)), shown(pictures))
    blocks += [f"[^{label}]: {escape_block_marks(inline(text))}" for label, text in content.notes if text]
    extraction.sections.append(Section(SectionKind.DOCUMENT, 1, join_blocks(blocks)))
    extraction.warnings.append(NATIVE_WORD6_WARNING if word[:2] == b"\xdc\xa5" else NATIVE_WARNING)
    return extraction


def _doc_pictures(data: bytes, word: bytes, extraction: Extraction,
                  options: ConvertOptions) -> Callable[[tuple[PicturePlace, ...]], str]:
    """What is written for pictures: each is registered in the order it is asked for."""
    budget = InflateBudget(options.max_uncompressed_bytes)
    in_data, in_word = PictureStream(data, budget), PictureStream(word, budget)

    def shown(places: tuple[PicturePlace, ...]) -> str:
        files = (in_word.file(place.start) if place.in_text_stream
                 else in_data.piece(place.start, place.end) if place.end else in_data.file(place.start) for place in places)
        return " ".join(extraction.add_image(file) for file in files)

    return shown


def _headings_by_look(paragraphs: list, typed: dict[int, str], inline: Callable[[str, bool], str]) -> None:
    """In a document with no heading style, the titles told by their look (`_look_headings`, found as the paragraphs are
    read: `_doc_binary._TitleLooks`) are headings of the second level. `typed` holds the text of each of them as it was
    read, with its marks."""
    if any(paragraph.level and not paragraph.in_table for paragraph in paragraphs):
        return
    for place, text in typed.items():
        paragraphs[place].level = 2
        paragraphs[place].text = " ".join(inline(text, False).split())


def _ppt97_copy(streams: OleStreams, pictures: bool) -> "list | None":
    """The slides of the PowerPoint 97 copy a presentation saved for both versions holds, None when it holds none
    that reads. A copy that says it is encrypted is reported as the presentation itself would be."""
    try:
        current_user = streams.read(_PPT_DUAL_STORAGE + "Current User")
        token = current_user[_CURRENT_USER_TOKEN_OFFSET:_CURRENT_USER_TOKEN_OFFSET + 4]
        if len(token) == 4 and int.from_bytes(token, "little") == _CURRENT_USER_ENCRYPTED_TOKEN:
            raise EncryptedDocumentError(_ENCRYPTED)
        return read_ppt(streams.read(_PPT_DUAL_STORAGE + "PowerPoint Document"), current_user, pictures=pictures)
    except (OSError, PptFormatError, struct.error, ValueError):
        return None


def _ppt_pictures(streams: OleStreams, name: str, options: ConvertOptions) -> PictureStream:
    """The stream of pictures of a presentation, one of none when it has none or it cannot be read: the text is kept."""
    try:
        stream = streams.read(name) if options.extract_images and streams.exists(name) else b""
    except OSError:
        stream = b""
    return PictureStream(stream, InflateBudget(options.max_uncompressed_bytes))


def extract_ppt_natively(data: bytes, options: ConvertOptions) -> Extraction:
    """A PowerPoint 97-2003 presentation read in Python (`_ppt_binary`), for a machine without LibreOffice: each slide's
    title, texts (a body placeholder's paragraphs as a bulleted list), tables, pictures and speaker notes, and one warning
    that names what is not read (charts). A file it cannot read gets the advice given before it existed:
    install LibreOffice, or save the file as PPTX (Pinned by: test_legacy_native.py)."""
    try:
        with OleFile(BytesIO(data)) as ole:
            streams = OleStreams(ole, len(data))
            text = None
            stream = "Pictures"
            current_user = streams.read("Current User")
            try:
                slides = read_ppt(streams.read("PowerPoint Document"), current_user, pictures=options.extract_images)
            except (OSError, PptFormatError, struct.error, ValueError):
                # A PowerPoint 95 presentation is another format under the same stream names: its `Current User` is
                # not the record of PowerPoint 97. One saved for both versions holds itself again as PowerPoint 97;
                # any holds its text in a stream of its own. A damaged PowerPoint 97 file is refused as before
                # (Pinned by: test_legacy_native_ppt.py::TestPowerPoint95)
                if len(current_user) >= 4 and struct.unpack_from("<H", current_user, 2)[0] == _CURRENT_USER_RECORD:
                    raise
                slides = _ppt97_copy(streams, options.extract_images)
                stream = _PPT_DUAL_STORAGE + stream
                if slides is None:
                    if not streams.exists(_PPT95_TEXT):
                        raise
                    # no more than can be written: the bytes of a character are four at most
                    written_max = None if options.max_chars is None else 4 * options.max_chars + _PPT95_TEXT_MIN
                    text, encoding = decode_text(streams.read(_PPT95_TEXT)[:written_max])
            pictures = _ppt_pictures(streams, stream, options) if text is None else None
    except (OSError, PptFormatError, struct.error, ValueError) as exc:
        raise UnsupportedFormatError(_NOT_INSTALLED.format(name="PowerPoint", extension="ppt", modern="PPTX")) from exc
    extraction = Extraction()
    if text is not None:
        # a paragraph ends at U+000D and a line within it at U+000B: each is a line of the slide, as in the other reader
        lines = [" ".join(line.split()) for line in _PPT95_NOT_TEXT.sub("", text).replace("\x0b", "\r").split("\r")]
        if not any(lines):
            raise UnsupportedFormatError(_NOT_INSTALLED.format(name="PowerPoint", extension="ppt", modern="PPTX"))
        extraction.sections.append(Section(SectionKind.DOCUMENT, 1, "\n\n".join(escape_block_marks(line) for line in lines if line)))
        extraction.warnings.append(NATIVE_PPT95_WARNING)
        extraction.warnings.extend(decoding_warnings([encoding]))
        return extraction

    # The texts come with the temporary marks of their bold, italic, raised and lowered runs (`_ppt_binary._marked`),
    # resolved as a paragraph of PPTX is (`pptx._paragraph_text`): a line bold throughout is left unmarked. A title
    # and the notes come without marks, plain text as in PPTX
    def written(text: str) -> list[str]:
        """The lines of a text: a paragraph is resolved whole, then each of its lines is one, as before."""
        if _PPT_MARK.search(text) is not None:
            text = "\n".join(
                resolve_inline(resolve_scripts(merge_emphasis_marks(paragraph.replace("\x0b", "\n"))), emphasis=options.keep_emphasis)
                if _PPT_MARK.search(paragraph) is not None else paragraph for paragraph in text.split("\n"))
        return [line.strip() for line in _PPT_LINE_END.split(text) if line.strip()]

    for index, slide in enumerate(slides, start=1):
        blocks = []
        for role, text in slide.texts:
            if role == "equation":
                blocks.append(text)  # LaTeX whose own syntax characters are escaped (`_mtef`)
                continue
            if role == "picture":
                blocks.append(extraction.add_image(pictures.file(text)))
                continue
            if role == "table":
                grid = TableGrid()
                for row, column, rows, columns, cell in text.cells:
                    grid.place_or_next(row, column, "\n".join(written(cell)),
                                       row_span=rows, col_span=columns)
                blocks.append(grid.render())
                if grid.omitted_rows():
                    extraction.warnings.append(omitted_rows_warning(grid.omitted_rows()))
                continue
            if role == "body":
                # an item for each line, as deep as its paragraph is nested (`_ppt_binary.LEVEL_MARK`), as in PPTX
                items = []
                for paragraph in text.split("\n"):
                    lines = written(paragraph.lstrip(LEVEL_MARK))
                    indent = "  " * (len(paragraph) - len(paragraph.lstrip(LEVEL_MARK)))
                    items.extend(f"{indent}- {escape_block_marks(line)}" for line in lines)
                blocks.append("\n".join(items))
                continue
            blocks.append("\n\n".join(escape_block_marks(line) for line in written(text)))
        notes = [line.strip() for text in slide.notes for line in _PPT_LINE_END.split(text) if line.strip()]
        if notes and options.include_speaker_notes:
            blocks.append("> Speaker notes: " + "\n> ".join(notes))
        title = slide.title
        if slide.hidden:
            title = f"{title} (hidden)" if title else "(hidden)"  # as the PPTX route marks it
        extraction.sections.append(Section(SectionKind.SLIDE, index, "\n\n".join(block for block in blocks if block), title))
    extraction.warnings.append(NATIVE_PPT_WARNING)
    return extraction
