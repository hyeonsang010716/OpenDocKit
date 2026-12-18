"""What a vision model answers about the tables of a page, and which of it is taken (`opendockit._table_edits`)."""

import os
import re

import pytest

from opendockit import convert
from opendockit._table_edits import Edit, Mistake, _Page, corrected, page_words, read_answer, split_blocks
from opendockit._table_edits import apply_edits as apply_all
from tests import builder


_NONE = re.compile("\0")
_LINES = "Region\n\nSales\n\nNorth\n\n1,250\n\nSouth\n\n980"
_TABLE = "| Region | Sales |\n| --- | --- |\n| North | 1,250 |\n| South | 980 |"


def _words(*rows: str) -> tuple:
    """Words on a page: each row a line, its words at steps of 100 points."""
    return tuple((word, 100.0 * col, 20.0 * row, 100.0 * col + 50, 20.0 * row + 10)
                 for row, line in enumerate(rows) for col, word in enumerate(line.split()))


def apply_edits(*arguments) -> str:
    return apply_all(*arguments).text


class TestBlocks:
    def test_the_blocks_hold_the_text_between_the_blank_lines(self):
        text = "# Title\n\nA paragraph\nof two lines\n\n\n| a | b |\n| --- | --- |\n| 1 | 2 |"

        assert [text[start:end] for start, end in split_blocks(text)] == [
            "# Title", "A paragraph\nof two lines", "| a | b |\n| --- | --- |\n| 1 | 2 |"]

    def test_an_empty_text_has_none(self):
        assert list(split_blocks("")) == []


class TestRead:
    @pytest.mark.parametrize("answer", [
        '{"edits": [{"blocks": [1, 2], "markdown": "x"}]}',
        'Here it is:\n```json\n{"edits": [{"blocks": [1, 2], "markdown": "x"}]}\n```',
    ])
    def test_an_answer_with_or_without_a_fence(self, answer):
        assert read_answer(answer) == [Edit((1, 2), "x")]

    def test_no_edits_is_an_answer(self):
        assert read_answer('{"edits": []}') == []

    @pytest.mark.parametrize("answer", ["", "The tables are right.", '{"edits": [{"blocks": [1', '{"tables": []}', '{"edits": 3}', "[]"])
    def test_what_is_no_answer(self, answer):
        assert read_answer(answer) is None

    @pytest.mark.parametrize("edit", ['{"blocks": [], "markdown": "x"}', '{"blocks": ["1"], "markdown": "x"}', '{"blocks": [true], "markdown": "x"}',
                                      '{"blocks": [1]}', '"x"', '{"blocks": [1], "markdown": 5}'])
    def test_an_edit_of_another_form_is_left_out(self, edit):
        assert read_answer('{"edits": [' + edit + ', {"blocks": [3], "markdown": "y"}]}') == [Edit((3,), "y")]

    def test_a_table_without_its_rule(self):
        assert corrected(_LINES, _TABLE.replace("| --- | --- |\n", "")) == _TABLE


class TestApply:
    def test_the_table_stands_where_its_first_block_stood_and_the_rest_is_as_it_was(self):
        text = f"# Report\n\nBefore  it\n\n{_LINES}\n\nAfter **it**"

        assert apply_edits(text, [Edit((2, 3, 4, 5, 6, 7), _TABLE)], (), _NONE) == f"# Report\n\nBefore  it\n\n{_TABLE}\n\nAfter **it**"

    @pytest.mark.parametrize("blocks", [(0, 1, 2, 3, 4, 6), (-1, 0), (0, 0, 1, 2, 3, 4, 5), (0, 1, 2, 3, 4, 99)])
    def test_blocks_that_are_not_there_or_not_those_of_the_table(self, blocks):
        assert apply_edits(_LINES, [Edit(blocks, _TABLE)], (), _NONE) == _LINES

    def test_a_block_is_in_one_edit(self):
        edits = [Edit((0, 1, 2, 3, 4, 5), _TABLE), Edit((4, 5), "| South | 980 |\n| --- | --- |")]

        assert apply_edits(_LINES, edits, (), _NONE) == _TABLE

    def test_a_refused_edit_does_not_stop_another(self):
        text = f"{_LINES}\n\nName\n\nAge\n\nKim\n\n31"
        edits = [Edit((0, 1, 2, 3, 4, 5), _TABLE.replace("980", "981")), Edit((6, 7, 8, 9), "| Name | Age |\n| --- | --- |\n| Kim | 31 |")]

        assert apply_edits(text, edits, (), _NONE) == f"{_LINES}\n\n| Name | Age |\n| --- | --- |\n| Kim | 31 |"

    def test_two_edits_that_share_their_text(self):
        """Two tables side by side, read into blocks that each hold a part of both."""
        text = "Name Age City\n\nKim 31\n\nSize\n\nSeoul 605"
        edits = [Edit((0, 1), "| Name | Age |\n| --- | --- |\n| Kim | 31 |"), Edit((2, 3), "| City | Size |\n| --- | --- |\n| Seoul | 605 |")]
        both = "| Name | Age |\n| --- | --- |\n| Kim | 31 |\n\n| City | Size |\n| --- | --- |\n| Seoul | 605 |"

        assert apply_edits(text, edits, (), _NONE) == both
        assert apply_edits(text, edits[::-1], (), _NONE) == both
        assert apply_edits(text, [edits[0], Edit((2, 3), edits[1].markdown.replace("605", "606"))], (), _NONE) == text
        assert apply_edits(text, [edits[0], Edit((1, 2, 3), edits[1].markdown)], (), _NONE) == text   # a block in both

    def test_a_block_with_a_picture_is_left_alone(self):
        text = _LINES.replace("980", "980 ⟦P⟧")

        assert apply_edits(text, [Edit((0, 1, 2, 3, 4, 5), _TABLE.replace("980", "980 ⟦P⟧"))], (), re.compile("⟦P⟧")) == text


