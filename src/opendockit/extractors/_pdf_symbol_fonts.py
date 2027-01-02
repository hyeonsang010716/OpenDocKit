"""The two fonts of signs every PDF reader has, Symbol and ZapfDingbats, in a PDF that says nothing of their codes."""

import re

from pdfminer import encodingdb
from pdfminer.pdffont import PDFType1Font
from pdfminer.pdftypes import resolve1
from pdfminer.psparser import PSLiteral

from opendockit.extractors._symbol_font import SYMBOL, ZAPF_DINGBATS, ZAPF_DINGBATS_NAMED


# The font's name (without the prefix of a subset and what follows a comma or a hyphen, in small letters) and its codes. The euro
# sign was given to A0 of Symbol later.
_SYMBOL = {**SYMBOL, 0xA0: "\u20ac"}
_FONTS = {"symbol": _SYMBOL, "symbolmt": _SYMBOL, "zapfdingbats": ZAPF_DINGBATS, "itczapfdingbats": ZAPF_DINGBATS, "zapfdingbatsitc": ZAPF_DINGBATS}


def own_encoding(font: PDFType1Font, spec: dict) -> dict[int, str]:
    """The characters of the codes of a simple font, read by pdfminer, where the font is Symbol or ZapfDingbats and the PDF names no
    encoding for it: the codes are those of the font (PDF 32000-1, 9.6.6.1), which pdfminer reads as letters by StandardEncoding.

    `n \u2265 5` read `n \u2021 5`, `\u2264 9` read `\u00a3 9`, `\u03c7\u00b2` read `c\u00b2`, an arrow `fi` and a check mark `4`, and nothing
    said so. A program that draws with the fonts every reader has (reportlab) writes each such sign this way (Pinned by:
    test_pdf_symbol_fonts.py).

    The names a PDF gives to single codes (/Differences) go first, those of ZapfDingbats (`a20`) among them, which pdfminer does not
    know. A font with an encoding of another name is read by it, and one whose program was read, by that."""
    read, name = font.cid2unicode, font.basefont if isinstance(font.basefont, str) else ""
    table = _FONTS.get(re.split(r"[,-]", re.sub(r"^[A-Z]{6}\+", "", name), maxsplit=1)[0].replace(" ", "").casefold())
    if table is None:
        return read
    encoding = resolve1(spec.get("Encoding"))
    named: dict[int, str] = {}
    if isinstance(encoding, dict):
        named = _named(encoding.get("Differences"))
        if encoding.get("BaseEncoding") is not None:
            return {**read, **named}
    elif encoding is not None or hasattr(font, "fontfile") or _is_drawn_by_its_numbers(spec):
        return read
    return {**table, **named}


def _is_drawn_by_its_numbers(spec: dict) -> bool:
    """Whether the font is a TrueType one with its program: what its codes draw is said by the `cmap` table of that program."""
    descriptor = resolve1(spec.get("FontDescriptor"))
    return isinstance(descriptor, dict) and "FontFile2" in descriptor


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
            except KeyError:
                pass
            code += 1
    return found
