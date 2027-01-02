"""Web links of a PDF (`_pdf_links`): the address of a link annotation written over the text it covers, the way every
other reader writes links (`ConvertOptions.keep_links`, docs/decisions/inline-formatting.md)."""

from io import BytesIO

import pytest

from opendockit import ConvertOptions, convert


def _page(lines: list[tuple[float, str]], links: list[tuple[int, str, str]], size: float = 11.0) -> bytes:
    """A page drawing each (y from the top, text) at the left margin, with a link over the words `words` of line `index`
    for each (index, words, address)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setFont("Helvetica", size)
    for y, text in lines:
        pdf.drawString(72, A4[1] - y, text)
    for index, words, address in links:
        y, text = lines[index]
        start = text.index(words)
        x0 = 72 + pdf.stringWidth(text[:start], "Helvetica", size)
        x1 = x0 + pdf.stringWidth(words, "Helvetica", size)
        pdf.linkURL(address, (x0, A4[1] - y - 3, x1, A4[1] - y + size), relative=0)
    pdf.save()
    return buffer.getvalue()


_LINE = "Read the full report on our website before the meeting."


class TestLinks:
    def test_the_words_under_a_link_are_its_text(self):
        text = convert(_page([(100, _LINE)], [(0, "full report", "https://example.org/report")]), "a.pdf").sections[0].text

        assert text == "Read the [full report](https://example.org/report) on our website before the meeting."

    def test_links_are_left_out_when_asked(self):
        data = _page([(100, _LINE)], [(0, "full report", "https://example.org/report")])

        assert convert(data, "a.pdf", ConvertOptions(keep_links=False)).sections[0].text == _LINE

    def test_an_address_that_is_its_own_text_stays_bare(self):
        line = "See https://example.org/report for the figures."
        text = convert(_page([(100, line)], [(0, "https://example.org/report", "https://example.org/report")]), "a.pdf")

        assert text.sections[0].text == line

    def test_only_web_and_mail_addresses_are_kept(self):
        data = _page([(100, _LINE)], [(0, "full report", "javascript:alert(1)"), (0, "website", "file:///etc/passwd")])

        assert convert(data, "a.pdf").sections[0].text == _LINE

    def test_brackets_in_the_text_of_a_link_do_not_open_another(self):
        line = "Read [the report](https://evil.example) here."
        text = convert(_page([(100, line)], [(0, "[the report](https://evil.example)", "https://example.org/r")]), "a.pdf")

        assert "](https://example.org/r)" in text.sections[0].text
        assert "[[the report](https://evil.example)]" not in text.sections[0].text

    def test_an_address_set_on_the_page_is_no_link_text(self):
        """Its first line, cut by a line break, or the address with the full stop of its sentence: the address is there
        to read, and written as a link it would stand twice."""
        lines = [(100, "See www.example.org. for more, or https://example.org/reports/"), (113.5, "annual-2024.pdf today.")]
        links = [(0, "www.example.org.", "http://www.example.org"), (0, "https://example.org/reports/", "https://example.org/reports/annual-2024.pdf")]
        text = convert(_page(lines, links), "a.pdf").sections[0].text

        assert "](" not in text

    def test_a_word_of_the_text_in_its_address_is_a_link(self):
        line = "Download the report or follow us on GitHub today."
        links = [(0, "report", "https://example.org/files/annual-report.pdf"), (0, "GitHub", "https://github.com/acme")]
        text = convert(_page([(100, line)], links), "a.pdf").sections[0].text

        assert text == ("Download the [report](https://example.org/files/annual-report.pdf) or follow us on "
                        "[GitHub](https://github.com/acme) today.")


class TestLinksOverLines:
    """A link the page broke over lines is one link: the break inside it is a space. Everything else keeps its lines."""

    def test_a_link_over_two_lines_is_written_once(self):
        lines = [(100, "The figures are in the annual"), (113.5, "report of the board for the year.")]
        data = _page(lines, [(0, "annual", "https://example.org/a"), (1, "report", "https://example.org/a")])

        assert convert(data, "a.pdf").sections[0].text == (
            "The figures are in the [annual report](https://example.org/a) of the board for the year.")

    def test_each_entry_of_a_linked_list_of_references_is_one_link(self):
        entries = [["Kelly, J.K., 1997. A test of neutrality based on associations. Genetics", "146 (3), 1197-1206."],
                   ["Kim, S.Y., Pritchard, J.K., 2007. Adaptive evolution of conserved", "noncoding elements in mammals and in the genomes of other animals", "alive today. PLoS Genetics 3 (9), e147."]]
        lines, links = [], []
        for number, entry in enumerate(entries):
            for text in entry:
                links.append((len(lines), text, f"https://example.org/ref{number}"))
                lines.append((100 + 13.5 * len(lines), text))
        text = convert(_page(lines, links), "a.pdf").sections[0].text

        assert text.split() == " ".join(f"[{' '.join(entry)}](https://example.org/ref{number})"
                                        for number, entry in enumerate(entries)).split()
        assert "\n[Kim, S.Y." in text  # the next entry begins on a line of its own

    def test_links_to_two_addresses_stay_on_their_lines(self):
        lines = [(100, "The figures are in the annual"), (113.5, "report of the board for the year.")]
        data = _page(lines, [(0, "annual", "https://example.org/a"), (1, "report", "https://example.org/b")])

        assert "in the [annual](https://example.org/a)\n[report](https://example.org/b) of" in convert(data, "a.pdf").sections[0].text

    @pytest.mark.parametrize(("first", "second"), [("the annual", "report"), ("annual report", "board")])
    def test_text_between_the_links_keeps_them_apart(self, first, second):
        """The link ends before the end of its line, or the next begins after the start of its own."""
        lines = [(100, "The figures are in the annual report now"), (113.5, "and the report of the board for the whole year.")]
        text = convert(_page(lines, [(0, first, "https://example.org/a"), (1, second, "https://example.org/a")]), "a.pdf").sections[0].text

        assert f"[{first}](https://example.org/a)" in text
        assert f"[{second}](https://example.org/a)" in text
        assert "now\nand" in text

    def test_a_break_that_ends_a_paragraph_stays(self):
        """The first line stops where the next word had room: the writer ended it (`_ends_its_paragraph`)."""
        lines = [(100, "Read the report."), (113.5, "The board has published the figures of the whole year in it."),
                 (127, "They are the first since the new rules came into force this May.")]
        links = [(index, text, "https://example.org/a") for index, (_, text) in enumerate(lines)]
        text = convert(_page(lines, links), "a.pdf").sections[0].text

        assert text.startswith("[Read the report.](https://example.org/a)\n\n[The board")

    @pytest.mark.parametrize("mark", ["2.", "3)", "-", "+", "1.2", "2.1.", "(2)", "[2]", "b)", "(b)", "iv)"])
    def test_an_item_of_a_list_stays_on_its_line(self, mark):
        lines = [(100, "1. The report of the board for the whole year"), (113.5, f"{mark} The figures of the board for the year")]
        links = [(index, text, "https://example.org/a") for index, (_, text) in enumerate(lines)]
        text = convert(_page(lines, links), "a.pdf").sections[0].text

        assert len([line for line in text.split("\n") if "](https://example.org/a)" in line]) == 2

    @pytest.mark.parametrize(("start", "apart"), [("\u2460 ", True), ("\uac00. ", True), ("(\uac00) ", True), ("\u203b ", True), ("\u25a1 ", True),
                                                  ("J. ", False), ("146 (3), ", False), ("2.5-fold ", False), ("-based ", False), ("\u2013 ", False)])
    def test_what_begins_an_item(self, start, apart):
        """An initial, a volume and a number inside a sentence begin the wrapped lines of a list of references."""
        from opendockit.extractors._inline import resolve_inline
        from opendockit.extractors._pdf_links import _mark_links
        from opendockit.extractors._pdf_model import _Line

        texts = ["the first line of the link", f"{start}the second"]
        lines = [_Line(top=12 * index, bottom=12 * index + 10, x0=0, x1=100, text=text, size=10, links=((text, "https://e.org/x", 0),))
                 for index, text in enumerate(texts)]
        written = resolve_inline(_mark_links("\n".join(texts), lines), emphasis=False)

        assert written.count("](https://e.org/x)") == (2 if apart else 1)
        assert ("\n" in written) == apart


class TestAddressesOverLines:
    """An address the page breaks over lines, each piece with a link to the whole of it (TeX, Word): written as it is, in one
    piece. 'https://github.com/' and 'a/b' under it named another page and none; of 936 addresses in fifty papers 205 were cut."""

    @staticmethod
    def _text(lines, links, step=13, **options):
        placed = [(100 + step * index, line) for index, line in enumerate(lines)]
        return convert(_page(placed, links), "a.pdf", options=ConvertOptions(**options)).sections[0].text

    @pytest.mark.parametrize(("address", "pieces"), [
        ("https://github.com/acme/long-name", ["https://github.com/", "acme/long-name"]),
        ("https://github.com/acme/name", ["https://github.com/acme/", "name"]),    # a piece that looks like a word
        ("https://github.com/acme/name", ["https:", "//github.", "com/acme/", "name"]),
        ("https://www.github.com/acme/name/", ["github.com/", "acme/name"]),
        ("https://doi.org/10.1000/abc.12", ["10.1000/", "abc.12"]),
        ("https://a.example/~user/pre-trained", ["https://a.example/~user/pre-", "trained"]),
        ("https://a.example/a%20b/c", ["https://a.example/a%20b/", "c"]),
        ("https://a.example/caf%C3%A9/menu", ["https://a.example/caf\u00e9/", "menu"]),
        ("https://github.com/acme/name", ["https://GitHub.com/", "Acme/Name"]),
        ("https://a.example/long-name/b", ["https://a.example/long\u2013name/", "b"]),    # a dash set for the hyphen
    ])
    def test_the_pieces_are_one_address(self, address, pieces):
        lines = [f"The code of the study is at {pieces[0]}", *pieces[1:-1], f"{pieces[-1]}, with the data."]

        text = self._text(lines, [(index, piece, address) for index, piece in enumerate(pieces)])

        assert text == f"The code of the study is at {''.join(pieces)}, with the data."

    def test_the_full_stop_outside_the_box_of_the_link(self):
        address = "https://github.com/acme/name"

        text = self._text(["The code is at https://github.", "com/acme/name."], [(0, "https://github", address), (1, "com/acme/name", address)])

        assert text == "The code is at https://github.com/acme/name."

    def test_the_full_stop_inside_the_box_of_the_link(self):
        address = "https://github.com/acme/name"

        text = self._text(["The code is at https://github.com/acme/", "name."], [(0, "https://github.com/acme/", address), (1, "name.", address)])

        assert text == "The code is at https://github.com/acme/name."

    def test_the_hyphen_of_an_address_stays(self):
        """Though the document writes the two halves as one word."""
        address = "https://a.example/pre-trained"

        text = self._text(["All pretrained models are at https://a.example/pre-", "trained and free."],
                          [(0, "https://a.example/pre-", address), (1, "trained", address)])

        assert text == "All pretrained models are at https://a.example/pre-trained and free."

    def test_lines_set_far_apart(self):
        """Lines wide enough apart to be paragraphs of their own, as a justified entry of a list of references leaves them."""
        address = "https://github.com/acme/name"
        lines = [(100 + 13 * index, f"Line {index} of the text, which is set close.") for index in range(8)]
        lines += [(230, "https:"), (256, "//github.com/"), (282, "acme/name"), (308, "More text.")]

        text = convert(_page(lines, [(8, "https:", address), (9, "//github.com/", address), (10, "acme/name", address)]), "a.pdf").sections[0].text

        assert text.endswith("close.\n\nhttps://github.com/acme/name\n\nMore text.")

    def test_two_links_set_far_apart_stay_two_paragraphs(self):
        lines = [(100 + 13 * index, f"Line {index} of the text, which is set close.") for index in range(8)] + [(230, "https://a.example/"), (256, "one")]

        text = convert(_page(lines, [(8, "https://a.example/", "https://a.example/one"), (9, "one", "https://b.example/one")]), "a.pdf").sections[0].text

        assert text.endswith("close.\n\nhttps://a.example/\n\n[one](https://b.example/one)")

    def test_an_address_that_is_not_written_to_its_end_keeps_its_link(self):
        address = "https://github.com/acme/name/issues"

        text = self._text(["The code is at https://github.com/acme/", "name on the web."],
                          [(0, "https://github.com/acme/", address), (1, "name", address)])

        assert text == f"The code is at https://github.com/acme/\n[name]({address}) on the web."

    def test_other_links_of_the_lines_stay(self):
        address = "https://github.com/acme/name"

        text = self._text(["See the guide and https://github.com/", "acme/name and the report"],
                          [(0, "guide", "https://b.example/"), (0, "https://github.com/", address), (1, "acme/name", address),
                           (1, "report", "https://c.example/")])

        assert text == "See the [guide](https://b.example/) and https://github.com/acme/name and the [report](https://c.example/)"

    def test_without_links(self):
        address = "https://github.com/acme/name"
        links = [(0, "guide", "https://b.example/"), (0, "https://github.com/", address), (1, "acme/name", address)]

        assert self._text(["See the guide and https://github.com/", "acme/name."], links, keep_links=False) == f"See the guide and {address}."

    def test_two_addresses_one_after_the_other(self):
        one, two = "https://github.com/acme/name", "https://github.com/acme/other"

        text = self._text(["See https://github.com/acme/", "name, https://github.com/", "acme/other and more."],
                          [(0, "https://github.com/acme/", one), (1, "name", one), (1, "https://github.com/", two), (2, "acme/other", two)])

        assert text == f"See {one}, {two} and more."

    @pytest.mark.parametrize(("lines", "links"), [
        # words of the text that stand in the address, and two addresses under each other
        (["Read the annual", "report of the year"], [(0, "annual", "https://a.example/annualreport"), (1, "report", "https://a.example/annualreport")]),
        (["https://a.example/one", "https://a.example/two"], [(0, "https://a.example/one", "https://a.example/one"), (1, "https://a.example/two", "https://a.example/two")]),
        (["https://a.example/", "one"], [(0, "https://a.example/", "https://a.example/"), (1, "one", "https://a.example/one")]),
        (["https://a.example/one", "one"], [(0, "https://a.example/one", "https://a.example/one"), (1, "one", "https://a.example/one")]),
        (["https://a.example/", "one"], [(0, "https://a.example/", "https://a.example/one"), (1, "one", "https://b.example/")]),
        (["https://a.example/one,", "two"], [(0, "https://a.example/one", "https://a.example/one/two"), (1, "two", "https://a.example/one/two")]),
    ])
    def test_lines_that_are_no_pieces_of_one_address_stay_apart(self, lines, links):
        text = self._text(lines, links, keep_links=True)

        assert not text.replace("[", "").startswith(lines[0] + lines[1])


    @pytest.mark.parametrize(("lines", "links", "last"), [
        (["Web: https://a.example/", "terms", "acme", "Berlin"], [(2, "acme", "https://b.example/acme")], "[acme](https://b.example/acme)\nBerlin"),
        (["Email or web: https://a.example/", "terms", "Email"], [(2, "Email", "https://b.example/")], "[Email](https://b.example/)"),
        # a line between them, without a link
        (["Email or web: https://a.example/", "terms", "Berlin", "Email"], [(3, "Email", "https://b.example/")], "Berlin\n[Email](https://b.example/)"),
    ])
    def test_the_next_link_is_on_its_own_line(self, lines, links, last):
        """A word of the line before, or of the address, is as the whole line of the link: the link was put into the address."""
        lines = [line.replace("a.example", "acme.example") for line in lines]
        address = "https://acme.example/terms"
        before = lines[0].split("https")[0]

        text = self._text(lines, [(0, "https://acme.example/", address), (1, "terms", address), *links])

        assert text == f"{before}{address}\n{last}"

    @pytest.mark.parametrize(("lines", "links", "text"), [
        (["Email us now", "Email"], [(1, "Email", "https://b.example/")], "Email us now\n[Email](https://b.example/)"),
        (["The guide and Email", "Email"], [(0, "guide", "https://a.example/"), (1, "Email", "https://b.example/")],
         "The [guide](https://a.example/) and Email\n[Email](https://b.example/)"),
        # a word divided at the end of a line, written in one piece before the next link
        (["All pretrained models of the guide are pre-", "trained and free."], [(0, "guide", "https://a.example/"), (1, "trained and", "https://b.example/")],
         "All pretrained models of the [guide](https://a.example/) are pre[trained and](https://b.example/) free."),
    ])
    def test_a_link_is_looked_for_after_the_line_before(self, lines, links, text):
        assert self._text(lines, links) == text

    def test_which_line_goes_on_with_an_address(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_paragraphs import _is_rest_of_an_address

        address = "https://acme.example/name/x"

        def line(text, top, piece=None, url=address):
            ends = (piece, url) if piece else None
            return _Line(top=top, bottom=top + 10, x0=0, x1=100, text=text, size=10,
                         end_links=(ends if piece and text.startswith(piece) else None, ends))

        start, middle = line("https://acme.example/", 0, "https://acme.example/"), line("name/", 20, "name/")
        assert _is_rest_of_an_address([start, middle], line("x", 40, "x"))
        assert not _is_rest_of_an_address([start, line("is name/", 20, "name/")], line("x", 40, "x"))  # words between the pieces
        assert not _is_rest_of_an_address([line("https://acme.example/", 0, "https://acme.example/", "https://b.example/"), middle], line("x", 40, "x"))
        assert not _is_rest_of_an_address([start, middle], line("x", 51, "x"))  # too far down
        assert not _is_rest_of_an_address([start, middle], line("x", 15, "x"))  # above the end of the line before, in another column
        assert not _is_rest_of_an_address([start, middle], line("x", 40))

    def test_the_full_stops_outside_the_boxes_of_three_links(self):
        address = "https://intranet.acme.example/a.html"
        links = [(0, "https://intranet", address), (1, "acme.example/a", address), (2, "html", address)]

        assert self._text(["See https://intranet.", "acme.example/a.", "html for more."], links) == f"See {address} for more."

    def test_a_letter_after_the_box_of_a_link_is_no_part_of_the_address(self):
        """It is asked with and without it."""
        address = "https://acme.example/name"

        assert self._text(["See https://acme.example/", "name\u201d"], [(0, "https://acme.example/", address), (1, "name", address)]) == f"See {address}\u201d"

    def test_two_links_over_the_rest_of_an_address(self):
        """The first is written, and it leads elsewhere: nothing is joined, and no address is lost."""
        address, other = "https://acme.example/menu", "https://other.example/x"

        text = self._text(["See https://acme.example/", "menu for more."], [(0, "https://acme.example/", address), (1, "menu for", other), (1, "menu", address)])

        assert text == f"See https://acme.example/\n[menu for]({other}) more."

    @pytest.mark.parametrize("keep_links", [True, False])
    @pytest.mark.parametrize(("words", "address"), [(("Soup", "Salad"), "https://a.example/soupsalad"), (("1", "2"), "https://a.example/2025/12")])
    def test_words_of_an_address_set_apart_stay_two_paragraphs(self, words, address, keep_links):
        """They do not write the address from its beginning."""
        lines = [(100 + 13 * index, f"Line {index} of the text, which is set close.") for index in range(8)] + [(230, words[0]), (256, words[1])]
        data = _page(lines, [(8, words[0], address), (9, words[1], address)])

        text = convert(data, "a.pdf", options=ConvertOptions(keep_links=keep_links)).sections[0].text

        assert text.endswith(f"close.\n\n[{words[0]}]({address})\n\n[{words[1]}]({address})" if keep_links else f"close.\n\n{words[0]}\n\n{words[1]}")

    def test_an_address_written_twice_over_lines_set_far_apart(self):
        """The second begins again under the end of the first."""
        address = "https://acme.example/name"
        lines = [(100 + 13 * index, f"Line {index} of the text, which is set close.") for index in range(8)]
        lines += [(230, "https://acme.example/"), (256, "name"), (282, "https://acme.example/"), (308, "name")]

        text = convert(_page(lines, [(index, lines[index][1], address) for index in range(8, 12)]), "a.pdf").sections[0].text

        assert text.endswith(f"close.\n\n{address}\n\n{address}")

    @pytest.mark.timing
    @pytest.mark.parametrize("keep_links", [True, False])
    def test_a_very_long_address_over_many_lines_takes_no_time(self, keep_links):
        """It was taken apart again for each line."""
        import time

        address = "https://a.example/" + "%61" * 50_000
        data = _page([(20 + 3 * index, "aaaa") for index in range(250)], [(index, "aaaa", address) for index in range(250)])

        started = time.perf_counter()
        convert(data, "a.pdf", options=ConvertOptions(keep_links=keep_links))

        assert time.perf_counter() - started < 5


class TestPlaces:
    def test_the_link_is_on_the_word_under_it_not_an_earlier_one(self):
        line = "The report and the report of the board."
        data = _page([(100, line)], [(0, "report of", "https://e.org/x")])
        text = convert(data, "a.pdf").sections[0].text

        assert text == "The report and the [report of](https://e.org/x) the board."

    def test_the_same_word_on_the_next_line_takes_the_link_of_that_line(self):
        lines = [(100, "The report is late and the"), (113.5, "report of the board is here.")]
        text = convert(_page(lines, [(1, "report", "https://e.org/x")]), "a.pdf").sections[0].text

        assert "The report is late and the\n[report](https://e.org/x) of the board" in text

    def test_links_listed_out_of_order_are_both_written(self):
        line = "See the guide and the appendix for details."
        links = [(0, "appendix", "https://e.org/b"), (0, "guide", "https://e.org/a")]
        text = convert(_page([(100, line)], links), "a.pdf").sections[0].text

        assert text == "See the [guide](https://e.org/a) and the [appendix](https://e.org/b) for details."

    def test_the_text_cannot_open_a_link_of_its_own(self):
        """The characters the inline marks are made of are taken out of the document's text first."""
        from opendockit.extractors._inline import resolve_inline
        from opendockit.extractors._pdf_links import _mark_links
        from opendockit.extractors._pdf_model import _Line

        line = _Line(top=0, bottom=10, x0=0, x1=100, text="Report and \x12click\x13javascript:alert(1)\x14 here", size=10,
                     links=(("Report", "https://example.org/r", 0),))
        written = resolve_inline(_mark_links(line.text, [line]), emphasis=False)

        assert written == "[Report](https://example.org/r) and clickjavascript:alert(1) here"


