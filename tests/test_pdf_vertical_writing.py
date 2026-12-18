"""Pages written from top to bottom in columns from right to left (`_pdf_vertical`)."""

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors import pdf as pdf_module
from tests.builder import pdf_of_glyphs


FIRST = "この法律は公布の日から起算して六月を超えない範囲内に"
SECOND = "おいて政令で定める日から施行する。"
THIRD = "第二条の規定は国の必要な措置について準用する。"


def column(number: int, text: str, *, y: float = 750, size: float = 12, right: float = 500, pitch: float = 24) -> tuple:
    """The text as the column with this number from the right."""
    return (right - number * pitch, y, size, text, True)


def rule(x0: float, y0: float, x1: float, y1: float) -> bytes:
    return b"%g %g m %g %g l S\n" % (x0, y0, x1, y1)


def read(runs: list[tuple], rules: bytes = b"", **given: object) -> str:
    return convert(pdf_of_glyphs(runs, vertical=True, around=(rules, b""), **given), "vertical.pdf").text


def squeezed(text: str) -> str:
    return "".join(text.split())


# enough columns for a few horizontal characters to be less than a tenth of the page
LONG = [column(number, text) for number, text in enumerate([FIRST, SECOND, THIRD] * 4)]


class TestColumns:
    def test_the_columns_are_read_from_the_right(self) -> None:
        # drawn from the left, so the order is that of the page and not of the file
        text = read([column(2, THIRD), column(1, SECOND), column(0, FIRST)])
        assert FIRST in text
        assert squeezed(FIRST + SECOND + THIRD) in squeezed(text)

    def test_a_number_set_upright_in_its_column_stays_in_its_place(self) -> None:
        x = 500 - 24
        text = read([column(0, FIRST), column(1, "平成"), (x - 7, 750 - 24 - 11, 12, "28", False), column(1, "年法律第七号を改正する。", y=750 - 36)])
        assert "平成28年法律第七号を改正する。" in text

    def test_points_and_brackets_made_for_vertical_writing_are_the_ordinary_ones(self) -> None:
        text = read([column(0, FIRST), column(1, "\ufe41号外\ufe42\ufe35一\ufe36を改める\ufe12")])
        assert "「号外」（一）を改める。" in text

    def test_the_lines_over_and_under_the_text_are_kept_as_they_stand(self) -> None:
        text = read([*LONG, (200, 800, 12, "Official gazette", False), (280, 40, 12, "page two", False)])
        assert text.index("Official gazette") < text.index(FIRST) < text.index(THIRD) < text.index("page two")

    def test_no_character_is_lost(self) -> None:
        runs = [*LONG, column(12, "備考"), (300, 400, 9, "note inside", False), (40, 20, 9, "foot", False)]
        text = squeezed(read(runs))
        assert all(squeezed("".join(run[3])) in text for run in runs)


    def test_numbers_set_upright_side_by_side_stay_in_their_columns(self) -> None:
        runs = [column(number, text, right=420) for number, text in enumerate([FIRST, SECOND, THIRD])]
        for n, (era, year, rest) in enumerate([("平成", "28", "年法律第七号を改正する。"), ("平成", "30", "年法律第九号を改正する。"),
                                               ("令和", "12", "年法律第八号を改正する。")]):
            x = 500 - 18 * n
            runs += [(x, 750, 12, era, True), (x - 7, 715, 12, year, False), (x, 714, 12, rest, True)]
        text = read(runs)
        assert all(line in text for line in ("平成28年法律第七号を", "平成30年法律第九号を", "令和12年法律第八号を"))

    def test_the_number_of_a_paragraph_over_its_column_begins_it(self) -> None:
        text = read([(493, 740, 12, "10", False), (500, 722, 12, FIRST, True), (469, 740, 12, "11", False), (476, 722, 12, SECOND, True),
                     column(2, THIRD, y=722)])
        assert squeezed("10" + FIRST + "11" + SECOND + THIRD) in squeezed(text)

    def test_a_running_title_beside_a_taller_side_title_stays_over_the_text(self) -> None:
        text = squeezed(read([(540, 812, 12, "官報第七百号", True), *LONG, (200, 795, 12, "Official gazette", False)]))
        assert text.index("Officialgazette") < text.index(FIRST)
        assert squeezed("".join(run[3] for run in LONG)) in text

    def test_columns_of_small_print_are_not_woven_together(self) -> None:
        large = [(500 - 40 * n, 750, 24, FIRST[:18], True) for n in range(4)]
        small = [(300 - 11 * n, 750, 9, text, True) for n, text in enumerate([FIRST, SECOND, THIRD])]
        assert squeezed(FIRST + SECOND + THIRD) in squeezed(read(large + small))

    def test_the_spaces_of_words_lying_on_their_side_are_kept(self) -> None:
        codes: dict[str, int] = {}
        for run in LONG:
            for glyph in run[3]:
                codes.setdefault(glyph, len(codes) + 1)
        words = "Act No of Japan"
        for glyph in words:
            codes.setdefault(glyph, len(codes) + 1)
        shown = b"".join(b"%04X" % codes[glyph] for glyph in words)
        text = read([*LONG, (60, 20, 9, words, False)], b"BT /F1 12 Tf 0 -1 1 0 206 760 Tm <" + shown + b"> Tj ET\n")
        assert text.count(words) == 2


