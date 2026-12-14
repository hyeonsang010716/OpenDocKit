"""Excel number formats applied to a cell value, shared by XLSX, XLS and XML Spreadsheet (and ODS through the value text):
dates, times, elapsed time, percentages, digit places, sections and literal text.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation
import functools
import math
import re

from openpyxl.styles.numbers import is_date_format


# Formats that show only the weekday (`aaa` = 목, `aaaa` = 목요일). openpyxl and xlrd do not treat a format without y, m, d, h, s as a
# date and return the serial number as is. The weekday letters are not imitated; the date is shown
# (Pinned by: test_spreadsheet.py::TestDateFormats).
_WEEKDAY_ONLY_FORMAT = re.compile(r"a{3,4}", re.IGNORECASE)


# A display format longer than this is not interpreted: the value is shown as under the General format. The format is analysed
# again for every cell in time proportional to its length, so a 6 KB workbook with a 100 KB format on 200 cells took 1.6 s (7.8 ms
# per cell). Excel accepts no format of more than 255 characters. Common to XLSX, XLS and Excel 2003 XML
# (Pinned by: test_audit_spreadsheet.py::TestVeryLongNumberFormat).
_MAX_FORMAT_LENGTH = 1024


def _format_within_length(number_format: str | None) -> str | None:
    return number_format if number_format is None or len(number_format) <= _MAX_FORMAT_LENGTH else None


# The format the General Date name of Excel 2003 XML stands for (`xml_spreadsheet._XML_NAMED_FORMATS`). The marker in front lets
# `format_cell` show only the date at midnight, as Excel does for that name.
_XML_GENERAL_DATE = "[$-x-general-date]yyyy-mm-dd h:mm:ss"


# For interpreting number formats: one left-to-right pass over quoted text, a backslash-escaped character, a bracket section
# (colour, condition, locale, currency, elapsed time) and runs of anything else. Taking them in turn keeps a `[` or `]` inside
# quotes or after a backslash a literal. Separate passes, brackets first, paired the `[` of one quoted literal with the `]` of a
# later one and dropped everything between: 3 under `"Lv.["0"]"` came out as `Lv.` (Excel `Lv.[3]`), 5 under `\[0\]` as `5`,
# and the `[>=` of the literal `" [>="` made the format conditional
# (Pinned by: test_spreadsheet.py::TestBracketsInsideFormatLiterals).
_FORMAT_TOKEN = re.compile(r'"([^"]*)"|\\(.)|\[([^\]]*)\]|[^"\\[]+|.', re.DOTALL)
# The same tokens past the last `]` of a format, where a `[` can open no bracket section (group 3 never matches).
_FORMAT_TOKEN_UNCLOSED = re.compile(r'"([^"]*)"|\\(.)|((?!))|[^"\\[]+|.', re.DOTALL)
_FORMAT_DATE_TOKENS = re.compile(r"[yYdDhHsS]|(?<![#0])[mM]")
# `_x` leaves a space as wide as the character x, `*x` fills the cell with x (the `_-` and `* ` of the accounting format
# `_-* #,##0_-`). They are for on-screen alignment, so they are not put into the value.
_FORMAT_PADDING = re.compile(r"[_*].?")


@functools.lru_cache(maxsize=1024)
def _format_tokens(number_format: str) -> tuple[re.Match[str], ...]:
    """The tokens of a format (`_FORMAT_TOKEN`), kept per format string. Past the last `]` the bracket alternative is not tried:
    at a `[` it looked for a `]` to the end of the format and failed, so a format of 1,024 `[` took 8 ms per cell, read three
    times for each (Pinned by: test_audit_spreadsheet.py::TestUnclosedBracketsInANumberFormat)."""
    last = number_format.rfind("]")
    tokens, position = [], 0
    while position < len(number_format):
        token = (_FORMAT_TOKEN if position < last else _FORMAT_TOKEN_UNCLOSED).match(number_format, position)
        tokens.append(token)
        position = token.end()
    return tuple(tokens)


def _no_bracket(_: str) -> str:
    return ""


@functools.lru_cache(maxsize=1024)
def _format_codes(number_format: str, bracket: Callable[[str], str] = _no_bracket) -> str:
    """The format codes of a format: quoted text and backslash-escaped characters left out, and each bracket section replaced by
    what `bracket` gives for it (by default nothing). Kept per format and `bracket`."""
    return "".join(bracket(token.group(0)) if token.group(3) is not None
                   else "" if token.group(1) is not None or token.group(2) is not None else token.group(0)
                   for token in _format_tokens(number_format))


def _elapsed_only(token: str) -> str:
    """A bracket section kept only when it is elapsed time (`[h]`, `[mm]`, `[ss]`)."""
    return token if _ELAPSED_FORMAT.fullmatch(token) else ""


def format_cell(value: object, number_format: str | None) -> str:
    """Turn a cell value into a string the way it appears on screen in Excel.

    Deliberate: emitting 108.2% as 1.082 or 125,000,000 as 125000000 makes an LLM misread the figures. Only percent, thousands
    separators, scaling by thousands, zero padding, decimal places, currency symbols, leading/trailing literals ("원") and the
    text section of a text cell are applied; complex things such as dates, fractions, exponents and conditional formats use the original value.
    Alignment padding (`_-`, `* `) is not part of the value, so it is removed
    (Pinned by: test_quality.py::TestSpreadsheetNumberFormats).
    """
    if type(value) is date:
        # openpyxl gives a date-only ISO cell (`t="d"`, `<v>2024-01-05</v>`) as a date, which no format branch below took, so it
        # ignored its display format (`2024-01-05` under `mmm-yy`, Excel `Jan-24`). It is that day at midnight, as a serial cell
        # is (Pinned by: test_spreadsheet_cell_values_and_controls.py::TestIsoDateCellsWithAFormat).
        value = datetime.combine(value, time())
    if isinstance(value, timedelta):
        return _elapsed_text(value, number_format)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value < 0 and number_format \
            and _is_date_number_format(number_format):
        return _negative_serial_text(float(value), number_format)
    if isinstance(value, datetime) and number_format and number_format.lower() != "general":
        if not _shows_time(number_format):
            return _date_text(value, number_format)  # a date-only format gets no time appended
        if not _shows_date(number_format):
            # For a value beyond one day (1.5) in a time-only format (`h:mm`), Excel shows `12:00`. No date (1900-01-01) is added
            # (Pinned by: test_spreadsheet.py::TestTimeDisplay).
            return _time_text(value.time(), number_format)
        if number_format != _XML_GENERAL_DATE:
            # A format showing both date and time shows the time at midnight too. Only midnight came out as `2024-01-01`, looking
            # different from the other cells of the same column (Pinned by: test_spreadsheet.py::TestDateTimeAtMidnight). XML
            # General Date shows the date only at midnight, as Excel does (deliberate).
            # Seconds only when the format shows them (Pinned by: test_spreadsheet_notes_pictures_and_times.py::TestTimeFormats).
            shown = _whole_seconds(value)
            return shown.isoformat(sep=" ", timespec="seconds" if _shows_seconds(number_format) else "minutes")
    if isinstance(value, time) and number_format and number_format.lower() != "general" and not _shows_date(number_format):
        return _time_text(value, number_format)
    if isinstance(value, str) and number_format:
        return _text_in_format(value, number_format)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not number_format:
        return _format_value(value)
    formatted = _apply_number_format(float(value), number_format)
    return formatted if formatted is not None else _format_value(value)


def _negative_serial_text(value: float, number_format: str) -> str:
    """A negative serial number with a date/time format. A time-only format gives a signed time (`-01:30:00`; `-1:30` in Excel's
    1904 system), and a format showing a date gives the original number (Excel shows `####`). Converting it to a date emitted a
    non-existent day (1899-12-25) or a time wrapped around the day (22:30) as if it were fact. Common to XLSX, XLS and XML and to
    the 1900 and 1904 systems (Pinned by: test_spreadsheet.py::TestNegativeDateSerials)."""
    if _is_elapsed_format(number_format):
        try:
            return _elapsed_text(timedelta(days=value), number_format)
        except OverflowError:
            # A value that does not fit in a duration (a billion days or more, or infinity) is shown as the number, as the
            # positive one is. It rejected the whole document
            # (Pinned by: test_audit_spreadsheet.py::TestNegativeValueTooLargeForADuration).
            return _format_value(value)
    if _shows_date(number_format) or math.isinf(value * 86400):
        # More seconds than a float holds (-1E+305 days, or infinity): `round` raised OverflowError and the whole workbook was
        # rejected. Shown as the number, as under an elapsed format
        # (Pinned by: test_audit_spreadsheet.py::TestNegativeValueTooLargeForADuration::test_time_only_format_whose_seconds_do_not_fit_in_a_float).
        return _format_value(value)
    seconds = round(-value * 86400)
    return f"-{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


# Elapsed time formats (`[h]:mm`, `[mm]:ss`, `[ss]`). Beyond 24 hours the value does not roll over into days but is shown cumulatively.
_ELAPSED_FORMAT = re.compile(r"\[(?:h+|m+|s+)\]", re.IGNORECASE)


@functools.lru_cache(maxsize=1024)
def _is_elapsed_format(number_format: str | None) -> bool:
    """Whether the format has an elapsed section (`[h]`, `[mm]`, `[ss]`) outside quoted text and backslash escapes. Searching the
    raw format took the literal `" [h]"` of `yyyy-mm-dd" [h]"` for one, so a date cell became a duration and came out as
    `yyyy-00-dd [h]` (Pinned by: test_spreadsheet.py::TestElapsedSectionsInsideFormatLiterals). Common to XLSX, XLS and XML.
    Kept per format: a sheet has a few formats over very many cells, and the format is read in one pass of tokens."""
    return bool(number_format) and _ELAPSED_FORMAT.search(_format_codes(number_format, _elapsed_only)) is not None


@functools.lru_cache(maxsize=1024)
def _is_date_number_format(number_format: str | None) -> bool:
    """Whether a number under the format is a date or time: openpyxl's `is_date_format` (a date or time code in the first
    section, not after `_` or `\\`), with the literals read in one pass from the left (`_FORMAT_TOKEN`).

    openpyxl strips quoted text with a lazy `".*?"`, which pairs a backslash-escaped quote with the opening quote of the literal
    after it: in `0\\"" screen"` (a screen size in inches) it was left with ` screen"` and took its `s` for seconds, so 27
    came out as `1900-01-27` and 31.5 as `1900-01-31` (Excel `27" screen`, `32" screen`). It never takes a format for a date
    that openpyxl does not (Pinned by: test_spreadsheet.py::TestEscapedQuoteBeforeAQuotedLiteral). Common to XLSX, XLS and XML.
    """
    if not is_date_format(number_format):
        return False
    codes = _format_codes(_first_section(number_format), _elapsed_only)
    return re.search(r"(?<![_\\])[dmhysDMHYS]", codes) is not None


@functools.lru_cache(maxsize=1024)
def _shows_time(number_format: str) -> bool:
    """Whether the format shows hours or seconds. Letters in quoted text and in bracket sections (colour, locale `[$-en-US]`,
    `[$-x-sysdate]`) are not format codes — the s/h inside them were taken as time and `00:00:00` was appended to date cells. Only
    elapsed time (`[h]`) is a time even inside brackets
    (Pinned by: test_spreadsheet.py::TestDateFormats::test_letters_inside_a_locale_bracket_are_not_time_codes)."""
    return re.search(r"[hHsS]", _format_codes(number_format, _elapsed_only)) is not None


# AM/PM markers. Removed first so that A, M and P are not taken as date/minute codes when counting date letters.
_FORMAT_AM_PM = re.compile(r"AM/PM|A/P", re.IGNORECASE)


@functools.lru_cache(maxsize=1024)
def _shows_date(number_format: str) -> bool:
    """Whether the format shows a date (year, month, day, weekday, era). `m` is minutes when the code right before it is `h` or the
    code right after it is `s` (same rule as Excel). Quoted text, backslash-escaped characters, bracket sections and AM/PM markers
    are not format codes. An elapsed section counts as the hour or second it shows (`[h]` → h, `[ss]` → s; `[mm]` is minutes and
    is left out): with every bracket section left out, the `mm` of `[h]:mm` and `[hh]:mm` read as a month, so an XLS zero
    duration came out as `0` instead of `0:00` (Pinned by: test_spreadsheet.py::TestXlsValues::test_zero_duration_is_a_duration)."""
    letters = _code_letters(number_format, _elapsed_hour_or_second)
    if re.search(r"[ydeg]|a{3}", letters):
        return True
    return any(letters[:run.start()][-1:] != "h" and letters[run.end():run.end() + 1] != "s"
               for run in re.finditer(r"m+", letters))


def _elapsed_hour_or_second(token: str) -> str:
    """The code letter an elapsed bracket section stands for in `_shows_date` (`[h]` → h, `[ss]` → s; `[mm]` → nothing)."""
    return token[1].lower().replace("m", "") if _ELAPSED_FORMAT.fullmatch(token) else ""


@functools.lru_cache(maxsize=1024)
def _code_letters(number_format: str, bracket: Callable[[str], str] = _no_bracket) -> str:
    """Only the letters of the format codes (lower case). Quoted text, backslash-escaped characters, bracket sections (unless
    `bracket` gives something for them) and AM/PM markers are left out."""
    codes = _FORMAT_AM_PM.sub("", _format_codes(number_format, bracket))
    return re.sub(r"[^A-Za-z]", "", codes).lower()


def _date_text(value: datetime, number_format: str) -> str:
    """Value of a date format that shows no time. A format that shows neither the day (d) nor the weekday (aaa) gives `YYYY-MM`,
    and `YYYY` if it does not show the month either (year or era only).

    `yyyy"년" m"월"`, `mmm-yy` and `yyyy` cells came out as `2024-01-01` with a day that is not there (the 1st) attached, and read
    as if the value were known down to the day. The shape is unified as a shortened date shape (`YYYY-MM-DD`) — the '년'/'월'
    literals of the format are not imitated (common to XLSX, XLS and XML, `format_cell`)
    (Pinned by: test_spreadsheet.py::TestDateFormatsWithoutADay).
    """
    letters = _code_letters(number_format)
    if "d" in letters or "aaa" in letters:
        return value.date().isoformat()
    if "m" in letters:
        return f"{value.year:04d}-{value.month:02d}"
    if re.search(r"[yeg]", letters):
        return f"{value.year:04d}"
    return value.date().isoformat()


@functools.lru_cache(maxsize=1024)
def _is_weekday_only(number_format: str | None) -> bool:
    """Whether the format codes of the first section are a weekday only (`aaa`, `aaaa`). Quoted text, bracket sections,
    backslash-escaped characters and symbols are ignored."""
    if not number_format or "a" not in number_format.lower():
        return False
    section = _FORMAT_SECTION.match(number_format)
    codes = _format_codes(section.group(0) if section else "")
    return _WEEKDAY_ONLY_FORMAT.fullmatch(re.sub(r"[^A-Za-z]", "", codes)) is not None


def _elapsed_text(value: timedelta, number_format: str | None) -> str:
    """Turn a duration into Excel's elapsed-time shape (`26:00`). Python's default shape (`1 day, 2:00:00`) is easy for an LLM to
    misread (Pinned by: test_spreadsheet.py::TestElapsedTime). The literals of the format (`[h]"시간" mm"분"` → `36시간 00분`) are
    kept by `_clock_text`.

    Below the smallest unit shown the value is truncated, as for `h:mm` (`_clock_text`): 1:29:45 under `[h]:mm` is `1:29`. It was
    rounded to `1:30` while the same value under `h:mm` gave `1:29` (Pinned by: test_audit_spreadsheet.py::TestElapsedMinutes).
    A value that truncates to zero carries no sign."""
    pattern = (number_format or "[h]:mm:ss").lower()
    seconds = round(value.total_seconds())
    sign, seconds = ("-" if seconds < 0 else ""), abs(seconds)
    # A backslash-escaped literal is a literal as a quoted one is: 90 minutes under `[mm]\m\i\n` came out as `90:00` and under
    # `[h]\h mm\m` as `1:30` (Excel `90min`, `1h 30m`), while `[mm]" min"` gave `90 min`
    # (Pinned by: test_spreadsheet.py::TestElapsedTime::test_backslash_escaped_literals_of_an_elapsed_format_are_kept).
    if number_format and any(token.group(1) is not None or token.group(2) is not None
                             for token in _format_tokens(_first_section(number_format))):
        clock = _clock_text(seconds, number_format, elapsed=True)
        if clock is not None:
            return (sign if seconds >= _smallest_unit(number_format) else "") + clock
    codes = _format_codes(pattern, _elapsed_only)
    units = {match.group(0)[1] for match in _ELAPSED_FORMAT.finditer(codes)}  # a colour name (`[Magenta]`) is not an elapsed section
    if units == {"s"}:
        return f"{sign}{seconds}"
    if "h" not in units and "m" in units:
        return f"{sign}{seconds // 60}:{seconds % 60:02d}"
    if "s" not in codes:
        minutes = seconds // 60
        return f"{sign if minutes else ''}{minutes // 60}:{minutes % 60:02d}"
    return f"{sign}{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


@functools.lru_cache(maxsize=1024)
def _shows_seconds(number_format: str) -> bool:
    """Whether the format shows seconds (s). Quoted text, backslash-escaped characters and bracket sections (elapsed seconds `[ss]`
    do count as seconds) are not format codes."""
    return "s" in _format_codes(number_format, _elapsed_only).lower()


@functools.lru_cache(maxsize=1024)
def _smallest_unit(number_format: str) -> int:
    """Seconds in the smallest time unit the first section shows: 1 for seconds, 60 for minutes, otherwise 3,600. Quoted text,
    backslash-escaped characters and bracket sections other than elapsed ones (`[Magenta]`) are not format codes."""
    codes = _format_codes(_first_section(number_format), _elapsed_only).lower()
    return 1 if "s" in codes else 60 if "m" in codes else 3600


@functools.lru_cache(maxsize=1024)
def _first_section(number_format: str) -> str:
    section = _FORMAT_SECTION.match(number_format)
    return section.group(0) if section else number_format


def _time_text(value: time, number_format: str) -> str:
    """The time of a time-only format. A format showing hours (h) follows the format (`_clock_text`); `mm:ss` without hours stays
    `00:01:44` as before.

    `h:mm`, `h:mm AM/PM` and `h"시" mm"분"` cells came out as 24-hour `18:03:40` with seconds attached (Pinned by:
    test_spreadsheet_notes_pictures_and_times.py::TestTimeFormats). Deliberate: showing `mm:ss` without hours as `01:44`, as the
    format says, is easily read as 1 hour 44 minutes, so the hours are included (test_spreadsheet.py::TestTimeDisplay).
    """
    shown = _whole_seconds(value)
    if "h" in _code_letters(_first_section(number_format)):
        clock = _clock_text(shown.hour * 3600 + shown.minute * 60 + shown.second, number_format, elapsed=False)
        if clock is not None:
            return clock
    return _format_value(shown)


# Time format tokens: quoted text, backslash-escaped character, bracket section, AM/PM, hour/minute/second codes (fractional
# seconds `.0` are dropped), padding (`_x`, `*x`), any other character.
_CLOCK_TOKEN = re.compile(r'"([^"]*)"|\\(.)|\[([^\]]*)\]|(AM/PM|A/P)|([hms])\5*(?:\.0+)?|[_*].?|(.)', re.IGNORECASE | re.DOTALL)
_KOREAN_LOCALE = re.compile(r"\$-(?:412|ko)\b", re.IGNORECASE)


@functools.lru_cache(maxsize=1024)
def _clock_tokens(section: str) -> tuple[re.Match[str], ...]:
    return tuple(_CLOCK_TOKEN.finditer(section))


def _clock_text(seconds: int, number_format: str, *, elapsed: bool) -> str | None:
    """Write a number of seconds according to the first section of a time format: `h`/`hh` hours (two digits when doubled),
    `m`/`mm` minutes, `s`/`ss` seconds, `AM/PM` (12-hour clock; the Korean locale `[$-412]` gives 오전/오후), elapsed sections
    `[h]`/`[mm]`/`[ss]` as cumulative values, quoted and backslash-escaped characters as they are; colour/locale sections and
    padding are left out.
    None if there is no time code at all. It is called for time-only formats, so `m` is always minutes. As in Excel, anything below
    the smallest shown unit is truncated (no rounding)."""
    section = _first_section(number_format)
    tokens = _clock_tokens(section)
    twelve = any(token.group(4) for token in tokens)
    korean = any(token.group(3) is not None and _KOREAN_LOCALE.match(token.group(3)) for token in tokens)
    units = {"h": 3600, "m": 60, "s": 1}
    largest = next((units[token.group(3)[0].lower()] for token in tokens
                    if elapsed and token.group(3) and _ELAPSED_FORMAT.fullmatch(token.group(0))), None)

    pieces, shown = [], False
    for token in tokens:
        quoted, escaped, bracket, am_pm, code, other = token.groups()
        if quoted is not None or escaped is not None:
            pieces.append(quoted if quoted is not None else escaped)
        elif bracket is not None:
            if elapsed and _ELAPSED_FORMAT.fullmatch(token.group(0)):
                width = len(bracket)
                pieces.append(f"{seconds // units[bracket[0].lower()]:0{width}d}")
                shown = True
        elif am_pm:
            morning = seconds // 3600 % 24 < 12
            if am_pm.upper() == "A/P":
                pieces.append("A" if morning else "P")
            else:
                pieces.append(("오전" if morning else "오후") if korean else ("AM" if morning else "PM"))
        elif code:
            unit = units[code.lower()]
            value = seconds // unit
            if largest is None or unit < largest:
                value %= 24 if unit == 3600 else 60
            if unit == 3600 and twelve:
                value = value % 12 or 12
            width = 2 if len(token.group(0).split(".")[0]) >= 2 else 1
            pieces.append(f"{value:0{width}d}")
            shown = True
        elif other is not None:
            pieces.append(other)

    return "".join(pieces).strip() if shown else None


# Splits a format string into `;` sections. A `;` inside quotes or after a backslash is a character.
_FORMAT_SECTION = re.compile(r'(?:"[^"]*"|\\.|[^;"\\])+|(?<=;)(?=;|$)|^(?=;)')


def _format_section(value: float, number_format: str) -> tuple[str, float, bool]:
    """Pick the section matching the sign of the value (positive;negative;zero;text), the value to put into that section, and
    whether the format itself shows the sign.

    Using only the first section turned -0.052 under `+0.0%;-0.0%` into `+-5.2%` and -1200 under `"▲"#,##0;"▼"#,##0` into
    `▲-1,200`. The negative section receives the absolute value (the sign is shown by the section's literals). An empty section
    shows nothing in Excel, but the first section is used so the value is not lost.
    The zero section is used only when it has a `0` place — imitating the `"-"??` of accounting formats emitted 0 as "-0", like a
    negative number (Pinned by: test_spreadsheet.py::TestNumberFormatSections). A format whose first section has no digit places
    (`"예";"예";"아니요"`) shows text per section, so the zero section is used as is — using the first section would turn 0 into
    "예" (Pinned by: test_spreadsheet.py::TestTextOnlyNumberFormats).
    Deliberate: if the negative section has no literal revealing that the value is negative (no literals, or the same as the
    positive section — `#,##0;[Red]#,##0`), the negative value is passed in as is so that `-` is attached; a negative section of
    text alone with no digit places shows its text as Excel does. Excel signals the
    negative with red, but colours are discarded, so emitting only the absolute value would make a loss read as a profit
    (Pinned by: test_spreadsheet.py::TestNegativeSectionWithoutSign). White space in the literals marks nothing: CJK Excel pads its
    sections with `_ ` and `\\ ` (`#,##0_ ;[Red]#,##0\\ `), and the escaped space made the negative section look marked, so
    -1234.5 came out as `1,235` (Pinned by: test_spreadsheet.py::TestNegativeSectionWithoutSign::test_space_literal_marks_nothing).
    """
    sections = [match.group(0) for match in _FORMAT_SECTION.finditer(number_format)]
    if value < 0 and len(sections) > 1 and sections[1].strip():
        positive, negative = ("".join(_section_literals(section).split()) for section in sections[:2])
        # A negative section of text alone (`"Yes";"Yes";"No"`, Excel 2003 XML's Yes/No) shows that text and no number, so there
        # is no amount to read as a profit: Excel shows `Yes` for -1 (VBA's and Access's True), and `-Yes` came out
        # (Pinned by: test_spreadsheet.py::TestTextOnlyNumberFormats).
        marked = negative != "" and (negative != positive or not _has_digit_places(sections[1]))
        return sections[1], (-value if marked else value), marked
    if value == 0 and len(sections) > 2 and ("0" in _format_codes(sections[2]) or not _has_digit_places(sections[0])):
        return sections[2], value, False
    return (sections[0] if sections else ""), value, False


def _text_in_format(text: str, number_format: str) -> str:
    """A text cell as its format shows it: the text section — the fourth, or the only one when it holds `@` — with each `@`
    replaced by the text and its literals around it (`@" 님"` → `홍길동 님`, `"(주)"@` → `(주)한빛`). Padding (`_x`, `*x`) and
    colour and locale sections are left out, a currency section is its symbol. The literals were dropped, and a name or code
    lost the title or prefix Excel shows with it (Pinned by: test_spreadsheet.py::TestTextSections). A text section without
    `@` (`"n/a"`) would hide the text and is not applied, nor is a format without a text section (Excel shows the text)."""
    if "@" not in number_format:  # General and every number format: nothing to look into
        return _format_value(text)
    sections = [match.group(0) for match in _FORMAT_SECTION.finditer(number_format)]
    section = sections[3] if len(sections) > 3 else sections[0] if len(sections) == 1 else ""
    if "@" not in _format_codes(section):
        return _format_value(text)
    text = _format_value(text)
    pieces = []
    for token in _format_tokens(section):
        quoted, escaped, bracket = token.groups()
        if bracket is not None:
            pieces.append(bracket[1:].split("-")[0] if bracket.startswith("$") else "")
        elif quoted is not None or escaped is not None:
            pieces.append(quoted if quoted is not None else escaped)
        else:
            pieces.append(_FORMAT_PADDING.sub("", token.group(0)).replace("@", text))
    return "".join(pieces).strip()


def _has_digit_places(section: str) -> bool:
    """Whether the section has digit places (`0`, `#`, `?`). Quoted text, backslash-escaped characters and bracket sections are not
    looked into."""
    return re.search(r"[0#?]", _format_codes(section)) is not None


# What is removed to keep only the literals of a section: bracket sections (colour, condition, currency), padding (`_x`, `*x`),
# digit places and separators, whitespace.
_FORMAT_NOT_LITERAL = re.compile(r'"([^"]*)"|\\(.)|\[[^\]]*\]|[_*].?|[0#?.,%\s]')


@functools.lru_cache(maxsize=1024)
def _section_literals(section: str) -> str:
    """The literals a format section shows around the value (the `()` of `(#,##0)`, the `▼` of `"▼"#,##0`, the `-` of `-#,##0`)."""
    return _FORMAT_NOT_LITERAL.sub(lambda match: match.group(1) or match.group(2) or "", section)


# Scientific formats (not imitated; the original value is used). Besides `E+` Excel also uses `E-`, `e+` and `e-` — looking only for
# `E+` turned 0.0000123 under `0.00E-00` into `0.0000`
# (Pinned by: test_core_spreadsheet.py::TestScientificFormatsWithAMinusSign). Quoted text and backslash-escaped characters are ignored.
_SCIENTIFIC = re.compile(r"E[+-]", re.IGNORECASE)
# Symbols and whitespace that can be used as literals without quotes in an Excel format.
_FORMAT_BARE_SYMBOLS = re.compile(r"[\s\-+()$:!^&'~{}<>=]*")


@functools.lru_cache(maxsize=1024)
def _section_layout(section: str) -> tuple[tuple[str, ...], str]:
    """The literals of a format section in order and the section with each of them as one `\x00` (`plain`), padding removed:
    what `_apply_number_format` writes a value into, kept per section."""
    # Each literal (quoted text, a backslash-escaped character — `\%` is the same literal as `"%"` — and a currency symbol) becomes
    # one `\x00` in `plain`, and its text goes into `literals` in order.
    literals, pieces = [], []
    for token in _format_tokens(section):
        quoted, escaped, bracket = token.groups()
        if bracket is not None:
            # A currency symbol (`[$₩-412]`) is a literal at the position where it sits in the format. Collecting it at the very
            # front emitted the negative section `\-[$₩-412]#,##0` as `₩-…` instead of Excel's `-₩…`
            # (Pinned by: test_spreadsheet.py::TestCurrencyPosition). Colour and locale sections are removed.
            symbol = bracket[1:].split("-")[0] if bracket.startswith("$") else ""
            if symbol:
                literals.append(symbol)
                pieces.append("\x00")
        elif quoted is not None or escaped is not None:
            literals.append(quoted if quoted is not None else escaped)
            pieces.append("\x00")
        else:
            pieces.append(token.group(0))
    return tuple(literals), _FORMAT_PADDING.sub("", "".join(pieces))


@functools.lru_cache(maxsize=1024)
def _is_conditional(number_format: str) -> bool:
    return any(token.group(3) is not None and token.group(3)[:1] in ("<", ">", "=") for token in _format_tokens(number_format))


def _apply_number_format(value: float, number_format: str) -> str | None:
    if _is_conditional(number_format):
        # A conditional format ([<=9999999]…;…) changes section depending on the value. It is not imitated; the original value is used
        return None
    if not math.isfinite(value):
        return None
    # A stored -0.0 (`<v>-0.0</v>`, `-0` in Excel 2003 XML) is zero, which Excel shows without a sign; it kept the sign of its
    # float into the rounded text ('-0.00', '-$0.00') while General showed 0 (Pinned by: test_spreadsheet.py::
    # TestNumberFormatRounding::test_negative_zero_is_shown_without_a_sign). A small negative rounded to zero keeps it (-0.001
    # under `0.00` is -0.00, as in Excel).
    if value == 0:
        value = 0.0

    # What the format says is worked out once per format and sign (`_number_plan`); only the value is handled per cell. Read
    # again for every cell, the format took about 3 µs of the 5 µs a formatted cell cost, and a sheet has a few formats over
    # very many cells (Pinned by: test_sheet_format_plans.py).
    plan = _number_plan(number_format, -1 if value < 0 else 0 if value == 0 else 1)
    if plan is None:
        return None
    if plan.negate:
        value = -value
    if plan.kind == _GENERAL_WITH_LITERALS:
        sign = "-" if value < 0 and not plan.signed else ""
        return f"{sign}{plan.prefix}{_format_value(abs(value))}{plan.suffix}"
    if plan.kind == _LITERALS_ONLY:
        return f"{'-' if value < 0 and not plan.signed else ''}{plan.prefix}"

    try:
        number = _rounded(value, plan.percents, plan.scale, plan.decimals)
    except InvalidOperation:
        return None  # a format with hundreds of decimal places — the original value is used
    text = f"{number:,.{plan.decimals}f}" if plan.comma else f"{number:.{plan.decimals}f}"
    # The sign goes before the leading literals (currency symbol included) (Excel: -₩1,200). For a value that used the negative
    # section the sign is shown by the format's literals.
    sign = "-" if text.startswith("-") and not plan.signed else ""
    integer, dot, rest = text.removeprefix("-").partition(".")
    if plan.optional_tail:
        rest = _without_trailing_zeros(plan.places, rest)
        dot = dot if rest else ""  # 12 under `0.###` → 12 (same as LibreOffice)
    if plan.fraction_literals is not None:
        rest = _fill_decimals(plan.fraction, plan.fraction_literals, rest)
    if plan.integer_mode == _FILL_DIGITS:
        integer = _fill_digits(plan.whole, plan.whole_literals, integer)
    elif plan.integer_mode == _PAD_ZEROS:
        digits = integer.replace(",", "").zfill(plan.zeros)
        integer = _grouped(digits) if plan.comma else digits
    elif plan.integer_mode == _DROP_ZERO and integer == "0" and any(char.isdigit() for char in rest):
        integer = ""
    return f"{sign}{plan.prefix}{integer}{dot}{rest}{plan.suffix}"


# The kinds of `_NumberPlan`: digit places to fill, the General format with literals around it, literals alone.
_DIGITS, _GENERAL_WITH_LITERALS, _LITERALS_ONLY = range(3)
# How the integer part is written (`_NumberPlan.integer_mode`): as formatted, filled into a template with literals, padded with
# zeros, or left out when it is a zero under optional places.
_AS_IS, _FILL_DIGITS, _PAD_ZEROS, _DROP_ZERO = range(4)


@dataclass(frozen=True, slots=True)
class _NumberPlan:
    """What a format section does to a number, worked out from the format alone (`_number_plan`).

    `negate`: the value is put into the section as its absolute value (a negative section that shows the sign itself);
    `signed`: the format shows the sign, so no `-` is added. For `_LITERALS_ONLY` the text shown is `prefix`."""

    kind: int
    negate: bool
    signed: bool
    prefix: str = ""
    suffix: str = ""
    percents: int = 0
    scale: int = 0
    decimals: int = 0
    comma: bool = False
    places: str = ""
    optional_tail: bool = False
    fraction: str = ""
    fraction_literals: tuple[str, ...] | None = None
    whole: str = ""
    whole_literals: tuple[str, ...] = ()
    integer_mode: int = _AS_IS
    zeros: int = 0


@functools.lru_cache(maxsize=1024)
def _number_plan(number_format: str, sign: int) -> _NumberPlan | None:
    """The plan of `number_format` for a value of this sign (-1, 0 or 1), or None when the format is not imitated and the
    original value is used. Which section a value takes, and whether that section shows the sign, depends only on the sign
    (`_format_section`)."""
    section, placed, signed_by_format = _format_section(float(sign), number_format)
    negate = placed != float(sign)
    section = section.lstrip()  # trailing whitespace may be part of `_ ` (underscore + space), so it is not stripped
    if section.lower() in ("general", "@", "") or _SCIENTIFIC.search(_format_codes(section)):
        return None

    cached_literals, plain = _section_layout(section)
    literals = list(cached_literals)
    if plain.replace("\x00", "").strip().lower() == "general":
        # The General format with only literals attached before/after (`General"명"`, `"약 "General`). The whole format was
        # discarded for having no digit places, and the unit was lost
        # (Pinned by: test_spreadsheet.py::TestGeneralFormatWithLiterals). `[Red]General`, with a colour but no literals, is the
        # original value.
        if not literals:
            return None
        before = plain.lower().index("general")
        pieces = iter(literals)
        prefix, suffix = ("".join(next(pieces, "") for _ in range(part.count("\x00")))
                          for part in (plain[:before], plain[before + len("general"):]))
        return _NumberPlan(_GENERAL_WITH_LITERALS, negate, signed_by_format, prefix.lstrip(), suffix.rstrip())
    if _FORMAT_DATE_TOKENS.search(plain.replace("\x00", "")) or "/" in plain:
        return None  # date and fraction (# ?/?) formats are not imitated; the original value is used

    def literal_text(part: str, pieces: Iterator[str] | None = None) -> str:
        pieces = iter(literals) if pieces is None else pieces
        return "".join(next(pieces, "") if char == "\x00" else char for char in part)

    # In a format that starts with the decimal point and has no integer places (`.00`), the number starts at the decimal point.
    # Cutting from the first digit place made the `.` a leading literal and the decimal places were read as integer places, so 0.5
    # became `.01` (Pinned by: test_spreadsheet.py::TestFormatsWithoutIntegerDigits).
    # A comma in front of the very first digit place is a thousands separator too (`\#,##0` → #1,234,567).
    start = re.search(r",*[0#?]|\.(?=[0#?])", plain)
    if start is None:
        # A section with only quoted/backslash-escaped literals and no digit places (`"매우 좋음"`) shows just those literals on
        # screen in Excel. Emitting the original value makes a rating of 5 read as 5 instead of "매우 좋음"
        # (Pinned by: test_spreadsheet.py::TestTextOnlyNumberFormats). A section without literals (colour-only `[Red]`, a bare
        # symbol `-`) or one mixed with a text placeholder (`@`) or unknown format codes is the original value.
        if not literals:
            return None
        text = literal_text(plain).strip()
        if not text or not _FORMAT_BARE_SYMBOLS.fullmatch(plain.replace("\x00", "")):
            return None
        return _NumberPlan(_LITERALS_ONLY, negate, signed_by_format, text)
    first = start.start()
    last = max(index for index, char in enumerate(plain) if char in "0#?.,")

    prefix_raw, core, suffix_raw = plain[:first], plain[first:last + 1], plain[last + 1:]
    literals_before = prefix_raw.count("\x00")
    # Leading/trailing literals are attached in the order they appear, with the spaces inside and between quotes kept
    # (`"약 "#,##0"원"` → 약 1,000원, `0.00 "USD"` → 0.00 USD). Only the spaces at the outer ends are removed — removing all spaces
    # gave `약1,000원` and `0.00USD`, unlike the LibreOffice and Excel screens
    # (Pinned by: test_spreadsheet.py::TestNumberFormatLiteralsAndOptionalDecimals).
    prefix = literal_text(prefix_raw).lstrip()
    # A `%` stays where the format puts it (`0.0 %` → 12.5 %, `%0` → %50); it was moved to right after the digits, giving
    # `12.5%` and `%50%` (Pinned by: test_audit_spreadsheet.py::TestPercentWhereTheFormatPutsIt).
    suffix = literal_text(suffix_raw, iter(literals[literals_before + core.count("\x00"):])).rstrip()
    # Deliberate: a % shielded by quotes or a backslash is a literal. Searching the original format string turned 2.5 under
    # `0.0"%p"` into "250.0%%p", 100 times too large (Pinned by: test_quality.py::TestSpreadsheetNumberFormats).
    # Each bare `%` multiplies by 100, as in Excel (`0%%`: 0.125 → 1250%%); kept where it stands, a second one showed a value
    # scaled once (`13%%`) (Pinned by: test_audit_spreadsheet.py::TestPercentWhereTheFormatPutsIt).
    percents = plain.count("%")
    # A comma between digit places is a thousands separator; commas attached after the digit places mean dividing by 1,000 once
    # per comma for display (`#,##0,` = in thousands).
    # Ignoring the trailing commas emits the 1,235 of a "단위: 천원" (unit: thousand won) table as 1,234,567, read as 1,000 times
    # too large.
    whole, _, fraction = core.partition(".")
    scale = len(whole) - len(whole.rstrip(",")) + len(fraction) - len(fraction.rstrip(","))
    whole = whole.rstrip(",")
    places = "".join(char for char in fraction if char in "0#?")
    # Literals between decimal places (`0.0\E+0`, `0.00" "00`) stay where they are, the decimal digits filling the places from
    # the left as in Excel. They were dropped, so 5 under `0.0\E+0` came out as `5.00` instead of `5.0E+0`
    # (Pinned by: test_audit_spreadsheet_fixes.py::TestLiteralsBetweenDecimalPlaces).
    fraction_literals = (tuple(literals[literals_before + whole.count("\x00"):])
                         if any(char not in "0#?," for char in fraction) else None)
    one_optional = False
    if (any(char not in "0#?," for char in whole) or "?" in whole) and "," not in whole:
        # A format with literals between digit places (phone number `0##\-####\-####`, date shape `0000\-00\-00`) fills the places
        # from the right and inserts the literals. Dropping the literals turned 010-1234-5678 into 1012345678
        # (Pinned by: test_quality.py::TestSpreadsheetNumberFormats). An integer place `?` without a digit is a space, as in
        # Excel (0.5 under `?.??` → ` .5 `, Pinned by: test_audit_spreadsheet.py::TestQuestionMarkPlaces).
        integer_mode = _FILL_DIGITS
    elif (one_optional := re.fullmatch(r"#*0+#", whole) is not None) or (
            whole.count("0") > 1 and all(char in "0#?," for char in whole)):
        # The 0s of the integer part are the minimum number of digits (employee number / postal code 001234 written as `000000`).
        # With a thousands separator Excel pads first and groups the padded digits: 1234 under `00,000` is `01,234` and 5 under
        # `0,000` is `0,005`. The padding was dropped, giving `1,234` and `5`
        # (Pinned by: test_spreadsheet.py::TestZeroPaddingWithAThousandsSeparator).
        # A `#` after a 0 shows its zero too: 5 under `0#` is `05` in LibreOffice. With more of them, or with a comma, it
        # pads less, Excel was not seen, and only the 0s count (Pinned by: test_sheet_format_plans.py::test_an_optional_place_after_a_zero).
        integer_mode = _PAD_ZEROS
    elif not whole.strip("#,"):
        # A `#` integer place shows nothing for a zero integer part, as does a format without integer places: 0.5 under `#.##` is
        # `.5` and under `.00` `.50` in Excel. Only the format without integer places dropped it, so `#.##` gave `0.5`.
        # Deliberate: when no other digit is shown (0 under `#,###`, `#` or `.##`, where Excel shows nothing), the 0 stays, as an
        # empty section gives the value instead of nothing
        # (Pinned by: test_audit_spreadsheet.py::TestZeroIntegerUnderOptionalPlaces).
        integer_mode = _DROP_ZERO
    else:
        integer_mode = _AS_IS
    return _NumberPlan(_DIGITS, negate, signed_by_format, prefix, suffix, percents, scale, len(places), "," in whole, places,
                       places.endswith(("#", "?")), fraction, fraction_literals, whole, tuple(literals[literals_before:]),
                       integer_mode, len(whole) - whole.index("0") if one_optional else whole.count("0"))


def _grouped(digits: str) -> str:
    """Digits with a thousands separator between every three from the right (leading zeros kept, unlike `format(n, ",")`)."""
    head = len(digits) % 3 or 3
    return ",".join([digits[:head], *(digits[index:index + 3] for index in range(head, len(digits), 3))])


def _without_trailing_zeros(places: str, digits: str) -> str:
    """The decimal digits with the zeros at the end that fall on optional places taken away: a `#` place shows nothing and a `?`
    place a space, as in Excel. A `0` place or a digit other than 0 ends it.

    A `?` place showed its 0, so 1.5 under `0.??` came out as `1.50` instead of Excel's `1.5 ` (the space keeps the column
    aligned on the decimal point; Pinned by: test_audit_spreadsheet.py::TestQuestionMarkPlaces)."""
    kept = list(digits)
    for index in range(len(places) - 1, -1, -1):
        if places[index] == "0" or kept[index] != "0":
            break
        kept[index] = " " if places[index] == "?" else ""
    return "".join(kept)


def _rounded(value: float, percents: int, scale: int, decimals: int) -> Decimal:
    """Apply percent (×100 per `%`) and scaling by thousands as the format says and round to `decimals` decimal places.

    Excel rounds 0.5 away from zero. With Python format specs (half to even, binary representation) 72.5 became 72 and 0.125
    became 0.12. Rounding is done on the value to 15 significant digits, as Excel shows it (and as General shows a float,
    `_format_value`): from `repr` (17 digits) 0.7*1.5 = 1.0499999999999998 came out as 1.0 under `0.0` (Excel 1.1) and
    1.255*100 = 125.49999999999999 as 125 under `0` (Excel 126). Digits past the 15th are zeros, as in Excel
    (1234567890123456789 under `0` is 1234567890123460000)
    (Pinned by: test_spreadsheet.py::TestNumberFormatRounding).
    """
    number = Decimal(format(value, ".15g"))
    if percents:
        number = _ROUNDING.multiply(number, 100 ** percents)
    if scale:
        number = number.scaleb(-3 * scale, context=_ROUNDING)
    return number.quantize(_decimal_places(decimals), rounding=ROUND_HALF_UP, context=_ROUNDING)


# The context of `_rounded`: even 1e308 keeps its integer part. One context passed to each operation, not a `localcontext` per
# cell (a third of the time a formatted cell took), and the same whatever context the caller's thread has set. Its flags are
# never read, so cells formatted in several threads at once do not depend on one another.
_ROUNDING = Context(prec=400)


@functools.lru_cache(maxsize=256)
def _decimal_places(decimals: int) -> Decimal:
    """The exponent `_rounded` quantizes to (`1E-2` for two decimal places)."""
    return Decimal(1).scaleb(-decimals, context=_ROUNDING)


def _fill_decimals(template: str, literals: list[str], digits: str) -> str:
    """Put the decimal digits into the decimal-part format (`0`/`#`/`?` places and literals) from the left. A `?` without a digit is
    a space and a `#` without one is nothing; scaling commas are not shown here."""
    pieces, remaining = iter(literals), iter(digits)
    filled = []
    for char in template:
        if char in "0#?":
            filled.append(next(remaining, " " if char == "?" else ""))
        elif char == "\x00":
            filled.append(next(pieces, ""))
        elif char != ",":
            filled.append(char)
    return "".join(filled)


def _fill_digits(template: str, literals: list[str], integer: str) -> str:
    """Fill the digits of the integer into the integer-part format (`0`/`#`/`?` places and literals) from the right. Leftover digits
    are put at the very front (same as Excel)."""
    pieces = iter(literals)
    tokens = [(char in "0#?", next(pieces, "") if char == "\x00" else char) for char in template]
    remaining = integer.lstrip("0")

    filled = []
    for is_digit, text in reversed(tokens):
        if not is_digit:
            filled.append(text)
        elif remaining:
            filled.append(remaining[-1])
            remaining = remaining[:-1]
        elif text != "#":
            filled.append("0" if text == "0" else " ")
    return remaining + "".join(reversed(filled))


def _format_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() and abs(value) < 1e15 else format(value, ".15g")
    if isinstance(value, (datetime, time)):
        value = _whole_seconds(value)
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time(0) else value.isoformat(sep=" ")
    if isinstance(value, (date, time)):
        return value.isoformat()
    return str(value).strip()


def _whole_seconds(value: datetime | time) -> datetime | time:
    """Round below the second. A time converted from a serial number keeps floating-point error and fractional seconds, and came
    out as `00:01:43.680000` (Excel shows `01:44`). A time wraps to 0 o'clock when it passes the day (same as Excel's time
    formats). Known accepted gap: fractional-second formats (`ss.0`) are also shown only down to the second
    (Pinned by: test_spreadsheet.py::TestTimeDisplay)."""
    if value.microsecond < 500_000:
        return value.replace(microsecond=0)
    if isinstance(value, time):
        return (datetime.combine(date.min, value.replace(microsecond=0)) + timedelta(seconds=1)).time()
    try:
        return value.replace(microsecond=0) + timedelta(seconds=1)
    except OverflowError:
        return value.replace(microsecond=0)
