"""Headings a vision model names, put into the text of a page (docs/decisions/headings-by-model.md)."""

import json
import re

import pytest

from opendockit._heading_edits import Named, headings_of, read_headings, with_headings, with_levels, without_marks
from opendockit._table_edits import Edit, apply_edits, split_blocks


_PICTURE = re.compile("<<picture>>")


def _with(text: str, *named: tuple[tuple[int, ...], str]) -> str:
    return with_headings(text, dict(enumerate(split_blocks(text))), [Named(blocks, title) for blocks, title in named], _PICTURE)


class TestRead:
    def test_the_list_in_any_wrapping(self):
        answer = '```json\n{"headings": [{"blocks": [2, 1, 2], "text": "Scope"}]}\n```'
        assert read_headings(answer) == [Named((1, 2), "Scope")]

    def test_one_of_another_form_is_left_out(self):
        named = ["Scope", {"blocks": [], "text": "a"}, {"blocks": ["1"], "text": "b"}, {"blocks": [1]}, {"blocks": [True], "text": "c"},
                 {"blocks": [1], "text": "d"}]
        assert read_headings(json.dumps({"headings": named})) == [Named((1,), "d")]

    @pytest.mark.parametrize("named", [["Scope"], [{"blocks": "0", "text": "Scope"}], [None, 3]])
    def test_a_list_of_nothing_that_can_be_read_does_not_say_there_is_none(self, named):
        assert read_headings(json.dumps({"headings": named})) is None
        assert read_headings('{"headings": []}') == []

    @pytest.mark.parametrize("answer", ["", "none", "{}", '{"headings": null}', '{"edits": []}', '{"headings": [', "[" * 9000 + "{}"])
    def test_none_to_read(self, answer):
        assert read_headings(answer) is None


class TestHeadings:
    def test_a_line_alone_becomes_one(self):
        assert _with("Scope\n\nThe text of it.", ((0,), "Scope")) == "## Scope\n\nThe text of it."

    def test_a_line_over_its_text_is_set_off(self):
        assert _with("Before it.\nScope\nThe text of it.\nMore.", ((0,), "Scope")) == "Before it.\n\n## Scope\n\nThe text of it.\nMore."

    def test_several_lines_are_one(self):
        assert _with("A title set\nover two lines\nThe text.", ((0,), "A title set over two lines")) == \
            "## A title set over two lines\n\nThe text."

    def test_one_over_two_blocks(self):
        assert _with("A title set\n\nover two lines\n\nThe text.", ((0, 1), "A title set over two lines")) == \
            "## A title set over two lines\n\nThe text."

    def test_one_of_the_rules_keeps_its_level(self):
        assert _with("### Scope\n\nThe text.", ((0,), "Scope")) == "### Scope\n\nThe text."

    def test_one_of_the_rules_the_model_does_not_name_is_text(self):
        assert _with("## Page 3 of 9\n\nThe text.") == "Page 3 of 9\n\nThe text."

    def test_a_mark_the_document_holds_is_escaped_again(self):
        assert _with("## # of people\n\nThe text.") == "\\# of people\n\nThe text."
        assert _with("\\# of people\n\nThe text.", ((0,), "# of people")) == "## # of people\n\nThe text."

    @pytest.mark.parametrize("line", ["## ```", "## ---", "## ~~~ code", "## ***"])
    def test_one_that_would_mark_something_else_stays(self, line):
        assert _with(f"{line}\n\nThe text.") == f"{line}\n\nThe text."

    @pytest.mark.parametrize("line", ["The <br> element", "a \\# b", "\\\\server", "snake_case_name", "2 * 3"])
    def test_every_sign_of_the_line_stays(self, line):
        """`<br>` and a backslash can be the text of the document."""
        assert _with(f"{line}\n\nThe text.", ((0,), line)) == f"## {line}\n\nThe text."
        assert _with(f"## {line}\n\nThe text.", ((0,), line)) == f"## {line}\n\nThe text."
        assert _with(f"## {line}\n\nThe text.") == f"{line}\n\nThe text."

    def test_emphasis_stays(self):
        assert _with("**Scope**\n\nThe text.", ((0,), "Scope")) == "## **Scope**\n\nThe text."

    def test_the_second_of_two_alike(self):
        assert _with("Scope\n\nText.\n\nScope\n\nText.", ((2,), "Scope")) == "Scope\n\nText.\n\n## Scope\n\nText."
        assert _with("Scope\nText.\nScope\nText.", ((0,), "Scope"), ((0,), "Scope")) == "## Scope\n\nText.\n\n## Scope\n\nText."


