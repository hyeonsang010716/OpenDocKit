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
        assert "The report goes on" in read([*body, column(0, "第二章　経済財政の現状と課題について述べる章の名前")])
        assert turned == [False]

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
