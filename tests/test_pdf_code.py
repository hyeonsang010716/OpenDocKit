"""Pinned for docs/decisions/pdf-code.md: a listing of code on a PDF page is a code block with its indentation, and text in
a font of fixed pitch that is no code is read as it was (`_pdf_code`)."""

from __future__ import annotations

from io import BytesIO
import re

import pytest

from opendockit import ConvertOptions, convert


_PROSE = ("The program reads the lines of a file one after the other, leaves out those",
          "that only hold a comment, and hands the others to the part that called it.")
_READER = ("def read(path):",
           "    with open(path) as lines:",
           "        for line in lines:",
           "            if line.startswith('#'):",
           "                continue",
           "            yield line.strip()")


_SENTENCE = "Please write the title of the paper as follows:"
_NOTE = "what the reader does here with the line it has read"
_TITLE = "\\title{<your title>}"
_IN_LEFT = ("The first thing a reader of such a file has to do", "is to open it, which may fail when it was moved or", "when another program holds it. The function below",
            "leaves that to the one who called it: an error in", "the middle of a run is seen at once there, and it is", "clear what was read until then and what was not.")
_IN_RIGHT = ("What was read has to be kept somewhere, and a list", "does well for this as long as the files are small.", "A class of its own takes no more lines than that,",
             "and leaves room for a check of what is put into it", "later on, without a change in any of the places that", "hand something over to it, however many they are.")


def _pdf(*parts, size: float = 9.0, outline: tuple[str, ...] = (), then=None) -> bytes:
    """Pages of parts, one under the other: a tuple of lines is set in Courier with its spaces moved over and not drawn, as a
    typesetter does; a string is a line of text; None starts a page."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    y = 780.0
    for part in parts:
        if part is None:
            pdf.showPage()
            y = 780.0
            continue
        if isinstance(part, str):
            pdf.setFont("Times-Roman", 11)
            pdf.drawString(60, y, part)
            y -= 14
            continue
        y -= 8
        pdf.setFont("Courier", size)
        for line in part:
            for match in re.finditer(r"\S+(?: \S+)*", line):
                pdf.drawString(66 + match.start() * size * 0.6, y, match.group())
            if line in outline:
                pdf.bookmarkPage(line)
                pdf.addOutlineEntry(line, line, 0)
            y -= size * 1.25
        y -= 8
    if then is not None:
        then(pdf)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _text(*parts, **more) -> str:
    return convert(_pdf(*parts, **more), "a.pdf", ConvertOptions(page_markers=False)).text


_HANGUL = "HYGothic-Medium"


def _mixed(pdf, x: float, y: float, *runs: tuple[str, str], size: float = 9.0, hangul: float = 9.0) -> None:
    """A line drawn run by run, each `(font, text)` right after the one before it. The spaces of a run in Courier are moved
    over; a run in another font is drawn as it is, so it holds none."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont

    if _HANGUL not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(UnicodeCIDFont(_HANGUL))
    for font, text in runs:
        if font != "Courier":
            own = hangul if font == _HANGUL else size
            pdf.setFont(font, own)
            pdf.drawString(x, y, text)
            x += pdf.stringWidth(text, font, own)
            continue
        pdf.setFont(font, size)
        for match in re.finditer(r"\S+", text):
            pdf.drawString(x + match.start() * size * 0.6, y, match.group())
        x += len(text) * size * 0.6


def _listing_at(pdf, y: float, lines: tuple[str, ...], size: float = 9.0, left: float = 66) -> float:
    """The lines of a listing drawn from `y` down; the height the next line would stand at."""
    for line in lines:
        _mixed(pdf, left, y, ("Courier", line), size=size)
        y -= size * 1.25
    return y


def _block(*lines: str) -> str:
    return "\n".join(("```", *lines, "```"))


_THREE_LISTINGS = [part for _ in range(3) for part in (_READER, _PROSE[0])]


