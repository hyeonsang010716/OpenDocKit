"""Equation Editor 3.0 and MathType equations (MTEF) → LaTeX, written as an Office equation is (`_omml`).

An OLE equation object (Equation.3, Equation.DSMT4 …) keeps its equation in the stream "Equation Native": a header of
`cbHdr` bytes, then MTEF ("MathType MTEF v.3 (Equation Editor 3.x)" and "MathType MTEF v.5 (MathType 4.0 and later)",
Design Science; the transcriptions of rtf2latex2e). MTEF is a tree of records: lines (slots), characters, templates
(fractions, roots, scripts, fences, big operators …), piles (lines stacked) and matrices. Versions 3 and 4 put the record
type and its options in one byte; version 5 gives each its own byte and adds definition records (fonts, encodings,
colours, preferences) that are skipped.

The LaTeX follows the notation of Office equations so that an equation reads the same whatever wrote it: characters
stay Unicode with LaTeX's syntax characters escaped, delimiters are the fence characters themselves, a big operator is its
character with limits (`∑_{i=1}^{n} x`), a function name is a word followed by a space, and text is literal text.

None comes back for anything this reader cannot read (an unknown version, a record it does not know, a stream that ends
early, more records or depth than the bounds): the caller keeps the picture of the equation instead.
"""

from dataclasses import dataclass, field
from io import BytesIO
import struct

from opendockit.extractors._mathml import braced, literal
from opendockit.extractors._ole import OleFile, OleStreams
from opendockit.extractors._omml import _group
from opendockit.extractors._symbol_font import SYMBOL as _SYMBOL


_OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
# Bounds: records read, nesting of structures, characters of the LaTeX written. Real equations are far below them.
_RECORDS_MAX = 20_000
_DEPTH_MAX = 64
_LATEX_MAX = 20_000

# Typefaces of a character (the value of the record less 128)
_TEXT, _FUNCTION = 1, 2
_TEXT_FE = 12
_EXPAND, _MARKER, _SPACE = 22, 23, 24

# Embellishments → (LaTeX command around the character, or text written after it)
_EMBELLISHMENTS = {
    2: ("\\dot", ""), 3: ("\\ddot", ""), 4: ("\\dddot", ""), 5: ("", "'"), 6: ("", "''"),
    8: ("\\tilde", ""), 9: ("\\hat", ""), 10: ("\\not", ""), 11: ("\\vec", ""), 12: ("\\overleftarrow", ""),
    13: ("\\overleftrightarrow", ""), 14: ("\\vec", ""), 15: ("\\overleftarrow", ""), 17: ("\\bar", ""),
    18: ("", "'''"), 19: ("\\overset{\u2322}", ""), 20: ("\\overset{\u2323}", ""), 21: ("\\cancel", ""),
    22: ("\\cancel", ""), 23: ("\\cancel", ""), 24: ("\\ddddot", ""), 25: ("\\underset{.}", ""),
    26: ("\\underset{..}", ""), 27: ("\\underset{...}", ""), 28: ("\\underset{....}", ""), 29: ("\\underline", ""),
    30: ("\\underset{\\sim}", ""), 31: ("\\underset{\u2322}", ""), 32: ("\\underset{\u2323}", ""),
    33: ("\\underrightarrow", ""), 34: ("\\underleftarrow", ""), 35: ("\\underleftrightarrow", ""),
}

# Characters that write nothing: MTCode's spaces and the marks of empty slots
_SILENT = frozenset(range(0xEF00, 0xEF10)) | {0xEB00}

# Typefaces whose characters are in the Symbol font: lower-case Greek, upper-case Greek, symbols
_SYMBOL_TYPEFACES = frozenset((4, 5, 6))


class MtefError(Exception):
    """The MTEF cannot be read."""


@dataclass(slots=True)
class _Line:
    items: list = field(default_factory=list)
    null: bool = False


@dataclass(slots=True)
class _Char:
    typeface: int
    char: str
    embellishments: list[int] = field(default_factory=list)