class TestTaken:
    def test_paragraphs_put_together_as_a_table(self):
        assert corrected(_LINES, _TABLE, _words("Region Sales", "North 1,250", "South 980")) == _TABLE

    def test_the_text_around_the_table_stays(self):
        assert corrected(f"Table 1\n\n{_LINES}\n\nSource: KOSIS", f"Table 1\n\n{_TABLE}\n\nSource: KOSIS") \
            == f"Table 1\n\n{_TABLE}\n\nSource: KOSIS"

    def test_a_merged_value_is_said_on_each_of_its_rows(self):
        old = "Seoul\n\nMen\n\n10\n\nWomen\n\n12"
        new = corrected(old, "| City | |\n| --- | --- |".replace("City", "Seoul") + "\n| Men | 10 |\n| Women | 12 |")
        assert new is not None
        assert corrected(old, "| Seoul | Men | 10 |\n| --- | --- | --- |\n| Seoul | Women | 12 |") is not None

    def test_the_table_is_in_the_form_the_converter_writes(self):
        """`outline` and `chunks` know that form only. A model writes its spans, its indents and its <thead> as it likes."""
        html = ("<table>\n <thead><tr><th colspan='2'>Sales by region</th></tr></thead>\n <tbody>\n  <tr><td>North</td><td>1,250</td></tr>"
                "\n  <tr><td>South</td><td>980</td></tr></tbody>\n</table>")
        written = corrected("Sales by region\n\nNorth 1,250\n\nSouth 980", html)

        assert written is not None and "<thead" not in written and "'" not in written
        assert all(value in written for value in ("Sales by region", "North", "1,250", "South", "980"))

    def test_an_invented_heading_is_text(self):
        assert corrected(f"Sales\n\n{_LINES}", f"## Sales\n\n{_TABLE}") == f"Sales\n\n{_TABLE}"

    def test_an_entity_is_the_character_it_stands_for(self):
        assert corrected("R&D\n\n5\n\nHR\n\n7", "| R&amp;D | 5 |\n| --- | --- |\n| HR | 7 |") == "| R&D | 5 |\n| --- | --- |\n| HR | 7 |"


