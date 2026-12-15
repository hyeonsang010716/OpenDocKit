"""Lists shared by DOCX, PPTX, HWP and HWPX: auto-numbering strings (1. 가. ① …) from the same number shapes, the prefix of
a list item, level marks inside a table cell, and the head and bullet level of a Hangul (HWP) paragraph.
"""

from dataclasses import dataclass, field
from decimal import Decimal
import re

from opendockit.extractors._notation import OLE_PLACEHOLDER
from opendockit.extractors._package import decimal_int
from opendockit.models import IMAGE_MARKER


# Upper bound for list indent levels (PowerPoint and Word use 0-8)
# (Pinned by: test_office.py::TestPptx::test_absurd_paragraph_level_does_not_build_a_huge_indent).
MAX_LEVEL = 8
# Largest list start number that is read as written (w:start, w:startOverride, a:buAutoNum startAt): what a signed 32-bit integer
# holds, ten digits. A longer one is not a number anybody set and reads as the default (`start_number`).
MAX_START_NUMBER = 2**31 - 1


def start_number(value: int, default: int = 1) -> int:
    """A list start number read from a file, or `default` when it is outside 0-2,147,483,647 (`MAX_START_NUMBER`).

    A start number of exactly 4,300 digits passed `decimal_int`, and the next item's number (one more digit) could not be written
    with `str()`, so the document was rejected as corrupted (Pinned by: test_office_robustness.py::TestHugeNumbersInOfficeDocuments::
    test_docx_start_number_of_thousands_of_digits_is_the_default). The bound is on the width of the number, not on what the
    applications let a user type (32,767): with that bound a list written to start at 40000 read '1. 2.'
    (Pinned by: same class, test_start_number_past_what_word_lets_a_user_type_is_kept)."""
    return value if 0 <= value <= MAX_START_NUMBER else default


# ---- Hand-typed bullets ------------------------------------------------------------------------------------------

# Bullet symbols other than '- ' / '* ' that make a line joined by a line break (DOCX w:br, PPTX a:br) inside a list item paragraph
# count as an item one level down (DOCX `_DocxRenderer._list_item_lines`, PPTX `pptx._item_lines`).
HAND_TYPED_BULLET = re.compile(r"[·•●○◦▪■□◆◇▶►➢✓]")


# ---- List levels inside table cells ------------------------------------------------------------------------------

def cell_level_mark(level: int) -> str:
    """Level mark of a list line inside a table cell: none for level 1, "└ " for level 2, "└─ " for level 3 …. Shared by HWP, HWPX
    and DOCX (also SmartArt in a cell and PPTX speaker-note quote blocks, where leading spaces are erased).

    Leading spaces of a line in a cell are erased when the table is built (`markdown._clean_cell`), so indentation cannot convey the
    level. Doubling the bullet ("-- ") cannot be used for numbered lists ("가.") and also reads as a long dash, so a box-drawing
    character was chosen: it does not clash with paragraph heads, is widely used in tree notation and is read by LLMs as a sub-item.
    It is one token per level, so it adds little noise to search and embeddings
    (Pinned by: test_hwp.py::TestListLevelsInsideTableCells).
    """
    return f"└{'─' * (level - 1)} " if level > 0 else ""


# ---- Hangul (HWP) paragraph heads --------------------------------------------------------------------------------


# Placeholders for non-text objects (pictures, and OLE objects / videos in HWP/HWPX). A paragraph piece holding only these is not
# text that takes a paragraph head.
_OBJECT_PLACEHOLDERS = re.compile(rf"{IMAGE_MARKER.pattern}|{re.escape(OLE_PLACEHOLDER)}|\[Video\]")


def is_placeholder_only(text: str) -> bool:
    """Is the paragraph piece nothing but object placeholders (HWP, HWPX)? In a numbered/outline paragraph where a picture comes
    before a table or text box, the head was attached to the first piece holding only the picture, so '2.' / '#' was left alone and
    the real text lost its number (Pinned by: test_hwp_heads_and_shapes.py::
    TestHeadOfAParagraphThatStartsWithAPicture)."""
    return not _OBJECT_PLACEHOLDERS.sub("", text).strip()