class TestHostileFiles:
    def _raw(self, annotation: bytes, extra: dict[int, bytes] | None = None) -> bytes:
        objects = {1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                   3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> "
                      b"/Contents 5 0 R /Annots [6 0 R] >>",
                   4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>", 6: annotation, **(extra or {})}
        content = b"BT /F1 11 Tf 72 700 Td (Read the full report here.) Tj ET"
        objects[5] = b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream"
        out, offsets = bytearray(b"%PDF-1.7\n"), {}
        for number in sorted(objects):
            offsets[number] = len(out)
            out += b"%d 0 obj\n" % number + objects[number] + b"\nendobj\n"
        size = max(objects) + 1
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % size
        for number in range(1, size):
            out += (b"%010d 00000 n \n" % offsets[number]) if number in offsets else b"0000000000 65535 f \n"
        out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xref)
        return bytes(out)

    @pytest.mark.timing
    def test_objects_that_point_twice_to_the_next_take_no_time(self):
        """An annotation key leading to objects that each point twice to the next: resolved all the way down (pdfplumber's
        `page.hyperlinks`), forty levels never ended."""
        import time

        extra = {20 + level: b"[%d 0 R %d 0 R]" % (21 + level, 21 + level) for level in range(40)}
        extra[60] = b"1"
        data = self._raw(b"<< /Type /Annot /Subtype /Link /Rect [72 695 200 712] /Foo 20 0 R "
                         b"/A << /S /URI /URI (https://example.org/) >> >>", extra)

        started = time.perf_counter()
        text = convert(data, "a.pdf").sections[0].text

        assert time.perf_counter() - started < 5
        assert "](https://example.org/)" in text

    @pytest.mark.timing
    def test_many_links_over_the_whole_page_take_linear_time(self):
        """Five hundred links each covering the whole page: every line looked at every character for each (two minutes)."""
        import time

        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=A4)
        pdf.setFont("Helvetica", 5)
        for row in range(115):
            pdf.drawString(20, A4[1] - 20 - row * 7, "word " * 40)
        for index in range(500):
            pdf.linkURL(f"https://example.org/{index}", (0, 0, A4[0], A4[1]), relative=0)
        pdf.save()

        started = time.perf_counter()
        convert(buffer.getvalue(), "a.pdf")

        assert time.perf_counter() - started < 10


