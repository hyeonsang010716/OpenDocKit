"""The names of the rows that stand beside a table whose cells are drawn around the values alone."""

import io

import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert


_HEIGHT = 792
_ROW = 14
_SIDES = (200, 260, 320, 380)
_NAMES = ["Germany", "France", "Italy", "Spain", "Austria"]
_VALUES = [["12.5", "21.6", "30.6"], ["20.6", "30.7", "26.0"], ["12.2", "34.7", "16.8"], ["19.3", "32.0", "21.3"], ["17.6", "21.8", "26.8"]]
_WHOLE = "".join(f"| {name} | {' | '.join(row)} |\n" for name, row in zip(_NAMES[1:], _VALUES[1:], strict=True)).strip()


def _text(pdf, x, y, text, size=8):
    pdf.setFont("Helvetica", size)
    pdf.drawString(x, _HEIGHT - y - 10, text)


def _grid(pdf, rows, sides=_SIDES, top=100, height=_ROW):
    pdf.grid(sides, [_HEIGHT - top - height * number for number in range(len(rows) + 1)])
    for number, row in enumerate(rows):
        for side, value in zip(sides, row, strict=False):
            _text(pdf, side + 5, top + height * number, value)


def _read(*texts, rows=_VALUES, draw=None):
    """The text of a page with a grid of `rows` from 100 down, and texts as (x, y, text) beside it."""
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, _HEIGHT))
    _grid(pdf, rows)
    for x, y, text in texts:
        _text(pdf, x, y, text)
    if draw:
        draw(pdf)
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


def _beside(names, x=100, step=_ROW, top=100):
    return [(x, top + step * number, name) for number, name in enumerate(names) if name]


def test_the_names_beside_the_cells_are_the_first_column():
    assert _read(*_beside(_NAMES)) == "| Germany | 12.5 | 21.6 | 30.6 |\n| --- | --- | --- | --- |\n" + _WHOLE


def test_the_names_of_the_columns_over_such_a_table_are_its_header():
    text = _read(*_beside(_NAMES), (100, 86, "Country"), (205, 86, "Perfumes"), (265, 86, "Skin care"), (325, 86, "Hair care"))
    assert text == "| Country | Perfumes | Skin care | Hair care |\n| --- | --- | --- | --- |\n| Germany | 12.5 | 21.6 | 30.6 |\n" + _WHOLE


def test_a_header_with_cells_and_a_name_of_the_first_column():
    text = _read(*_beside(["Country", *_NAMES]), rows=[["Perfumes", "Skin care", "Hair care"], *_VALUES])
    assert text == "| Country | Perfumes | Skin care | Hair care |\n| --- | --- | --- | --- |\n| Germany | 12.5 | 21.6 | 30.6 |\n" + _WHOLE


def test_a_column_between_the_names_and_the_cells():
    text = _read(*_beside(_NAMES), *_beside(["1.1", "1.2", "1.3", "1.4", "1.5"], x=165))
    assert text.startswith("| Germany | 1.1 | 12.5 | 21.6 | 30.6 |\n") and "| Austria | 1.5 | 17.6 | 21.8 | 26.8 |" in text


def test_columns_of_values_at_the_other_side():
    text = _read(*_beside(_NAMES), *_beside(["", "", "7.1", "7.2", "7.3"], x=400), *_beside(["", "", "8.1", "8.2", "8.3"], x=440))
    assert text.startswith("| Germany | 12.5 | 21.6 | 30.6 | | |\n") and text.endswith("| Austria | 17.6 | 21.8 | 26.8 | 7.3 | 8.3 |")


def test_a_name_on_two_lines():
    rows = [*_VALUES, ["1.1", "2.2", "3.3"]]

    def draw(pdf):
        pdf.grid(_SIDES, [_HEIGHT - 184, _HEIGHT - 208])
        for side, value in zip(_SIDES, ["1.1", "2.2", "3.3"], strict=False):
            _text(pdf, side + 5, 189, value)
        _text(pdf, 100, 183, "Bosnia and")
        _text(pdf, 100, 193, "Herzegovina")

    text = _read(*_beside([*_NAMES, "Croatia"]), rows=rows, draw=draw)
    assert "| Croatia | 1.1 | 2.2 | 3.3 |" in text and "| Bosnia and<br>Herzegovina | 1.1 | 2.2 | 3.3 |" in text