def paragraph_head(mark: str, level: int, *, in_cell: bool, heading: bool) -> str:
    """Paragraph head text for HWP/HWPX. `mark` is a number ('가.'), a bullet ('-') or nothing (''); `level` is the level, from 0.

    Lower-level numbers in the body take the same `list_item_prefix` form as DOCX/PPTX (`  - 가. `) — with only indentation added,
    `clean_text` erased it and a blank line appeared at every item (Pinned by:
    test_hwp_heads_and_shapes.py::TestLowerLevelNumbers). Inside a cell it is `cell_level_mark`; an outline paragraph that becomes a
    heading gets the number only (a bullet is dropped — the same as a numbered heading in DOCX).
    """
    if not mark:
        return ""
    if heading:
        return "" if mark == "-" else f"{mark} "
    if in_cell:
        return f"{cell_level_mark(level)}{mark} "
    return f"{'  ' * level}- " if mark == "-" else list_item_prefix(mark, level)


# Hangul (HWP) paragraph left margins (HWPUNIT, the HWP binary value) that are equal within this much are the same level.
_MARGIN_TOLERANCE = 100


@dataclass(slots=True)
class BulletNesting:
    """Aligns the output level of HWP/HWPX bullet paragraphs by left margin. Hangul reports that make □, ○ and - separate bullet
    definitions, all at level 0, and express the hierarchy by paragraph margin alone became a flat `- ` list, with no telling which
    item something was under.

    Conservatively: one level down only when the level equals that of the immediately preceding unclosed bullet item and the margin
    is larger. With an equal or smaller margin that item is closed (sibling / upper level). A non-bullet paragraph closes only items
    indented more than itself, and with no margin (0) closes them all (the same direction as DOCX `_list_depth` /
    `_close_list_items`). Numbered paragraphs are not touched. Table cells, footnotes and text boxes are counted separately (the
    caller creates a new one. Pinned by: test_hwp_heads_and_shapes.py::TestBulletNestingByMargin).
    """

    _open: list[tuple[int, int, int]] = field(default_factory=list)  # unclosed earlier items: (level, left margin, emitted depth)

    def bullet(self, level: int, margin: int) -> int:
        """Output level of one bullet paragraph."""
        items = self._open
        while items and items[-1][1] >= margin - _MARGIN_TOLERANCE:
            items.pop()
        depth = min(items[-1][2] + 1, 8) if items and items[-1][0] == level else level
        items.append((level, margin, depth))
        return depth

    def other(self, margin: int) -> None:
        """Earlier items closed by a non-bullet paragraph (numbered, heading, body)."""
        if margin <= _MARGIN_TOLERANCE:
            self._open.clear()
        while self._open and self._open[-1][1] > margin + _MARGIN_TOLERANCE:
            self._open.pop()


# ---- Auto-numbering ----------------------------------------------------------------------------------------------

