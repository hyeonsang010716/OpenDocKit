"""Spaces read between East Asian characters that only stand apart by the character spacing of their line
(`_pdf_wide_spacing._without_spacing_gaps`)."""

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_cell_text import _closed_up
from opendockit.extractors._pdf_wide_spacing import _without_spacing_gaps
from tests.test_pdf import _FONT, _korean_pdf


_JAPANESE = "HeiseiMin-W3"
_CHINESE = "STSong-Light"
_SIZE = 10


def _read(*lines: list[tuple[str, float]], font: str = _FONT) -> str:
    """The text of a page of lines, each a list of (text, gap): every character of `text` is drawn at a place of its own,
    `gap` sizes after the one before it ended. A gap before the first character of a run is the run's own."""
    def draw(pdf, index):
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont

        if font != _FONT:
            pdfmetrics.registerFont(UnicodeCIDFont(font))
        pdf.setFont(font, _SIZE)
        for row, line in enumerate(lines):
            x = 60.0
            for text, gap in line:
                for letter in text:
                    x += gap * _SIZE
                    pdf.drawString(x, 760 - row * 40, letter)
                    x += pdf.stringWidth(letter, font, _SIZE)

    return convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text.replace("#", "").strip()


class TestJapaneseLines:
    def test_a_comma_set_close_does_not_keep_its_line_spelled_out(self):
        """A letter of a school: the glyph of the comma is wide, so nothing parts it from the letter before it, and the line
        was read '保 護 者 の 皆 様 に'."""
        assert _read([("保護者の皆様におかれましては", 0.25), ("、", 0.0), ("長期にわたる休業", 0.25)], font=_JAPANESE) \
            == "保護者の皆様におかれましては、長期にわたる休業"

    def test_a_number_set_solid_does_not_keep_its_line_spelled_out(self):
        assert _read([("令和元年の人口は", 0.2), ("、", 0.0), ("６５", 0.2), ("歳以上である", 0.2)], font=_JAPANESE) \
            == "令和元年の人口は、６５歳以上である"

    def test_a_justified_line_whose_gaps_differ(self):
        """The word processor widened some gaps of the line and not others: 'オ 将 来の平均寿命は 男性'."""
        assert _read([("オ", 0.0), ("将来", 0.13), ("の平均寿命は", 0.0), ("男", 0.2), ("性", 0.0), ("である", 0.11)], font=_JAPANESE) \
            == "オ将来の平均寿命は男性である"

    def test_the_two_names_of_a_person_stay_apart(self):
        assert _read([("増渕", 0.24), ("享", 0.55), ("士", 0.24)], font=_JAPANESE) == "増渕 享士"

    @pytest.mark.parametrize(("gap", "apart"), [(0.22, False), (0.29, True), (0.5, True)])
    def test_a_gap_wider_than_a_quarter_over_the_spacing_is_a_space(self, gap, apart):
        assert _read([("令和二年度", 0.0), ("放", gap), ("課後等", 0.0)], font=_JAPANESE) == ("令和二年度 放課後等" if apart else "令和二年度放課後等")

    def test_a_space_character_stays(self):
        assert _read([("保護者の皆様", 0.2), ("、", 0.0), (" ", 0.0), ("長期にわたる", 0.2)], font=_JAPANESE) == "保護者の皆様、 長期にわたる"

    def test_the_days_over_a_calendar_stay_apart(self):
        assert _read([("月火水木金", 0.63)], font=_JAPANESE) == "月 火 水 木 金"

    def test_the_words_of_full_width_english_stay_apart(self):
        """A Chinese journal sets its English in full-width letters, narrower than their squares."""
        words = [("ｌｏｗ", 0.0), ("ｄｏｓｅ", 0.15)]

        assert _read([*words, ("组中", 0.12)], font=_CHINESE).startswith("ｌｏｗ ｄ")


