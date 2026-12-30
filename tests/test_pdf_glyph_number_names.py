"""Text of a figure by matplotlib: a Type3 font whose codes are the characters and whose glyphs are named by their numbers."""

import pytest

from opendockit import ConvertOptions, convert
from tests.test_pdf_fonts import _page_pdf


def _text(shown: str, names: dict[str, str], extra: bytes = b"") -> str:
    """`shown` in a Type3 font whose code for each character has the glyph name of `names`."""
    codes = sorted(names, key=ord)
    differences = " ".join(f"{ord(character)} /{names[character]}" for character in codes)
    procedures = " ".join(f"/{name} 5 0 R" for name in dict.fromkeys(names.values()))
    font = (f"<< /Type /Font /Subtype /Type3 /Name /ArialMT /BaseFont /ArialMT /FontBBox [0 -200 1000 900]"
            f" /FontMatrix [0.001 0 0 0.001 0 0] /FirstChar 0 /LastChar 255 /Widths [{'560 ' * 256}]"
            f" /Encoding << /Type /Encoding /Differences [{differences}] >> /CharProcs << {procedures} >>").encode() + extra + b" >>"
    content = b"BT /F1 10 Tf 72 700 Td <" + shown.encode("latin-1").hex().encode() + b"> Tj ET"
    page = _page_pdf(content, {b"F1": font}, {5: b"<< /Length 8 >>\nstream\n560 0 d0\nendstream"})
    return convert(page, "a.pdf", ConvertOptions(page_markers=False)).text


def _numbered(shown: str, first: int = 3) -> dict[str, str]:
    """The names by the number of the glyph: that of the space is `first`, 3 in Arial and 4 in Roboto."""
    return {character: f"uni{ord(character) - 32 + first:08x}" for character in shown}


@pytest.mark.parametrize("first", [3, 4])
@pytest.mark.parametrize("shown", ["TXT 0.25", "Training Steps", "5\u00d7 more"])
def test_the_code_is_the_character(shown, first):
    """The names say '7;7' for 'TXT', and control characters for the digits."""
    assert _text(shown, _numbered(shown, first)) == shown


def test_names_that_may_be_characters_are_read():
    assert _text("abc", {"a": "uni00000058", "b": "uni00000059", "c": "uni0000005a"}).replace("\x00", "") != "abc"
    assert _text("a b", {"a": "X", " ": "uni00000003", "b": "Y"}).replace(" ", "").startswith("X")


def test_a_map_to_unicode_goes_first():
    assert _text("TXT 0", _numbered("TXT 0"), b" /ToUnicode 5 0 R") != "TXT 0"


def test_codes_that_are_no_characters_are_left():
    names = {"\x01": "uni00000003", "\x02": "uni00000037"}

    assert "\x02" not in _text("\x02\x02", names)