class TestRefused:
    @pytest.mark.parametrize("new", [
        _TABLE.replace("1,250", "1,520"),                          # two digits changed places
        _TABLE.replace("980", "98"),                               # one lost
        _TABLE.replace("980", "980 %"),                            # one added
        _TABLE.replace("North", "Nroth"),                          # the letters of another word
        _TABLE.replace("1,250", "1,25").replace("980", "9800"),    # a digit moved to another number
        "The sales were good.",
        "",
        "| Region | Sales |",                                      # a row and no table
        "<table><tr><td onclick=x>Region</td></tr></table>",
        "<table><tr><td>Region</td></tr>",
        "<table><tr><td><table><tr><td>Region</td></tr></table></td></tr></table>",
        '<table><tr><td colspan="99999" rowspan="99999">Region</td></tr></table>',
        "</table>",
    ])
    def test_what_is_not_the_text_of_the_page(self, new):
        assert corrected(_LINES, new) is None

    def test_a_copy_that_is_not_of_a_merged_cell(self):
        assert corrected(_LINES, f"{_TABLE}\n| East | |\n| North | 1,250 |") is None
        assert corrected(_LINES, f"{_TABLE}\n\nNorth") is None

    def test_an_address_the_page_does_not_show(self):
        old = "Name\n\n[Kim](https://a.example/1)\n\nAge\n\n31"
        table = "| Name | [Kim](https://a.example/%s) |\n| --- | --- |\n| Age | 31 |"

        assert corrected(old, table % "1") is not None
        assert corrected(old, table % "2") is None
        assert corrected(old, (table % "1").replace("[Kim](https://a.example/1)", "Kim")) is None

    def test_a_table_made_into_paragraphs(self):
        assert corrected(_TABLE, _LINES) is None

    def test_the_same_table_said_again(self):
        assert corrected(_TABLE, "<table><tr><th>Region</th><th>Sales</th></tr><tr><td>North</td><td>1,250</td></tr>"
                                 "<tr><td>South</td><td>980</td></tr></table>") is None

    @pytest.mark.parametrize("new", [
        "| Region | Sales |\n| --- | --- |\n| North | 980 |\n| South | 1,250 |",
        "| Region | Sales |\n| --- | --- |\n| 1,250 | North |\n| South | 980 |",
    ])
    def test_two_values_exchanged(self, new):
        words = [("Region", 10, 10, 50, 20), ("Sales", 100, 10, 140, 20), ("North", 10, 30, 50, 40), ("1,250", 100, 30, 140, 40),
                 ("South", 10, 50, 50, 60), ("980", 100, 50, 140, 60)]
        old = "Region Sales\n\nNorth 1,250\n\nSouth 980"

        assert corrected(old, new, words) is None
        assert corrected(old, "| Region | Sales |\n| --- | --- |\n| North | 1,250 |\n| South | 980 |", words) is not None

    @pytest.mark.parametrize(("rows", "right", "wrong"), [
        # beside its place, and below it
        (("North 10", "South 14 16", "East 7 8"), "| North | 10 | |\n| --- | --- | --- |\n| South | 14 | 16 |\n| East | 7 | 8 |",
         "| North | | 10 |\n| --- | --- | --- |\n| South | 14 | 16 |\n| East | 7 | 8 |"),
        (("North 10 12", "South _ 16"), "| North | 10 | 12 |\n| --- | --- | --- |\n| South | | 16 |",
         "| North | | 12 |\n| --- | --- | --- |\n| South | 10 | 16 |"),
        (("North 10 _ 5", "South _ 16 6", "East 7 8 9"), "| North | 10 | | 5 |\n| --- | --- | --- | --- |\n| South | | 16 | 6 |\n| East | 7 | 8 | 9 |",
         "| North | | | 5 |\n| --- | --- | --- | --- |\n| South | 10 | 16 | 6 |\n| East | 7 | 8 | 9 |"),
    ])
    def test_a_value_in_a_blank_cell(self, rows, right, wrong):
        old = "\n\n".join(" ".join(rows).replace("_ ", "").split())

        assert corrected(old, right, _words(*rows)) is not None
        assert corrected(old, wrong, _words(*rows)) is None

    def test_values_on_the_heading_above(self):
        """Each value stands once, and all are level with one another: only the name of the row shows it."""
        rows = ("Assets _ _", "Cash 27,729 52,164", "Stock 11,020 9,318")
        old = "\n\n".join(" ".join(rows).replace("_ ", "").split())

        assert corrected(old, "| Assets | | |\n| --- | --- | --- |\n| Cash | 27,729 | 52,164 |\n| Stock | 11,020 | 9,318 |", _words(*rows)) is not None
        assert corrected(old, "| Assets | 27,729 | 52,164 |\n| --- | --- | --- |\n| Cash | | |\n| Stock | 11,020 | 9,318 |", _words(*rows)) is None

    @pytest.mark.parametrize("wrong", [("0.429<br>(0.4)", "0.568<br>(0.1)"), ("0.568<br>(0.4)", "0.429<br>(0.1)")])
    def test_cells_of_two_lines_exchanged(self, wrong):
        words = _words("Model One Two", "Age 0.568 0.429", "_ (0.1) (0.4)", "Size 0.77 0.88")
        old = "Model\n\nOne\n\nTwo\n\nAge\n\n0.568<br>(0.1)\n\n0.429<br>(0.4)\n\nSize\n\n0.77\n\n0.88"
        table = "| Model | One | Two |\n| --- | --- | --- |\n| Age | {} | {} |\n| Size | 0.77 | 0.88 |"

        assert corrected(old, table.format("0.568<br>(0.1)", "0.429<br>(0.4)"), words) is not None
        assert corrected(old, table.format(*wrong), words) is None

    @pytest.mark.parametrize(("cell", "other", "wrong"), [
        ("( 500 )", "980", ("500", "( 980 )")), ("5 kg", "7", ("5", "7 kg")), ("$ 5", "7", ("5", "$ 7")), ("5 %", "7", ("5", "7 %")),
        ("not safe", "safe", ("safe", "not safe")),
    ])
    def test_marks_of_another_number(self, cell, other, wrong):
        def words(*rows):
            return tuple((word, 100.0 * col + 20 * at, 20.0 * row, 100.0 * col + 20 * at + 15, 20.0 * row + 10)
                         for row, cells in enumerate(rows) for col, text in enumerate(cells) for at, word in enumerate(text.split()))
        page = words(("Item", "State"), ("Coal", cell), ("Gas", other))
        old = f"Item\n\nState\n\nCoal\n\n{cell}\n\nGas\n\n{other}"
        table = "| Item | State |\n| --- | --- |\n| Coal | {} |\n| Gas | {} |"

        assert corrected(old, table.format(cell, other), page) is not None
        assert corrected(old, table.format(*wrong), page) is None

    def test_a_mark_that_begins_the_next_line(self):
        """Between the number and the mark stand the words of the next column."""
        words = (("Course", 0.0, 0.0, 50.0, 10.0), ("Hours", 100.0, 0.0, 150.0, 10.0), ("Credits", 200.0, 0.0, 250.0, 10.0),
                 ("Total", 0.0, 25.0, 50.0, 35.0), ("600h", 100.0, 20.0, 130.0, 30.0), ("60", 200.0, 25.0, 220.0, 35.0),
                 ("+", 100.0, 31.0, 105.0, 41.0), ("Stage", 108.0, 31.0, 140.0, 41.0))
        old = "Course\n\nHours\n\nCredits\n\nTotal\n\n600h\n+ Stage\n\n60"
        assert corrected(old, "| Course | Hours | Credits |\n| --- | --- | --- |\n| Total | 600h + Stage | 60 |", words) is not None

    def test_a_value_that_stands_twice(self):
        rows = ("Name Men Women", "North 40 12", "South 14 40", "East 17 12", "West 19 20")
        old = "\n\n".join(" ".join(rows).split())
        table = "| Name | Men | Women |\n| --- | --- | --- |\n| North | {} | {} |\n| South | 14 | 40 |\n| East | 17 | 12 |\n| West | 19 | 20 |"

        assert corrected(old, table.format(40, 12), _words(*rows)) is not None
        assert corrected(old, table.format(12, 40), _words(*rows)) is None

    def test_a_title_found_elsewhere(self):
        """Its words stand once on the page, in a sentence far under the table."""
        rows = ("North 10 12", "South 14 16", "East 7 8")
        words = (*_words(*rows), ("Sales", 300.0, 400.0, 350.0, 410.0))
        new = "| | Sales | Men |\n| --- | --- | --- |\n| North | 10 | 12 |\n| South | 14 | 16 |\n| East | 7 | 8 |"

        assert corrected("Sales Men\n\n" + "\n\n".join(" ".join(rows).split()), new, words) is not None

    def test_values_exchanged_where_each_cell_has_its_own_line(self):
        cells = ("Region", "Sales", "North", "1,250", "South", "980")
        words = tuple((cell, 300.0 if index % 2 else 72.0, 40.0 * index, 340.0 if index % 2 else 112.0, 40.0 * index + 11)
                      for index, cell in enumerate(cells))

        assert corrected(_LINES, _TABLE, words) is not None
        assert corrected(_LINES, "| Region | Sales |\n| --- | --- |\n| North | 980 |\n| South | 1,250 |", words) is None

    def test_a_table_from_right_to_left(self):
        rows = ("10 7 \u05d0\u05d1", "12 8 \u05d2\u05d3")
        new = "| \u05d0\u05d1 | 7 | 10 |\n| --- | --- | --- |\n| \u05d2\u05d3 | 8 | 12 |"

        assert corrected("\n\n".join(" ".join(rows).split()), new, _words(*rows)) is not None

    def test_cells_in_another_order_than_on_the_page(self):
        """Letters and numbers are the same when the values of two columns change places."""
        old = "Region\n\nMen\n\nWomen\n\nNorth\n\n10\n\n12\n\nSouth\n\n14\n\n16"
        page = _words("Region Men Women", "North 10 12", "South 14 16")
        right = "| Region | Men | Women |\n| --- | --- | --- |\n| North | 10 | 12 |\n| South | 14 | 16 |"

        assert corrected(old, right, page) == right
        assert corrected(old, right.replace("10 | 12", "12 | 10").replace("14 | 16", "16 | 14"), page) is None
        assert corrected(old, right.replace("10 | 12", "14 | 16").replace("| South | 14 | 16 |", "| South | 10 | 12 |"), page) is None


