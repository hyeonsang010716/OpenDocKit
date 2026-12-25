"""What differs between the versions of Python this package runs on, made the same.

`sum`: from Python 3.12 the built-in `sum` adds floats with a running compensation (Neumaier's improvement of Kahan's
summation), so the same floats can add up to a different last bit than on 3.11, which adds them one by one. A position on a
page that comes out a hair apart can fall on the other side of a tolerance, and a table is then read otherwise. Every
module of this package that adds numbers takes `sum` from here: on 3.12 and later it is the built-in itself, and on 3.11
it is `sum_as_from_3_12`, the code of 3.12 and 3.13 (`builtin_sum_impl` of `Python/bltinmodule.c`) step by step, so a
document gives the same text on 3.11 as on 3.12 and 3.13 (core.md). Measured on 7,794 real documents: 5 PDFs (6 files)
came out different on 3.11, all from pdfplumber, which snaps rules with the built-in sum and is given this one there
(`_pdf_pdfminer`); the sums of this package's own modules changed none of them, and take this one so that none can
(Pinned by: test_compat.py). Not made the same: 3.14 adds an int among floats with the compensation too, and each version
has its own Unicode database (14.0 in 3.11, 15.0 in 3.12), as 3.12, 3.13 and 3.14 differ among themselves already.

`which`: on Windows `shutil.which` looks in the current folder before the folders of PATH, so a program put in the
folder a server runs from was started as LibreOffice (legacy-office.md). From 3.12 it does not where the system says not
to (the variable `NoDefaultCurrentDirectoryInExePath`), which Windows does not set by default; and with the variable set
it still does where PATH ends in a `;` (an empty entry is the current folder to it) and where there is no PATH at all
(it searches `os.defpath`, `.;C:\\bin`). Measured on Windows 11 with 3.11.15, 3.12.3 and 3.13.14: a `soffice.exe` in the
current folder was found in each of those cases. `which` here never gives a program of the current folder that PATH does
not name, on any version and whatever the variable says; elsewhere it is `shutil.which` (Pinned by: test_compat.py::TestWhich).
"""

import builtins
from itertools import chain, islice
import math
import os
import shutil
import struct
import sys


# The C `long` that 3.12 reads an int into inside a sum of floats: 64 bits on Linux and macOS, 32 on Windows.
_LONG_MAX = 2 ** (8 * struct.calcsize("l") - 1) - 1
_LONG_MIN = -_LONG_MAX - 1
# The `Py_ssize_t` that 3.12 keeps a sum of ints in until it would overflow.
_SSIZE_MAX = sys.maxsize
_SSIZE_MIN = -sys.maxsize - 1
# The kinds of item 3.12 adds in its loop of ints (`PyLong_CheckExact`, `PyBool_Check`)
_INTS = frozenset((int, bool))
# How many items are looked at together before ints are handed to the built-in, which adds them as 3.12 does: the first
# look is short, and each next one twice as long up to the last size, so a short sum costs little and a long one few looks
_CHUNK_FIRST = 256
_CHUNK_LAST = 65_536
_builtin_sum = builtins.sum


def sum_as_from_3_12(iterable, /, start=0):
    """`sum(iterable, start)` as Python 3.12 and 3.13 compute it, on any version."""
    if isinstance(start, str):
        raise TypeError("sum() can't sum strings [use ''.join(seq) instead]")
    if isinstance(start, bytes):
        raise TypeError("sum() can't sum bytes [use b''.join(seq) instead]")
    if isinstance(start, bytearray):
        raise TypeError("sum() can't sum bytearray [use b''.join(seq) instead]")
    items = iter(iterable)
    result = start
    # A start that fits a C long, and then ints (and bools) that do, are added exactly while the total stays a Py_ssize_t; the
    # first other item, or one that would make it overflow, is added as `+` adds it, and what follows goes on from there.
    if type(result) is int and _LONG_MIN <= result <= _LONG_MAX:
        # Ints add up exactly on every version: a run of them that cannot leave those bounds at any step is handed to the
        # built-in, which counts a million in a millisecond where this loop takes tens of them
        size = _CHUNK_FIRST
        while chunk := list(islice(items, size)):
            if set(map(type, chunk)) <= _INTS and _LONG_MIN <= (low := min(chunk)) and (high := max(chunk)) <= _LONG_MAX \
                    and abs(result) + len(chunk) * max(-low, high) <= _SSIZE_MAX:   # no step of the run can overflow
                result = _builtin_sum(chunk, result)
                size = min(size * 2, _CHUNK_LAST)
                continue
            items = chain(chunk, items)
            break
        else:
            return result
        for item in items:
            if (type(item) is int or type(item) is bool) and _LONG_MIN <= item <= _LONG_MAX \
                    and _SSIZE_MIN <= result + item <= _SSIZE_MAX:
                result += item
                continue
            result = result + item
            break
        else:
            return result
    # Floats are added with Neumaier's compensation, and an int that fits a C long as a plain double addition; the
    # compensation is added at the end, or before the first item of another kind, which is added as `+` adds it.
    if type(result) is float:
        total, compensation = result, 0.0
        for item in items:
            if type(item) is float:
                added = total + item
                if abs(total) >= abs(item):
                    compensation += (total - added) + item
                else:
                    compensation += (item - added) + total
                total = added
                continue
            if isinstance(item, int):
                value = int.__int__(item)   # the value itself, as C reads it, not what a subclass makes of it
                if _LONG_MIN <= value <= _LONG_MAX:
                    total += float(value)
                    continue
            if compensation and math.isfinite(compensation):
                total += compensation
            result = total + item
            break
        else:
            if compensation and math.isfinite(compensation):
                total += compensation
            return total
    for item in items:
        result = result + item
    return result


sum = sum if sys.version_info >= (3, 12) else sum_as_from_3_12

# Where `shutil.which` searches the current folder though PATH does not name it: Windows
_WINDOWS = sys.platform == "win32"
# The extensions of a program where PATHEXT says none (those of `shutil`)
_DEFAULT_PATHEXT = ".COM;.EXE;.BAT;.CMD;.VBS;.JS;.WS;.MSC"


def which(name: str) -> str | None:
    """`shutil.which(name)`, and on Windows never a program of the current folder that PATH does not name.

    What `shutil.which` found in a folder of PATH is what it found. What it found in the current folder is passed over
    and the folders of PATH alone are searched (`_on_path`), and so is everything where there is no PATH at all, where
    `shutil.which` searches `os.defpath` (`.;C:\\bin`) in its place: the current folder, and one any user of the machine
    can create."""
    found = shutil.which(name)
    if found is None or not _WINDOWS:
        return found
    if "PATH" in os.environ and os.path.dirname(found) not in ("", os.curdir):
        return found
    return _on_path(name)


def _on_path(name: str) -> str | None:
    """The program `name` in the folders PATH names, in their order, as `shutil.which` looks on Windows: the name as it
    is where it ends in an extension of PATHEXT, and then the name with each extension. An empty entry of PATH (a `;`
    at its end) names no folder, and without PATH no folder is searched."""
    extensions = [extension.rstrip(".") for extension in (os.environ.get("PATHEXT") or _DEFAULT_PATHEXT).split(os.pathsep)
                  if extension]
    names = [name] if any(name.upper().endswith(extension.upper()) for extension in extensions) else []
    names += [name + extension for extension in extensions]
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        for each in names if folder else ():
            candidate = os.path.join(folder, each)
            if os.path.exists(candidate) and os.access(candidate, os.F_OK | os.X_OK) and not os.path.isdir(candidate):
                return candidate
    return None