def test_a_row_without_a_name_among_many():
    names = [f"Region {number}" for number in range(12)]
    names[7] = ""
    text = _read(*_beside(names), rows=[[f"{number}.1", f"{number}.2", f"{number}.3"] for number in range(12)])
    assert "| Region 6 | 6.1 | 6.2 | 6.3 |\n| | 7.1 | 7.2 | 7.3 |\n| Region 8 |" in text


def _left_out(text):
    """Whether the table came out without a column more, and nothing of the names was lost."""
    return "| 12.5 | 21.6 | 30.6 |" in text and "| Germany |" not in text


@pytest.mark.parametrize("texts", [
    _beside(["Germany", "", "", "Spain", "Austria"]),  # two of the rows have none
    _beside(_NAMES, step=11),  # the lines of a list beside the table, in their own step
    [(100, 100 + _ROW * number + off, name) for number, (name, off) in enumerate(zip(_NAMES, (0, 4, -4, 3, -3), strict=True))],
    [*_beside(_NAMES), *_beside(["7.1", "see page 3", "7.3", "7.4", "7.5"], x=400)],  # a text at the other side is of something else
])
def test_what_does_not_name_the_rows_stays_beside_the_table(texts):
    assert _left_out(_read(*texts))


def test_sentences_are_no_names():
    def draw(pdf):
        for number, name in enumerate(_NAMES):
            _text(pdf, 5, 102 + _ROW * number, name + " and what was said of it in the year before this one by those who asked for the numbers again", size=3)

    assert _left_out(_read(draw=draw))


def test_the_lines_of_a_paragraph_in_step_with_the_rows_are_no_names():
    lines = ["The table at the right gives the", "share of each group in the sales", "of the country; those of luxury", "goods are counted among the", "others where they were stated."]

    def draw(pdf):
        for number, line in enumerate(lines):
            text = pdf.beginText(60, _HEIGHT - 110 - _ROW * number)
            text.setFont("Helvetica", 8)
            text.setWordSpace((130 - pdf.stringWidth(line, "Helvetica", 8)) / line.count(" "))
            text.textLine(line)
            pdf.drawText(text)

    text = _read(draw=draw)
    assert "| 12.5 | 21.6 | 30.6 |" in text and "| The table" not in text


@pytest.mark.parametrize("lines", [
    ["Sales rose in the north", "because the shops there", "opened on Sundays. In the", "south they fell, and the", "reasons for that are many"],
    ["Open the lid", "Remove the filter", "Rinse it well.", "Let it dry.", "Put it back"],
    ["1. Open the lid", "2. Remove it", "3. Rinse it well", "4. Let it dry", "5. Put it back"],
    ["\u2022 New shops", "\u2022 Online now", "\u2022 Good outlook", "\u2022 No debts", "\u2022 Dividend kept"],
    ["Figure 3. Correlation", "Between scores", "Of three tests", "Five groups", "All pupils"],
    ["Jane Miller", "Head of Sales", "London", "jane@example.com", "www.example.com"],
    ["1", "2", "3", "4", "5"],  # the numbers of the lines
])
def test_text_in_step_with_the_rows_is_no_column_of_names(lines):
    assert "| 12.5 | 21.6 | 30.6 |" in (text := _read(*_beside(lines))) and f"| {lines[1]} |" not in text


@pytest.mark.parametrize("at", [100 - _ROW, 100 + 5 * _ROW])
def test_text_that_goes_on_over_or_under_the_table_is_no_column_of_names(at):
    assert _left_out(_read(*_beside(_NAMES), (100, at, "Portugal")))
    assert not _left_out(_read(*_beside(_NAMES), (108, at, "Portugal")))


def test_a_heading_of_the_outline_among_them_stays_one():
    def draw(pdf):
        pdf.bookmarkHorizontal("entry", 100, _HEIGHT - 98)
        pdf.addOutlineEntry("Germany", "entry")

    assert _left_out(_read(*_beside(_NAMES), draw=draw))