class TestListing:
    def test_indentation_is_kept(self) -> None:
        text = _text(*_PROSE, _READER, *_PROSE)
        assert _block(*_READER) in text
        assert text.count("```") == 2
        assert text.startswith(_PROSE[0]) and text.endswith(_PROSE[1])

    def test_a_comment_is_no_heading_and_has_no_backslash(self) -> None:
        listing = ("# read the file", "import os", "", "print(os.name)")
        assert _block(*listing) in _text(*_PROSE, listing, *_PROSE)

    def test_two_blank_lines_between_functions_stay(self) -> None:
        listing = ("def one():", "    return 1", "", "", "def two():", "    return 2")
        assert _block(*listing) in _text(*_PROSE, listing, *_PROSE)

    def test_comments_in_a_column_are_no_table(self) -> None:
        listing = ("x = 5                 # an attribute of the class",
                   "y = Ten()             # an instance of the other",
                   "z = Ten().value       # what the instance holds",
                   "w = Ten().other       # and what else it holds")
        assert _block(*listing) in _text(*_PROSE, listing, *_PROSE)

    def test_what_a_session_answers_belongs_to_it(self) -> None:
        listing = ("$ git status", "On branch main", "nothing to commit, working tree clean")
        assert _block(*listing) in _text(*_PROSE, listing, *_PROSE)

    def test_settings_on_two_indentations(self) -> None:
        listing = ("server:", "  host: 0.0.0.0", "  ports:", "    - 80", "    - 443")
        assert _block(*listing) in _text(*_PROSE, listing, *_PROSE)

    def test_output_beside_listings_is_a_listing(self) -> None:
        output = ("Color.RED", "Color.BLUE", "  and the rest")
        listings = [part for _ in range(3) for part in (_READER, _PROSE[0])]
        assert _block(*output) in _text(*_PROSE, *listings, output, *_PROSE)
        assert "```" not in _text(*_PROSE, output, *_PROSE)

    def test_more_output_than_code(self) -> None:
        """What the programs printed holds more lines than the programs: it does not weigh against the pitch of the code."""
        output = ("Color.RED", "Color.BLUE", "  and the rest", "Color.GREEN", "  and no more")
        listings = [part for _ in range(3) for part in (_READER, _PROSE[0])]
        outputs = [part for _ in range(4) for part in (output, _PROSE[1])]
        text = _text(*_PROSE, *listings, *outputs, *_PROSE)
        assert text.count(_block(*output)) == 4 and text.count(_block(*_READER)) == 3

    def test_more_text_than_code_in_the_pitch(self) -> None:
        """Three short listings in a document that sets its quotations in the same font: what holds no statement is no listing."""
        quotation = ("the successful experience and avoid repeating the", "errors from failed experience", "that we have seen in the years before")
        output = ("Color.RED", "Color.BLUE", "  and the rest")
        listings = [part for _ in range(3) for part in (_READER[:2], _PROSE[0])]
        quotations = [part for _ in range(3) for part in (quotation, _PROSE[1])]
        text = _text(*_PROSE, *listings, *quotations, output, *_PROSE)
        assert text.count("```") == 6 and _block(*output) not in text
        assert _block(*output) in _text(*_PROSE, *listings, *quotations[:2], output, *_PROSE)
        assert _block(*output) in _text(*_PROSE, *listings, *quotations[:4], output, *_PROSE), "as many lines of text as of code"
        two = [part for _ in range(4) for part in (quotation[:2], _PROSE[1])]
        assert _block(*output) not in _text(*_PROSE, *listings, *two, output, *_PROSE), "text of two lines weighs: eight lines of it and six of code"

    def test_single_lines_of_text_in_the_pitch_do_not_weigh(self) -> None:
        """A line of its own in the font of the code is a path, a command or a line a paragraph quotes: seven of them and six lines of code."""
        output = ("Color.RED", "Color.BLUE", "  and the rest")
        listings = [part for _ in range(3) for part in (_READER[:2], _PROSE[0])]
        quoted = [part for _ in range(7) for part in (("the successful experience and avoid repeating the",), _PROSE[1])]
        text = _text(*_PROSE, *listings, *quoted, output, *_PROSE)
        assert _block(*output) in text and text.count("```") == 8

    @pytest.mark.parametrize("name", ["\\title", "--title", "%title"])
    @pytest.mark.parametrize(("sentence", "at"), [(_SENTENCE, 60), (_SENTENCE, 75), ("and", 60), ("", 60)],
                             ids=["a sentence", "a sentence that begins a paragraph, set in", "one word", "nothing"])
    def test_a_name_in_the_margin_beside_the_text(self, sentence: str, at: float, name: str) -> None:
        """The name of a command in the margin, in the font of the code, beside the sentence that says what follows: with
        the line under that sentence it is no listing, which would be written before the sentence. A word is no sentence."""
        def named(pdf) -> None:
            pdf.setFont("Courier", 9)
            pdf.drawString(60 - 10 * 5.4, 400, name)
            pdf.drawString(60, 380, _TITLE)  # where the text of the page begins
            pdf.setFont("Times-Roman", 11)
            pdf.drawString(at, 400, sentence)

        text = _text(*_PROSE, *_THREE_LISTINGS, then=named).replace("\\%", "%").replace("\\-", "-")
        assert text.count(_block(*_READER)) == 3
        if sentence == _SENTENCE:
            assert text.count("```") == 6 and text.endswith(f"{name}\n\n{sentence}\n\n{_TITLE}")
        else:
            assert _block(name, " " * 10 + _TITLE) in text

    @pytest.mark.parametrize("left", [60, 59.5, 60.5], ids=["where the text begins", "half a point left of it", "half a point right of it"])
    def test_a_listing_goes_on_under_a_name_in_the_margin(self, left: float) -> None:
        """The name stands under a listing and beside the sentence after it: the listing ends there, the line under the
        sentence is no line of it, and nothing is moved."""
        def named(pdf) -> None:
            under = _listing_at(pdf, 420, _READER, left=left) - 10
            pdf.setFont("Courier", 9)
            pdf.drawString(left - 10 * 5.4, under, "\\email")
            pdf.drawString(left, under - 20, "\\email{<your address>}")
            pdf.setFont("Times-Roman", 9)
            pdf.drawString(60, under, "Inside it you can write the address of each of the authors with")
            pdf.drawString(30, 100, "12")  # a mark in the margin reaches into no text

        text = _text(*_PROSE, *_THREE_LISTINGS, then=named)
        assert text.count(_block(*_READER)) == 4 and text.count("```") == 8
        assert text.endswith("```\n\n\\email\n\nInside it you can write the address of each of the authors with\n\n\\email{<your address>}\n\n12")

    def test_a_name_under_a_listing_beside_a_paragraph(self) -> None:
        """The paragraph beside the name goes on under it, so that no line of code follows the name: the name is still no line
        of the listing over it, whose lines it set in by as far as the margin is wide."""
        def named(pdf) -> None:
            under = _listing_at(pdf, 420, _READER, left=60) - 10
            pdf.setFont("Courier", 9)
            pdf.drawString(60 - 10 * 5.4, under, "\\email")
            pdf.setFont("Times-Roman", 9)
            pdf.drawString(60, under, "Inside it you can write the address of each of the authors, and")
            pdf.drawString(60, under - 11, "the address of the institute they work at after that.")

        text = _text(*_PROSE, *_THREE_LISTINGS, then=named)
        assert text.count(_block(*_READER)) == 4 and text.count("```") == 8

    @pytest.mark.parametrize(("over", "under", "cut"), [
        ("result = compute(first, second, third)", "x = 1", True), ("x = 1", "result = compute(first, second, third)", True), ("x = 1", "x = 1", False),
    ], ids=["over the sentence beside the name", "under it", "neither"])
    def test_the_text_beside_a_name_stands_over_or_under_a_line_of_the_block(self, over: str, under: str, cut: bool) -> None:
        """The line of the block right over the name, or the one right under it, reaches as far as the sentence beside the name."""
        def named(pdf) -> None:
            pdf.setFont("Courier", 9)
            pdf.drawString(60, 420, over)
            pdf.drawString(60 - 10 * 5.4, 400, "\\title")
            pdf.drawString(60, 380, under)
            pdf.setFont("Times-Roman", 9)
            pdf.drawString(150, 400, _SENTENCE)

        text = _text(*_PROSE, *_THREE_LISTINGS, then=named)
        assert (_block(" " * 10 + over, "\\title", " " * 10 + under) in text) != cut
        assert not cut or text.endswith(f"{_block(over)}\n\n\\title\n\n{_SENTENCE}\n\n{_block(under)}")

    def test_the_code_under_a_name_keeps_its_own_left_edge(self) -> None:
        """The first line under the name is set in, the second is not: the block they make begins where the second does."""
        def named(pdf) -> None:
            pdf.setFont("Courier", 9)
            pdf.drawString(60 - 10 * 5.4, 400, "\\title")
            pdf.drawString(60 + 4 * 5.4, 380, _TITLE)
            pdf.drawString(60, 368.75, "\\maketitle")
            pdf.setFont("Times-Roman", 9)
            pdf.drawString(60, 400, _SENTENCE)

        assert _text(*_PROSE, *_THREE_LISTINGS, then=named).endswith(f"\\title\n\n{_SENTENCE}\n\n" + _block("    " + _TITLE, "\\maketitle"))

    @pytest.mark.parametrize(("lefts", "wide", "found"), [
        ((60, 60, 60), True, True), ((60, 60), True, False), ((60, 60, 60, 60, 60), False, False),
        ((59.6, 60, 60.4), True, True), ((59.2, 60, 60.8), True, False), ((60, 60, 60, 75, 75, 75), True, True),
        ((60, 60, 60, -30, -30, -30), True, True), ((60, 60, 60, 40), True, False), ((60, 60, 60, 59), True, False),
        ((60, 60, 60, 59.4), True, True),
    ], ids=["three wider lines", "two", "short lines", "to a point", "further apart", "the leftmost of two such places",
            "left of it, lines of fixed pitch", "a line of text reaches over it from the left",
            "from a point left of it", "from less than a point"])
    def test_where_the_text_of_a_page_begins(self, lefts: tuple[float, ...], wide: bool, found: bool) -> None:
        """Where three of the wider lines that are not of fixed pitch begin, to a point, and no line of text reaches over from
        the left. A page without such a place has no margin, and the name and the line under it are one block, as they were."""
        def draw(pdf) -> None:
            for at, left in enumerate(lefts):
                pdf.setFont(*(("Times-Roman", 9) if left > 0 else ("Courier", 9)))
                pdf.drawString(abs(left), 790 - 14 * at, _PROSE[0] if wide else "to the one that called it.")
            for at in range(3):
                _listing_at(pdf, 690 - 90 * at, _READER)
                pdf.setFont("Times-Roman", 9)
                pdf.drawString(100, 612 - 90 * at, "and then")
            pdf.setFont("Courier", 9)
            pdf.drawString(60 - 10 * 5.4, 400, "\\title")
            pdf.drawString(60, 380, _TITLE)
            pdf.setFont("Times-Roman", 9)
            pdf.drawString(75, 400, _SENTENCE)

        text = _text(then=draw)
        assert text.count(_block(*_READER)) == 3
        assert (_block("\\title", " " * 10 + _TITLE) in text) != found
        assert not found or f"\\title\n\n{_SENTENCE}\n\n{_TITLE}" in text

    @pytest.mark.parametrize(("beside", "set_in"), [
        ((("Times-Roman", 9, 50, 400, "12"),), 0),
        ((("Times-Roman", 9, 45, 400, "see the title of the paper"),), 0),
        ((("Times-Roman", 9, 300, 400, "see the next part"),), 0),
        ((("Times-Roman", 9, 60, 400, _SENTENCE),), 34),
        ((("Times-Roman", 9, 60, 400, _SENTENCE), ("Times-Roman", 9, 50, 100, "1234")), 0),
        ((("Courier", 6, 60, 400, "(see the next part)"),), 0),
        ((("Times-Roman", 11, 60, 400, _SENTENCE), ("Courier", 6, 400, 400, "(see the next part)")), 0),
        ((("Times-Roman", 9, 60, 409, "The line over the name is not beside it."),), 0),
    ], ids=["a mark in the margin", "a line that begins in the margin", "far to the right", "a sentence that ends before the code begins",
            "a sentence, on a page with a mark that reaches from the margin into the text", "a mark in a smaller font of fixed pitch", "a sentence, and a mark of fixed pitch", "a line higher"])
    def test_what_is_no_text_beside_a_name_in_the_margin(self, beside: tuple[tuple, ...], set_in: int) -> None:
        """No line of the text stands between the name and the line under it: they are one block, as they were."""
        def named(pdf) -> None:
            pdf.setFont("Courier", 9)
            pdf.drawString(60 - 10 * 5.4, 400, "\\title")
            pdf.drawString(60 + set_in * 5.4, 380, _TITLE)
            pdf.drawString(60, 360, "\\maketitle" if set_in else "")
            for font, size, at, height, words in beside:
                pdf.setFont(font, size)
                pdf.drawString(at, height, words)

        under = [" " * 10 + "\\maketitle"] if set_in else []
        assert _block("\\title", " " * (10 + set_in) + _TITLE, *under) in _text(*_PROSE, *_THREE_LISTINGS, then=named)

    @pytest.mark.parametrize(("name_at", "code_at"), [(3, 57), (33, 60), (60 - 6 * 5.4, 60), (12, 66), (8.5, 62.5)],
                             ids=["code that begins three points left of the text", "a name that reaches into the text",
                                  "a name that ends where the text begins", "code that is set in", "code that is set in by less than a character"])
    def test_what_is_no_name_in_the_margin(self, name_at: float, code_at: float) -> None:
        """A line that reaches from the margin into the text is no name and stands beside none, a name ends before the text,
        and the code under it begins where the text does: the lines are one block, as they were."""
        def named(pdf) -> None:
            pdf.setFont("Courier", 9)
            pdf.drawString(name_at, 400, "\\title")
            pdf.drawString(code_at, 380, _TITLE)
            pdf.setFont("Times-Roman", 9)
            pdf.drawString(100, 400, _SENTENCE)

        text = _text(*_PROSE, *_THREE_LISTINGS, then=named)
        assert _block("\\title", " " * round((code_at - name_at) / 5.4) + _TITLE) in text

    def test_lines_left_of_the_text_one_under_the_other_are_no_names(self) -> None:
        """A listing in a column of its own, left of the text, and a line of fixed pitch of the other column right under it:
        the last line of the listing ends before the text with a line of the text beside it, but the line over it is no
        line of the text. A name stands alone between such lines."""
        lines = ("total = 0", "for n in range(10):", "    total += n", "print(total)", "rest = total % 7", "print(rest)")

        def draw(pdf) -> None:
            pdf.setFont("Helvetica-Bold", 12)
            pdf.drawString(60, 780, "Summing up")
            _listing_at(pdf, 754, lines, left=310 - 46 * 5.4)
            pdf.setFont("Courier", 9)
            pdf.drawString(310, 754 - 6 * 11.25, "print(total, file=log)")
            pdf.setFont("Times-Roman", 9)
            for at, row in enumerate((0, 1, 5, 9, 10, 11)):
                pdf.drawString(310, 754 - 11.25 * row, _IN_RIGHT[at])

        assert _block(*lines, " " * 46 + "print(total, file=log)") in _text(then=draw)

    @pytest.mark.parametrize("font", [_HANGUL, "Times-Roman"])
    @pytest.mark.parametrize("left", [66, 60])
    def test_three_comments_beside_short_lines_that_begin_at_one_place(self, left: float, font: str) -> None:
        """Three comments, each a fifth of the page wide, begin where the lines under them do: no text of the page begins
        there, and the lines they stand beside are lines of the listing."""
        opens = "{ //" if font == _HANGUL else "{"
        lines = ("while (more(reader))", opens, "        step(reader);", "}", "if (count > limit)", opens, "        stop(reader);", "}",
                 "else", opens, "        print(reader);", "}", "return count;")
        words = (("\ud30c\uc77c\uc758 \ub05d\uc5d0 \uc774\ub97c \ub54c\uae4c\uc9c0 \ud55c \uc904\uc529 \uc77d\ub294\ub2e4",) * 3 if font == _HANGUL
                 else ("// until the end of the file, a line at a time",) * 3)

        def draw(pdf) -> None:
            _listing_at(pdf, 420, lines, left=left)
            for at, row in enumerate((1, 5, 9)):
                _mixed(pdf, left + 8 * 5.4, 420 - row * 11.25, (font, words[at]))

        text = _text(*_PROSE, _READER, *_PROSE, then=draw)
        assert text.count("```") == 4 and re.search(r"```\nwhile \(more\(reader\)\)\n\{.*\n        step\(reader\);\n\}\nif \(count > limit\)\n\{.*\n"
                                                    r"        stop\(reader\);\n\}\nelse\n\{.*\n        print\(reader\);\n\}\nreturn count;\n```", text)


    @pytest.mark.parametrize(("lines", "row", "column"), [
        (("config = {", "  name: 'reader',", "  lines: [", "    1, 2, 3", "  ]", "}", "start(config);"), 5, 2),
        (("while (true)", "{", "    line = read(file);", "    if (line == NULL) break;", "}", "return count(lines);"), 1, 12),
        (("{", "    line = read(file);", "    if (line == NULL) break;", "}", "return count(lines);"), 0, 6),
    ], ids=["a line that ends before the text, under the listing", "over a line that begins in it", "the first line of the listing"])
    def test_a_note_beside_a_short_line_where_the_text_is_set_in(self, lines: tuple[str, ...], row: int, column: int) -> None:
        """Three paragraphs begin set in and go on with a short line: the text of the page is found further right than it
        begins, and `}` of a listing that begins with the text ends before it. The listing it closes or opens does not."""
        def draw(pdf) -> None:
            y = 780.0
            for at in range(3):
                pdf.setFont("Times-Roman", 11)
                pdf.drawString(75, y, "The program reads the lines of a file one after the other and hands them")
                pdf.drawString(60, y - 14, "to the one that called it.")
                y -= 28
                if at == 1:
                    top = y - 6
                    y = _listing_at(pdf, top, lines, left=60) - 6
                    pdf.setFont("Times-Roman", 9)
                    pdf.drawString(60 + column * 5.4, top - row * 11.25, "what the reader does here")

        text = _text(then=draw)
        assert _block(*lines) in text and text.count("```") == 2

    @pytest.mark.parametrize(("lines", "notes", "margin", "cut"), [
        (("{", "   line = read(file);", "   if (line == NULL) break;", "}"), {0: _NOTE, 3: "the end"}, False, True),
        (("{", "   line = read(file);", "   if (line == NULL) break;", "}"), {0: "the start", 3: "the end"}, False, False),
        (("{", "   line = read(file);", "   if (line == NULL) break;", "}"), {0: _NOTE}, False, False),
        (("{", "   line = read(file);", "   if (line == NULL) break;", "}"), {3: _NOTE}, False, False),
        (("{", "    line = read(file);", "    if (line == NULL) break;", "}"), {0: _NOTE, 3: "the end"}, False, False),
        (("{", "   line = read(file);", "   if (line == NULL) break;", "return count(lines);"), {0: _NOTE}, False, False),
        (("{", *("   line = read(file);",) * 3, "}", "{", *("   line = read(file);",) * 3, "}"), dict.fromkeys((0, 4, 5, 9), _NOTE), False, False),
        (("{", "   line = read(file);", "   if (line == NULL) break;", "}"), {0: _NOTE, 3: "the end"}, True, False),
    ], ids=["a sentence and a word", "words", "the last bracket has none", "the first has none", "the lines between begin right of the text",
            "a line of the listing reaches into the text", "two of them one under the other", "a line of the text begins in the margin"])
    def test_a_short_line_left_of_the_text_with_a_note_beside_it(self, lines: tuple[str, ...], notes: dict[int, str], margin: bool,
                                                                 cut: bool) -> None:
        """Known gap: every line of text of the page begins at one place and the listing begins left of it. Its brackets end
        before the text and are taken out of it, both before the lines between them, when each has a note beside it, one
        of the notes is as wide as a sentence, the lines between begin where the text does, to a point, and no line of
        the listing reaches into the text. A page whose paragraphs go on left of where they begin has no such place."""
        def draw(pdf) -> None:
            y = 780.0
            for at in range(3):
                pdf.setFont("Times-Roman", 11)
                pdf.drawString(75, y, "The program reads the lines of a file one after the other and hands them")
                pdf.drawString(58.8, y - 14, "to the one that called it." if margin else "")
                y -= 28
                if at == 1:
                    top = y - 6
                    y = _listing_at(pdf, top, lines, left=58.8) - 6
                    pdf.setFont("Times-Roman", 9)
                    for row, note in notes.items():
                        pdf.drawString(58.8 + 6 * 5.4, top - row * 11.25, note)

        text = _text(then=draw)
        assert (_block(*lines) in text) != cut
        assert not cut or f"{_NOTE}\n\n" + _block(*(line.strip() for line in lines[1:-1])) in text

    @pytest.mark.parametrize(("ends", "cut"), [(0.5, False), (1.5, True)], ids=["half a point before the text", "a point and a half"])
    def test_two_names_and_where_the_second_ends(self, ends: float, cut: bool) -> None:
        """Two names, each over its line, the second with a word beside it. Where that one ends closer than a point to the text
        it is no name, and neither is the first."""
        def named(pdf) -> None:
            pdf.setFont("Courier", 9)
            pdf.drawString(6, 420, "\\email")
            pdf.drawString(60, 408.75, "\\email{<your address>}")
            pdf.drawString(60 - ends - 4 * 5.4, 397.5, "\\url")
            pdf.drawString(60, 386.25, "\\url{<your page>}")
            pdf.setFont("Times-Roman", 9)
            pdf.drawString(75, 420, _SENTENCE)
            pdf.drawString(75, 397.5, "and")

        text = _text(*_PROSE, *_THREE_LISTINGS, then=named)
        assert ("\\email\n\nPlease" in text) == ("\\url\n\nand\n\n" in text) == cut

    def test_a_note_beside_a_line_where_the_text_stands_in_another_column(self) -> None:
        """The column of the listing holds a title and no line of text, and the text of the page begins in the column to its
        right: every line of the listing ends before it, and the note beside one of them is no sentence of that text."""
        lines = ("total = 0", "for n in range(10):", "    total += n", "print(total)", "result = compute(total, n) + offset_of(total)", "print(result)")

        def draw(pdf) -> None:
            pdf.setFont("Helvetica-Bold", 12)
            pdf.drawString(60, 780, "Summing up")
            _listing_at(pdf, 754, lines, left=60)
            pdf.setFont("Helvetica", 8)
            pdf.drawString(60 + 16 * 5.4, 754 - 3 * 11.25, "prints 45")
            pdf.setFont("Times-Roman", 9)
            for at, line in enumerate(_IN_RIGHT + _IN_LEFT):
                pdf.drawString(310, 780 - 11 * at, line)

        text = _text(then=draw)
        assert _block(*lines) in text and text.count("```") == 2

    def test_a_piece_half_a_line_lower_is_no_piece_of_the_line(self) -> None:
        """Where the lines are put in order and where they join a row, one line is the same thing."""
        lines = ("def add(total):", "    x = 1", "    total = total + x * 2", "    return total")

        def draw(pdf) -> None:
            _listing_at(pdf, 420, lines)
            pdf.setFont("Courier", 9)
            pdf.drawString(66 + 30 * 5.4, 420 - 11.25 - 4, "# one")

        text = _text(*_PROSE, _READER, *_PROSE, then=draw)
        assert "    x = 1\n" + " " * 30 + "# one\n" in text

    @pytest.mark.parametrize("left", [66, 60], ids=["a listing that is set in", "one that begins where the text does"])
    def test_a_note_beside_a_line_with_a_name_in_the_margin(self, left: float) -> None:
        """Known gap: the name is a piece of the line it stands beside. The row ends where its last piece does, in the text, and
        the note beside it cuts nothing."""
        def noted(pdf) -> None:
            _listing_at(pdf, 420, ("while (true)", "{", "    line = read(file);", "    if (line == NULL) break;", "}"), left=left)
            pdf.setFont("Courier", 9)
            pdf.drawString(left - 10 * 5.4, 420 - 11.25, "\\loop")
            pdf.setFont("Times-Roman", 9)
            pdf.drawString(left + 3 * 5.4, 420 - 11.25, "the loop begins")

        text = _text(*_PROSE, _READER, *_PROSE, then=noted)
        assert text.count("```") == 4 and re.search(r"```\n +while \(true\)\n[^`]*\{\n +line = read\(file\);\n +if \(line == NULL\) break;\n +\}\n```", text)

    @pytest.mark.parametrize(("row", "font", "beside"), [
        ("{", "Times-Roman", "// until the file ends"),
        ("{ //", _HANGUL, "\ud30c\uc77c\uc758 \ub05d\uae4c\uc9c0"),
    ], ids=["a comment of its own", "the words of a comment"])
    def test_a_comment_beside_a_short_line_of_a_listing(self, row: str, font: str, beside: str) -> None:
        """The line under it begins where the short line has ended, under its comment: it is the next line of the listing."""
        def commented(pdf) -> None:
            _listing_at(pdf, 420, ("while (true)", row, "        line = read(file);", "        if (line == NULL) break;", "}"))
            _mixed(pdf, 66 + (len(row) + 3) * 5.4, 420 - 11.25, (font, beside))

        text = _text(*_PROSE, _READER, *_PROSE, then=commented)
        assert re.search(r"```\nwhile \(true\)\n\{.*\n        line = read\(file\);\n        if \(line == NULL\) break;\n\}\n```", text)

    @pytest.mark.parametrize(("lines", "at"), [
        (("def add(total):", "    x = 1", "    total = total + x * 2 + offset", "    return total"), 66 + 11 * 5.4),
        (("while (true)", "{", "    line = read(file);", "    if (line == NULL) break;", "}"), 400),
        (("while (true)", "{", "    line = read(file);", "    if (line == NULL) break;", "}"), -(66 + 6 * 5.4)),
    ], ids=["the next line begins under the line", "far to the right", "a mark in a smaller font of fixed pitch"])
    def test_text_beside_a_line_that_the_next_line_is_not_under(self, lines: tuple[str, ...], at: float) -> None:
        def explained(pdf) -> None:
            _listing_at(pdf, 420, lines)
            pdf.setFont(*(("Times-Roman", 9) if at > 0 else ("Courier", 6)))
            pdf.drawString(abs(at), 420 - 11.25, "what it starts with" if at > 0 else "(see 1)")

        assert _block(*lines) in _text(*_PROSE, _READER, *_PROSE, then=explained)

    @pytest.mark.parametrize(("lines", "row", "column", "left"), [
        (("while (true)", "{", "    line = read(file);", "    if (line == NULL) break;", "}", "return count(lines);"), 4, 6, 66),
        (("while (true)", "{", "    line = read(file);", "    if (line == NULL) break;", "}", "return count(lines);"), 1, 3, 66),
        (("def load(path):", "    try:", "        f = open(path)", "    except OSError:", "        return None", "    return f.read()"), 1, 10, 66),
        (("if (count > limit)", "    stop(reader);", "else", "    line = read(file, count);", "return line;"), 2, 8, 66.3),
        (("if (count > limit)", "    stop(reader);", "else", "    line = read(file, count);", "return line;"), 2, 8, 30),
        (("if (count > limit) {", "        stop(reader);", "}", "return count;"), 2, 30 / 5.4, 30),
        (("if (x)", "{", "    y = read(file);", "    z = read(file);"), 1, 4, 60 - 4 * 5.4),
    ], ids=["a closing brace", "an opening brace", "try", "else, where the next line begins at its end", "code that begins in the margin",
            "a note where the text begins, beside code that begins left of it", "a line that reaches two characters into the text"])
    def test_a_note_beside_a_short_line_of_a_listing(self, lines: tuple[str, ...], row: int, column: float, left: float) -> None:
        """The note stands over the line that follows the short one, or under the one before it, and the listing stays whole:
        the short line stands in no margin."""
        def noted(pdf) -> None:
            for at, line in enumerate(lines):
                _mixed(pdf, left, 420 - at * 11.25, ("Courier", line))
            pdf.setFont("Times-Roman", 9)
            pdf.drawString(left + column * 5.4, 420 - row * 11.25, "what the reader does here")

        text = _text(*_PROSE, _READER, *_PROSE, then=noted)
        assert _block(*lines) in text and text.count("```") == 4, "the short line stands in no margin, or the line after it not in the text"

    def test_a_quotation_beside_listings(self) -> None:
        quotation = ("the successful experience and avoid repeating the", "errors from failed experience")
        listings = [part for _ in range(3) for part in (_READER, _PROSE[0])]
        text = _text(*_PROSE, *listings, quotation, *_PROSE)
        assert text.count(_block(*_READER)) == 3 and text.count("```") == 6

    def test_a_line_of_dots_is_no_leader(self) -> None:
        listing = ("print('..........')", "x = '..............'")
        assert _block(*listing) in _text(*_PROSE, listing, *_PROSE)

    def test_a_fence_in_the_listing_does_not_end_it(self) -> None:
        listing = ("text = read()", "```", "x = 1", "```", "y = f(x)")
        assert "\n".join(("````", *listing, "````")) in _text(*_PROSE, listing, *_PROSE)

    def test_a_comment_in_another_script_stays_on_its_line(self) -> None:
        def korean(pdf) -> None:
            from reportlab.pdfbase import pdfmetrics
            from reportlab.pdfbase.cidfonts import UnicodeCIDFont

            pdfmetrics.registerFont(UnicodeCIDFont("HYGothic-Medium"))
            pdf.setFont("Courier", 9)
            pdf.drawString(66, 400, "total = a + b  #")
            pdf.drawString(66, 388.75, "print(total)")
            pdf.setFont("HYGothic-Medium", 9)
            pdf.drawString(66 + 17 * 5.4, 400, "합계")

        assert _block("total = a + b  # 합계", "print(total)") in _text(*_PROSE, _READER, *_PROSE, then=korean)


    def test_a_comment_that_comes_before_the_code_of_its_line(self) -> None:
        """The comments stand in a column of their own, and their Hangul is a little taller than the code: by its middle, each
        comes before the code of its own line."""
        def draw(pdf) -> None:
            for index, (code, comment) in enumerate((("def area(w, h):", "\ub113\uc774"), ("    return w * h", "\uacf1\ud55c\ub2e4"),
                                                     ("print(area(2, 3))", "\ucd9c\ub825"))):
                y = 600 - index * 11.25
                _mixed(pdf, 66, y, ("Courier", code))
                _mixed(pdf, 66 + 22 * 5.4, y, ("Courier", "# "), (_HANGUL, comment), hangul=10.5)

        assert _block("def area(w, h):       # \ub113\uc774", "    return w * h      # \uacf1\ud55c\ub2e4",
                      "print(area(2, 3))     # \ucd9c\ub825") in _text(*_PROSE, *_PROSE, then=draw)

    def test_the_lines_of_a_page_row_by_row(self) -> None:
        from opendockit.extractors._pdf_code import _row_by_row
        from opendockit.extractors._pdf_model import _Line

        def piece(top: float, at: int, text: str, height: float = 10.0) -> _Line:
            return _Line(top=top, bottom=top + height, x0=6.0 * at, x1=6.0 * (at + len(text)), text=text, size=10, typed=(6.0, 6.0 * at, text, ""))

        lines = [piece(98.5, 40, "# one", 12.0), piece(100, 0, "x = 1"), piece(99.6, 20, "+ y", 10.5), piece(112, 0, "z = 2"), piece(110.5, 40, "# two", 12.0),
                 piece(103.5, 60, "lower")]
        assert [line.text for line in _row_by_row(lines)] == ["x = 1", "+ y", "# one", "lower", "z = 2", "# two"]

        def order(*pieces: _Line) -> str:
            return " ".join(line.text for line in _row_by_row(list(pieces)))

        assert order(piece(100, 9, "b"), piece(102.9, 0, "a")) == "a b" and order(piece(100, 9, "b"), piece(103.1, 0, "a")) == "b a", "0.3 of a height"
        assert order(piece(96, 9, "b", 8.0), piece(97, 0, "a", 12.0)) == "b a", "of the lower of the two heights: 3 points are more than 0.3 of 8"
        assert order(piece(96, 9, "b", 8.0), piece(96, 0, "a", 12.0)) == "a b"
        assert order(piece(94, 9, "b", 12.0), piece(99, 0, "a", 8.0)) == "b a", "whichever of the two comes first"
        assert order(piece(98, 5, "a", 4.0), piece(90.5, 9, "b", 20.0), piece(92, 0, "c", 20.0)) == "a b c", "the lowest of the row, not the last"
        assert order(piece(100, 5, "a"), piece(102.5, 9, "b"), piece(105, 0, "c")) == "a b c", "from the first piece of the row, not from the last"
        assert order(piece(90, 5, "a", 20.0), piece(98.5, 9, "b", 4.0), piece(92, 0, "c", 20.0)) == "a b c", "of the lowest height of the row"

    def test_code_that_prints_another_script(self) -> None:
        """The words between the quotes are most of the letters of these lines, and they are code."""
        def draw(pdf) -> None:
            _mixed(pdf, 66, 600, ("Courier", "total = 3000 + 2000"))
            _mixed(pdf, 66, 588.75, ("Courier", 'print("'), (_HANGUL, "\uae08\uc561\uc740\uc0bc\ucc9c\uc6d0\uc785\ub2c8\ub2e4"), ("Courier", '")'))
            _mixed(pdf, 66, 577.5, ("Courier", 'print("'), (_HANGUL, "\ud569\uacc4\ub294\uc624\ucc9c\uc6d0\uc785\ub2c8\ub2e4"), ("Courier", '", total)'))

        assert _block("total = 3000 + 2000", 'print("\uae08\uc561\uc740\uc0bc\ucc9c\uc6d0\uc785\ub2c8\ub2e4")',
                      'print("\ud569\uacc4\ub294\uc624\ucc9c\uc6d0\uc785\ub2c8\ub2e4", total)') in _text(*_PROSE, *_PROSE, then=draw)

    def test_the_sums_of_a_session_hold_no_letter(self) -> None:
        listing = (">>> 12 + 5", "17", ">>> 12 - 5", "7")
        text = _text(*_PROSE, _READER, *_PROSE, listing, *_PROSE)
        assert _block(*listing) in text and text.count("```") == 4
        assert _text(*_PROSE, _READER, *_PROSE, tuple(line.removeprefix(">>> ") for line in listing), *_PROSE).count("```") == 2


