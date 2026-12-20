"""A DOCX or PPTX that LibreOffice wrote from a .doc or .ppt (`legacy`): what its readers leave out that they keep otherwise.

A date or time field that updates itself holds, in such a package, the moment of the conversion. LibreOffice computes it from
the clock when it loads the file: a .ppt stores no value for it (the character `*` stands in its place), and of a .doc it
does not keep the result Word stored. The same file then gave another text on every run (POI's `datetime.ppt`: thirteen
dates and times of the minute it was converted; `Bug60942.doc`: '12/12/97' read as the day of the conversion). Those fields
are left out (docs/decisions/legacy-office.md). A field that does not update itself keeps its text: LibreOffice writes a
locked Word field with `w:fldLock`, and a fixed date of a .ppt as plain text.

The footer, header and date areas of a page of a .ppt come back as text boxes that say `<footer>`, `<header>` and
`<date/time>`, what Impress shows in an empty area. They are left out too (`SLIDE_PLACEHOLDER_WORDS`, `NOTES_PLACEHOLDER_WORDS`).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
import re


# Whether the package being read is one LibreOffice wrote from a .doc or .ppt (`read_as_converted`)
_CONVERTED: ContextVar[bool] = ContextVar("converted_by_libreoffice", default=False)
# The Word fields whose value is the time they are updated at: DATE and TIME, whatever their switches (`\@ "dd/MM/yy"`)
_CLOCK_INSTRUCTION = re.compile(r"\s*(?:DATE|TIME)(?![^\s\\])", re.IGNORECASE)
_ON = frozenset(("1", "true", "on"))
# What the boxes say that LibreOffice writes for the areas of a page of a .ppt (`pptx._drop_placeholder_words`). `<footer>` and
# `<header>` are tags of HTML as well, which a slide may show; `<date/time>` is no tag, and stands on every page LibreOffice
# writes the others on. A slide has no header area: `<header>` came back on notes pages only
DATE_PLACEHOLDER = "<date/time>"
SLIDE_PLACEHOLDER_WORDS = frozenset((DATE_PLACEHOLDER, "<footer>"))
NOTES_PLACEHOLDER_WORDS = SLIDE_PLACEHOLDER_WORDS | {"<header>"}


@contextmanager
def read_as_converted() -> Iterator[None]:
    """Within it, the DOCX and PPTX readers read a package that LibreOffice converted from a .doc or .ppt."""
    token = _CONVERTED.set(True)
    try:
        yield
    finally:
        _CONVERTED.reset(token)


def drops_clock_fields() -> bool:
    """Whether the fields that hold the time of the conversion are left out of what is being read."""
    return _CONVERTED.get()


def is_clock_field(instruction: str, lock: str | None) -> bool:
    """A Word field (its instruction, its `w:fldLock`) whose result LibreOffice computed from the clock."""
    return (lock or "").strip().lower() not in _ON and _CLOCK_INSTRUCTION.match(instruction) is not None


def is_clock_text_field(kind: str | None) -> bool:
    """A field of a DrawingML paragraph (`a:fld`, its `type`) that shows the date or time it is displayed at."""
    return (kind or "").startswith("datetime")