class TestNotTaken:
    """Where the name is not whole lines of text, nothing is marked."""

    @pytest.mark.parametrize(("text", "named"), [
        ("Scope. The text of it goes on.\n\nMore.", ((0,), "Scope.")),   # the rest of the line would be in the heading
        ("Scope\n\nMore.", ((0,), "The scope")),   # another text
        ("Scope\n\nMore.", ((1,), "Scope")),   # another block
        ("Scope\n\nMore.", ((7,), "Scope")),
        ("Scope\n\nMore.", ((0,), "")),
        ("Scope\n\nMore.", ((0,), "**")),
        ("One\nbetween\nTwo\n\nMore.", ((0,), "One Two")),   # text would be moved
        ("| Scope |\n| --- |\n| a |", ((0,), "| Scope |")),
        ("<table>\n<tr><td>a</td></tr>\n</table>", ((0,), "<table>")),
        ("```\nScope\n```", ((0,), "Scope")),
        ("One\n\nTwo\n\nMore.", ((0,), "One Two")),   # past the blocks it names
        ("One\n***\nTwo", ((0,), "One Two")),
        ("<<picture>> Scope\n\nMore.", ((0,), "<<picture>> Scope")),
    ])
    def test_the_text_stays(self, text, named):
        assert _with(text, named) == text

    def test_a_comment_of_a_code_block_is_no_heading(self):
        text = "```\n# a comment\n```\n\n## Scope"
        assert [heading.title for heading in headings_of(text)] == ["Scope"]
        assert _with(text) == "```\n# a comment\n```\n\nScope" and without_marks(text) == "```\n# a comment\n```\n\nScope"


class TestAfterATable:
    def test_the_blocks_are_found_where_they_went(self):
        text = "Sales\n\nRegion\n\nUnits\n\nNorth\n\n9\n\nCosts\n\nThe text."
        applied = apply_edits(text, [Edit((1, 2, 3, 4), "| Region | Units |\n| --- | --- |\n| North | 9 |")], (), _PICTURE)
        assert len(applied.taken) == 1
        assert [applied.text[slice(*applied.places[block])] for block in (0, 5, 6)] == ["Sales", "Costs", "The text."]
        assert all(applied.text[slice(*applied.places[block])].startswith("| Region") for block in (1, 2, 3, 4))
        assert with_headings(applied.text, applied.places, [Named((0,), "Sales"), Named((5,), "Costs")], _PICTURE) == \
            "## Sales\n\n| Region | Units |\n| --- | --- |\n| North | 9 |\n\n## Costs\n\nThe text."

    def test_a_title_the_rules_had_read_into_the_table(self):
        text = "Before.\n\n| Costs | |\n| --- | --- |\n| Region | Units |\n| North | 9 |\n\nAfter."
        applied = apply_edits(text, [Edit((1,), "Costs\n\n| Region | Units |\n| --- | --- |\n| North | 9 |")], (), _PICTURE)
        assert len(applied.taken) == 1
        assert "\n\n## Costs\n\n| Region" in with_headings(applied.text, applied.places, [Named((1,), "Costs")], _PICTURE)


class TestLevels:
    def test_each_gets_its_own(self):
        assert with_levels("# a\n\ntext\n\n### b\n\n## c", [2, None, 9]) == "## a\n\ntext\n\n### b\n\n###### c"


class TestHostileAnswers:
    def test_the_cost_of_many_names_is_bounded(self):
        text = "\n".join("ab" for _ in range(4000))
        named = read_headings(json.dumps({"headings": [{"blocks": [0], "text": "ab " * 4000}] * 5000}))
        assert len(named) == 300
        assert with_headings(text, {0: (0, len(text))}, named, _PICTURE) == text