class TestTextBesideCode:
    """A line of text that starts with a word in the font of the code is no line of the listing it stands under or over
    (`_text_goes_on`)."""

    _PARTICLE = "\ub97c\ubd80\ub974\uba74\ud30c\uc77c\uc758\uc904\uc744\ucc28\ub840\ub85c\ub3cc\ub824\uc900\ub2e4"

    @staticmethod
    def _chars(*given: tuple[str, str, float]) -> list[dict]:
        """Characters of size 10, each `(text, font, gap before it in characters)`, in a font 0.6 of the size wide."""
        chars, x = [], 0.0
        for text, font, gap in given:
            x += gap * 6.0
            for char in text:
                chars.append({"fontname": font, "text": char, "x0": x, "x1": x + (6.0 if char.isascii() else 10.0), "size": 10.0})
                x = chars[-1]["x1"]
        return chars

    @pytest.mark.parametrize("ends", [((_HANGUL, _PARTICLE), ("Times-Roman", ".")), ((_HANGUL, _PARTICLE[:6]), ("Times-Roman", "3"), (_HANGUL, _PARTICLE[6:])),
                                      ((_HANGUL, _PARTICLE[:6]), ("Times-Roman", "API"), (_HANGUL, _PARTICLE[6:]))], ids=["full stop", "figure", "letters"])
    @pytest.mark.parametrize("under", [True, False], ids=["under", "over"])
    def test_a_sentence_that_starts_with_a_name_of_the_code(self, ends, under: bool) -> None:
        def draw(pdf) -> None:
            if under:
                _mixed(pdf, 66, _listing_at(pdf, 600, _READER), ("Courier", "read(path)"), *ends)
            else:
                _mixed(pdf, 66, 600, ("Courier", "read(path)"), *ends)
                _listing_at(pdf, 600 - 11.25, _READER)

        text = _text(*_PROSE, *_PROSE, then=draw)
        assert _block(*_READER) in text and text.count("```") == 2
        assert sum(1 for line in text.splitlines() if line.startswith("read(path)") and line.endswith(("\ub2e4", "\ub2e4."))) == 1

    def test_a_sentence_with_a_space_after_its_first_word_and_a_full_stop(self) -> None:
        def draw(pdf) -> None:
            _mixed(pdf, 66, _listing_at(pdf, 600, _READER), ("Courier", "yield "), (_HANGUL, self._PARTICLE[1:]), ("Times-Roman", "."))

        text = _text(*_PROSE, *_PROSE, then=draw)
        assert _block(*_READER) in text and text.count("```") == 2

    @pytest.mark.parametrize("lines", [
        ("def read(path):", '    """', ("    path", "\uc5d0\uc788\ub294\ud30c\uc77c\uc744\uc77d\ub294\ub2e4"), '    """', "    return open(path)"),
        ("/*", (" * n", "\ubc88\uc9f8\uc904\uc744\ub3cc\ub824\uc900\ub2e4"), " */", "line = read(file, n);"),
        ("$ cd work", ("$ mkdir test_", "\ud3f4\ub354"), "$ ls"),
    ], ids=["a docstring", "a comment over lines", "a name that ends in Hangul"])
    def test_a_line_of_code_that_ends_in_another_script(self, lines) -> None:
        """A particle right after a name does not say text: the body of a docstring reads the same."""
        def draw(pdf) -> None:
            for at, line in enumerate(lines):
                _mixed(pdf, 66, 600 - at * 11.25, *([("Courier", line)] if isinstance(line, str) else [("Courier", line[0]), (_HANGUL, line[1])]))

        text = _text(*_PROSE, _READER, *_PROSE, then=draw)
        assert _block(*(line if isinstance(line, str) else "".join(line) for line in lines)) in text and text.count("```") == 4

    def test_what_a_program_printed_in_another_script_stays(self) -> None:
        """Every sign of the line is typed: it is no sentence, though a particle follows its first word."""
        def draw(pdf) -> None:
            _mixed(pdf, 66, _listing_at(pdf, 600, _READER), ("Courier", "76"), (_HANGUL, "\uc740"), ("Courier", "("), (_HANGUL, "\ub294"),
                   ("Courier", ")6"), (_HANGUL, "\uc758\ubc30\uc218"), ("Courier", "."))

        assert _block(*_READER, "76\uc740(\ub294)6\uc758\ubc30\uc218.") in _text(*_PROSE, *_PROSE, then=draw)

    def test_the_conditions_one_by_one(self) -> None:
        from opendockit.extractors._pdf_code import _as_typed

        def typed(*given: tuple[str, str, float]) -> bool:
            return _as_typed(self._chars(*given), {"Fixed": 0.6}) is not None

        text = "\uc744\uc4f4\ub2e4"
        assert not typed(("f(n)", "Fixed", 0), (text, "Text", 0), (".", "Text", 0))
        assert not typed(("return", "Fixed", 0), (text, "Text", 1), (".", "Text", 0)), "a space after the first word, a full stop of the text"
        assert not typed(("f(n)", "Fixed", 0), (text, "Text", 0), ("3", "Text", 0)) and not typed(("f(n)", "Fixed", 0), (text, "Text", 0), ("API", "Text", 0))
        assert not typed(("f(n)", "Fixed", 0), (text, "Text", 0), ("(", "Fixed", 0), (text, "Text", 0), (".", "Text", 0)), "one sign of the text after one of the code"
        assert not typed(("f(n)", "Fixed", 0), (text, "Text", 0), (".", "Text", 0), (text, "Text", 0), (")", "Fixed", 0)), "one sign of the text before one of the code"
        assert not typed(("f(n)", "Fixed", 0), (text, "Text", 0), ("`", "Text", 0)), "no quote mark"
        assert not typed(("f(n)", "Fixed", 0), (text, "Text", 0), ('"', "Text", 0), (text, "Text", 0), (".", "Text", 0)), "what follows a quote mark is asked"
        assert _as_typed(self._chars(("f(n)", "Fixed", 0), (text, "Text", 0), (".", "Wide", 0)), {"Fixed": 0.6, "Wide": 0.7}) is None, "a wider font of fixed pitch"
        assert not typed(("f(n)", "Fixed", 0), (text, "Text", 0), (".", "Text", 0), (" # a", "Fixed", 0)), "before the sign of a comment"
        assert typed(("user@host:", "Fixed", 0), ("\u223c", "Signs", 0), ("$", "Text", 0), (" ls", "Fixed", 0)), "no letter of these scripts"
        assert typed(("f(n)", "Fixed", 0), (text, "Text", 0), (".", "Fixed", 0)), "the full stop is typed: what a program printed"
        assert typed(("x = 1  # f(n)", "Fixed", 0), (text, "Text", 0), (". (a)", "Text", 0)), "a comment may be set in another font as a whole"
        assert typed(('print("', "Fixed", 0), (text, "Text", 0), ('", n)  # ', "Fixed", 0), (text, "Text", 0), (" (n).", "Text", 0)), "and after a string"
        assert typed(("f(n)", "Fixed", 0), (text, "Text", 0), ("//", "Text", 0), (" (n).", "Text", 0)), "its sign too"
        assert typed(("(2)", "Fixed", 0), (text, "Text", 0), ("'", "Text", 0), ("$'", "Fixed", 0)), "a quote mark comes with the Hangul"
        assert typed(("(2)", "Fixed", 0), (text, "Text", 0), ('"', "Text", 0), ('$"', "Fixed", 0))
        assert typed(('print("', "Fixed", 0), (text, "Text", 0), ("3000.", "Text", 0), ('")', "Fixed", 0)), "inside a string that is open"
        assert typed(("print('", "Fixed", 0), (text, "Text", 0), ("3000.", "Text", 0), ("')", "Fixed", 0))
        assert not typed(('f("n")', "Fixed", 0), (text, "Text", 0), (".", "Text", 0)), "a string that is closed"
        assert typed(("r", "Fixed", 0), ("\u00e9", "Text", 0), ("pertoire = 1", "Fixed", 0)) and typed(("r", "Fixed", 0), ("\u00e9", "Text", 0))
        def with_latin_of_one_width(*given: tuple[str, str, float]) -> bool:
            return _as_typed(self._chars(*given), {"Fixed": 0.6, "Slanted": 0.6, "Text": 0.5}) is not None

        assert not with_latin_of_one_width(("f(n)", "Fixed", 0), (text, "Text", 0), (".", "Text", 0)), "a font of Hangul with Latin of one width"
        assert with_latin_of_one_width(("f(n)", "Fixed", 0), (text, "Text", 0), (".", "Slanted", 0)), "another face of the code"
        ligature = [*self._chars(("f(n)", "Fixed", 0), (text, "Text", 0)), {"fontname": "Text", "text": "\u3231\u3231", "x0": 60.0, "x1": 70.0, "size": 10.0},
                    *({"fontname": "Text", "text": char, "x0": 70.0 + 6 * at, "x1": 76.0 + 6 * at, "size": 10.0} for at, char in enumerate("#.a"))]
        assert _as_typed(ligature, {"Fixed": 0.6}) is not None, "the sign of the comment is found where it stands, behind a character of two"
        for start, gap in (("f(n)", 0), ("return", 1), ("    path", 0), ("total_", 0), ("3", 0), ('print("', 0), ("x = ", 0), ("SELECT * FROM `", 0)):
            assert typed((start, "Fixed", 0), (text, "Text", gap)), "known gap: no sign after the Hangul says whose line it is"