def _placed(texts: list[tuple[float, float, str]], links: list[tuple[int, str]], *, grid: tuple | None = None) -> bytes:
    """A page drawing each (x, y from the top, text), with a link over the whole of text `index` for each (index, address);
    with `grid` = (x positions, y positions from the top), the rules of a table drawn over it."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setFont("Helvetica", 10)
    for x, y, text in texts:
        pdf.drawString(x, A4[1] - y, text)
    for index, address in links:
        x, y, text = texts[index]
        pdf.linkURL(address, (x, A4[1] - y - 3, x + pdf.stringWidth(text, "Helvetica", 10), A4[1] - y + 10), relative=0)
    if grid:
        xs, ys = grid
        for y in ys:
            pdf.line(xs[0], A4[1] - y, xs[-1], A4[1] - y)
        for x in xs:
            pdf.line(x, A4[1] - ys[0], x, A4[1] - ys[-1])
    pdf.save()
    return buffer.getvalue()


def _table(rows: list[list[str]], links: list[tuple[int, int, str]]) -> bytes:
    """A ruled table of `rows` (three columns), with a link over the cell (row, column) for each (row, column, address)."""
    xs, ys = (72, 222, 372, 522), [100 + 20 * index for index in range(len(rows) + 1)]
    texts = [(xs[column] + 4, ys[row] + 14, cell) for row, cells in enumerate(rows) for column, cell in enumerate(cells)]
    return _placed(texts, [(row * 3 + column, address) for row, column, address in links], grid=(xs, ys))


class TestLinksOfLinesMadeLater:
    def test_links_of_pieces_joined_into_one_row_are_kept(self):
        """Pieces set far apart on one line are joined into one row after the links are set on them: the row was made
        without them, and a footer of five links lost all five."""
        texts = [(72, 700, "El Comercio"), (250, 700, "Burgosconecta"), (420, 700, "XL Semanal")]
        data = _placed(texts, [(0, "https://elcomercio.es/"), (1, "https://burgosconecta.es/"), (2, "https://xlsemanal.com/")])

        text = convert(data, "a.pdf").sections[0].text

        assert "[El Comercio](https://elcomercio.es/)" in text and "[XL Semanal](https://xlsemanal.com/)" in text
        assert "[Burgosconecta](https://burgosconecta.es/)" in text


class TestLinksInTables:
    _ROWS = [["Name", "Site", "Phone"], ["Library", "Opening hours", "555-0100"], ["Museum", "Opening hours", "555-0199"]]

    def test_a_link_in_a_cell_is_written_in_it(self):
        text = convert(_table(self._ROWS, [(1, 0, "https://library.example/")]), "a.pdf").sections[0].text

        assert "| [Library](https://library.example/) |" in text

    def test_one_text_linked_on_every_row_takes_each_rows_address(self):
        links = [(1, 1, "https://library.example/hours"), (2, 1, "https://museum.example/hours")]
        text = convert(_table(self._ROWS, links), "a.pdf").sections[0].text

        assert text.index("(https://library.example/hours)") < text.index("(https://museum.example/hours)")
        assert text.count("[Opening hours]") == 2

    def test_the_text_before_a_link_does_not_change_it(self):
        """`New![Download](…)` is a picture and `D:\\[report](…)` no link: links of a table are resolved without the text before
        them. The text of a table written as HTML is not Markdown and stays."""
        from opendockit.extractors._pdf_links import link_table_text

        box = (0.0, 0.0, 500.0, 500.0)
        links = [("Download", "https://a.example/", 10, 20, 10, 20), ("report", "https://b.example/", 10, 20, 40, 50)]

        assert link_table_text("| New!Download | D:\\report |", box, links) == (
            "| New\\![Download](https://a.example/) | D:\\\\[report](https://b.example/) |")
        assert link_table_text("<table><tr><td>New!Download</td></tr></table>", box, links[:1]) == (
            "<table><tr><td>New![Download](https://a.example/)</td></tr></table>")

    def test_a_text_the_table_holds_more_often_than_its_links_stays_text(self):
        """Which of two cells holding one text the link was on is not known from the written table: it is left out."""
        text = convert(_table(self._ROWS, [(2, 1, "https://museum.example/hours")]), "a.pdf").sections[0].text

        assert "](" not in text and text.count("Opening hours") == 2

    def test_links_of_one_row_whose_tops_differ_a_little_keep_the_order_of_the_row(self):
        """Two cells side by side with the same text, linked to different addresses, the right one set two points higher
        (cells centred vertically): sorted by their tops, the right cell's link went to the left cell."""
        xs, ys = (72, 222, 372), (100, 130, 160)
        texts = [(76, 118, "Salsa"), (226, 118, "Yoga"), (76, 148, "Click here"), (226, 146, "Click here")]
        data = _placed(texts, [(2, "https://zoom.example/salsa"), (3, "https://zoom.example/yoga")], grid=(xs, ys))

        text = convert(data, "a.pdf").sections[0].text

        assert text.index("salsa)") < text.index("yoga)")