@dataclass(slots=True)
class _Template:
    selector: int
    variation: int
    parts: list = field(default_factory=list)  # lines, piles, matrices and characters in the order of the record
    v5: bool = False  # selectors and variations are numbered as in MTEF 5


@dataclass(slots=True)
class _Pile:
    lines: list[_Line] = field(default_factory=list)


@dataclass(slots=True)
class _Matrix:
    rows: int
    columns: int
    cells: list[_Line] = field(default_factory=list)


# Characters of LaTeX one document may take from its equation objects: past them an equation keeps its preview, as before
# it was read. Objects naming one large equation again and again wrote it every time (30 million characters from 39 KB)
DOCUMENT_LATEX_MAX = 1_000_000


def charged(budget: dict, latex: str | None) -> str | None:
    """`latex` when the document's budget of equation text (`budget["left"]`, set on first use) still holds it, else None."""
    if not latex:
        return None
    left = budget.setdefault("left", DOCUMENT_LATEX_MAX)
    if len(latex) > left:
        return None
    budget["left"] = left - len(latex)
    return latex


def is_equation(prog_id: str | None) -> bool:
    """Whether an OLE object's ProgID is an equation's: Equation Editor 3.0 (`Equation.3`) and MathType (`Equation.DSMT4` …)."""
    return bool(prog_id) and prog_id.strip().lower().startswith("equation.")


def ole_equation_latex(container: bytes) -> str | None:
    """The LaTeX of an OLE equation object from the bytes of its compound file (an `oleObject.bin` of DOCX or PPTX, the
    storage of a .ppt), or None when it holds no "Equation Native" stream that can be read."""
    if not container.startswith(_OLE_SIGNATURE):
        return None
    try:
        with OleFile(BytesIO(container)) as ole:
            streams = OleStreams(ole, len(container))
            if not streams.exists("Equation Native"):
                return None
            return equation_native_latex(streams.read("Equation Native"))
    except (OSError, ValueError, OverflowError, struct.error, IndexError):  # olefile: OverflowError for a huge sector shift
        return None


def equation_native_latex(stream: bytes) -> str | None:
    """The LaTeX of an "Equation Native" stream (its header of `cbHdr` bytes, then MTEF), or None."""
    if len(stream) < 2:
        return None
    header = struct.unpack_from("<H", stream, 0)[0]
    return mtef_latex(stream[header:]) if 0 < header < len(stream) else None


def mtef_latex(data: bytes) -> str | None:
    """The LaTeX of an MTEF equation, or None when it cannot be read."""
    try:
        root = _Reader(data).equation()
        latex = " ".join(_write(root, 0).split())
    except (MtefError, IndexError, ValueError, struct.error, RecursionError):  # ValueError: a name with no end
        return None
    return latex if latex and len(latex) <= _LATEX_MAX else None