class TestContent:
    """Found by attacking the checks, not in answers of a model: each was accepted once, and said another thing."""

    TABLE = "| Name | Days |\n| --- | --- |\n| Kim | 40 |\n| Lee | 40 |\n| Park | 7 |\n| Choi | 40 |"

    @pytest.mark.parametrize(("old", "new"), [
        # a number lost or invented, paid for by its copies in other rows
        ("40 people were absent in May.\n\n" + TABLE + "\n\nSource: KOSIS",
         "people were absent in May.\n\n" + TABLE + "\n| Source: | KOSIS |"),
        (TABLE + "\n\nSource: KOSIS", TABLE.replace("| Choi | 40 |", "| Choi | |") + "\n| Source: | KOSIS |"),
        (TABLE.replace("| Choi | 40 |", "| Choi | |") + "\n\nSource: KOSIS", TABLE + "\n| Source: | KOSIS |"),
        # the sign of a number lost, moved, or made of a dash that says "nothing"
        ("Item Sum\n\nLoss -1,250\n\nGain 980", "| Item | Sum |\n| --- | --- |\n| Loss | 1,250 |\n| - Gain | 980 |"),
        ("Item Sum\n\nLoss -\n\nGain 980", "| Item | Sum |\n| --- | --- |\n| Loss | |\n| Gain | -980 |"),
        ("A B C\n\n-5 3 -", "| A | B | C |\n| --- | --- | --- |\n| 5 | -3 | - |"),
        ("A B\n\n.05 12", "| A | B |\n| --- | --- |\n| 05 | 12 . |"),
        ("A B\n\nx - $500", "| A | B |\n| --- | --- |\n| x | $500 |"),
        ("A B\n\n- $500 x", "| A | B |\n| --- | --- |\n| $500 | x |"),
        # the stars of a result
        ("A B\n\n0.52*** 0.11", "| A | B |\n| --- | --- |\n| 0.52 | 0.11 |"),
        ("A B\n\n0.52*** 0.11", "| A | B |\n| --- | --- |\n| 0.52 | 0.11*** |"),
        # the address of another link, and one cut in two
        ("A B\n\n[Kim](https://a.example/k) [Lee](https://a.example/l)",
         "| A | B |\n| --- | --- |\n| [Kim](https://a.example/l) | [Lee](https://a.example/k) |"),
        ("A B\n\nhttps://a.example/x y", "| A | B |\n| --- | --- |\n| https://a.exam ple/x | y |"),
        # running text in another order, its words run together, a word cut in two
        ("Drug A is not safe. Drug B is safe.\n\nA B\n\n1 2", "Drug A is safe. Drug B is not safe.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |"),
        ("Drug A is not safe. Drug B is safe.\n\n1 2", "| Drug A is safe. Drug B is not safe. | |\n| --- | --- |\n| 1 | 2 |"),
        ("Pay Kim 5 USD and Lee 900 USD\n\nA B\n\n1 2", "Pay Kim 900 USD and Lee 5 USD\n\n| A | B |\n| --- | --- |\n| 1 | 2 |"),
        ("The sales are listed\n\nA B\n\n1 2", "Thesalesarelisted\n\n| A | B |\n| --- | --- |\n| 1 | 2 |"),
        # two equal values with a unit are two values
        ("| Kim | 3명 |\n| --- | --- |\n| Lee | 3명 |\n\nSource KOSIS", "| Kim | 3명 |\n| --- | --- |\n| Lee | |\n| Source | KOSIS |"),
        ("| Kim | 12 kg |\n| --- | --- |\n| Lee | |\n\nSource KOSIS", "| Kim | 12 kg |\n| --- | --- |\n| Lee | 12 kg |\n| Source | KOSIS |"),
        ("| Kim | 12% -5 a |\n| --- | --- |\n| Lee | 12% -5 b |\n\nx y", "| Kim | 12% -5 a |\n| --- | --- |\n| Lee | 12% b |\n| x | y |"),
        ("| 12% -5 | a |\n| --- | --- |\n| 12% -5 | b |\n\nx y", "| 12% -5 | a |\n| --- | --- |\n| 12% | b |\n| x | y |"),
        # a merged cell is no payment for a value lost elsewhere
        ("40 people were absent.\n\nKim 40\n\nChoi 40",
         "people were absent.\n\n<table>\n<tr><td>Kim</td><td colspan=\"2\">40</td></tr>\n<tr><td>Choi</td><td>40</td><td></td></tr>\n</table>"),
        # a dash that says "nothing" put before a number
        ("Loss -\n\nGain 980", "| Loss | |\n| --- | --- |\n| Gain | - 980 |"),
        ("A\n\n-\n\n$500\n\nB", "| A | -$500 |\n| --- | --- |\n| B | |"),
        ("- Kim\n- Lee\n\nA\n\n- 500", "| - Kim | - Lee |\n| --- | --- |\n| A | 500 |"),
        ("1\n\n\u00bd\n\nA\n\nB", "| A | 1\u00bd |\n| --- | --- |\n| B | |"),
        # stars after letters of any language
        ("매출액*과 영업이익*은\n\nA 1", "매출액과 영업이익은\n\n| A | 1 |\n| --- | --- |\n| | |"),
        # a word out of the middle of a sentence
        ("Drug A is not safe. Drug B is safe.\n\n1 2", "Drug A is\nsafe. Drug B is safe.\n\n| 1 | 2 |\n| --- | --- |\n| not | |"),
        # the addresses of two links with the same words
        ("A [here](https://a.example/k)\n\nB [here](https://a.example/l)",
         "| A | [here](https://a.example/l) |\n| --- | --- |\n| B | [here](https://a.example/k) |"),
        ("therapist office\n\n1 2", "| the rapist | office |\n| --- | --- |\n| 1 | 2 |"),
    ])
    def test_another_text(self, old, new):
        assert corrected(old, new) is None

    @pytest.mark.parametrize("written", ["1\\,250", "\\$5", "D:\\(x86)"])
    def test_a_backslash_of_the_model_is_not_in_the_text(self, written):
        word = written if written.startswith("D") else written.replace("\\", "")

        assert corrected(f"A B\n\n{word} x", f"| A | B |\n| --- | --- |\n| {written} | x |") == f"| A | B |\n| --- | --- |\n| {word} | x |"

    def test_a_backslash_of_the_page_stays(self):
        assert corrected("A B\n\nD:\\(x86) x", "| A | B |\n| --- | --- |\n| D:(x86) | x |") == "| A | B |\n| --- | --- |\n| D:\\(x86) | x |"

    def test_a_title_over_two_lines(self):
        old = "Drive Weight Code\nFemale x Male each KEN\n\n3/8 40g -5190K\n\n1/2 50g -6680K"
        new = "| Drive Female x Male | Weight each | Code KEN |\n| --- | --- | --- |\n| 3/8 | 40g | -5190K |\n| 1/2 | 50g | -6680K |"
        assert corrected(old, new) == new

    @pytest.mark.parametrize("new", [
        "| 2024 | Q1 | 10 |\n| --- | --- | --- |\n| 2024 | Q2 | 12 |",
        "<table>\n<tr><td rowspan=\"2\">2024</td><td>Q1</td><td>10</td></tr>\n<tr><td>Q2</td><td>12</td></tr>\n</table>",
    ])
    def test_a_year_that_covers_rows(self, new):
        assert corrected("2024\n\nQ1 10\n\nQ2 12", new) is not None

    def test_a_space_of_html_is_an_empty_cell(self):
        assert corrected("Net sales\n\n5\n\nB", "| Net&nbsp;sales | 5 |\n| --- | --- |\n| B | &nbsp; |") == "| Net sales | 5 |\n| --- | --- |\n| B | |"

    def test_line_breaks_in_a_paragraph_and_paragraphs_in_another_order(self):
        old = "1) one<br>2) two\n\nA 5\n\nlast words\n\nB 7"
        assert corrected(old, "last words\n\n1) one<br>2) two\n\n| A | 5 |\n| --- | --- |\n| B | 7 |") is not None

    def test_a_label_the_rules_wrote_on_each_row(self):
        old = "| Time | Hall |\n| --- | --- |\n| 10:00~11:00 | doors |\n| 10:00~11:00 | coffee |\n| 11:00~12:00 | talk |\n\nEnd 12:00"
        new = "| Time | Hall |\n| --- | --- |\n| 10:00~11:00 | doors |\n| | coffee |\n| 11:00~12:00 | talk |\n| End | 12:00 |"
        assert corrected(old, new) == new

    def test_one_of_two_rows_that_are_the_same(self):
        row = "| 2024-05-01 | Cafe | 5,000 |"
        table = f"| Date | Payee | Sum |\n| --- | --- | --- |\n{row}\n{row}\n| 2024-05-02 | Taxi | 9,900 |"
        assert corrected(table + "\n\nTotal\n\n19,900", table.replace(row + "\n", "", 1) + "\n| Total | | 19,900 |") is None

    @pytest.mark.parametrize("title", ["Weight each", "March 31, 2010 RMB"])
    def test_a_title_the_rules_cut(self, title):
        first, _, rest = title.rpartition(" ")
        old = f"Item {first} Code\n(x) {rest} KEN\n\nA 5 7\n\nB 6 8"
        assert corrected(old, f"| Item (x) | {title} | Code KEN |\n| --- | --- | --- |\n| A | 5 | 7 |\n| B | 6 | 8 |") is not None

    def test_a_word_cut_by_the_border_of_two_lines_is_one(self):
        assert corrected("Minis-\n\nter 5\n\nOffice 7", "| Minis-ter | 5 |\n| --- | --- |\n| Office | 7 |") is not None