class TestAddressWrittenOut:
    """An address written out over several lines, a link drawn over each line: the pieces with no dot or slash ('n-',
    'que-') do not show their address by themselves, and written as links in a cell they put pieces of it between
    brackets."""

    _PIECES = ["https://fondation-", "terre-", "solidaire.org/circular-", "economy"]
    _ADDRESS = "https://fondation-terresolidaire.org/circular-economy"

    def test_in_running_text_the_last_piece_keeps_the_whole_address(self):
        """Cut by line breaks in running text, the address is whole only in the link of its last piece; real pages whose
        text came out of order gave it nowhere else."""
        texts = [(72, 100 + 13 * index, piece) for index, piece in enumerate(self._PIECES)]
        data = _placed(texts, [(index, self._ADDRESS) for index in range(len(texts))])

        text = convert(data, "a.pdf").sections[0].text

        assert f"[economy]({self._ADDRESS})" in text

    def test_the_pieces_of_an_address_in_a_cell_are_no_links(self):
        """A narrow cell of a ruled table (a real list of foundations wrote '[n-](…)' and '[que-](…)')."""
        texts = [(76, 114 + 13 * index, piece) for index, piece in enumerate(self._PIECES)] + [(226, 114, "2016")]
        data = _placed(texts, [(index, self._ADDRESS) for index in range(len(self._PIECES))],
                       grid=((72, 222, 372), (100, 170)))

        text = convert(data, "a.pdf").sections[0].text

        assert "](" not in text and "economy" in text

    def test_a_word_of_the_address_away_from_it_is_a_link(self):
        """The address set out on the page, and further down a word of it linked to it: the word is no piece of the
        address written out."""
        texts = [(72, 100, "https://example.org/annual-report"), (72, 200, "Read the"), (116, 200, "report")]
        data = _placed(texts, [(0, "https://example.org/annual-report"), (2, "https://example.org/annual-report")])

        text = convert(data, "a.pdf").sections[0].text

        assert "[report](https://example.org/annual-report)" in text