class _Reader:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._at = 0
        self._records = 0
        if not data:
            raise MtefError
        self.version = data[0]
        # MTEF 2 (MathType 3, Equation Editor 1) has the records of MTEF 3 with characters of 8 bits in the font's own
        # encoding: the Symbol font for Greek and symbols, the platform's code page for the rest
        self._code_page = "mac_roman" if self.version == 2 and len(data) > 1 and data[1] == 0 else "cp1252"
        self._symbol_fonts: set[int] = set()
        if self.version in (2, 3, 4):
            self._at = 5
        elif self.version == 5:
            end = data.index(0, 5)  # the application key, ended by a zero byte
            self._at = end + 2  # and the equation options
        else:
            raise MtefError

    def _byte(self) -> int:
        value = self._data[self._at]
        self._at += 1
        return value

    def _word(self) -> int:
        value = struct.unpack_from("<H", self._data, self._at)[0]
        self._at += 2
        return value

    def _unsigned(self) -> int:
        value = self._byte()
        return self._word() if value == 255 else value

    def _tag(self) -> tuple[int, int]:
        """(record type, options) of the next record."""
        self._records += 1
        if self._records > _RECORDS_MAX:
            raise MtefError
        if self.version == 5:
            kind = self._byte()
            options = self._byte() if kind in (1, 2, 3, 4, 5, 6, 16, 18) else 0  # END and most definition records have none
            return kind, options
        tag = self._byte()
        return tag & 0x0F, tag >> 4

    def _nudge(self, options: int, kind: int) -> None:
        if options & 0x08 and kind in (1, 2, 3, 4, 5, 6):
            dx, dy = self._byte(), self._byte()
            if dx == 128 and dy == 128:
                self._at += 4

    def equation(self):
        """The first line or pile of the equation, after the records that come before it."""
        while True:
            kind, options = self._tag()
            if kind in (1, 4):
                return self._structure(kind, options, 0)
            if kind == 0:
                raise MtefError
            self._skip(kind, options)

    def _skip(self, kind: int, options: int) -> None:
        """A record that is not part of the structure: sizes, fonts, rulers, colours, definitions."""
        if kind == 7:
            self._ruler()
        elif kind == 8:
            if self.version == 5:
                self._unsigned()
                self._byte()
            else:
                typeface = self._byte()
                self._byte()
                end = self._data.index(0, self._at)
                if self._data[self._at:end].lower() == b"symbol":
                    self._symbol_fonts.add(-typeface)
                self._at = end + 1
        elif kind == 9:
            first = self._byte()
            self._at += 2 if first == 101 else 3 if first == 100 else 1
        elif 10 <= kind <= 14:
            pass
        elif self.version == 5 and kind == 15:
            self._unsigned()
        elif self.version == 5 and kind == 16:
            self._at += 8 if options & 0x01 else 6
            if options & 0x04:
                self._at = self._data.index(0, self._at) + 1
        elif self.version == 5 and kind == 17:
            self._unsigned()
            self._at = self._data.index(0, self._at) + 1
        elif self.version == 5 and kind == 18:
            self._preferences()
        elif self.version == 5 and kind == 19:
            self._at = self._data.index(0, self._at) + 1
        elif self.version == 5 and kind >= 100:
            # A record of a later version: its length, then that many bytes. The length is read before it is added: in
            # `self._at += self._unsigned()` the position was taken before the length moved it, so the skip landed short and
            # the whole equation was lost (Pinned by: test_mtef.py::TestRecordsThatAreNotTheEquation)
            length = self._unsigned()
            self._at += length
        else:
            raise MtefError
        if self._at > len(self._data):
            raise MtefError

    def _ruler(self) -> None:
        stops = self._byte()
        self._at += 3 * stops

    def _preferences(self) -> None:
        """EQN_PREFS: two arrays of dimensions (a count, then nibbles ended by 0xF per dimension) and the styles."""
        for _ in range(2):
            count = self._byte()
            nibbles, ended = 0, 0
            while ended < count:
                byte = self._byte()
                for nibble in (byte >> 4, byte & 0x0F):
                    nibbles += 1
                    if nibbles > 1 and nibble == 0x0F:
                        ended += 1
                        nibbles = 0
                        if ended == count:
                            break
        for _ in range(self._byte()):
            if self._unsigned():
                self._byte()

    def _list(self, depth: int) -> list:
        """The records of an object list, up to its END record."""
        if depth > _DEPTH_MAX:
            raise MtefError
        items: list = []
        while True:
            kind, options = self._tag()
            if kind == 0:
                return items
            if kind in (1, 2, 3, 4, 5):
                items.append(self._structure(kind, options, depth))
            elif kind == 6:
                raise MtefError  # an embellishment outside a character's list
            else:
                self._skip(kind, options)

    def _structure(self, kind: int, options: int, depth: int):
        self._nudge(options, kind)
        if kind == 1:
            if options & 0x04:
                self._at += 2
            if options & 0x02:
                self._tag()
                self._ruler()
            if options & 0x01:
                return _Line(null=True)
            return _Line(self._list(depth + 1))
        if kind == 2:
            return self._char(options, depth)
        if kind == 3:
            selector = self._byte()
            variation = self._byte()
            if self.version == 5 and variation & 0x80:
                variation = (variation & 0x7F) | self._byte() << 8
            self._byte()  # template options
            return _Template(selector, variation, self._list(depth + 1), self.version == 5)
        if kind == 4:
            self._at += 2  # alignments
            if options & 0x02:
                self._tag()
                self._ruler()
            return _Pile([item for item in self._list(depth + 1) if isinstance(item, _Line)])
        self._at += 3  # alignments
        rows, columns = self._byte(), self._byte()
        self._at += (2 * (rows + 1) + 7) // 8 + (2 * (columns + 1) + 7) // 8
        return _Matrix(rows, columns, [item for item in self._list(depth + 1) if isinstance(item, _Line)])

    def _char(self, options: int, depth: int) -> _Char:
        if self.version == 5:
            typeface = self._unsigned() - 128
            code = None if options & 0x20 else self._word()
            if options & 0x04:
                position = self._byte()
            elif options & 0x10:
                position = self._word()
            else:
                position = None
            value = code if code is not None else position
            embellished = options & 0x01
        elif self.version == 2:
            typeface = self._byte() - 128
            byte = self._byte()
            symbolic = typeface in _SYMBOL_TYPEFACES or typeface in self._symbol_fonts
            text = _SYMBOL.get(byte, "") if symbolic else bytes((byte,)).decode(self._code_page, "replace")
            value = ord(text) if text else byte
            embellished = options & 0x02
        else:
            typeface = self._byte() - 128
            value = self._word()
            embellished = options & 0x02
        if value is None or 0xD800 <= value <= 0xDFFF:
            raise MtefError
        char = _Char(typeface, chr(value))
        if embellished:
            while True:
                kind, embell_options = self._tag()
                if kind == 0:
                    break
                if kind != 6:
                    raise MtefError
                self._nudge(embell_options, kind)
                char.embellishments.append(self._byte())
                if self.version in (3, 4) and self._tag()[0] != 0:
                    # Equation Editor 3.0 ends each embellishment with an END of its own, then the list with another
                    # (MTEF 2 and 5 end only the list)
                    raise MtefError
        return char