class TestColumns:
    """Listings in the two columns of a page are two."""
    _LEFT = ("def read(path):", "    with open(path) as f:", "        return f.read()")
    _RIGHT = ("class Store:", "    def add(self, x):", "        self.x.append(x)")

    @pytest.mark.parametrize("lower", [0.0, 60.0, 5.0])
    @pytest.mark.parametrize("offset", [0.0, 0.9, 1.7, 2.4, 3.3])
    def test_each_column_keeps_its_listing(self, lower: float, offset: float) -> None:
        def draw(pdf) -> None:
            for x, down, listing in ((60, 0.0, self._LEFT), (310 + offset, lower, self._RIGHT)):
                y = 700.0 - down
                pdf.setFont("Times-Roman", 10)
                for index in range(6):
                    pdf.drawString(x, y, (_IN_LEFT if x == 60 else _IN_RIGHT)[index])
                    y -= 12
                pdf.setFont("Courier", 8)
                y -= 6
                for line in listing:
                    pdf.drawString(x + (len(line) - len(line.lstrip())) * 4.8, y, line.lstrip())
                    y -= 10

        text = _text(then=draw)
        left, right = text.find(_block(*self._LEFT)), text.find(_block(*self._RIGHT))
        assert 0 < text.find(_IN_LEFT[-1]) < left < text.find(_IN_RIGHT[0]) < right