class TestKoreanLines:
    def test_a_font_put_in_place_of_a_wider_one(self):
        """A form saved again on a Mac: every syllable of the full-width font it was set in keeps its place, and the glyphs of
        the font put in its place are narrower. The spaces are characters of the line."""
        line = [("1.", 0.06), (" ", 0.0), ("사업장", 0.135), (" ", 0.13), ("소재지확인", 0.135), (" ", 0.13), ("10", 0.06), ("자리", 0.135)]

        assert _read(line) == "1. 사업장 소재지확인 10자리"

    def test_words_apart_by_a_gap_alone_stay_apart(self):
        """Hangul writes no glyph for a space, so a gap is all there is between two words."""
        assert _read([("사업자", 0.0), ("등", 0.22), ("록", 0.0), ("번", 0.25), ("호", 0.0)]) == "사업자 등록 번호"

    def test_a_word_gap_beside_the_spacing_of_the_line_stays(self):
        assert _read([("(", 0.0), ("사업장의", 0.15), ("소", 0.45), ("재지를", 0.15), (",", 0.0)]) == "(사업장의 소재지를,"

    def test_syllables_typed_a_space_apart_stay_apart(self):
        assert _read([("※", 0.0), ("기관장님", 0.5), (",", 0.0)]) == "※ 기 관 장 님,"


class TestCells:
    def test_a_line_of_a_cell_with_a_comma(self):
        chars, x = [], 50.0
        for letter in "開示請求者、本人又は代理人":
            x += 0.0 if letter == "、" else 2.0
            chars.append({"text": letter, "x0": x, "x1": x + 10, "top": 100.0, "bottom": 110.0, "doctop": 100.0, "size": 10.0,
                          "upright": True, "height": 10.0, "width": 10.0, "fontname": "F", "object_type": "char",
                          "matrix": (1, 0, 0, 1, x, 0)})
            x += 10

        assert _closed_up(chars, "開 示 請 求 者、 本 人 又 は 代 理 人") == "開示請求者、本人又は代理人"


def _line(*glyphs: tuple[str, float], size: float = 10.0) -> list[dict]:
    """Characters one size wide, each `gap` pt after the one before it."""
    chars, x = [], 0.0
    for text, gap in glyphs:
        x += gap
        chars.append({"text": text, "x0": x, "x1": x + size, "size": size, "matrix": (1, 0, 0, 1, x, 0)})
        x += size
    return chars


class TestWithoutSpacingGaps:
    def test_circles_of_a_row_are_items(self):
        assert _without_spacing_gaps(_line(("〇", 0), ("〇", 2), ("〇", 2)), "〇 〇 〇", []) == "〇 〇 〇"

    def test_two_digits_are_joined_only_in_a_line_with_a_spacing(self):
        assert _without_spacing_gaps(_line(("１", 0), ("２", 2)), "１ ２", []) == "１ ２"
        assert _without_spacing_gaps(_line(("第", 0), ("５", 2), ("月", 2), ("１", 2), ("４", 2), ("日", 2), ("分", 2), ("散", 2), ("登", 2)),
                                     "第 ５ 月 １ ４ 日 分 散 登", []) == "第５月１４日分散登"

    def test_a_short_line_takes_the_spacing_of_its_page(self):
        assert _without_spacing_gaps(_line(("확", 0), ("인", 1.5)), "확 인", [1.5]) == "확인"
        assert _without_spacing_gaps(_line(("확", 0), ("인", 1.5)), "확 인", []) == "확 인"

    def test_a_line_read_in_another_order_is_left(self):
        assert _without_spacing_gaps(_line(("開", 0), ("示", 2)), "示 開", []) == "示 開"

    def test_glyphs_of_several_characters_and_marks_between(self):
        line = _line(("(cid:7)", 0), ("開", 2), ("示", 2), ("請", 2), ("求", 2))

        assert _without_spacing_gaps(line, "(cid:7) 開 示 請 求", []) == "(cid:7)開示請求"