def _write(node, depth: int) -> str:
    if depth > _DEPTH_MAX:
        raise MtefError
    if isinstance(node, _Line):
        return _write_line(node.items, depth + 1)
    if isinstance(node, _Pile):
        return " \\\\ ".join(_write(line, depth + 1) for line in node.lines)
    if isinstance(node, _Matrix):
        cells = [_write(cell, depth + 1) for cell in node.cells]
        columns = max(node.columns, 1)
        rows = [" & ".join(cells[start:start + columns]) for start in range(0, len(cells), columns)]
        return "\\begin{matrix}" + " \\\\ ".join(rows) + "\\end{matrix}"
    if isinstance(node, _Template):
        return _write_template(node, depth + 1)
    return _write_char(node)


def _write_line(items: list, depth: int) -> str:
    """The items of a line: runs of text characters as `\\text{…}`, runs of function letters as a word followed by a space,
    the rest one after another."""
    pieces: list[str] = []
    index = 0
    while index < len(items):
        item = items[index]
        if isinstance(item, _Char) and item.typeface in (_TEXT, _TEXT_FE) and not item.embellishments:
            run = ""
            while index < len(items) and isinstance(items[index], _Char) and items[index].typeface in (_TEXT, _TEXT_FE) \
                    and not items[index].embellishments:
                run += items[index].char
                index += 1
            # text as an Office equation writes it (`_omml`): literal, its spaces kept
            pieces.append("".join(_MORE_ESCAPES.get(char, char) for char in literal(run)))
            continue
        if isinstance(item, _Char) and item.typeface == _FUNCTION and item.char.isalpha():
            word = ""
            while index < len(items) and isinstance(items[index], _Char) and items[index].typeface == _FUNCTION \
                    and items[index].char.isalpha() and not items[index].embellishments:
                word += items[index].char
                index += 1
            # set apart from a letter, digit or closing bracket before it, as `_omml` sets a function apart (`a_n cos x`)
            before = " " if pieces and pieces[-1][-1:] and (pieces[-1][-1].isalnum() or pieces[-1][-1] in ")]}") else ""
            pieces.append(before + word + " ")
            if not word:
                pieces.append(_write_char(item))
                index += 1
            continue
        pieces.append(_write(item, depth))
        index += 1
    return "".join(pieces)