class TestEveryCharacter:
    """What the text of a line holds is in the code block, or there is none."""

    def test_a_hyphen_that_arrives_as_a_soft_one(self) -> None:
        from tests.builder import pdf_of_glyphs

        lines = ("x = a \xad b", "print(x \xad\xad y)", "git log \xad\xadoneline")
        runs = [(66, 700 - 12 * index, 10, line, False) for index, line in enumerate(lines)]
        text = convert(pdf_of_glyphs(runs), "a.pdf").text
        assert "a - b" in text and "--oneline" in text

    def test_the_text_as_typed_has_the_hyphen(self) -> None:
        from opendockit.extractors._pdf_code import _as_typed

        line = [{"fontname": "Any", "text": text, "x0": at * 6.0, "x1": at * 6.0 + 6, "size": 10.0} for at, text in enumerate("a \xad b")]
        assert _as_typed(line, {"Any": 0.6})[2] == "a - b"

    def test_figures_between_the_pieces_of_a_line(self) -> None:
        def draw(pdf) -> None:
            for index in range(3):
                pdf.setFont("Courier", 9)
                pdf.drawString(66, 600 - index * 11.25, f"x = f({index})")
                pdf.drawString(180, 600 - index * 11.25, f"y = g({index})")
                pdf.setFont("Times-Roman", 9)
                pdf.drawString(166, 600 - index * 11.25, str(7 + index * index))

        text = _text(*_PROSE, *_PROSE, then=draw)
        assert all(re.search(rf"\b{figure}\b", text) for figure in ("7", "8", "11"))

    def test_the_mark_of_a_note_behind_a_line(self) -> None:
        def draw(pdf) -> None:
            pdf.setFont("Courier", 10)
            pdf.drawString(66, 600, "import os")
            pdf.drawString(66, 588, "value = os.name")
            pdf.setFont("Times-Roman", 6)
            pdf.drawString(157, 596, "1")

        text = _text(*_PROSE, *_PROSE, then=draw)
        assert re.search(r"os\.name\s*(?:\^|\[\^)?1", text) or re.search(r"^1$", text, re.MULTILINE)

    def test_bullets_drawn_as_shapes(self) -> None:
        def draw(pdf) -> None:
            for index, line in enumerate(("git add .", "git commit -m x", "git push origin")):
                pdf.circle(60, 603 - index * 14, 1.6, stroke=0, fill=1)
                pdf.setFont("Courier", 10)
                pdf.drawString(70, 600 - index * 14, line)

        with_bullets = _text(*_PROSE, *_PROSE, then=draw)
        assert len(re.findall(r"^\W+ git \w+", with_bullets, re.MULTILINE)) == 3


