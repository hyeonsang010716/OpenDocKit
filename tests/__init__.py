"""Test suite. Sample documents are built in memory by `tests.builder`."""

from collections.abc import Iterator
from contextlib import contextmanager
import ctypes
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

import pytest

from opendockit.extractors._html_base import HTML5_TOKENIZER, READS_LIKE_A_BROWSER


if os.name == "nt":
    from ctypes import wintypes


# Some HTML and mail tests pin behavior that needs an HTML5 parser: libxml2 2.14 or, where lxml bundles an older one (its
# Windows wheels), html5lib. Only an install that has neither loses that content (docs/limitations.md), and there these
# tests are skipped and the extractor reports the gap with a warning.
needs_html5_tokenizer = pytest.mark.skipif(not READS_LIKE_A_BROWSER, reason="needs an HTML5 parser: libxml2 2.14 or html5lib")

# A few tests pin how long a crafted page takes, and that holds only where libxml2's own tokenizer reads it. html5lib is
# quadratic on the same pages, and the builder gate (`_html_base.builder_for`) hands them to the older parser instead, which
# is quadratic on them too — so neither builder keeps the promise where libxml2 is older than 2.14.
needs_libxml2_html5_tokenizer = pytest.mark.skipif(
    not HTML5_TOKENIZER, reason="the time this pins holds only with the HTML5 tokenizer of libxml2 2.14")


def has_extra(*modules: str) -> bool:
    """Whether the packages an optional extra installs are importable. The development environment has every extra; a packager
    running the tests from the source distribution has none, and a test of an extra's code is then skipped, not failed."""
    try:
        return all(importlib.util.find_spec(module) is not None for module in modules)
    except ModuleNotFoundError:  # the package of a dotted name is missing ('google' of 'google.genai')
        return False


# `OpenAIImageDescriber` (the `openai` extra)
needs_openai_extra = pytest.mark.skipif(not has_extra("httpx", "langchain_core", "langchain_openai"),
                                        reason="needs the openai extra")


if os.name == "posix":
    def process_is_alive(pid: int) -> bool:
        """Whether the process still exists. Not for a child of this process: `waitpid` is needed to see it has ended."""
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:   # it exists and belongs to someone else
            return True
        return True
else:
    _STILL_ACTIVE = 259

    def process_is_alive(pid: int) -> bool:
        """The same question on Windows, asked through a process handle: `os.kill(pid, 0)` ends the process there."""
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return code.value == _STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)


def file_at_length(folder: Path, length: int, data: bytes, suffix: str = ".docx") -> Path:
    """A file holding `data` whose full path is exactly `length` characters, made under `folder` (Windows).

    Written through the long form (`\\\\?\\`), so that it can be made however long it is, under folders with Korean names, as
    a synchronised folder has them. The path returned is the ordinary one, as a user or an agent would pass it.
    """
    current = os.path.abspath(folder)
    level = "깊은 폴더 이름입니다 " + "x" * 20   # 31 characters
    while length - len(current) - 1 - len(level) - 1 >= 20:
        current = os.path.join(current, level)
    name_length = length - len(current) - 1
    stem = "보고서 " + "x" * (name_length - len("보고서 ") - len(suffix))
    path = os.path.join(current, stem + suffix)
    assert len(path) == length and len(stem) > 0
    os.makedirs("\\\\?\\" + current, exist_ok=True)
    with open("\\\\?\\" + path, "wb") as handle:
        handle.write(data)
    return Path(path)