def _write_char(char: _Char) -> str:
    if char.typeface == _SPACE or ord(char.char) in _SILENT:
        # MathType's spaces are one space: dropped, `for 2<->2 P` read `for2<->2P`
        return " "
    if char.typeface == _MARKER or 0xE000 <= ord(char.char) <= 0xF8FF:
        # markers, and glyphs of MathType's own fonts (the expanding bars of a fence are U+EC07 and U+EC08): a fence or
        # an operator then takes the symbol its template names
        return ""
    text = _fence(char.char)
    for embellishment in char.embellishments:
        command, after = _EMBELLISHMENTS.get(embellishment, ("", ""))
        if embellishment == 7:
            text = "\u2035" + text  # a backwards prime stands before its character
        else:
            text = f"{command}{{{text}}}" if command else text + after
    return text


# Angle brackets written as the angle bracket of mathematics, as Office equations and LibreOffice write them
_ANGLES = str.maketrans({"\u2329": "\u27e8", "\u232a": "\u27e9", "\u3008": "\u27e8", "\u3009": "\u27e9"})


# Characters LaTeX reads as syntax beyond `_omml._literal`'s: `&` splits a matrix row, `~` is a space (in equations it
# stands for "similar to", U+223C), `_` and `^` start scripts
_MORE_ESCAPES = {"&": "\\&", "~": "\u223c", "_": "\\_", "^": "\\^{}"}


def _fence(char: str) -> str:
    return {"{": "\\{", "}": "\\}"}.get(char) or _MORE_ESCAPES.get(char) or literal(char.translate(_ANGLES))


def _slots(template: _Template, depth: int) -> tuple[list[str], list[str]]:
    """The LaTeX of the slots of a template in their order (an empty slot is ""), and its characters."""
    slots = [_write(part, depth) for part in template.parts if not isinstance(part, _Char)]
    chars = [_write_char(part) for part in template.parts if isinstance(part, _Char)]
    return slots, [char for char in chars if char]


def _slot(slots: list[str], index: int) -> str:
    return slots[index].strip() if index < len(slots) else ""