class TestLineNumbers:
    @staticmethod
    def _numbered(numbers: tuple[str, ...]):
        def draw(pdf) -> None:
            for index, (number, line) in enumerate(zip(numbers, _READER, strict=True)):
                pdf.setFont("Times-Roman", 7)
                pdf.drawRightString(56, 600 - index * 11.25, number)
                pdf.setFont("Courier", 9)
                pdf.drawString(66 + (len(line) - len(line.lstrip())) * 5.4, 600 - index * 11.25, line.lstrip())

        return draw

    def test_the_numbers_of_the_lines_are_left_out(self) -> None:
        text = _text(*_PROSE, *_PROSE, then=self._numbered(("1", "2", "3", "4", "5", "6")))
        assert text.endswith(_block(*_READER))
        assert not re.search(r"^\d$", text, re.MULTILINE)

    @pytest.mark.parametrize("numbered_blank", [True, False])
    def test_a_blank_line_in_a_numbered_listing(self, numbered_blank: bool) -> None:
        listing = ("import os", "", "print(os.name)", "print(os.sep)", "")

        def draw(pdf) -> None:
            for index, line in enumerate(listing):
                pdf.setFont("Times-Roman", 7)
                if line or numbered_blank:
                    pdf.drawRightString(56, 600 - index * 11.25, str(index + 1))
                pdf.setFont("Courier", 9)
                pdf.drawString(66, 600 - index * 11.25, line)

        text = _text(*_PROSE, *_PROSE, then=draw)
        assert text.endswith(_block(*listing[:-1]))
        assert not re.search(r"^\d$", text, re.MULTILINE)

    def test_numbers_that_do_not_stand_under_one_another(self) -> None:
        def draw(pdf) -> None:
            for index, line in enumerate(_READER):
                pdf.setFont("Times-Roman", 7)
                pdf.drawRightString(56 - (index % 3) * 5, 600 - index * 11.25, str(index + 1))
                pdf.setFont("Courier", 9)
                pdf.drawString(66 + (len(line) - len(line.lstrip())) * 5.4, 600 - index * 11.25, line.lstrip())

        text = _text(*_PROSE, *_PROSE, then=draw)
        assert "```" not in text and all(re.search(rf"\b{number}\b", text) for number in range(1, 7))

    def test_other_figures_beside_the_lines_are_kept(self) -> None:
        text = _text(*_PROSE, *_PROSE, then=self._numbered(("7", "2", "30", "4", "5", "1")))
        assert "```" not in text
        assert all(re.search(rf"\b{number}\b", text) for number in ("7", "30"))

    def test_a_column_of_years_is_no_line_numbers(self) -> None:
        """Figures that count up, but stand well away from the lines, are the column of a table."""
        def table(pdf) -> None:
            for index, line in enumerate(("x = f(1)", "y = f(2)", "z = f(3)")):
                pdf.setFont("Courier", 9)
                pdf.drawString(60, 600 - index * 11.25, str(2019 + index))
                pdf.drawString(260, 600 - index * 11.25, line)

        text = _text(*_PROSE, *_PROSE, _READER, *_PROSE, then=table)
        assert _block(*_READER) in text
        assert all(str(year) in text for year in (2019, 2020, 2021))