class TestMistakes:
    """What the model is told of an edit whose text is wrong (`tables._refined_text`)."""

    def test_the_words_lost_and_added(self):
        result = apply_all(_LINES, [Edit((0, 1, 2, 3, 4, 5), _TABLE.replace("980", "98 %"))], (), _NONE)

        assert result.mistakes == [Mistake((0, 1, 2, 3, 4, 5), ("980",), ("98", "%"))] and result.taken == []

    def test_the_words_are_listed_in_the_same_order_in_every_process(self):
        """They are in the question asked again: one listed by the order of a set came in another order in each process."""
        import subprocess
        import sys

        script = ("from opendockit._table_edits import _parts\n"
                  "from opendockit._table_content import lost_and_added\n"
                  "old = '| 12% -5 | a 3 |\\n| --- | --- |\\n| 12% -5 | b 3 |\\n| 7 x +2 | c |\\n| 7 x +2 | d |'\n"
                  "new = '| 12% | a |\\n| --- | --- |\\n| 12% -5 | b 3 |\\n| 7 | c |\\n| 7 x | d +2 |'\n"
                  "print(lost_and_added(_parts(old), _parts(new)))")
        listed = {subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True,
                                 env={**os.environ, "PYTHONHASHSEED": str(seed)}).stdout for seed in range(8)}
        assert len(listed) == 1 and "-5" in listed.pop()

    def test_none_for_an_edit_refused_for_something_else(self):
        for edit in (Edit((0,), "Region"), Edit((0, 1, 2, 3, 4, 5), "| Region | Sales |"), Edit((9,), "x")):
            assert apply_all(_LINES, [edit], (), _NONE).mistakes == []

    def test_none_for_a_block_with_a_picture(self):
        assert apply_all("Region P\n\n980", [Edit((0, 1), "| Region |\n| --- |\n| 98 |")], (), re.compile("P")).mistakes == []

    def test_what_was_taken(self):
        edit = Edit((0, 1, 2, 3, 4, 5), _TABLE)
        assert apply_all(_LINES, [edit], (), _NONE).taken == [edit]