class TestLinksInTablesReviewed:
    """Found by an independent review."""

    def test_links_of_a_ruled_table_take_the_order_of_their_cells(self):
        """The left cell of a row holds two lines and its link is on the second, lower than the right cell's link to
        another address: ordered by height the addresses were swapped. The cells of a ruled table say which is first."""
        texts = [(76, 114, "Doc"), (76, 127, "Link"), (226, 114, "Link")]
        data = _placed(texts, [(1, "https://a.example/left"), (2, "https://b.example/right")],
                       grid=((72, 222, 372), (100, 140)))

        text = convert(data, "a.pdf").sections[0].text

        assert "| Doc<br>[Link](https://a.example/left) | [Link](https://b.example/right) |" in text

    def test_two_links_on_one_line_of_a_cell_keep_their_order_in_two_fonts(self):
        """The right link in another font on the same baseline has its middle a little higher: ordered by height inside
        the cell the two addresses were swapped."""
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=A4)
        height = A4[1]
        for y in (100, 130, 160):
            pdf.line(72, height - y, 372, height - y)
        for x in (72, 222, 372):
            pdf.line(x, height - 100, x, height - 160)
        pdf.setFont("Helvetica", 10)
        for x, y, text in ((76, 118, "Name"), (226, 118, "Info"), (76, 148, "Doc"), (226, 148, "Link")):
            pdf.drawString(x, height - y, text)
        pdf.setFont("Courier", 10)
        pdf.drawString(260, height - 148, "Link")
        pdf.linkURL("https://a.example/first", (226, height - 151, 246, height - 138), relative=0)
        pdf.linkURL("https://b.example/second", (260, height - 151, 285, height - 138), relative=0)
        pdf.save()

        text = convert(buffer.getvalue(), "a.pdf").sections[0].text

        assert text.index("(https://a.example/first)") < text.index("(https://b.example/second)")

    def test_links_of_one_text_whose_order_is_not_certain_stay_text(self):
        """Without the cells, a link higher and further right than another to a different address may stand in the same
        row of the table, and be written after it."""
        from opendockit.extractors._pdf_links import link_table_text

        entries = [("Link", "https://a.example/left", 76, 95, 121, 131), ("Link", "https://b.example/right", 226, 245, 108, 118)]
        text = "| Doc<br>Link | Link |"

        assert link_table_text(text, (72, 100, 372, 140), entries) == text
        cells = ((0, 72, 100, 222, 140), (0, 222, 100, 372, 140))
        assert link_table_text(text, (72, 100, 372, 140), entries, cells=cells) == (
            "| Doc<br>[Link](https://a.example/left) | [Link](https://b.example/right) |")

    def test_a_link_over_a_line_with_a_low_rectangle_is_written_in_its_cell(self):
        """A rectangle tighter than the line's box covered the line yet started below its top: the link was recorded
        twice, and a text with two links and one place in the table kept none."""
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=A4)
        pdf.setFont("Helvetica", 10)
        rows = [["Name", "Site", "Phone"], ["Library", "Opening", "555-0100"], ["Museum", "Closed", "555-0199"],
                ["Park", "Always", "555-0142"]]
        for row, cells in enumerate(rows):
            for column, cell in enumerate(cells):
                pdf.drawString(72 + 150 * column, A4[1] - 100 - 16 * row, cell)
        width = pdf.stringWidth("Opening", "Helvetica", 10)
        pdf.linkURL("https://library.example/", (222, A4[1] - 116 - 3, 222 + width, A4[1] - 116 + 5), relative=0)
        pdf.save()

        text = convert(buffer.getvalue(), "a.pdf").sections[0].text

        assert "[Opening](https://library.example/)" in text

    def test_a_word_of_an_address_in_the_next_cell_is_a_link(self):
        """A cell beside the address, on the same line, is no piece of the address written out below it."""
        rows = [["Name", "Site", "Report"], ["Annual", "https://example.org/report", "report"]]
        text = convert(_table(rows, [(1, 1, "https://example.org/report"), (1, 2, "https://example.org/report")]),
                       "a.pdf").sections[0].text

        assert "[report](https://example.org/report)" in text

    def test_link_text_with_mark_characters_or_in_markup_is_not_placed(self):
        """The marks a link is written with cannot come from the document's text, and an HTML table's markup
        ('colspan="2"', '&lt;') is no cell text."""
        from opendockit.extractors._pdf_links import link_table_text

        box = (0.0, 0.0, 500.0, 500.0)
        forged = "x\x13https://evil.example/) | b\x14y"
        assert link_table_text(f"| {forged} |", box, [(forged, "https://a.example/", 10, 20, 10, 20)]) == f"| {forged} |"

        html = '<table><tr><td colspan="2">2</td></tr></table>'
        assert link_table_text(html, box, [("2", "https://a.example/", 10, 20, 10, 20)]) == (
            '<table><tr><td colspan="2">[2](https://a.example/)</td></tr></table>')
