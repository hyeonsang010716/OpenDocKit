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


def _block(*lines: str) -> str:
    return "\n".join(("```", *lines, "```"))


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

        def losing(page) -> None:
            steps(page)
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

        def losing(page) -> None:
            steps(page)
            found.append(len(page.listings))
            if page.listings:
                page.lines.remove(next(line for line in page.lines if line.code))

        monkeypatch.setattr(pdf, "_find_tables_and_order", losing)
        assert "```" not in _text(*listings)
        assert found == [12, 11, 10, 0]

    def test_only_the_broken_one_goes(self, monkeypatch) -> None:
        import opendockit.extractors.pdf as pdf

        steps, calls = pdf._find_tables_and_order, []

        def losing(page) -> None:
            steps(page)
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
        assert not _reads_as_code(self._block_of('a = "\uae08\uc561\uc740 \uc6d0\uc785\ub2c8\ub2e4"', 'b = "\ud569\uacc4\ub294 \uc6d0\uc785\ub2c8\ub2e4"'))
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
        assert not _mostly_cjk(["print(total)  # \ud569\uacc4"])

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
