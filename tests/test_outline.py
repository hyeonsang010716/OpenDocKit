"""`ConversionResult.outline`: the headings and tables of the text, read back from it (`outline.py`)."""

import asyncio
from dataclasses import replace
from io import BytesIO
import pickle

from openpyxl import Workbook
import pytest

from opendockit import ConvertOptions, OutlineItem, convert, describe_images
from opendockit.markdown import TableGrid
from opendockit.models import ConversionResult, DocumentFormat, Section, SectionKind
from opendockit.outline import blocks
from tests import builder
from tests.timing import fastest


def _markdown(text: str) -> ConversionResult:
    return convert(text.encode(), "a.md")


def _html(body: str, **options) -> ConversionResult:
    return convert(f"<html><body>{body}</body></html>".encode(), "a.html", ConvertOptions(**options))


def _document(text: str, format: DocumentFormat = DocumentFormat.DOCX) -> ConversionResult:
    """A result of one section holding `text`, as a reader of `format` would have written it."""
    return ConversionResult(format, text, [Section(SectionKind.DOCUMENT, 1, text)])


def _written(result: ConversionResult) -> list[str]:
    return [result.text[item.start:item.end] for item in result.outline()]


def _titles(result: ConversionResult) -> list[tuple[int | None, str | None, tuple[str, ...]]]:
    return [(item.level, item.title, item.path) for item in result.outline()]


