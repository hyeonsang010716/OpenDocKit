"""The two fonts of signs every PDF reader has, Symbol and ZapfDingbats, in a PDF that says nothing of their codes."""

import re

from pdfminer import encodingdb
from pdfminer.fontmetrics import FONT_METRICS
from pdfminer.pdffont import PDFType1Font
from pdfminer.pdftypes import resolve1
from pdfminer.psparser import PSLiteral

from opendockit.extractors._symbol_font import SYMBOL, ZAPF_DINGBATS, ZAPF_DINGBATS_NAMED


# The euro sign was given to A0 of Symbol later
_SYMBOL = {**SYMBOL, 0xA0: "\u20ac"}
# A font's name, without the prefix of a subset and what follows a comma or a hyphen, in small letters
_FONTS = {"symbol": _SYMBOL, "symbolmt": _SYMBOL, "zapfdingbats": ZAPF_DINGBATS, "itczapfdingbats": ZAPF_DINGBATS, "zapfdingbatsitc": ZAPF_DINGBATS}
# The signs of Symbol that begin an item of a list, and the characters a list is written with
_ITEM_SIGNS = {"\u2212": "-", "\u2217": "*"}
# The characters pdfminer's widths of Symbol name otherwise than `SYMBOL` does, and what it names them (from F8E5 on, the private use area)
_NAMED_OTHERWISE = {"\u0394": "\u2206", "\u03a9": "\u2126", "\u03bc": "\xb5", "\u203e": "\uf8e5", "\u23d0": "\uf8e6", "\u23af": "\uf8e7",
                    "\xae": "\uf8e8", "\xa9": "\uf8e9", "\u2122": "\uf8ea", "\u27e8": "\u2329", "\u27e9": "\u232a", "\u23ae": "\uf8f5",
                    **{chr(0x239B + number): chr(code) for number, code in enumerate((*range(0xF8EB, 0xF8EE), *range(0xF8F6, 0xF8F9),
                                                                                    *range(0xF8EE, 0xF8F1), *range(0xF8F9, 0xF8FC),
                                                                                    *range(0xF8F1, 0xF8F4), 0xF8F4, *range(0xF8FC, 0xF8FF)))}}


def _widths() -> dict[str, dict[str | int, float]]:
    """The widths of the two fonts by character. pdfminer has them, but names a sign of ZapfDingbats by the number in the name of its glyph
    (`a20` is the character of number 20), so that each sign was as wide as another or had no width."""
    symbol, dingbats = (dict(FONT_METRICS[name][1]) for name in ("Symbol", "ZapfDingbats"))
    signs = {character: dingbats.get(chr(int(name[1:]))) for name, character in ZAPF_DINGBATS_NAMED.items()}
    signs = {" ": 278, **{character: width for character, width in signs.items() if width is not None}}
    return {"Symbol": {**symbol, **{character: symbol[name] for character, name in _NAMED_OTHERWISE.items() if name in symbol}},
            "ZapfDingbats": {**dingbats, **signs}}


_WIDTHS = _widths()


def read_as_signs(font: PDFType1Font, spec: dict) -> None:
    """Gives a simple font that is Symbol or ZapfDingbats the characters of its own codes, and their widths.

    Every PDF reader has the two fonts, and a PDF that draws with them names the font and no more: the codes are those of the font
    (PDF 32000-1, 9.6.6.1). pdfminer reads them as letters by StandardEncoding: `n \u2265 5` read `n \u2021 5`, `\u2264 9` read `\u00a3 9`,
    `\u03c7\u00b2` read `c\u00b2`, an arrow `fi` and a check mark `4`, and nothing said so. A program that draws with these fonts (reportlab) writes
    each such sign this way (Pinned by: test_pdf_symbol_fonts.py).

    The fonts hold no letters, so an encoding of letters (WinAnsiEncoding) named for one that is not in the file is passed over, as
    pdfium does for a Type 1 font; it draws the letters for a TrueType font, where the one file seen means the pieces of a brace. The names
    a PDF gives to single codes (/Differences) go first, those of ZapfDingbats (`a20`) among them, which pdfminer does not know.
    A font that is in the file is read by the encoding named for it, and by that of its program."""
    name = str(font.basefont)
    table = _table_of(name)
    if table is None:
        return
    if name in _WIDTHS:
        font.widths = _WIDTHS[name]
    encoding = resolve1(spec.get("Encoding"))
    named = _named(encoding.get("Differences")) if isinstance(encoding, dict) else {}
    descriptor = resolve1(spec.get("FontDescriptor"))
    program = isinstance(descriptor, dict) and next((key for key in ("FontFile", "FontFile2", "FontFile3") if key in descriptor), None)
    if program:
        base = encoding.get("BaseEncoding") if isinstance(encoding, dict) else encoding
        if base is not None or encoding is None and (program == "FontFile2" or hasattr(font, "fontfile")):
            font.cid2unicode = {**font.cid2unicode, **named} if named else font.cid2unicode
            return
    font.cid2unicode = {**table, **named}


def _table_of(name: str) -> dict[int, str] | None:
    return _FONTS.get(re.split(r"[,-]", re.sub(r"^[A-Z]{6}\+", "", name), maxsplit=1)[0].replace(" ", "").casefold())


def as_drawn(value: str, fontnames: set[str]) -> str:
    """The value of a field as its appearance shows it: a field drawn in ZapfDingbats alone is ticked with the value `4`, and the page
    shows a check mark (Pinned by: test_pdf_symbol_fonts.py::TestAFieldTickedWithALetter)."""
    if not fontnames or any(_table_of(name) is not ZAPF_DINGBATS for name in fontnames):
        return value
    return "".join(ZAPF_DINGBATS.get(ord(letter), letter) for letter in value)


def with_a_mark_of_a_list(text: str, chars: list[dict]) -> str:
    """The text of a line whose first sign is the minus or the asterisk of Symbol, alone or before a space, written with the character
    a list has: Word sets the dash of a list in Symbol, and with U+2212 none of the items was one
    (Pinned by: test_pdf_symbol_fonts.py::TestListsWithTheirMarkInSymbol)."""
    if text[:1] not in _ITEM_SIGNS or text[1:2].strip():
        return text
    first = next((char for char in chars if char["text"].strip()), None)
    if first is None or first["text"] != text[0] or _table_of(str(first.get("fontname"))) is not _SYMBOL:
        return text
    return _ITEM_SIGNS[text[0]] + text[1:]


def _named(differences: object) -> dict[int, str]:
    """The characters of the codes that /Differences names; a name that says no character leaves its code as it is, and
    `.notdef` says that nothing is drawn."""
    found: dict[int, str] = {}
    code = 0
    differences = resolve1(differences)
    for item in differences if isinstance(differences, list) else ():
        item = resolve1(item)
        if isinstance(item, int):
            code = item
        elif isinstance(item, PSLiteral):
            try:
                found[code] = " " if item.name == ".notdef" else ZAPF_DINGBATS_NAMED.get(item.name) or encodingdb.name2unicode(item.name)
            except (KeyError, ValueError):  # ValueError: a name that only looks like a code ('uarrow', 'u110000')
                pass
            code += 1
    return found