class TestTiers:
    upper = [FIRST[:16], SECOND[:14], "上の段の終わりの行である。"]
    lower = ["下の段の初めの行はここから", "二行目に続いて述べることを", "三行目で終わりとする。"]

    def runs(self) -> list[tuple]:
        return [*(column(n, text) for n, text in enumerate(self.upper)), *(column(n, text, y=530) for n, text in enumerate(self.lower))]

    def test_a_tier_is_read_to_its_end_before_the_one_below_it(self) -> None:
        text = squeezed(read(self.runs(), rule(430, 543, 520, 543)))
        assert squeezed("".join(self.upper + self.lower)) in text

    def test_the_rule_of_a_table_is_no_border_of_a_tier(self) -> None:
        """Rows of two cells with a rule between them that is as long as the text is wide."""
        borders = b"".join(rule(x, 330, x, 755) for x in (440, 464, 488, 512))
        across = b"".join(rule(440, y, 512, y) for y in (330, 543, 755))
        text = read(self.runs(), borders + across)
        assert [f"| {above} | {below} |" for above, below in zip(self.upper, self.lower, strict=True)] == [
            line for line in text.splitlines() if line.startswith("| ") and "---" not in line]


    def test_one_rule_that_crosses_the_border_makes_it_a_table(self) -> None:
        """A table of two rows, open at its sides, whose rows are divided by one rule."""
        text = read(self.runs(), rule(430, 543, 520, 543) + rule(470, 330, 470, 755))
        assert squeezed("".join(self.upper + self.lower)) not in squeezed(text)
        assert text.index(self.lower[0]) < text.index(self.upper[2])


class TestOtherPagesAreLeftAlone:
    """A page is turned only when nearly every character on it is drawn downwards by its font."""

    @pytest.fixture
    def turned(self, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
        seen: list[bool] = []
        original = pdf_module._turned_page

        def watched(page: object) -> object:
            result = original(page)
            seen.append(result is not page)
            return result

        monkeypatch.setattr(pdf_module, "_turned_page", watched)
        return seen

    def test_a_vertical_page_is_turned(self, turned: list[bool]) -> None:
        read([column(0, FIRST), column(1, SECOND)])
        assert turned == [True]

    def test_a_horizontal_page_with_its_chapter_name_down_the_margin(self, turned: list[bool]) -> None:
        body = [(60, 700 - 20 * n, 12, "The report goes on with the figures of the year", False) for n in range(6)]
        assert "The report goes on" in read([*body, column(0, "第二章\u3000経済財政の現状と課題について述べる章の名前")])
        assert turned == [False]

    def test_horizontal_lines_drawn_with_a_font_that_writes_downwards(self, turned: list[bool]) -> None:
        lines = ["この報告書は令和八年度の予算の概要", "について説明するものである。また、", "各省の事業を順に述べることとする。"]
        text = read([(80 + 12 * i, 700 - 20 * j, 12, glyph, True) for j, line in enumerate(lines) for i, glyph in enumerate(line)])
        assert turned == [False]
        assert all(line in text for line in lines)

    def test_a_few_characters_of_decoration(self, turned: list[bool]) -> None:
        read([column(0, "謹賀新年")])
        assert turned == [False]

    def test_a_page_with_text_at_an_angle(self, turned: list[bool]) -> None:
        stamp = b"BT /F1 12 Tf 0.7 0.7 -0.7 0.7 200 300 Tm <0001> Tj ET\n"
        read([column(0, FIRST), column(1, SECOND)], stamp)
        assert turned == [False]


def test_a_page_of_vertical_writing_has_no_words_for_a_model() -> None:
    """`refine_pages` compares the words of the picture with the lines, which stand turned (`_read_page_from`)."""
    data = pdf_of_glyphs([column(0, FIRST), column(1, SECOND)], vertical=True)
    result = convert(data, "vertical.pdf", ConvertOptions(page_pictures=True))
    assert FIRST in result.text and not result.page_pictures