# Hangul (HWP) number shapes. HWP writes the number in this order (bits 5-8 of the paragraph head info attribute), HWPX this name
# (numFormat).
NUMBER_SHAPES = (
    "DIGIT", "CIRCLED_DIGIT", "ROMAN_CAPITAL", "ROMAN_SMALL", "LATIN_CAPITAL", "LATIN_SMALL", "CIRCLED_LATIN_CAPITAL",
    "CIRCLED_LATIN_SMALL", "HANGUL_SYLLABLE", "CIRCLED_HANGUL_SYLLABLE", "HANGUL_JAMO", "CIRCLED_HANGUL_JAMO",
    "HANGUL_PHONETIC", "IDEOGRAPH", "CIRCLED_IDEOGRAPH", "DECAGON_CIRCLE", "DECAGON_CIRCLE_HANJA",
)
# The ten heavenly stems Hangul numbers with in the shapes DECAGON_CIRCLE (갑, 을, 병 …) and DECAGON_CIRCLE_HANJA (甲, 乙, 丙 …).
# What Hangul writes after the tenth is not known; Arabic digits are written there
_STEMS = {"DECAGON_CIRCLE": "갑을병정무기경신임계", "DECAGON_CIRCLE_HANJA": "甲乙丙丁戊己庚辛壬癸"}
_HANGUL = "가나다라마바사아자차카타파하"
# How Hangul (the program) goes on after 하: the same fourteen consonants with the next vowel, 거 너 더 ... 허, then 고, 구, 그 and
# 기, and 가 again after 히, the 84th (Hangul 12.30 writes 15 거, 29 고, 43 구, 57 그, 71 기, 84 히, 85 가; rhwp, hwplib and
# kordoc number the same way). The syllable of a consonant and a vowel is at U+AC00 + (consonant * 21 + vowel) * 28.
_HANGUL_BY_VOWEL = "".join(chr(0xAC00 + ((ord(letter) - 0xAC00) // 588 * 21 + vowel) * 28)
                           for vowel in (0, 4, 8, 13, 18, 20) for letter in _HANGUL)
_JAMO = "ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ"
# Counting numbers (일, 一): digit characters, place characters (십, 백, 천), empty-place character. Numbers after 10 are also written
# as counting words — shapes checked on screen in LibreOffice (십일, 이십, 백일, 백십일, 十一, 二十, 一百, 一百零一, 一百一十一). Korean
# does not write '일' before a place and does not write empty places
# (Pinned by: test_office_round45.py::TestNumbersPastTheTable).
_COUNTING = {"HANGUL_PHONETIC": ("일이삼사오육칠팔구", "십백천", ""), "IDEOGRAPH": ("一二三四五六七八九", "十百千", "零"),
             "LEGAL_SIMPLIFIED": ("壹贰叁肆伍陆柒捌玖", "拾佰仟", "零"), "LEGAL_TRADITIONAL": ("壹貳參肆伍陸柒捌玖", "拾佰仟", "零")}
# Word's lists of letters and of words, as LibreOffice shows them. The Japanese ones start again at their end; past the end of
# another the number is written in digits (Word and LibreOffice go on in different ways)
# (Pinned by: test_office.py::TestDocxNumbering::test_numbers_of_other_scripts).
_KATAKANA = "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲン"
_IROHA = "イロハニホヘトチリヌルヲワカヨタレソツネナラムウヰノオクヤマケフコエテアサキユメミシヱヒモセスン"
_SEQUENCES = {
    "KATAKANA": _KATAKANA, "IROHA": _IROHA, "ZODIAC": "子丑寅卯辰巳午未申酉戌亥",
    "RUSSIAN_SMALL": "абвгдежзиклмнопрстуфхцчшщыэюя", "RUSSIAN_CAPITAL": "АБВГДЕЖЗИКЛМНОПРСТУФХЦЧШЩЫЭЮЯ",
    "ARABIC_ALPHA": "\u0623\u0628\u062a\u062b\u062c\u062d\u062e\u062f\u0630\u0631\u0632\u0633\u0634\u0635\u0636\u0637\u0638\u0639"
                    "\u063a\u0641\u0642\u0643\u0644\u0645\u0646\u0647\u0648\u064a",
    "ARABIC_ABJAD": "\u0627\u0628\u062c\u062f\u0647\u0648\u0632\u062d\u0637\u064a\u0643\u0644\u0645\u0646\u0633\u0639\u0641\u0635"
                    "\u0642\u0631\u0634\u062a\u062b\u062e\u0630\u0636\u0638\u063a",
}
_STARTING_AGAIN = ("KATAKANA", "IROHA")
_NATIVE_KOREAN = (("", "하나", "둘", "셋", "넷", "다섯", "여섯", "일곱", "여덟", "아홉"),
                  ("", "열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔"))
_HEBREW = ("\u05d0\u05d1\u05d2\u05d3\u05d4\u05d5\u05d6\u05d7\u05d8", "\u05d9\u05db\u05dc\u05de\u05e0\u05e1\u05e2\u05e4\u05e6")  # 1-9, 10-90
# Word's koreanDigital writes a digit per place (10 → 일영, same as the LibreOffice screen)
_HANGUL_DIGIT_LETTERS = "영일이삼사오육칠팔구"
# Circled characters only as far as Unicode has them (beyond that, written without the circle). The same for parenthesized digits
# and digits with a full stop (Word-only shapes).
_CIRCLED = {
    "CIRCLED_DIGIT": "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳",
    "PARENTHESIZED_DIGIT": "⑴⑵⑶⑷⑸⑹⑺⑻⑼⑽⑾⑿⒀⒁⒂⒃⒄⒅⒆⒇",
    "DIGIT_FULL_STOP": "⒈⒉⒊⒋⒌⒍⒎⒏⒐⒑⒒⒓⒔⒕⒖⒗⒘⒙⒚⒛",
    "CIRCLED_LATIN_CAPITAL": "ⒶⒷⒸⒹⒺⒻⒼⒽⒾⒿⓀⓁⓂⓃⓄⓅⓆⓇⓈⓉⓊⓋⓌⓍⓎⓏ",
    "CIRCLED_LATIN_SMALL": "ⓐⓑⓒⓓⓔⓕⓖⓗⓘⓙⓚⓛⓜⓝⓞⓟⓠⓡⓢⓣⓤⓥⓦⓧⓨⓩ",
    "CIRCLED_HANGUL_SYLLABLE": "㉮㉯㉰㉱㉲㉳㉴㉵㉶㉷㉸㉹㉺㉻",
    "CIRCLED_HANGUL_JAMO": "㉠㉡㉢㉣㉤㉥㉦㉧㉨㉩㉪㉫㉬㉭",
    "CIRCLED_IDEOGRAPH": "㊀㊁㊂㊃㊄㊅㊆㊇㊈㊉",
}
_UNCIRCLED = {"CIRCLED_DIGIT": "DIGIT", "PARENTHESIZED_DIGIT": "DIGIT", "DIGIT_FULL_STOP": "DIGIT",
              "CIRCLED_LATIN_CAPITAL": "LATIN_CAPITAL", "CIRCLED_LATIN_SMALL": "LATIN_SMALL",
              "CIRCLED_HANGUL_SYLLABLE": "GANADA", "CIRCLED_HANGUL_JAMO": "HANGUL_JAMO",
              "CIRCLED_IDEOGRAPH": "IDEOGRAPH"}
# Word number format (w:numFmt) → Hangul (HWP) number shape name. A format not listed here is written in Arabic digits: words
# (One, First), and those Word and LibreOffice write differently (japaneseLegal). 01., ⑴, ⒈
# and １ are Word-only shapes that Hangul lacks, so they get names of their own (Pinned by: test_office.py::
# TestOfficeReadingOrderAndListMarks::test_zero_padded_parenthesized_full_stop_and_full_width_numbers).
DOCX_NUMBER_SHAPES = {
    "decimal": "DIGIT", "decimalZero": "ZERO_PADDED_DIGIT", "decimalEnclosedParen": "PARENTHESIZED_DIGIT",
    "decimalEnclosedFullstop": "DIGIT_FULL_STOP", "decimalFullWidth": "FULLWIDTH_DIGIT",
    "decimalEnclosedCircle": "CIRCLED_DIGIT", "decimalEnclosedCircleChinese": "CIRCLED_DIGIT",
    "upperRoman": "ROMAN_CAPITAL", "lowerRoman": "ROMAN_SMALL", "upperLetter": "LATIN_CAPITAL",
    "lowerLetter": "LATIN_SMALL", "ganada": "GANADA", "chosung": "HANGUL_JAMO",
    "koreanDigital": "HANGUL_DIGIT", "koreanCounting": "HANGUL_PHONETIC", "ideographDigital": "IDEOGRAPH",
    "chineseCounting": "IDEOGRAPH", "japaneseCounting": "IDEOGRAPH", "ideographEnclosedCircle": "CIRCLED_IDEOGRAPH",
    # 一、二、三 as Word for Chinese numbers (Simplified and Traditional), and the characters of a sum of money (壹贰叁)
    "chineseCountingThousand": "IDEOGRAPH", "taiwaneseCounting": "IDEOGRAPH", "taiwaneseCountingThousand": "IDEOGRAPH",
    "chineseLegalSimplified": "LEGAL_SIMPLIFIED", "ideographLegalTraditional": "LEGAL_TRADITIONAL",
    "ideographTraditional": "DECAGON_CIRCLE_HANJA", "ideographZodiac": "ZODIAC",
    "aiueo": "KATAKANA", "aiueoFullWidth": "KATAKANA", "iroha": "IROHA", "irohaFullWidth": "IROHA",
    "koreanLegal": "HANGUL_NATIVE", "koreanDigital2": "IDEOGRAPH_DIGIT", "ordinal": "ORDINAL",
    "russianLower": "RUSSIAN_SMALL", "russianUpper": "RUSSIAN_CAPITAL", "hebrew1": "HEBREW",
    "arabicAlpha": "ARABIC_ALPHA", "arabicAbjad": "ARABIC_ABJAD",
    "none": "NONE",
}
_FULLWIDTH_DIGITS = str.maketrans("0123456789", "０１２３４５６７８９")
# Numbers below this have far fewer digits than `str()` accepts (`_arabic`)
_SHORT_NUMBER = 10**4000
_ROMAN = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"),
          (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))


def format_number(value: int, shape: str) -> str:
    """Write one number in a number shape (a `NUMBER_SHAPES` name). Unknown shapes and out-of-range values give Arabic digits. "NONE"
    (DOCX numFmt none) is empty text — Word does not write that level's number and shows only the rest of the number text (lvlText)."""
    if shape == "NONE":
        return ""
    if value < 1:
        return str(value)  # no caller counts down, so a number below 1 is never longer than the one read from the file
    if shape in _CIRCLED:
        circled = _CIRCLED[shape]
        return circled[value - 1] if value <= len(circled) else format_number(value, _UNCIRCLED[shape])
    if shape in ("ROMAN_CAPITAL", "ROMAN_SMALL") and value < 4000:
        roman = _roman(value)
        return roman if shape == "ROMAN_CAPITAL" else roman.lower()
    if shape in ("LATIN_CAPITAL", "LATIN_SMALL") and value <= 26 * 3:
        # After A…Z come AA, BB … (both Word and Hangul repeat the same letter). The start number is a file value, so the length is bounded
        letter = chr(ord("A") + (value - 1) % 26) * ((value - 1) // 26 + 1)
        return letter if shape == "LATIN_CAPITAL" else letter.lower()
    if shape in _STEMS and value <= 10:
        return _STEMS[shape][value - 1]
    if shape in ("HANGUL_SYLLABLE", "GANADA", "HANGUL_JAMO"):
        # HANGUL_SYLLABLE is the shape of Hangul, the program (HWP, HWPX); GANADA is 가나다 of Word and LibreOffice, which
        # start again at 가 (Pinned by: test_office_round45.py::TestNumbersPastTheTable).
        letters = {"HANGUL_SYLLABLE": _HANGUL_BY_VOWEL, "GANADA": _HANGUL}.get(shape, _JAMO)
        return letters[(value - 1) % len(letters)]
    if shape in _COUNTING and value < 10_000:
        return _counting_number(value, *_COUNTING[shape])
    if shape in _SEQUENCES or shape in _FURTHER_SHAPES:
        return _further_number(value, shape)
    if shape == "HANGUL_DIGIT":
        return "".join(_HANGUL_DIGIT_LETTERS[int(digit)] for digit in _arabic(value))
    if shape == "ZERO_PADDED_DIGIT":
        return _arabic(value).zfill(2)
    if shape.startswith("ZERO_PADDED_DIGIT_") and shape[18:].isdigit():  # a custom DOCX format of that width (`001`)
        return _arabic(value).zfill(int(shape[18:]))
    if shape == "FULLWIDTH_DIGIT":
        return _arabic(value).translate(_FULLWIDTH_DIGITS)
    return _arabic(value)


_FURTHER_SHAPES = frozenset({"ORDINAL", "IDEOGRAPH_DIGIT", "HANGUL_NATIVE", "HEBREW"})


def _further_number(value: int, shape: str) -> str:
    """A number in one of the shapes only Word has (`_SEQUENCES`, `_FURTHER_SHAPES`), or in digits past its end."""
    if shape in _SEQUENCES:
        letters = _SEQUENCES[shape]
        if shape in _STARTING_AGAIN or value <= len(letters):
            return letters[(value - 1) % len(letters)]
    elif shape == "ORDINAL":
        ending = "th" if value % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(value % 10, "th")
        return _arabic(value) + ending
    elif shape == "IDEOGRAPH_DIGIT":
        return "".join("零一二三四五六七八九"[int(digit)] for digit in _arabic(value))
    elif value < 100:
        tens, ones = divmod(value, 10)
        if shape == "HANGUL_NATIVE":
            return _NATIVE_KOREAN[1][tens] + _NATIVE_KOREAN[0][ones]
        if value in (15, 16):   # 9 + 6 and 9 + 7: 10 + 5 and 10 + 6 would spell the name of God
            return _HEBREW[0][8] + _HEBREW[0][value - 10]
        return (_HEBREW[1][tens - 1] if tens else "") + (_HEBREW[0][ones - 1] if ones else "")
    return _arabic(value)


def _arabic(value: int) -> str:
    """Decimal digits of a number. `str()` refuses an integer of more than 4,300 digits (Python's integer string length limit), and a
    number read from a file with the most digits `decimal_int` accepts gains one when counted on; `Decimal` writes it exactly
    (Pinned by: test_office_robustness.py::TestHugeNumbersInOfficeDocuments::test_number_one_digit_past_the_string_limit_is_written)."""
    return str(value) if -_SHORT_NUMBER < value < _SHORT_NUMBER else str(Decimal(value))


def list_item_prefix(number: str, depth: int) -> str:
    """Head of a numbered list item (DOCX, PPTX): indentation + number. If the number of a lower level (depth > 0) is not of the
    '1.' form, a bullet is added, as in `- a. `.

    `markdown.clean_text` / `join_blocks` recognize only lines starting with `-`, `*` or `1.` as list items, keeping their
    indentation and joining the items. Sub-items like 'a.', '1)', '①', '1.1.' lost their indentation and gained blank lines around
    them, so there was no telling they were sub-items. It is the same form as letter numbers in HTML. The top level keeps the number
    as is — adding a bullet to '제1조' / '가.' paragraphs is noise
    (Pinned by: test_office.py::TestDocxNumbering::test_sub_items_with_numbers_other_than_digit_period_keep_their_level).
    The '1.' form is ASCII digits only, as in CommonMark: full-width '１.' (decimalFullWidth) matched `\\d` and ran into the item
    above (Pinned by: test_office.py::TestDocxNumbering::test_sub_items_with_full_width_digits_take_a_bullet).
    Two spaces per level is the depth; `markdown.clean_text` moves a nested item to the content column of its parent, which
    under a number is wider than two (`markdown._ListNesting`).
    """
    indent = "  " * depth
    return f"{indent}{number} " if depth == 0 or re.fullmatch(r"[0-9]+\.", number) else f"{indent}- {number} "


def _counting_number(value: int, digits: str, units: str, zero: str) -> str:
    """1-9999 as counting words: 'digit + place' from the highest place. If there is an empty-place character (零), one is inserted
    for an empty place between digits. The 1 before a place is never written in Korean, and in Han characters is omitted only at the
    very front of 10-19 (十一, 一百一十一)."""
    parts = []
    gap = False
    for place in range(3, -1, -1):
        digit = value // 10 ** place % 10
        if digit == 0:
            gap = gap or bool(parts)
            continue
        if gap and zero:
            parts.append(zero)
        gap = False
        unit = units[place - 1] if place else ""
        parts.append(unit if digit == 1 and unit and not zero else digits[digit - 1] + unit)
    text = "".join(parts)
    return text[1:] if zero and digits[0] == "一" and 10 <= value < 20 else text   # 十一, but 壹拾壹


def _roman(value: int) -> str:
    parts = []
    for amount, symbol in _ROMAN:
        count, value = divmod(value, amount)
        parts.append(symbol * count)
    return "".join(parts)


# Longest number text (DOCX w:lvlText, HWP/HWPX paragraph head format) that is written as it is: its characters plus its level
# numbers, once the level numbers that can never be written are taken out. The same bound as the chart number formats
# (`_charts._MAX_FORMAT_CHARS`). A longer one is the level's own number and a period, as when DOCX writes no lvlText
# (Pinned by: test_audit_core.py::TestLongNumberText).
_MAX_NUMBER_TEXT = 255
# (U+0000 and one digit: the number text of a `.doc`, where a level is one character and a digit after it is text)
_NUMBER_TOKENS = {"^": re.compile(r"\^(\d+|[Nn:])?"), "%": re.compile(r"%(\d+)"), "\x00": re.compile("\x00([1-9])")}


def _number_pieces(template: str, mark: str) -> tuple[str | int | None, ...] | None:
    """A number text split once into literal text and level numbers (the level index from 0, None for `^N` / `^n`, the level
    itself), or None when it is longer than `_MAX_NUMBER_TEXT`. A level number below 1 — or of more than 4,300 digits, a level that
    does not exist (`decimal_int`), not an error that rejects the document (Pinned by:
    test_audit_core.py::TestHugeLevelNumberInNumberText) — is never written and is left out here.

    `^N` / `^n` (the number of the level itself) is Hangul (HWP) notation only. Read for DOCX too, `%N` made '100%Note %1.' come
    out as '1001ote 1.' (Pinned by: test_audit_core.py::TestLetterAfterAPercentSignInNumberText).

    Hangul also writes level 10 as `^:`, the character after `9` (beside `^10`), and draws nothing for a `^` that names no
    level, as in the head `^  □` of a list whose mark is typed into the number text: they came out as `1.1.1.1.1.1.1.1.1.^:.`
    and `^ □` (Pinned by: test_hwp_heads_and_shapes.py::TestCaretsOfHangulNumberText).

    The text was substituted again for every numbered paragraph, empty ones included (they still count): a 100 KB lvlText of
    level numbers that are empty at that level, on 300 empty numbered paragraphs (a 36 KB file), took 2.3 s. Each list keeps the
    split of its levels (`Numbering._pieces`), so nothing of a document outlives its conversion."""
    pieces: list[str | int | None] = []
    size = 0
    position = 0
    for match in _NUMBER_TOKENS[mark].finditer(template):
        token = match.group(1)
        # a `^` alone (Hangul only: the `%` pattern always has its digits) names no level, like a level below 1
        target = None if token in ("N", "n") else 9 if token == ":" else decimal_int(token, 0) - 1 if token else -1
        literal = template[position:match.start()]
        position = match.end()
        size += len(literal) + (target is None or target >= 0)
        if size > _MAX_NUMBER_TEXT:
            return None
        if literal:
            pieces.append(literal)
        if target is None or target >= 0:
            pieces.append(target)
    literal = template[position:]
    if size + len(literal) > _MAX_NUMBER_TEXT:
        return None
    if literal:
        pieces.append(literal)
    return tuple(pieces)


@dataclass(frozen=True, slots=True)
class NumberLevel:
    """One level of a numbered list. `<mark><level>` in `template` (HWP/HWPX `^1`, DOCX `%1`) is replaced by that level's number."""

    template: str
    shape: str = "DIGIT"
    start: int = 1
    # Legal-style numbering (DOCX w:isLgl): in this level's number text, the numbers of the upper levels are also written in Arabic
    # digits ('1.1.' under 'I.'). The level's own number keeps its zeros: Word's "Article I / Section 1.01 / (a)" list is a
    # decimalZero level with w:isLgl, and it came out as 'Section 1.1'
    # (Pinned by: test_office.py::TestOfficeLineBreaksNestedFieldsAndMetadata::test_docx_legal_numbering_shows_every_level_in_arabic_digits,
    # test_docx_legal_numbering_keeps_the_zeros_of_its_own_level).
    legal: bool = False
    # The deepest upper level that makes this level count from 1 again (1-based, DOCX w:lvlRestart — ECMA-376 17.9.11). None restarts
    # whenever any shallower level, the one right above included, appears (the default; HWP/HWPX always use this). 0 never restarts —
    # '제N조' (Article N) continuing across chapters
    # (Pinned by: test_office_revisions_and_numbering.py::TestDocxLevelRestart).
    restart_after: int | None = None


@dataclass(slots=True)
class Numbering:
    """Per-level counters of one numbered list (HWP/HWPX paragraph numbering, DOCX w:num).

    When a level's number appears, deeper levels count from the start again (except levels held back by DOCX w:lvlRestart), and
    shallower levels that have not appeared yet are taken at their start number
    (the "4. → 4.1.1.1." behavior of ParaHead in the public hwpxlib sample. Pinned by: test_hwp.py::TestParagraphNumbering,
    TestHwpxObjects::test_paragraph_numbers_and_bullets_are_kept).
    """

    levels: list[NumberLevel]
    mark: str = "^"
    counters: dict[int, int] = field(default_factory=dict)
    _pieces: dict[tuple[int, str], tuple[str | int | None, ...]] = field(default_factory=dict, repr=False, compare=False)

    def advance(self, level: int) -> str:
        """Number string of one paragraph at `level` (from 0). A level not in the definition uses the shape of the last level."""
        if not self.levels:
            return ""
        level = min(max(level, 0), len(self.levels) - 1)
        for shallower in range(level):
            self.counters.setdefault(shallower, self._level(shallower).start)
        self.counters[level] = self.counters[level] + 1 if level in self.counters else self._level(level).start
        for deeper in [key for key in self.counters if key > level and self._restarts_after(key, level)]:
            del self.counters[deeper]

        def number(target: int | None) -> str:
            target = level if target is None else target
            if target > level:
                return ""
            shape = self._level(target).shape
            if self.levels[level].legal and not (target == level and shape.startswith("ZERO_PADDED_DIGIT")):
                shape = "DIGIT"
            return format_number(self.counters.get(target, self._level(target).start), shape)

        template = self.levels[level].template
        pieces = self._pieces.get((level, template))
        if pieces is None:
            pieces = _number_pieces(template, self.mark)
            if pieces is None:   # too long: the level's own number, as when no number text is written
                pieces = _number_pieces(f"{self.mark}{level + 1}.", self.mark)
            self._pieces[level, template] = pieces
        return "".join(piece if isinstance(piece, str) else number(piece) for piece in pieces).strip()

    def _level(self, level: int) -> NumberLevel:
        return self.levels[min(level, len(self.levels) - 1)]

    def _restarts_after(self, deeper: int, level: int) -> bool:
        """When a number at `level` (from 0) appears, is the deeper `deeper` level counted again (`NumberLevel.restart_after`)?"""
        restart_after = self._level(deeper).restart_after
        return restart_after is None or level < restart_after