@contextmanager
def held_open(path: Path, *, sharing_reads: bool = False) -> Iterator[None]:
    """Hold `path` open without sharing it, as an editor that locks its document does (Windows), or `sharing_reads` only,
    as one that lets others read its file and not write it. Opened through the long form, so that a path of any length can
    be held."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                     wintypes.DWORD, wintypes.HANDLE]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    generic_read, open_existing = 0x80000000, 3
    sharing = 0x00000001 if sharing_reads else 0   # FILE_SHARE_READ, or nothing at all
    handle = kernel32.CreateFileW("\\\\?\\" + os.path.abspath(path), generic_read, sharing, None, open_existing, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        kernel32.CloseHandle(handle)


@contextmanager
def kept_online(folder: Path, name: str, size: int = 50_000) -> Iterator[Path]:
    """A file of `size` bytes whose data is not on this computer, as OneDrive keeps a file online, while its sync program is
    not running (Windows): `folder` is registered as a sync root of its own (Cloud Files API), a placeholder with none of
    its data is made in it, and no program is connected to download it. Its first read fails as a read of a OneDrive file
    does while OneDrive is closed. Undone at the end; skipped where the system has no Cloud Files API."""

    class Guid(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8)]

    class Registration(ctypes.Structure):   # CF_SYNC_REGISTRATION
        _fields_ = [("StructSize", wintypes.ULONG), ("ProviderName", wintypes.LPCWSTR), ("ProviderVersion", wintypes.LPCWSTR),
                    ("SyncRootIdentity", ctypes.c_void_p), ("SyncRootIdentityLength", wintypes.DWORD),
                    ("FileIdentity", ctypes.c_void_p), ("FileIdentityLength", wintypes.DWORD), ("ProviderId", Guid)]

    class Policies(ctypes.Structure):   # CF_SYNC_POLICIES
        _fields_ = [("StructSize", wintypes.ULONG), ("HydrationPrimary", wintypes.USHORT),
                    ("HydrationModifier", wintypes.USHORT), ("PopulationPrimary", wintypes.USHORT),
                    ("PopulationModifier", wintypes.USHORT), ("InSync", wintypes.ULONG), ("HardLink", wintypes.ULONG),
                    ("PlaceholderManagement", wintypes.ULONG)]

    class BasicInfo(ctypes.Structure):   # FILE_BASIC_INFO
        _fields_ = [("CreationTime", ctypes.c_longlong), ("LastAccessTime", ctypes.c_longlong),
                    ("LastWriteTime", ctypes.c_longlong), ("ChangeTime", ctypes.c_longlong), ("FileAttributes", wintypes.DWORD)]

    class Metadata(ctypes.Structure):   # CF_FS_METADATA
        _fields_ = [("BasicInfo", BasicInfo), ("FileSize", ctypes.c_longlong)]

    class CreateInfo(ctypes.Structure):   # CF_PLACEHOLDER_CREATE_INFO
        _fields_ = [("RelativeFileName", wintypes.LPCWSTR), ("FsMetadata", Metadata), ("FileIdentity", ctypes.c_void_p),
                    ("FileIdentityLength", wintypes.DWORD), ("Flags", wintypes.DWORD), ("Result", ctypes.c_long),
                    ("CreateUsn", ctypes.c_longlong)]

    try:
        cloud = ctypes.WinDLL("cldapi")
    except OSError:
        pytest.skip("this Windows has no Cloud Files API")
    for function in (cloud.CfRegisterSyncRoot, cloud.CfUnregisterSyncRoot, cloud.CfCreatePlaceholders):
        function.restype = ctypes.c_long
    hydration_full, population_always_full, file_attribute_normal = 2, 3, 0x80
    folder.mkdir(parents=True, exist_ok=True)
    root, path = str(folder.resolve()), folder.resolve() / name
    identity = ctypes.create_string_buffer(b"opendockit test")
    registration = Registration(ctypes.sizeof(Registration), "opendockit tests", "1.0", ctypes.cast(identity, ctypes.c_void_p),
                                len(identity.raw), None, 0, Guid.from_buffer_copy(uuid.uuid4().bytes_le))
    policies = Policies(ctypes.sizeof(Policies), hydration_full, 0, population_always_full, 0, 0, 0, 0)
    if cloud.CfRegisterSyncRoot(root, ctypes.byref(registration), ctypes.byref(policies), 0) != 0:
        pytest.skip("this Windows does not register a sync root (the Cloud Files filter is not running)")
    try:
        info = CreateInfo(name, Metadata(BasicInfo(0, 0, 0, 0, file_attribute_normal), size),
                          ctypes.cast(identity, ctypes.c_void_p), len(identity.raw), 0, 0, 0)
        made = wintypes.DWORD()
        assert cloud.CfCreatePlaceholders(root, ctypes.byref(info), 1, 0, ctypes.byref(made)) == 0 and info.Result == 0
        try:
            yield path
        finally:
            path.unlink(missing_ok=True)
    finally:
        cloud.CfUnregisterSyncRoot(root)


def wait_until_gone(pid: int, seconds: float = 5.0) -> bool:
    """Wait for a process to end. False if it is still there after `seconds`."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not process_is_alive(pid):
            return True
        time.sleep(0.05)
    return not process_is_alive(pid)


def interpreter_itself() -> tuple[str, dict[str, str] | None]:
    """The program that runs this Python, and the environment to start it with (None: this one), so that the process
    started is the interpreter and not the launcher of a virtual environment (Windows), which runs the interpreter as a
    child of its own. `__PYVENV_LAUNCHER__` tells that interpreter whose environment it runs in, as multiprocessing tells
    its workers. Elsewhere, and outside a virtual environment, it is `sys.executable` as it is."""
    if os.path.normcase(sys.executable) == os.path.normcase(getattr(sys, "_base_executable", sys.executable)):
        return sys.executable, None
    return sys._base_executable, {**os.environ, "__PYVENV_LAUNCHER__": sys.executable}


def run_without_a_console(arguments: list[str], timeout: float) -> subprocess.CompletedProcess:
    """Run this Python with `arguments` in a process that has no console at all, as one started with DETACHED_PROCESS runs
    it (Windows). Standard input and output go nowhere; the caller reads a file.

    The interpreter itself is started, not the launcher of a virtual environment (`interpreter_itself`): started detached,
    the launcher gives the interpreter it starts a console of its own, and the process asked about would have one.
    """
    executable, environment = interpreter_itself()
    return subprocess.run([executable, *arguments], env=environment, creationflags=subprocess.DETACHED_PROCESS,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout,
                          check=False)


# Read by a script run without a console (`run_without_a_console`): whether this process has a console, and whether that
# console has a window — a console made with CREATE_NO_WINDOW has none.
CONSOLE_PROBE = """
import ctypes
from ctypes import wintypes

def console_state() -> dict:
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetConsoleWindow.restype = wintypes.HWND
    return {"console": kernel32.GetConsoleProcessList((wintypes.DWORD * 1)(), 1) > 0,
            "window": bool(kernel32.GetConsoleWindow())}
"""