class TestCells:
    """An edit may take a line out of a table it does not belong to. The cells of the table stay apart."""

    _CONTACT = "| Office | Customs | Head | Kim | (02-1) |\n| --- | --- | --- | --- | --- |\n| | Division 2 | Staff | Lee | (02-2) |"

    @pytest.mark.parametrize("new", [
        "| Office | Customs | Head | Kim (02-1) |\n| --- | --- | --- | --- |\n| | Division 2 | Staff | Lee (02-2) |",
        "| Office | Customs<br>Division 2 | Head | Kim | (02-1) |\n| --- | --- | --- | --- | --- |\n"
        "| Office | Customs<br>Division 2 | Staff | Lee | (02-2) |",
        "| Office | Customs | Head |\n| --- | --- | --- |\n\nKim (02-1) Division 2 Staff Lee (02-2)",
        "Office Customs Head Kim (02-1) Division 2 Staff Lee (02-2)",
    ])
    def test_neighbours_put_into_one_cell_or_a_table_made_text(self, new):
        assert corrected(self._CONTACT, new) is None

    def test_neighbours_joined_in_a_table_that_grew(self):
        rows = "| Kim | 02-120 | Head |\n| Lee | 02-130 | Staff |"
        old = "Name\n\nPhone\n\nPost\n\n" + rows.replace("\n", "\n| --- | --- | --- |\n")
        head = "| Name | Phone | Post |\n| --- | --- | --- |\n"

        assert corrected(old, head + rows) is not None
        assert corrected(old, head + "| Kim 02-120 | | Head |\n| Lee 02-130 | | Staff |") is None

    def test_the_number_of_an_item_goes_with_its_name(self):
        old = "| 1. | Alphabet | 4,72 |\n| --- | --- | --- |\n| 2. | Nestle | 3,78 |\n\n3. Novo\n\n2,21"
        assert corrected(old, "| 1. Alphabet | 4,72 |\n| --- | --- |\n| 2. Nestle | 3,78 |\n| 3. Novo | 2,21 |") is not None

    def test_a_note_read_as_the_last_row_leaves_the_table(self):
        note = "Note: 1) without the branches"
        old = _TABLE + f"\n| {note} | |"

        assert corrected(old, f"{_TABLE}\n\n{note}") == f"{_TABLE}\n\n{note}"

    def test_a_line_beside_the_table_read_as_a_column_leaves_it(self):
        old = "| Size | Order | All have a groove |\n| --- | --- | --- |\n| E10 | 7485K | on each face |\n| E12 | 7487K | of the drive. |"
        table = "| Size | Order |\n| --- | --- |\n| E10 | 7485K |\n| E12 | 7487K |"

        assert corrected(old, f"{table}\n\nAll have a groove on each face of the drive.") is not None

    def test_a_comment_of_the_model_is_not_text(self):
        assert corrected(_LINES, f"{_TABLE}\n\n<!-- the header was apart -->") == _TABLE
        assert corrected(f"{_LINES}\n\nNote", f"{_TABLE}\n\n<!-- Note -->") is None