def _workbook(*sheets: tuple[str, list[list[object]]]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for title, rows in sheets:
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


_SPANNED = "<table><tr><th colspan=2>Budget</th></tr><tr><td>a</td><td>1</td></tr></table>"


class TestOffsets:
    """`text[start:end]` is the heading or the table, and every line that is not blank is in one block."""

    _DOCUMENTS = [
        ("a.docx", builder.docx_bytes), ("a.docx", builder.docx_with_images), ("a.pptx", builder.pptx_bytes),
        ("a.xlsx", lambda: _workbook(("One", [["a", "b"], [1, 2]]), ("Two", [["c", "d"], [3, 4]]))),
        ("a.pdf", builder.pdf_with_images), ("a.hwpx", builder.hwpx_with_images),
        ("a.html", lambda: f"<h1>T</h1><p>x</p>{_SPANNED}<ul><li>y{_SPANNED}</li></ul><pre># no\n\n| a |</pre>".encode()),
        ("a.md", lambda: b"# T\n\n```\n# no\n```\n\na | b\n- | -\n1 | 2\n\n> # quoted\n"),
    ]

    @pytest.mark.parametrize("options", [{}, {"page_markers": False}, {"max_chars": 60}, {"max_chars": 7}, {"max_chars": 0}])
    @pytest.mark.parametrize(("name", "make"), _DOCUMENTS)
    def test_the_blocks_cover_the_text(self, name, make, options):
        result = convert(make(), name, ConvertOptions(**options))

        position = 0
        for block in blocks(result):
            assert not result.text[position:block.start].strip()
            assert result.text[block.start:block.end].strip()
            assert (block.start == 0 or result.text[block.start - 1] == "\n") and result.text[block.end:block.end + 1] in ("", "\n")
            position = block.end
        assert not result.text[position:].strip()

    def test_asking_changes_nothing(self):
        result = convert(builder.docx_with_images(), "a.docx")
        before = pickle.dumps(result)

        assert result.outline() == result.outline()
        assert pickle.dumps(result) == before

    def test_after_a_description_the_places_are_those_of_the_new_text(self):
        class Reader:
            async def describe(self, image):
                return "A chart of sales\n\n| Q | Sales |\n| --- | --- |\n| 1 | 120 |"

        result = convert(builder.docx_with_images(), "a.docx")
        described = asyncio.run(describe_images(result, Reader()))

        assert len(described.text) > len(result.text)
        assert all(part.lstrip("> ").startswith(("#", "|", "<table>")) for part in _written(described))

    def test_a_text_that_was_replaced_is_read_as_one_piece(self):
        result = replace(_html("<h1>Old</h1>"), text="# New\n\ntext")

        assert result.outline() == [OutlineItem("heading", "New", 1, (), 0, 5, SectionKind.DOCUMENT, 1)]

    def test_an_empty_result(self):
        assert convert(b"  ", "a.txt").outline() == []
        assert ConversionResult(DocumentFormat.DOCX, "").outline() == []
        assert ConversionResult(DocumentFormat.DOCX, "# A").outline()[0].title == "A"


class TestHeadings:
    def test_the_title_is_as_it_is_written(self):
        result = _html("<h1>The new plan</h1><h2>C #</h2><h3><a href='https://e.com'>Link</a></h3>")

        assert [(item.level, item.title) for item in result.outline()] == [
            (1, "The new plan"), (2, "C #"), (3, "[Link](https://e.com)")]
        assert _written(result) == ["# The new plan", "## C #", "### [Link](https://e.com)"]

    def test_number_signs_in_code_are_none(self):
        assert _html("<h1>A</h1><pre># comment\n## more</pre>").outline()[1:] == []

    @pytest.mark.parametrize(("name", "text"), [("a.txt", "# a comment\n| a | b |\n| --- | --- |\n| 1 | 2 |"), ("a.py", "# TODO\nx = 1")])
    def test_plain_text_has_none(self, name, text):
        result = convert(text.encode(), name)

        assert result.format is DocumentFormat.TEXT and result.text == text
        assert result.outline() == []

    def test_forms_only_an_author_writes(self):
        result = _markdown("## Closed ##\n\n   # Indented\n\n#no space\n\n####### seven\n\n#\n\n# #\n\n~~~\n# code\n~~~\n")

        assert [(item.level, item.title) for item in result.outline()] == [(2, "Closed"), (1, "Indented")]

    def test_in_a_list_or_a_quotation(self):
        """A fifth of the headings of real web pages stand there: menus and cards are lists."""
        result = _html("<h2>Shops</h2><ul><li><h3>Address</h3><p>Seoul</p></li></ul><blockquote><h3>Said</h3><p>x</p></blockquote>")

        assert _written(result) == ["## Shops", "- ### Address", "> ### Said"]
        assert [item.title for item in result.outline()] == ["Shops", "Address", "Said"]

    def test_in_the_description_of_a_picture_there_is_none(self):
        """What a vision model wrote over a part of a picture is no part of the document. A page it read is."""
        result = _document("# Report\n\n> [Image] A poster\n>\n> ## Big sale\n>\n> | a | b |\n> | --- | --- |\n> | 1 | 2 |\n\n> ## Quoted\n\n"
                           "<!-- Text read from image -->\n## Scanned")

        assert [(item.kind, item.title) for item in result.outline()] == [
            ("heading", "Report"), ("table", None), ("heading", "Quoted"), ("heading", "Scanned")]

    def test_settings_and_comments_of_a_markdown_file_have_none(self):
        result = _markdown("---\n# set by hand\ntitle: x\n---\n\n# A\n\n<!--\n# old\n-->\n\n<!-- open\n\n# B\n\n    # code\n\n\t| a |\n\t| - |\n")

        assert [item.title for item in result.outline()] == ["A", "B"]

    def test_an_underlined_title_of_a_markdown_file(self):
        result = _markdown("2025.5.12\n=======\ntext\n\nlast cell\n---\n\na line\nof two\n======\n\n=====\n=====\n")

        assert _titles(result) == [(1, "2025.5.12", ())]
        assert _written(result) == ["2025.5.12\n======="]

    def test_a_line_of_equals_signs_in_another_document_is_text(self):
        assert _html("<p>Santa Fiora<br>======</p>").outline() == []


class TestPaths:
    def test_a_heading_stands_under_those_of_lower_levels_before_it(self):
        result = _html("<h1>A</h1><h3>A.1</h3><h2>A.2</h2><table><tr><td>x</td><td>y</td></tr></table><h1>B</h1>")

        assert _titles(result) == [(1, "A", ()), (3, "A.1", ("A",)), (2, "A.2", ("A",)), (None, None, ("A", "A.2")), (1, "B", ())]

    def test_a_sheet_is_the_heading_of_what_is_on_it_and_ends_the_one_before(self):
        result = convert(_workbook(("Sales", [["a", "b"], [1, 2]]), ("Costs", [["c", "d"], [3, 4]])), "a.xlsx")

        assert [(item.kind, item.path, item.section_kind, item.section_index) for item in result.outline()] == [
            ("heading", (), SectionKind.SHEET, 1), ("table", ("Sheet: Sales",), SectionKind.SHEET, 1),
            ("heading", (), SectionKind.SHEET, 2), ("table", ("Sheet: Costs",), SectionKind.SHEET, 2)]

    def test_on_a_slide_everything_stands_under_its_title_whatever_the_level(self):
        sections = [Section(SectionKind.SLIDE, 1, "# Big\n\n## Small", "One"), Section(SectionKind.SLIDE, 2, "text\n\n# Other")]
        result = ConversionResult(DocumentFormat.PPTX, "## Slide 1: One\n\n# Big\n\n## Small\n\n## Slide 2\n\ntext\n\n# Other", sections)

        assert _titles(result) == [(2, "Slide 1: One", ()), (1, "Big", ("Slide 1: One",)), (2, "Small", ("Slide 1: One", "Big")),
                                   (2, "Slide 2", ()), (1, "Other", ("Slide 2",))]

    def test_a_message_of_a_mailbox_is_the_heading_of_what_is_in_it(self):
        """Its own headings can be of a higher level than the one the converter gives it."""
        result = _document("## Message 1\n\n# Sales\n\n## Forwarded message\n\n# Costs\n\n## Message 2\n\n# More", DocumentFormat.HTML)

        assert [(item.title, item.path) for item in result.outline()] == [
            ("Message 1", ()), ("Sales", ("Message 1",)), ("Forwarded message", ("Message 1",)),
            ("Costs", ("Message 1", "Forwarded message")), ("Message 2", ()), ("More", ("Message 2",))]

    def test_the_messages_are_named_as_the_mail_reader_names_them(self):
        mail = "From a@b.c Mon Jan  1 00:00:00 2024\nSubject: {0}\nContent-Type: text/html\n\n<h1>{0}</h1><p>x</p>\n\n"
        result = convert((mail.format("One") + mail.format("Two")).encode(), "a.mbox")

        assert [(item.title, item.path) for item in result.outline()] == [
            ("Message 1", ()), ("One", ("Message 1",)), ("Message 2", ()), ("Two", ("Message 2",))]

    def test_a_heading_in_a_quotation_holds_to_its_end(self):
        result = _html("<h2>A</h2><blockquote><h1>Q</h1><h2>Q.1</h2></blockquote><h3>A.1</h3>")

        assert _titles(result) == [(2, "A", ()), (1, "Q", ("A",)), (2, "Q.1", ("A", "Q")), (3, "A.1", ("A",))]

    def test_a_heading_of_a_page_holds_on_the_next(self):
        sections = [Section(SectionKind.PAGE, 1, "# Chapter"), Section(SectionKind.PAGE, 2, "## Part")]
        result = ConversionResult(DocumentFormat.PDF, "<!-- Page 1 -->\n\n# Chapter\n\n<!-- Page 2 -->\n\n## Part", sections)

        assert [(item.title, item.path, item.section_index) for item in result.outline()] == [
            ("Chapter", (), 1), ("Part", ("Chapter",), 2)]


class TestTables:
    def test_both_kinds_the_converter_writes(self):
        result = _html(f"<table><tr><td>a</td><td>b</td></tr><tr><td>1|2</td><td>3</td></tr></table><p>x</p>{_SPANNED}")

        first, second = _written(result)
        assert first == "| a | b |\n| --- | --- |\n| 1\\|2 | 3 |"
        assert second.startswith("<table>\n<tr>") and second.endswith("</table>")

    def test_a_table_in_a_table_is_part_of_it(self):
        grid, inner = TableGrid(), TableGrid()
        for row, cells in enumerate((("a", "b"), ("c", "d"))):
            for col, cell in enumerate(cells):
                inner.place(row, col, cell)
        for row, cells in enumerate((("x", grid.embed(inner)), ("y", "z"))):
            for col, cell in enumerate(cells):
                grid.place(row, col, cell)
        text = grid.render()
        assert text.count("<table>") == 2

        assert _written(_document(f"{text}\n\nafter\n\n{text}")) == [text, text]

    def test_tables_one_after_another_are_two(self):
        assert len(_html(f"{_SPANNED}{_SPANNED}").outline()) == 2

    @pytest.mark.parametrize("text", ["<table>", "<table> starts a table\n\n<tr> a row", "<table>\n<tr>\n\nis how one begins"])
    def test_a_tag_in_prose_is_no_table(self, text):
        """It would have taken all that follows with it."""
        result = _markdown(f"{text}\n\n# Next\n\ntext")

        assert [item.title for item in result.outline()] == ["Next"]

    @pytest.mark.parametrize("text", ["<table>\n<tr> is how one starts", "<table><tr><td> opens one\n\n# Next\n\n</table> ends it",
                                      "<table>\n</table>", "- |\n- |\n- |"])
    @pytest.mark.parametrize("exceeded", [False, True])
    def test_in_what_the_converter_writes_only_its_own_form_is_one(self, text, exceeded):
        """Also in a section before the one that was cut."""
        result = replace(_document(f"{text}\n\n# Last\n\ntext"), exceeded=exceeded)

        assert [item.kind for item in result.outline()] == ["heading"] * (1 + text.count("# Next"))

    def test_tables_of_neighbouring_items_are_two(self):
        item = "- | a | b |\n  | --- | --- |\n  | 1 | 2 |"

        assert _written(_markdown(f"{item}\n{item}\n\n> | a |\n> | --- |\n| b |\n| --- |\n")) == [
            item, item, "> | a |\n> | --- |", "| b |\n| --- |"]

    @pytest.mark.parametrize("table", ["<table>\n\n<tr><td>a</td></tr>\n</table>", "<table border=1>\n<!-- x -->\n<tr>\n<td>\n# in a cell\n</td></tr></table>",
                                       "<TABLE><COL>\n<TR><TD>a</TABLE>"])
    def test_html_tables_an_author_wrote(self, table):
        assert _written(_markdown(f"x\n\n{table}\n\ny")) == [table]

    def test_a_table_cut_at_the_limit_reaches_to_the_end(self):
        rows = "".join(f"<tr><td>{n}</td><td>{n}</td></tr>" for n in range(50))
        result = _html(f"<p>before</p><table><tr><th colspan=2>T</th></tr>{rows}</table>", max_chars=200)

        assert result.exceeded and "</table>" not in result.text
        (item,) = result.outline()
        assert (item.kind, item.end) == ("table", len(result.text))

    def test_forms_only_an_author_writes(self):
        result = _markdown("a | b\n:- | -:\n1 | 2\nafter\n\n- | x | y |\n  | --- | --- |\n  | 1 | 2 |\n\na | b | c\n--- | ---\n\na\n---\n")

        assert _written(result) == ["a | b\n:- | -:\n1 | 2", "- | x | y |\n  | --- | --- |\n  | 1 | 2 |"]


class TestCut:
    """A text that stops at the limit: what stood open there is what it was."""

    def test_code_is_code_up_to_the_cut(self):
        page = "<h1>A</h1><pre># one\nx = 1\n# two\n| a | b |\n| --- | --- |\n| 1 | 2 |\n</pre><h1>B</h1>"
        whole = _html(page)
        assert [item.title for item in whole.outline()] == ["A", "B"]

        for limit in range(len(whole.text)):
            assert [item.title for item in _html(page, max_chars=limit).outline() if item.title not in ("A", "B")] == []

    def test_every_cut_of_a_table_is_a_table_to_the_end(self):
        whole = _html(f"<p>before</p>{_SPANNED}<p>after</p>")
        start, end = whole.outline()[0].start, whole.outline()[0].end

        for limit in range(start + len("<table>\n<"), end):
            result = _html(f"<p>before</p>{_SPANNED}<p>after</p>", max_chars=limit)
            assert [(item.kind, item.start, item.end) for item in result.outline()] == [("table", start, len(result.text))]


@pytest.mark.timing
class TestTime:
    """Text written to make the reading slow takes time in proportion to its length."""

    @pytest.mark.parametrize("unit", ["<table>\n<tr>\n", "<table><tr>", "# a #\n", "```\n", "| a |\n", "| a |\n| --- |\n", "a" + " " * 40,
                                      "#" + " " * 40, "|" + "-" * 40, "> " * 20 + "\n", "# " + "# " * 20 + "\n", "===\n", "\\|", "<!--\n", "- " * 20 + "\n",
                                      "<table>\n<tr></tr>\n", "> [Image] a\n", "1. "])
    def test_hostile_text_takes_linear_time(self, unit):
        def result(size: int) -> ConversionResult:
            text = unit * (size // len(unit))
            return _document(text, DocumentFormat.MARKDOWN)

        small, large = result(100_000), result(800_000)
        assert fastest(large.outline) < 8 * 3 * max(fastest(small.outline), 0.005)
