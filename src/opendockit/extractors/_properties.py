"""What a document says about itself: when it was last changed (`metadata["modified"]`), and the property sets of the
binary Office and Hangul formats, which hold the title and the author too.

Only the last change is reported, not the date a document was made: that one is copied from the template a document starts
from, so 255 of 623 public HWPX files were made at 2008-09-16T00:00:00Z and 26 of 458 XLSX at 2006-09-16T00:00:00Z.
"""

from datetime import datetime, timedelta
from io import BytesIO
import re
import struct

from opendockit.extractors._codecs import portable_codec
from opendockit.extractors._ole import OleFile, OleStreams


SUMMARY_MAX_BYTES = 64 * 1024
_TITLE, _AUTHOR, _LAST_SAVED = 2, 4, 13
_CODE_PAGE = 1
# Type numbers of MS-OLEPS
_INT16, _BYTES, _WIDE, _FILETIME = 0x02, 0x1E, 0x1F, 0x40
_CODE_PAGES = {1200: "utf-16-le", 65001: "utf-8", 10000: "mac-roman"}

# No format read here could be saved before: an earlier date is a counter at zero (1601, 1904, 1970) or a date never set (0001)
_EARLIEST_YEAR = 1980
# The document python-docx and python-pptx start from carries its own last change, and they leave it in every file they write
_LEFT_BY_A_LIBRARY = frozenset(("2013-12-23T23:15:00Z", "2013-01-27T09:15:58Z"))
_ISO = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})"
                  r"(?:[T ]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.[0-9]{1,12})?)?\s?(Z|[+-][0-9]{2}:?[0-9]{2})?)?")
_PDF = re.compile(r"(?:D:)?([0-9]{4})([0-9]{2})([0-9]{2})"
                  r"(?:([0-9]{2})([0-9]{2})([0-9]{2})?(?:(Z|[+-][0-9]{2}[':]?(?:[0-9]{2})?)|(?![0-9])).{0,6})?",
                  re.DOTALL)


def moment(text: object) -> str | None:
    """A date as a document writes it (ISO 8601, or `D:20240305102030+09'00'` of a PDF) as `2024-03-05T10:20:30+09:00`: with
    the zone the document states and without one where it states none, without the fraction of a second, and only the day
    where only the day is stated. None for what is no date, or one before `_EARLIEST_YEAR`."""
    if not isinstance(text, str) or len(text) > 64:
        return None
    text = text.strip("\x00 \t\r\n")
    found = _ISO.fullmatch(text) or _PDF.fullmatch(text)
    if found is None:
        return None
    year, month, day, hour, minute, second = (int(part or 0) for part in found.groups()[:6])
    try:
        # (a leap second is written by no program, and refused)
        value = datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None
    if year < _EARLIEST_YEAR:
        return None
    if found[4] is None:
        return value.date().isoformat()
    return value.isoformat() + _zone(found[7])


def _zone(stated: str | None) -> str:
    """`Z`, `+09:00` or nothing, from `Z`, `+09:00`, `+0900`, `+09'00'` or `+09'`."""
    if stated is None:
        return ""
    digits = re.sub(r"[^0-9]", "", stated).ljust(4, "0")
    if int(digits) == 0:
        return "Z"
    hours, minutes = digits[:2], digits[2:]
    return f"{stated[0]}{hours}:{minutes}" if int(hours) <= 14 and int(minutes) < 60 else ""


def last_change(text: object) -> str | None:
    """`moment` of the last change an Office package states, unless it is the one a library left in its template."""
    found = moment(text)
    return None if found in _LEFT_BY_A_LIBRARY else found


def property_set(stream: bytes, encoding: str | None = None) -> dict[str, str]:
    """`title`, `author` and `modified` of a property set stream (MS-OLEPS), those it states. Its strings of bytes are read in
    `encoding`, else in the code page it names, and left out where they are not text in that one.

    olefile's `getproperties` is not used. It trusts the value count as is, and a 21KB file with 8 bytes changed to FF hung
    looping 4.3 billion times (Pinned by: test_hwp.py::TestHwpSummaryInformation). Only the needed values are read, within
    the first `SUMMARY_MAX_BYTES` of the stream, and anything out of range is dropped."""
    values = _values(stream[:SUMMARY_MAX_BYTES])
    page = values.get(_CODE_PAGE)
    errors = "replace"
    if encoding is None:
        encoding = portable_codec(_CODE_PAGES.get(page, f"cp{page}")) if isinstance(page, int) else "ascii"
        errors = "strict"
    found = {}
    for key, number in (("title", _TITLE), ("author", _AUTHOR)):
        value = values.get(number)
        if isinstance(value, bytes):
            try:
                value = value.decode(encoding, errors).split("\x00")[0] if encoding else None
            except UnicodeDecodeError:
                continue
        if isinstance(value, str) and (value := value.strip("\x00 ").strip()):
            found[key] = value
    saved = values.get(_LAST_SAVED)
    if isinstance(saved, int) and (modified := _from_filetime(saved)):
        found["modified"] = modified
    return found


def _from_filetime(ticks: int) -> str | None:
    """A FILETIME (tenths of a microsecond since 1601, UTC) as `moment` writes it."""
    try:
        return moment((datetime(1601, 1, 1) + timedelta(microseconds=ticks // 10)).isoformat(timespec="seconds") + "Z")
    except OverflowError:
        return None


def _values(stream: bytes) -> dict[int, str | bytes | int]:
    """The values of the first section of a property set stream that `property_set` can use, by their number."""
    if len(stream) < 48:
        return {}
    section = int.from_bytes(stream[44:48], "little")
    if section + 8 > len(stream):
        return {}
    count = min(int.from_bytes(stream[section + 4:section + 8], "little"), (len(stream) - section - 8) // 8)

    values: dict[int, str | bytes | int] = {}
    for index in range(count):
        number, offset = struct.unpack_from("<II", stream, section + 8 + index * 8)
        if number not in (_CODE_PAGE, _TITLE, _AUTHOR, _LAST_SAVED):
            continue
        value_at = section + offset
        if value_at + 8 > len(stream):
            continue
        kind, length = struct.unpack_from("<II", stream, value_at)
        start = value_at + 8
        texts = number in (_TITLE, _AUTHOR)
        if texts and kind == _WIDE and start + length * 2 <= len(stream):
            values[number] = stream[start:start + length * 2].decode("utf-16-le", errors="replace")
        elif texts and kind == _BYTES and start + length <= len(stream):
            values[number] = stream[start:start + length]
        elif number == _CODE_PAGE and kind == _INT16:
            values[number] = length & 0xFFFF
        elif number == _LAST_SAVED and kind == _FILETIME and start + 4 <= len(stream):
            values[number] = int.from_bytes(stream[value_at + 4:value_at + 12], "little")
    return values


def ole_summary(data: bytes) -> dict[str, str]:
    """`property_set` of the summary information of a DOC, PPT or XLS. It is an extra: one that does not read is empty."""
    try:
        with OleFile(BytesIO(data)) as ole:
            streams = OleStreams(ole, len(data))
            return property_set(streams.read("\x05SummaryInformation", SUMMARY_MAX_BYTES))
    except (OSError, ValueError, struct.error):  # no container, a damaged one, or no such stream
        return {}