class TestNoListing:
    """Text in a font of fixed pitch that is no code comes out as it does without this module."""

    @staticmethod
    def _untouched(data: bytes, monkeypatch) -> str:
        text = convert(data, "a.pdf").text
        with monkeypatch.context() as patch:
            patch.setattr("opendockit.extractors.pdf._mark_code", lambda *_: None)
            assert convert(data, "a.pdf").text == text
        assert "```" not in text
        return text

    @pytest.mark.parametrize("lines", [
        ("Released at : 2026. 11. 21. (Sat)  < 2026. 11. 20. (Fri) 14:30 >",),
        ("4567 Innovation Blvd", "San Francisco, CA 94103", "(415) 555-0199", "Store #0342 - Downtown SF", "Total: $ 100.00"),
        ("QUESTION PRESENTED", "Whether the Double Jeopardy Clause of the Fifth Amendment",
         "bars the prosecution of petitioner in federal district court.", "United States v. Denezpi, No. 18-cr-267 (June 5, 2019)"),
        ("Name:", "Date of birth:", "Address:"),
        ("Dear Sir;", "I have the honour to send you the list (see below);", "it is complete, for all I know."),
        ("<------- HOURLY STEPS ------->",),
        ("- the first item of a list", "- and the second one", "- and the third"),
    ])
    def test_text_that_is_typed(self, lines, monkeypatch) -> None:
        self._untouched(_pdf(*_PROSE, lines, *_PROSE), monkeypatch)

    @pytest.mark.parametrize("lines", [
        *((line,) for line in (
            "return the form to the office", "make sure the box is closed", "import duties are paid by the buyer", "import duties",
            "public notice is hereby given,", "cat food", "echo sounder depth", "for all purposes:", "for example:", "case number:",
            "Section(a)", "double room (two beds)", "$ in millions", "git is a system that keeps versions", "SELECT ONE OF THE FOLLOWING")),
        ("From: Mary Jones", "To: John Smith", "Date: 3 May 2021", "Subject: the call", "", "return my call before the end of the week"),
        ("To: Mary Jones", "c/o Smith & Sons;", "make cheques payable to Smith"),
        ("- Name: John Smith", "- Address: 12 High Street", "- Phone: 555 0199"),
        ("Name = John", "Date = 3 May", "Sum = 12"),
        ("- the first item", "  - one that belongs to it", "- the second item"),
        ("SELECT ONE OF THE FOLLOWING", "( ) the first of them", "( ) the second of them"),
        ("Q: What did you see (that day)?", "A: Nothing; it was dark.", "Q: And then?", "A: For a while:", "   nothing."),
        ("Smith, J. (2001). The art of it. London: Press.", "Jones, M. (1999). Of rows; and columns. Paris.", "Brown, A. (2010). Notes (new ed.)."),
        ("if you can keep your head when all about you:", "  while others wait;", "return to the start of it"),
    ])
    def test_words_of_code_in_sentences(self, lines, monkeypatch) -> None:
        self._untouched(_pdf(*_PROSE, lines, *_PROSE), monkeypatch)

    def test_a_document_that_is_typed_as_a_whole(self, monkeypatch) -> None:
        self._untouched(_pdf(_PROSE, _READER, _PROSE, _PROSE), monkeypatch)

    def test_names_of_commands_beside_what_they_do(self, monkeypatch) -> None:
        def table(pdf) -> None:
            for index, (name, what) in enumerate((("git add", "puts a file on the stage"), ("git log", "shows the commits"),
                                                  ("git push", "sends them to the server"), ("git diff", "shows what changed"))):
                pdf.setFont("Courier", 10)
                pdf.drawString(66, 600 - index * 16, name)
                pdf.setFont("Times-Roman", 10)
                pdf.drawString(200, 600 - index * 16, what)

        text = self._untouched(_pdf(*_PROSE, *_PROSE, then=table), monkeypatch)
        assert re.search(r"git push\W+sends them", text)

    def test_a_title_of_the_outline_stays_a_heading(self) -> None:
        text = _text(*_PROSE, ("Reader.read(path)",), *_PROSE, _READER, outline=("Reader.read(path)",))
        assert re.search(r"^#+ Reader\.read\(path\)$", text, re.MULTILINE)
        assert _block(*_READER) in text
        assert _block("Reader.read(path)") in _text(*_PROSE, ("Reader.read(path)",), *_PROSE, _READER)

    def test_a_command_set_as_a_title(self, monkeypatch) -> None:
        self._untouched(_pdf(*_PROSE, *_PROSE, ("git push origin",), *_PROSE, size=16), monkeypatch)

    def test_text_beside_columns_of_a_listing_keeps_its_order(self) -> None:
        text = _text(*_PROSE, _READER, *_PROSE, _READER, *_PROSE)
        assert text.count(_block(*_READER)) == 2
        assert [line for line in text.splitlines() if line in _PROSE] == [*_PROSE] * 3


class TestFixedPitch:
    def test_a_glyph_without_unicode_is_no_call(self) -> None:
        from opendockit.extractors._pdf_code import _as_typed

        def chars(*texts: str) -> list[dict]:
            return [{"fontname": "Any", "text": text, "x0": at * 6.0, "x1": at * 6.0 + 6, "size": 10.0} for at, text in enumerate(texts)]

        assert _as_typed(chars("f", "(", ")"), {"Any": 0.6}) == (6.0, 0.0, "f()", "")
        assert _as_typed(chars("(cid:0)"), {"Any": 0.6}) is None

    def test_the_widths_say_it_and_not_the_name(self) -> None:
        from opendockit.extractors._pdf_code import _fixed_fonts

        def chars(font: str, widths: dict[str, float]) -> list[dict]:
            return [{"fontname": font, "text": text, "x0": 0.0, "x1": width * 10, "size": 10.0} for text, width in widths.items()]

        fixed = chars("Any", dict.fromkeys("illumination", 0.55))
        assert _fixed_fonts(fixed) == {"Any": pytest.approx(0.55)}
        # figures are equally wide in most fonts, and wide letters alone may be
        assert _fixed_fonts(chars("Courier", dict.fromkeys("0123456789.", 0.55) | {".": 0.25})) == {}
        assert _fixed_fonts(chars("Any", dict.fromkeys("0123456789", 0.55))) == {}
        assert _fixed_fonts(chars("Any", dict.fromkeys("abdeghnopqu", 0.55))) == {}
        # the slanted face of a comment that shows a few letters only
        assert set(_fixed_fonts(fixed + chars("Any-Italic", dict.fromkeys("abc", 0.55)))) == {"Any", "Any-Italic"}
        assert set(_fixed_fonts(fixed + chars("Any-Bold", {">": 0.55}))) == {"Any", "Any-Bold"}  # that of a prompt
        assert set(_fixed_fonts(fixed + chars("Other", dict.fromkeys("abc", 0.45)))) == {"Any"}

    def test_a_listing_goes_on_through_the_converter(self) -> None:
        result = convert(_pdf(*_PROSE, _READER, *_PROSE), "a.pdf")
        assert any("            yield line.strip()" in chunk.text for chunk in result.chunks(400))
        assert result.warnings == []


class TestBrokenListings:
    def test_a_listing_a_table_takes_a_line_of_leaves_the_page_as_it_was(self, monkeypatch) -> None:
        """Three listings, each of which loses a line: the page is read again until none does, to the text without any."""
        import opendockit.extractors.pdf as pdf

        data = _pdf(*_PROSE, _READER, *_PROSE, ("x = f(1)", "y = f(2)"), *_PROSE, ("$ git push",), *_PROSE)
        with monkeypatch.context() as patch:
            patch.setattr(pdf, "_mark_code", lambda *_: None)
            before = convert(data, "a.pdf").text
        found, steps = [], pdf._find_tables_and_order

        def losing(page, stated) -> None:
            steps(page, stated)
            found.append(len(page.listings))
            code = [line for line in page.lines if line.code]
            if code:
                page.lines.remove(code[0])
                page.lines[0].text = "written on"

        monkeypatch.setattr(pdf, "_find_tables_and_order", losing)
        assert convert(data, "a.pdf").text == before
        assert found == [3, 2, 1, 0]

    def test_a_page_is_not_read_once_for_every_listing(self, monkeypatch) -> None:
        import opendockit.extractors.pdf as pdf

        listings = [part for number in range(12) for part in ((f"x{number} = f({number})", "y = g(x)"), _PROSE[0])]
        found, steps = [], pdf._find_tables_and_order

        def losing(page, stated) -> None:
            steps(page, stated)
            found.append(len(page.listings))
            if page.listings:
                page.lines.remove(next(line for line in page.lines if line.code))

        monkeypatch.setattr(pdf, "_find_tables_and_order", losing)
        assert "```" not in _text(*listings)
        assert found == [12, 11, 10, 0]

    def test_only_the_broken_one_goes(self, monkeypatch) -> None:
        import opendockit.extractors.pdf as pdf

        steps, calls = pdf._find_tables_and_order, []

        def losing(page, stated) -> None:
            steps(page, stated)
            if not calls:
                page.lines.remove(next(line for line in page.lines if line.code and line.text.startswith("y =")))
            calls.append(page)

        monkeypatch.setattr(pdf, "_find_tables_and_order", losing)
        text = _text(*_PROSE, _READER, *_PROSE, ("x = f(1)", "y = f(2)"), *_PROSE)
        assert _block(*_READER) in text
        assert text.count("```") == 2 and "x = f(1)\ny = f(2)" in text