@pytest.mark.parametrize("first", [["2020", "2021", "2022", "2023", "2024"], ["5", "4", "3", "2", "1"], ["03/01", "04/01", "05/01", "06/01", "09/01"]])
def test_rows_counted_or_dated_in_the_table_have_their_names(first):
    text = _read(*_beside(_NAMES), rows=[[number, *row[:2]] for number, row in zip(first, _VALUES, strict=True)])
    assert f"| {first[1]} | 20.6 | 30.7 |" in text and "| France |" not in text


def test_the_days_of_a_month_have_no_names_beside_them():
    text = _read(*_beside(["Pay day", "Office closed", "Team lunch", "Holiday"]), rows=[[str(3 * week + day) for day in (1, 2, 3)] for week in range(4)])
    assert "| 4 | 5 | 6 |" in text and "| Office closed |" not in text


@pytest.mark.parametrize("rest", [_VALUES[:1], _VALUES[:2], [["12.5", "n.a.", "30.6"], ["n.a.", "n.a.", "26.0"], ["12.2", "34.7", "n.a."]]])
def test_the_rest_of_the_table_on_the_next_page_has_its_header(rest):
    """One row is enough for a table that is the first thing on its page: with other columns than on the page before it lost its header."""
    def draw(pdf):
        pdf.showPage()
        _grid(pdf, rest, top=60)
        for x, y, text in _beside(_NAMES[:len(rest)], top=60):
            _text(pdf, x, y, text)

    text = _read(*_beside(["Country", *_NAMES]), rows=[["Perfumes", "Skin care", "Hair care"], *_VALUES], draw=draw)
    header = "| Country | Perfumes | Skin care | Hair care |\n| --- | --- | --- | --- |\n"
    assert text.count(header) == 2 and text.endswith(header + "\n".join(f"| {name} | {' | '.join(row)} |" for name, row in zip(_NAMES, rest, strict=False)))


def test_a_table_that_has_names_gets_no_others():
    rows = [[name, *row[:2]] for name, row in zip(_NAMES, _VALUES, strict=True)]
    text = _read(*_beside(["a", "b", "c", "d", "e"]), rows=rows)
    assert "| Germany | 12.5 | 21.6 |" in text and "| a |" not in text


def test_one_row_with_a_name_may_be_the_header():
    assert "| Country | Share of | 2024 | 2023 |" in _read(*_beside(["Country", *_NAMES]), rows=[["Share of", "2024", "2023"], *_VALUES])
    assert "| Country |" not in _read(*_beside(["Country", *_NAMES]), rows=[["Share of", "2024", "2023"], ["Sum", "1.1", "2.2"], *_VALUES[1:]])


def test_a_name_over_several_columns_stays_over_them():
    def draw(pdf):
        pdf.rect(_SIDES[0], _HEIGHT - 100, _SIDES[-1] - _SIDES[0], _ROW)
        _text(pdf, 240, 86, "Share of sales")

    text = _read(*_beside(["Perfumes", *_NAMES[1:]]), draw=draw)
    assert '<th></th><th colspan="3">Share of sales</th>' in text and "<td>France</td><td>20.6</td>" in text


# a text over the table and one under it: without them the table may be the rest of one on the page before
_AROUND = [(300, 86, "What was sold"), (100, 300, "The text goes on."), (100, 600, "It ends here.")]


def test_a_grid_with_two_rows_of_values_is_a_part_of_a_table():
    assert _left_out(_read(*_AROUND, *_beside(_NAMES), rows=[*_VALUES[:2], ["12.2", "", ""], ["", "", ""], ["", "", ""]]))


def test_names_between_two_tables_are_given_to_neither():
    def draw(pdf):
        _grid(pdf, _VALUES, sides=(420, 470, 520, 570))

    text = _read(*_beside(_NAMES), draw=draw)
    assert "| Germany |" not in text and "Germany" in text


def test_two_rows_are_no_proof():
    assert _left_out(_read(*_AROUND, *_beside(_NAMES[:2]), rows=_VALUES[:2]))
    assert not _left_out(_read(*_AROUND[1:], *_beside(_NAMES[:2]), rows=_VALUES[:2]))
    assert "| 1-10 |" not in _read(*_AROUND[1:], *_beside(["1-10"]), rows=_VALUES[:1])