class TestOnAPage:
    def test_the_words_of_the_page_have_no_spaces_or_marks(self):
        words = page_words([{"text": "1,250", "x0": 1, "top": 2, "x1": 3, "bottom": 4}, {"text": " * ", "x0": 0, "top": 0, "x1": 0, "bottom": 0}])

        assert words == (("1,250", 1, 2, 3, 4),)

    def test_every_document_comes_back_as_it_is_without_edits(self):
        text = convert(builder.pdf_bytes(), "a.pdf").text

        assert apply_edits(text, [], (), _NONE) == text


class TestHostileAnswers:
    """The text of a document is in the question, so an answer can be anything. It costs a moment and changes nothing."""

    @pytest.mark.parametrize("answer", [
        "[" * 100_000, '{"edits": ' + "[" * 100_000, "{" * 50_000 + "}" * 50_000,
    ])
    def test_nesting(self, answer):
        assert read_answer(answer) is None

    @pytest.mark.parametrize("new", [
        "<table>" * 20_000, "<table><tr>" + "<td>" * 20_000, "|" * 100_000, "| " * 50_000 + "\n" + "| " * 50_000,
        "<table><tr>" + '<td rowspan="150" colspan="150"></td>' * 500 + "</tr></table>", "<td " + "rowspan=1 " * 20_000 + ">", "&#" * 50_000,
        "](" * 50_000, "#" * 100_000, "\\" * 100_000,
    ])
    def test_forms(self, new):
        assert corrected(_LINES, new) is None

    def test_a_mark_in_every_cell(self):
        """Each `$` was looked for among all the others, and the table refused for what that cost."""
        rows = [("Item", "Sum", "Last")] + [(f"n{row}x", f"$ {10_000 + 2 * row}", f"$ {10_001 + 2 * row}") for row in range(400)]
        words = tuple((word, 100.0 * col + 20 * at, 20.0 * row, 100.0 * col + 20 * at + 15, 20.0 * row + 10)
                      for row, cells in enumerate(rows) for col, cell in enumerate(cells) for at, word in enumerate(cell.split()))
        lines = ["| " + " | ".join(cells) + " |" for cells in rows]
        table = "\n".join([lines[0], "| --- | --- | --- |", *lines[1:]])

        assert corrected("\n\n".join(cell for cells in rows for cell in cells), table, words) is not None

    def test_a_page_of_one_word(self):
        """Each cell was looked for at each of its words: 40 seconds for a page of 24,000."""
        words = [("a", 10.0, 10.0, 20.0, 20.0)] * 24_000
        cells = " | ".join("a " * 2_000 + f"b{number}" for number in range(12))
        page = _Page(words)

        assert all(page.spot(("a" * 2_000) + f"b{number}") is None for number in range(12))
        assert page._steps < 330_000
        assert corrected("a b", f"| {cells} |\n| --- |", words) is None

    def test_comments_that_are_not_closed(self):
        assert corrected("a 1\n\nb 2", "<!--" * 50_000) is None   # 25 seconds once

    def test_a_table_of_one_value(self):
        rows = "\n".join("| " + " | ".join(["0"] * 40) + " |" for _ in range(40))
        old = rows.replace("\n", "\n" + "| --- " * 40 + "|\n", 1)

        assert corrected(old + "\n\nNote A", old + "\n| Note | A |" + " |" * 38) is not None

    def test_a_thousand_edits_for_one_block(self, monkeypatch):
        tried = []
        monkeypatch.setattr("opendockit._table_edits.corrected", lambda *args: tried.append(args))
        apply_edits("one\n\ntwo", [Edit((0,), "x")] * 1_000, (), re.compile("(?!)"))

        assert len(tried) == 2