class TestLimits:
    """The conditions of the decision row, one by one."""

    @staticmethod
    def _block_of(*lines: str):
        from opendockit.extractors._pdf_code import _Block
        from opendockit.extractors._pdf_model import _Line

        return _Block(6.0, 0.0, [[_Line(top=12.0 * at, bottom=12.0 * at + 10, x0=0, x1=6.0 * len(line), text=line, size=10, typed=(6.0, 0.0, line, ""))]
                                 for at, line in enumerate(lines)])

    def test_a_command_in_bold_on_a_line_of_its_own(self) -> None:
        def draw(font: str):
            def with_font(pdf) -> None:
                pdf.setFont(font, 9)
                pdf.drawString(66, 600, "git push origin")
            return with_font

        assert "```" in _text(*_PROSE, *_PROSE, then=draw("Courier"))
        assert "```" not in _text(*_PROSE, *_PROSE, then=draw("Courier-Bold"))

    def test_one_statement_among_sentences(self) -> None:
        from opendockit.extractors._pdf_code import _reads_as_code

        sentences = ("The first of them went home", "and the second stayed there", "until the evening of the day")
        assert _reads_as_code(self._block_of("x = f(1)", "y = f(2)", *sentences))
        assert not _reads_as_code(self._block_of("x = f(1)", "y = f(2)", *sentences * 3))
        assert not _reads_as_code(self._block_of("x = f(1)", *sentences))

    def test_lines_of_another_script(self) -> None:
        from opendockit.extractors._pdf_code import _reads_as_code

        assert _reads_as_code(self._block_of("total = f(1)  # \ud569\uacc4", "print(total)"))
        assert _reads_as_code(self._block_of('a = "\uae08\uc561\uc740 \uc6d0\uc785\ub2c8\ub2e4"', 'b = "\ud569\uacc4\ub294 \uc6d0\uc785\ub2c8\ub2e4"'))
        assert _reads_as_code(self._block_of("x = 1", "# \uae08\uc561\uc740 \uc6d0\uc785\ub2c8\ub2e4 \ud569\uacc4\ub294 \uc6d0\uc785\ub2c8\ub2e4", "y = x + 1"))
        assert not _reads_as_code(self._block_of('"\uae08\uc561\uc740 \uc6d0\uc785\ub2c8\ub2e4"', '"\ud569\uacc4\ub294 \uc6d0\uc785\ub2c8\ub2e4"')), "no statement"
        assert not _reads_as_code(self._block_of("1. \ud68c\uc6d0 \uc815\ubcf4 \uc870\ud68c", "2. \uc0c1\ud488 \ub4f1\ub85d", "x = 1"))
        assert not _reads_as_code(self._block_of("\uae08\uc561 = f(1) \uc6d0\uc785\ub2c8\ub2e4", "\ud569\uacc4\ub294 = f(2) \uc6d0\uc785\ub2c8\ub2e4"))

    def test_a_document_with_a_few_words_in_another_font(self) -> None:
        assert "```" not in _text(_PROSE[0], _READER, _PROSE, _PROSE, _PROSE, _PROSE)

    @pytest.mark.parametrize("name, value", [("leftwards", True), ("values_in_place", [object()]), ("simple", True)])
    def test_pages_that_are_left_alone(self, name: str, value, monkeypatch) -> None:
        import opendockit.extractors.pdf as pdf

        found, mark = [], pdf._mark_code

        def with_flag(pages, *rest) -> None:
            before = [getattr(page, name) for page in pages]
            for page in pages:
                setattr(page, name, value)
            mark(pages, *rest)
            for page, old in zip(pages, before, strict=True):
                setattr(page, name, old)
            found.extend(page.listings for page in pages)

        monkeypatch.setattr(pdf, "_mark_code", with_flag)
        assert "```" not in _text(*_PROSE, _READER, *_PROSE)
        assert found == [{}]

    def test_a_raised_sign_and_characters_over_each_other(self) -> None:
        from opendockit.extractors._pdf_code import _as_typed

        def chars(*given: tuple[str, float, float]) -> list[dict]:
            return [{"fontname": "Any", "text": text, "x0": x, "x1": x + size * 0.6, "size": size} for text, x, size in given]

        assert _as_typed(chars(("x", 0, 10.0), ("2", 6, 10.0)), {"Any": 0.6}) is not None
        assert _as_typed(chars(("x", 0, 10.0), ("2", 6, 6.0)), {"Any": 0.6}) is None
        assert _as_typed(chars(("x", 0, 10.0), ("2", 1, 10.0)), {"Any": 0.6}) is None

    def test_a_very_long_line(self) -> None:
        from opendockit.extractors._pdf_code import _is_statement

        assert _is_statement("rm " + "1" * 300 + "/a")
        assert not _is_statement("rm " + "1" * 80_000 + "/a")

    def test_text_of_another_script_in_the_pitch_of_the_code(self) -> None:
        from opendockit.extractors._pdf_code import _mostly_cjk

        assert _mostly_cjk(["\uae08\uc561\uc740 \uc6d0\uc785\ub2c8\ub2e4 (a)"]) and _mostly_cjk(["2021 - 300"])
        assert not _mostly_cjk([">>> 12 + 5", "17"]) and _mostly_cjk(["12 + 5", "17"]) and _mostly_cjk(["$ .50", "$ .75"])
        assert not _mostly_cjk(["print(total)  # \ud569\uacc4"])
        assert _mostly_cjk([]) and _mostly_cjk(["12 + 5", "17", ">>> 3 * 4", "12"]) and _mostly_cjk(["12 >>> 5", "17"])
        assert _mostly_cjk([">" * 20]) and _mostly_cjk([">>>>>>>>>>", "=========="]) and _mostly_cjk([">>> ...", "..."]), "a line of arrows is no prompt"
        assert _mostly_cjk([">" * 10, "17"]), "nor is it one over a figure"
        assert not _mostly_cjk(["    >>> 12 + 5", "    17"]), "a session that is set in"
        assert not _mostly_cjk(['    a = "\uae08\uc561\uc740 \uc6d0\uc785\ub2c8\ub2e4"', '    b = "\ud569\uacc4\ub294 \uc6d0\uc785\ub2c8\ub2e4"']), "set in"
        said, sums = "\uae08\uc561\uc740 \uc6d0\uc785\ub2c8\ub2e4", "\ud569\uacc4\ub294 \uc6d0\uc785\ub2c8\ub2e4"
        assert not _mostly_cjk([f'a = "{said}"', f'b = "{sums}"']) and not _mostly_cjk([f"a = '{said}'", f"b = '{sums}'"])
        assert not _mostly_cjk([f"x = 1;  // {said} {sums}"]) and not _mostly_cjk(["x = 1", f"# {said} {sums}"])
        assert _mostly_cjk([f'"{said}"', f'"{sums}"']), "no statement: what a program printed in quotes is text as before"
        assert _mostly_cjk(["x = 1", f"C#{said} {sums}"]), "no comment without a space before its sign"

    def test_figures_joined_to_the_lines_that_number_nothing(self) -> None:
        def draw(pdf) -> None:
            for index, line in enumerate(("x = f(1)", "y = f(2)", "z = f(3)")):
                pdf.setFont("Times-Roman", 9)
                pdf.drawRightString(62, 600 - index * 11.25, str(90 - index * 20))
                pdf.setFont("Courier", 9)
                pdf.drawString(66, 600 - index * 11.25, line)

        text = _text(*_PROSE, *_PROSE, then=draw)
        assert "```" not in text and all(figure in text for figure in ("90", "70", "50"))

    def test_a_line_right_under_another_may_stand_off_the_grid(self) -> None:
        def draw(step: float):
            def listing(pdf) -> None:
                pdf.setFont("Courier", 9)
                pdf.drawString(66, 600, "def add(a, b):")
                pdf.drawString(66 + 5.4 * 3.6, 600 - step, "return a + b")
            return listing

        assert _block("def add(a, b):", "    return a + b") in _text(*_PROSE, *_PROSE, then=draw(11.25))
        assert _block("def add(a, b):", "    return a + b") not in _text(*_PROSE, *_PROSE, then=draw(30))