def _write_template(template: _Template, depth: int) -> str:
    slots, chars = _slots(template, depth)
    kind = (_V5_KINDS if _is_v5(template) else _V3_KINDS).get(template.selector)
    main = _slot(slots, 0)
    if kind is None:
        return " ".join(slot for slot in slots if slot)
    name = kind[0]
    if name == "fence":
        left, right = _fence_sides(template, kind, chars)
        return f"{left}{main}{right}"
    if name == "root":
        index = _slot(slots, 1)
        return f"\\sqrt[{_optional(index)}]{{{main}}}" if index else f"\\sqrt{{{main}}}"
    if name == "fraction":
        if kind[1] == "slash" or (_is_v5(template) and template.variation & 0x02):
            return f"{_group(main)}/{_group(_slot(slots, 1))}"
        return f"\\frac{{{main}}}{{{_slot(slots, 1)}}}"
    if name in ("scripts", "prescripts"):
        sub, sup = _slot(slots, 0), _slot(slots, 1)
        marks = (f"_{braced(sub)}" if sub else "") + (f"^{braced(sup)}" if sup else "")
        before = name == "prescripts" or (_is_v5(template) and template.variation & 0x01)
        return f"{{}}{marks}" if before else marks
    if name == "bar":
        command = "\\underline" if kind[1] == "under" else "\\overline"
        double = template.variation & 0x01 if _is_v5(template) else template.variation == 1
        text = f"{command}{{{main}}}"
        return f"{command}{{{text}}}" if double else text
    if name == "bigop":
        # the operator is the template's character, or a line of its own (a big operator made of any symbol, which
        # writers also use to set a word under a letter), or the symbol the template names
        operator = _slot(slots, 3) or (chars[-1] if chars else kind[1])
        # the slots come as main, lower, upper (the specification lists upper first; every equation measured has the lower
        # limit second)
        lower, upper = _slot(slots, 1), _slot(slots, 2)
        limits = (f"_{braced(lower)}" if lower else "") + (f"^{braced(upper)}" if upper else "")
        return f"{operator}{limits} {main}"
    if name == "limit":
        lower, upper = _slot(slots, 1), _slot(slots, 2)
        return main + (f"_{braced(lower)}" if lower else "") + (f"^{braced(upper)}" if upper else "")
    if name == "hbrace":
        small = _slot(slots, 1)
        top = kind[1] == "over" if not _is_v5(template) else template.variation & 0x01
        if top:
            return f"\\overbrace{{{main}}}" + (f"^{braced(small)}" if small else "")
        return f"\\underbrace{{{main}}}" + (f"_{braced(small)}" if small else "")
    if name == "arrow":
        command = kind[1] if not _is_v5(template) else _v5_arrow(template.variation)
        filled = [slot for slot in (_slot(slots, 0), _slot(slots, 1)) if slot]
        if not _is_v5(template) and template.variation == 1:
            return f"\\{command}[{_optional(main)}]{{}}"
        if _is_v5(template):
            top = _slot(slots, 0) if template.variation & 0x04 else ""
            bottom = _slot(slots, 1 if template.variation & 0x04 else 0) if template.variation & 0x08 else ""
            return f"\\{command}[{_optional(bottom)}]{{{top}}}" if bottom else f"\\{command}{{{top}}}"
        if len(filled) == 2:
            return f"\\{command}[{_optional(filled[1])}]{{{filled[0]}}}"
        return f"\\{command}{{{filled[0] if filled else ''}}}"
    if name == "over":
        if _is_v5(template):
            command = _v5_vector(template.variation)
        elif template.selector in (46, 47):  # Equation Editor 3.0: 0 points left, 1 right, 2 both ways
            side = "under" if template.selector == 46 else "over"
            command = f"\\{side}" + {0: "leftarrow", 2: "leftrightarrow"}.get(template.variation, "rightarrow")
        else:
            command = kind[1]
        return f"{command}{{{main}}}"
    if name == "division":
        quotient = _slot(slots, 1)
        return (f"{quotient} " if quotient else "") + f"\\overline{{){main}}}"
    if name == "dirac":
        left, right = _slot(slots, 0), _slot(slots, 1)
        return "\u27e8" + left + ("|" if left and right else "") + right + "\u27e9"
    return f"{kind[1]}{{{main}}}" if kind[1] else main


def _is_v5(template: _Template) -> bool:
    return template.v5


def _fence_sides(template: _Template, kind: tuple, chars: list[str]) -> tuple[str, str]:
    """The left and right fence of a fence template: its own characters, the side it has from its variation."""
    if _is_v5(template):
        if template.selector == 9:  # an interval: both sides are given by the characters
            return (chars[0] if chars else "", chars[1] if len(chars) > 1 else "")
        has_left, has_right = bool(template.variation & 0x01), bool(template.variation & 0x02)
    else:
        has_left, has_right = template.variation in (0, 1), template.variation in (0, 2)
    default_left, default_right = kind[1]
    left = (chars[0] if chars else default_left) if has_left else ""
    right = (chars[-1] if chars and (len(chars) > 1 or not has_left) else default_right) if has_right else ""
    return left, right


def _v5_arrow(variation: int) -> str:
    if variation & 0x02:  # harpoons
        return "xrightleftharpoons"
    if variation & 0x01:  # a pair of arrows
        return "xrightleftarrows"
    if variation & 0x10 and variation & 0x20:
        return "xleftrightarrow"
    return "xleftarrow" if variation & 0x10 else "xrightarrow"


def _optional(text: str) -> str:
    """An optional argument in braces when it holds a bracket, which would end it."""
    return f"{{{text}}}" if "]" in text or "[" in text else text


def _v5_vector(variation: int) -> str:
    under = "under" if variation & 0x04 else "over"
    if variation & 0x01 and variation & 0x02:
        return f"\\{under}leftrightarrow"
    return f"\\{under}leftarrow" if variation & 0x01 else f"\\{under}rightarrow"


_FENCES = {0: ("\u27e8", "\u27e9"), 1: ("(", ")"), 2: ("\\{", "\\}"), 3: ("[", "]"), 4: ("|", "|"), 5: ("\u2016", "\u2016"),
           6: ("\u230a", "\u230b"), 7: ("\u2308", "\u2309"), 8: ("\u27e6", "\u27e7")}

# Equation Editor 3.0 (MTEF 3 and 4): selector → (kind, detail)
_V3_KINDS = {
    **{selector: ("fence", sides) for selector, sides in _FENCES.items() if selector < 8},
    8: ("fence", ("\\{", "\\{")), 9: ("fence", ("\\}", "\\}")), 10: ("fence", ("\\}", "\\{")), 11: ("fence", ("\\{", ")")),
    12: ("fence", ("(", "\\}")),
    13: ("root", ""), 14: ("fraction", ""), 15: ("scripts", ""), 16: ("bar", "under"), 17: ("bar", "over"),
    18: ("arrow", "xleftarrow"), 19: ("arrow", "xrightarrow"), 20: ("arrow", "xleftrightarrow"),
    21: ("bigop", "\u222b"), 22: ("bigop", "\u222c"), 23: ("bigop", "\u222d"), 24: ("bigop", "\u222b"),
    25: ("bigop", "\u222c"), 26: ("bigop", "\u222d"), 27: ("hbrace", "over"), 28: ("hbrace", "under"),
    29: ("bigop", "\u2211"), 30: ("bigop", "\u2211"), 31: ("bigop", "\u220f"), 32: ("bigop", "\u220f"),
    33: ("bigop", "\u2210"), 34: ("bigop", "\u2210"), 35: ("bigop", "\u22c3"), 36: ("bigop", "\u22c3"),
    37: ("bigop", "\u22c2"), 38: ("bigop", "\u22c2"), 39: ("limit", ""), 40: ("division", ""),
    41: ("fraction", "slash"), 42: ("bigop", "\u222b"), 43: ("bigop", "\u2211"), 44: ("prescripts", ""),
    45: ("dirac", ""), 46: ("over", "\\underrightarrow"), 47: ("over", "\\overrightarrow"),
    48: ("over", "\\overset{\u2322}"),
}

# MathType 4 and later (MTEF 5): selector → (kind, detail)
_V5_KINDS = {
    **{selector: ("fence", sides) for selector, sides in _FENCES.items()},
    9: ("fence", ("", "")), 10: ("root", ""), 11: ("fraction", ""), 12: ("bar", "under"), 13: ("bar", "over"),
    14: ("arrow", ""), 15: ("bigop", "\u222b"), 16: ("bigop", "\u2211"), 17: ("bigop", "\u220f"),
    18: ("bigop", "\u2210"), 19: ("bigop", "\u22c3"), 20: ("bigop", "\u22c2"), 21: ("bigop", "\u222b"),
    22: ("bigop", "\u2211"), 23: ("limit", ""), 24: ("hbrace", ""), 25: ("hbrace", ""), 26: ("division", ""),
    27: ("scripts", ""), 28: ("scripts", ""), 29: ("scripts", ""), 30: ("dirac", ""), 31: ("over", ""),
    32: ("other", "\\widetilde"), 33: ("other", "\\widehat"), 34: ("other", "\\overset{\u2322}"), 35: ("other", ""),
    36: ("other", "\\cancel"), 37: ("other", "\\boxed"),
}
