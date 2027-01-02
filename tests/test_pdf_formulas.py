"""Formulas of pages set by TeX, written in LaTeX (`_pdf_formulas`). The pages are drawn as TeX draws them: every letter in the font of its
kind, raised and lowered letters smaller and off the base line, the rule of a fraction as a thin rectangle."""
from types import SimpleNamespace

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors import _pdf_formulas
from opendockit.extractors._pdf_formula_fonts import _NAMES_OF_SIGNS, _as_meant, _formula_font, _in_latex, _sign_by_number
from opendockit.extractors._pdf_formula_text import _FORMULAS, _goes_on_small, _is_formula_alone, _last_letter, _note_formula
from opendockit.extractors._pdf_formulas import _has_a_formula_at_it, _read_as
from opendockit.extractors._pdf_outline import _squeezed
from tests.builder import pdf_of_glyphs
from tests.test_pdf import _raw_pdf
from tests.timing import fastest


_FONTS = {"text": b"CMR10", "bold": b"CMBX10", "slanted": b"CMTI10", "italic": b"CMMI10", "signs": b"CMSY10", "large": b"CMEX10", "board": b"MSBM10",
          "abx": b"TeX-matha10", "esint": b"esint10", "times": b"Times-Roman", "further": b"txsyc", "kp": b"Kp--M-Italic",
          "design": b"MathDesign-CH-Regular-MathDesignSymbolA-10", "charter": b"CharterBT-Italic", "upright": b"CharterBT-Roman",
          "ot1": b"MathDesign-CH-Regular-OT1-10", "rtxr": b"rtxr",
          "whole": b"CambriaMath"}
_NAMES = {"arrowleft": 18, "alpha": 1, "beta": 2, "element": 3, "minus": 4, "lessequal": 5, "infinity": 6, "arrowright": 7, "radical": 8, "acute": 9, "asteriskmath": 11,
          "tilde": 12, "similar": 14, "Gamma": 15, "periodcentered": 16, "dagger": 17, "degree": 20, "circumflex": 21, "grave": 22, "uni2211FE01": 23, "uni221AFE01": 24,
          "bracelefttp": 25, "braceleftmid": 130, "braceleftbt": 27, "braceex": 28, "uni23A7": 29, "uni23A8": 30, "uni23A9": 31, "bracerighttp": 127,
          "bracerightmid": 128, "bracerightbt": 129, "uni007BFE02": 131, "parenlefttp": 132, "parenleftbt": 133, "parenrighttp": 134, "parenrightbt": 135,
          "nequal": 136, "nelement": 137, "Zbbb": 138, "negationslash": 139, "mapsto": 140, "Ccal": 141, "vec": 142, "square": 143, "equivalence": 144,
          "hbar": 145, "summation": 146, "integral": 147}
_WIDTH = 500  # of every character, in thousandths of its size


class _Sheet:
    """A page drawn letter by letter, with the pen where the last letter ended."""

    def __init__(self, left: float = 0.0):
        self.x, self.y, self.left, self.out = left + 72.0, 700.0, left, []
        self.links: list[bytes] = []
        self.names = b" ".join(b"%d /%s" % (code, name.encode()) for name, code in _NAMES.items())

    def put(self, text: str, font: str = "text", size: float = 10, up: float = 0, gap: float = 0) -> "_Sheet":
        """`text`, or the glyph of that name, `up` over the base line and `gap` after the last letter."""
        self.x += gap
        codes = bytes([_NAMES[text]]) if text in _NAMES else text.encode("latin-1")
        self.out.append(b"BT /%s %g Tf 1 0 0 1 %.2f %.2f Tm <%s> Tj ET" % (font.encode(), size, self.x, self.y + up, codes.hex().encode()))
        self.x += len(codes) * size * _WIDTH / 1000
        return self

    def raised(self, text: str, font: str = "text", back: float = 0) -> "_Sheet":
        return self.put(text, font, 7, 3.6, -back)

    def lowered(self, text: str, font: str = "text", back: float = 0) -> "_Sheet":
        return self.put(text, font, 7, -1.5, -back)

    def link(self, x0: float, x1: float, url: bytes = b"https://example.org/a") -> "_Sheet":
        self.links.append(b"<< /Type /Annot /Subtype /Link /Rect [%.2f %.2f %.2f %.2f] /A << /S /URI /URI (%s) >> >>" % (x0, self.y - 3, x1, self.y + 8, url))
        return self

    def rule(self, x0: float, x1: float, up: float) -> "_Sheet":
        self.out.append(b"%.2f %.2f %.2f 0.4 re f" % (x0, self.y + up - 0.2, x1 - x0))
        return self

    def line(self, down: float = 12, x: float = 72) -> "_Sheet":
        self.x, self.y = self.left + x, self.y - down
        return self

    def text(self, figure: "_Sheet | None" = None, **options) -> str:
        """The page converted, with `figure` drawn on it as a Form XObject."""
        content = b"\n".join(self.out) + (b"\n/Figure Do" if figure else b"")
        encoding = b"/Encoding << /Type /Encoding /Differences [%s] >>" % self.names
        objects = {1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                   3: b"<< /Type /Page /Parent 2 0 R /MediaBox [%g 0 %g 842] /Contents 4 0 R /Resources << /Font << %s >> >> >>"
                      % (self.left, self.left + 595, b" ".join(b"/%s %d 0 R" % (key.encode(), 5 + at) for at, key in enumerate(_FONTS))),
                   4: b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content)}
        for at, name in enumerate(_FONTS.values()):
            objects[5 + at] = (b"<< /Type /Font /Subtype /Type1 /BaseFont /ABCDEF+%s %s /FirstChar 0 /LastChar 255 /Widths [%s] /FontDescriptor << "
                               b"/Type /FontDescriptor /FontName /ABCDEF+%s /Flags 4 /Ascent 750 /Descent %d /FontBBox [0 -960 1000 750] >> >>"
                               % (name, encoding, b" ".join(b"0" if code == _NAMES["negationslash"] else b"500" for code in range(256)), name, {b"CMSY10": -960, b"CMEX10": -2960}.get(name, -250)))
        if figure:
            drawn, resources = b"\n".join(figure.out), objects[3].partition(b"/Resources ")[2].removesuffix(b" >>")
            objects[5 + len(_FONTS)] = (b"<< /Type /XObject /Subtype /Form /BBox [0 0 595 842] /Resources %s /Length %d >>\nstream\n%s\nendstream"
                                        % (resources, len(drawn), drawn))
            objects[3] = objects[3].replace(b"/Resources <<", b"/Resources << /XObject << /Figure %d 0 R >>" % (5 + len(_FONTS)))
        objects[3] = objects[3].removesuffix(b">>") + b"/Annots [%s] >>" % b" ".join(self.links)
        return convert(_raw_pdf(objects), "a.pdf", ConvertOptions(page_markers=False, **options)).text


@pytest.fixture
def formulas():
    """Say which texts are formulas of the document."""
    token = _FORMULAS.set(set())
    yield lambda *texts: [_note_formula(text) for text in texts]
    _FORMULAS.reset(token)


class TestFormulasOfALine:
    def test_raised_and_lowered_letters(self):
        page = _Sheet().put("where ").put("x", "italic").lowered("i").put("element", "signs", gap=2.8).put("R", "board", gap=2.8).raised("n", "italic")

        assert page.put(" holds").text() == r"where $x_i \in \mathbb{R}^n$ holds"

    def test_both_at_one_letter_and_one_at_another(self):
        page = _Sheet().put("so ").put("x", "italic").raised("2").lowered("i", "italic", back=3.5).put("j", "italic", 5, -2.5)

        assert page.put(" is").text() == "so $x_{i_j}^2$ is"

    def test_a_mark_raised_at_a_raised_letter(self):
        page = _Sheet().put("a", "italic").put("t", "italic", 7, 4.1).put("minus", "signs", 7, 4.1).put("t", "italic", 7, 4.1)

        assert page.put("j", "italic", 5, 7.4).text() == "$a^{t-t^j}$"

    def test_a_letter_alone_stays_text(self):
        page = _Sheet().put("the angle ").put("alpha", "italic").put(" and ").put("x", "italic").put(" of 0.11 ").put("minus", "signs").put(" 2")

        assert page.text() == "the angle \u03b1 and x of 0.11 \u2212 2"

    def test_a_sign_in_brackets_alone_stays_text(self):
        assert _Sheet().put("the sign (").put("element", "signs").put(") is read").text() == "the sign (\u2208) is read"

    def test_the_marks_of_the_sentence_stay_outside(self):
        page = _Sheet().put("(see ").put("x", "italic").lowered("1").put(", ").put("x", "italic").lowered("2").put(").")

        assert page.text() == "(see $x_1$, $x_2$)."

    def test_names_of_functions_and_the_space_after_a_sign(self):
        page = _Sheet().put("log", gap=0).put("alpha", "italic", gap=1.7).put("x", "italic").put("lessequal", "signs", gap=2.8).put("M", "italic", gap=2.8)

        assert page.text() == r"$\log \alpha x \le M$"

    @pytest.mark.parametrize("mark", [("dagger", "signs"), ("asteriskmath", "signs"), ("a", "italic")])
    def test_the_mark_of_a_note_makes_no_formula_of_a_word(self, mark):
        assert "$" not in _Sheet().put("Mendes").raised(*mark).put(" and others").text()

    def test_cells_near_each_other_are_two_formulas(self):
        page = _Sheet().put("10").raised("minus", "signs").raised("3").put("10", gap=6).raised("minus", "signs").raised("5").put(" m")

        assert page.text() == "$10^{-3}$ $10^{-5}$ m"

    def test_a_bracket_after_a_wide_letter_stays_in_the_formula(self):
        page = _Sheet().put("is ").put("a", "italic").lowered("1").put("=", gap=2.8).put("[", gap=2.8).put("X,", "italic").put("Y", "italic", gap=1.7)

        assert page.put("]", gap=2.2).put("; and").text() == "is $a_1 = [X, Y ]$; and"

    def test_a_sign_put_together_with_a_slash(self):
        page = _Sheet().put("i", "italic").put("element", "signs", gap=2.8).put("/", gap=-5).put("A", "italic", gap=2.8)

        assert page.text() == r"$i \notin A$"

    def test_a_power_of_ten_set_as_text(self):
        """In a cell of a table it was 108, beside `$10^{-8}$`. A figure raised at any other number may be the mark of a note."""
        page = _Sheet().put("of ").put("x", "italic").lowered("i").put(" to ").put("10").raised("8").put(" and 3 ").put("10").raised("2.5")

        assert page.put(" or 110").raised("3").put(" at 25").raised("4").text() == "of $x_i$ to $10^8$ and 3 $10^{2.5}$ or 110^3 at 25^4"

    def test_an_accent_and_a_vector(self):
        page = _Sheet().put("let ").put("tilde").put("x", "italic", gap=-5).put("=", gap=2.8).put("v", "bold", gap=2.8)

        assert page.put(" be").text() == r"let $\tilde{x} = \mathbf{v}$ be"

    def test_a_relation_put_together_of_two_signs(self):
        page = _Sheet().put("A", "italic").put("similar", "signs", up=2.4, gap=2.8).put("=", gap=-5).put("B", "italic", gap=2.8)

        assert page.text() == r"$A \cong B$"

    def test_a_page_that_does_not_begin_at_zero(self):
        """pdfplumber adds the left end of such a page to every place; the lines were moved by it twice, away from their letters."""
        page = _Sheet(left=40).put("of ").put("F").lowered("2,2").put(" and ").put("x", "italic").lowered("i").put(" here")

        assert page.text() == "of F_{2,2} and $x_i$ here"


class TestNamesWithRaisedMarks:
    def test_the_number_of_an_author_makes_no_formula_of_the_name(self):
        page = _Sheet().put("Luca Bindini").raised("1[0009")
        for part in ("0008", "7024", "2888]"):
            page.raised("minus", "signs").raised(part)

        assert "$" not in page.put(" and others").text()

    def test_other_raised_numbers_in_brackets_are_a_formula(self):
        assert "$" in _Sheet().put("Bindini").raised("1[0009").raised("minus", "signs").raised("8]").put(" and others").text()

    @pytest.mark.parametrize("mark", ["\u00b6", "\u00a7", "\u2660", "\u2661", r"\natural", r"\star"])
    def test_the_marks_papers_give_their_authors(self, mark):
        name = SimpleNamespace(base=100.0, scripts=[SimpleNamespace(text=text, font="signs", base=104.0) for text in (mark, "*")])

        assert not _has_a_formula_at_it(name)
        name.scripts.append(SimpleNamespace(text=r"\infty", font="signs", base=104.0))
        assert _has_a_formula_at_it(name)


class TestFractionsInALineOfWord:
    """Word sets the lower part of a small fraction 1.13 of its size under the rule, TeX 0.94."""

    def test_is_no_index(self):
        page = _Sheet().put("x", "italic").put("=", gap=2.8)
        left = page.x + 2.8
        page.put("1", size=7, up=5.6, gap=2.8).put("2", size=7, up=-5.4, gap=-3.5).rule(left, page.x, 2.5).put("y", "italic")

        assert page.text() == r"$x = \frac{1}{2}y$"

    def test_one_of_full_size_is_as_near_as_before(self):
        """The rule of a table, with a row over and one under it."""
        page = _Sheet().put("x", "italic", up=4.4).put("y", "italic", up=-11.3, gap=-5).rule(72, 77, 0)

        assert "frac" not in page.text()


class TestFractionsAndLargeSigns:
    def test_a_fraction(self):
        page = _Sheet().put("a", "italic").put("=", gap=2.8)
        left = page.x + 4
        page.put("x", "italic", up=6.8, gap=5.2).put("2n", "italic", up=-6.9, gap=-7.5).rule(left, page.x, 2.5)

        assert page.text() == r"$a = \frac{x}{2n}$"

    def test_a_small_fraction_between_two_lines(self):
        page = _Sheet().put("text over it is here").line().put("is ")
        left = page.x
        page.put("1", size=7, up=3.9).put("alpha", "italic", 7, -3.4, -3.5).rule(left, page.x, 2.5).put(" of it")

        assert page.text() == "text over it is here\nis $\\frac{1}{\\alpha}$ of it"

    def test_a_fraction_that_is_an_exponent(self):
        """Nothing of its size stands beside it. The exponent was `p`, and the 1 a line of its own."""
        page = _Sheet().put("x", "italic")
        left = page.x
        page.put("1", size=6, up=7.3).put("p", "italic", 6, 0.8, -3).rule(left, page.x, 6).put("=", gap=3).put("y", "italic", gap=2.8)

        assert page.text() == r"$x^{\frac{1}{p}} = y$"

    def test_a_number_underlined_in_a_cell_is_no_fraction_with_the_next_row(self):
        """The best value but one of a table, in letters smaller than the text: 202 and 195 were written as one fraction."""
        page = _Sheet().put("The text of the page is larger than its table, and x", "text").lowered("i", "italic").put(" is a name").line(40)
        page.put("202", size=6, up=1.2).put("195", size=6, up=-5.6, gap=-9).rule(72, 81, 0)

        assert "frac" not in page.text()

    def test_the_limit_of_an_integral_beside_the_lower_part(self):
        """It stands as high as the lower part, which seemed to go on past the rule."""
        page = _Sheet().put("a", "italic").put("=", gap=2.8).put("Z", "large", 10, 13.6, 1.7).put("x+y+zw", "italic", 7, -6.9, -2)
        left = page.x + 2
        page.put("1", up=6.8, gap=4.5).put("xy", "italic", up=-6.9, gap=-7.5).rule(left, page.x, 2.5).put("dx", "italic", gap=1)

        assert page.text() == r"$a = \int_{x+y+zw} \frac{1}{xy}dx$"

    def test_an_index_over_a_sum_is_no_limit_of_it(self):
        """The last index of the upper part stands over the sign of the lower one, higher than a limit does."""
        page = _Sheet().put("a", "italic").put("=", gap=2.8)
        left = page.x + 4
        page.put("x", "italic", up=6.8, gap=4).put("y", "italic", up=6.8).put("d", "italic", 7, 5.3)
        page.put("P", "large", 10, -1.9, -9).put("i", "italic", 7, -12.3).put("z", "italic", up=-9.3, gap=1.7).rule(left, page.x, 2.5)

        assert "xy_d" in page.text() and r"\sum_i z" in page.text()

    def test_a_sum_in_a_small_fraction(self):
        """What is summed is as small as the limits there, and no limit."""
        page = _Sheet().put("a", "italic").put("=", gap=2.8)
        left = page.x + 2
        page.put("1", size=7, up=6.4, gap=8).put("P", "large", 10, 1.9, -9.5).put("i", "italic", 5, -8.6).put("z", "italic", 7, -4.9, 1).rule(left, page.x, 2.5)

        assert page.text() == r"$a = \frac{1}{\sum_i z}$"

    def test_the_lower_limit_in_the_lower_part(self):
        """It is the farthest from the rule, and the upper limit is nearer to it than the line is."""
        page = _Sheet().put("a", "italic").put("=", gap=2.8)
        left = page.x + 4
        page.put("1", up=6.8, gap=13).put("R", "large", 10, -1.2, -14).put("b", "italic", 7, -3.7).put("m", "italic", 5, -4.7)
        page.put("c", "italic", 7, -12.8, -8).put("mn", "italic", 5, -13.8).put("dx", "italic", up=-9.2, gap=3).rule(left, page.x, 2.5)

        assert page.text() == r"$a = \frac{1}{\int_{c_{mn}}^{b_m} dx}$"

    def test_a_small_letter_of_the_line_below_is_no_part(self):
        page = _Sheet().put("a", "italic").put("=", gap=2.8)
        left = page.x + 4
        page.put("1", up=6.8, gap=6.5).put("xy", "italic", up=-6.9, gap=-7.5).rule(left, left + 10, 2.5).put("n", "italic", 5, -14, -4)

        assert r"$a = \frac{1}{xy}$" in page.text()

    def test_letters_nobody_can_place_in_a_fraction_leave_the_rest_of_the_line(self):
        """Two exponents over each other have no name in LaTeX; the line with such a fraction was written as it is drawn, all of it."""
        page = _Sheet().put("a", "italic").lowered("i", "italic").put("=", gap=2.8)
        left = page.x + 4
        page.put("1", up=6.8, gap=5.25).put("G", "italic", up=-6.9, gap=-6.25).put("5", size=5, up=-2.5).put("2", size=5, up=-5.7, gap=-2.5)
        page.rule(left, left + 7.5, 2.5)

        assert "frac" not in page.text() and "$a_i" in page.text()

    @pytest.mark.parametrize(("limit", "gap", "read"), [("x+y", 1.7, True), ("x+y+zw+x+y", 1.7, True), ("x+y+zw+x+y", 16, False)])
    def test_a_sign_with_a_long_limit_in_a_fraction(self, limit, gap, read):
        """The letter after the limit stands farther from the sign than three letters are wide: the part was two lines, and no fraction."""
        page = _Sheet().put("a", "italic").put("=", gap=2.8)
        left = page.x + 4
        page.put("Z", "large", 10, 20.4, 4).put(limit, "italic", 7, 3.4, -2).put("b", "italic", up=6.8, gap=gap)
        right, middle = page.x, (left + page.x) / 2
        page.put("c", "italic", up=-6.9, gap=middle - 2.5 - right).rule(left, right, 2.5)

        assert (rf"\frac{{\int_{{{limit}}} b}}{{c}}" in page.text()) == read

    @pytest.mark.parametrize(("up", "down", "read"), [(6.8, -6.9, True), (8.3, -6.9, False), (6.8, -8.3, False)])
    def test_names_in_a_fraction(self, up, down, read):
        """Two names over a rule are a line of text, as in the head of a table, but for a fraction as far from its rule as TeX sets it."""
        page = _Sheet().put("x", "italic").put("=", gap=2.8)
        left = page.x + 4
        page.put("best", up=up, gap=4).put("-", "italic", up=up, gap=2).put("cost", up=up, gap=2).put("cost", up=down, gap=-34.5).rule(left, left + 49, 2.5)

        assert ("frac" in page.text()) == read

    def test_an_exponent_under_the_rule(self):
        """TeX sets a lower part with an exponent deeper, and the index beside the exponent belongs to it as well."""
        page = _Sheet().put("a", "italic").put("=", gap=2.8)
        left = page.x + 4
        page.put("1", up=6.8, gap=10).put("y", "italic", up=-9, gap=-11).put("n", "italic", 7, -4.2).put("0", size=7, up=-10.6, gap=-3.5).put("z", "italic", up=-9)
        page.rule(left, page.x, 2.5)

        assert page.text() == r"$a = \frac{1}{y_0^nz}$"

    def test_a_lower_part_as_deep_without_an_exponent_is_none(self):
        page = _Sheet().put("a", "italic").put("=", gap=2.8)
        left = page.x + 4
        page.put("1", up=6.8, gap=8).put("yz", "italic", up=-9, gap=-9).put("n", "italic", 7, -10.5).rule(left, page.x, 2.5)

        assert "frac" not in page.text()

    def test_a_root_and_a_line_over_a_letter(self):
        page = _Sheet().put("radical", "signs", up=8.9).put("n", "italic")
        page.rule(page.x - 5, page.x, 9.1).put("lessequal", "signs", gap=2.8).put("z", "italic", gap=2.8).rule(page.x - 5, page.x, 5.8)

        assert page.text() == r"$\sqrt{n} \le \overline{z}$"

    def test_words_underlined_over_a_line_of_text_are_no_fraction(self):
        page = _Sheet().put("FINANCIAL REPORT").rule(72, 152, -2).line().put("of the year x", x := "text").line().put("x", "italic").lowered("i").put(" too")

        assert x and "frac" not in page.text()

    def test_a_year_underlined_over_a_number_is_no_fraction(self):
        page = _Sheet().put("2019").rule(72, 92, -2).line(14).put("1845").line(14).put("x", "italic").lowered("i").put(" too")

        assert "frac" not in page.text()

    def test_a_sum_with_limits(self):
        """TeX draws the upper limit first, then the sign, which hangs from its base line, then the lower limit."""
        page = _Sheet().put("s", "italic").put("=", gap=2.8).put("n", "italic", 7, 12, 6).put("X", "large", 10, 9.6, -6.5)
        page.put("i", "italic", 7, -9.6, -9).put("=1", size=7, up=-9.6).put("x", "italic", gap=1.7).lowered("i", "italic")

        assert page.text() == r"$s = \sum_{i=1}^n x_i$"

    def test_a_limit_under_its_name(self):
        page = _Sheet().put("sup").put("n", "italic", 7, -7, -14).put("element", "signs", 7, -7).put("N", "board", 7, -7).put("x", "italic", gap=6)

        assert page.lowered("n", "italic").text() == r"$\sup_{n\in\mathbb{N}} x_n$"


    def test_the_upper_limit_after_a_bracket_is_not_raised_at_it(self):
        page = _Sheet().put("N", "italic").put('"', "large", 10, 17).put("n", "italic", 7, 12, 1).put("X", "large", 10, 9.6, -6.5)
        page.put("i", "italic", 7, -9.6, -7).put("x", "italic", gap=5).lowered("i", "italic").put("#", "large", 10, 17)

        assert page.text() == r"$N[\sum_i^nx_i]$"

    @pytest.mark.parametrize(("up", "text"), [(0, r"$a = \|x_i\|_L$"), (12, None)])
    def test_a_bar_of_pieces_is_one_when_what_follows_stands_at_its_middle(self, up, text):
        """In a matrix the first line stands higher: such a bar is a sign nobody knows."""
        def bar(page):
            left = page.x
            for piece in range(5):
                page.x = left
                page.put("\r", "large", 10, 17.5 - 6 * piece)
            return page

        page = bar(_Sheet().put("a", "italic").put("=", gap=2.8).put("", gap=2.8)).put("x", "italic", up=up).put("i", "italic", 7, up - 1.5)
        written = bar(page).put("L", "italic", 7, -14).text()

        assert written == text if text else r"\|" not in written

    def test_a_small_fraction_after_a_raised_letter(self):
        page = _Sheet().put("is ").put("N", "italic").raised("j", "italic")
        left = page.x + 1.2
        page.put("a", "italic", 7, 3.6, 1.2).put("y", "italic", 7, -3.4, -3.5).rule(left, page.x, 2.5)

        assert page.put(" of").text() == r"is $N^j\frac{a}{y}$ of"

    def test_the_full_stop_under_the_rule_of_a_root(self):
        page = _Sheet().put("by ").put("radical", "signs", up=8.9)
        left = page.x
        page.put("n", "italic").put(".").rule(left, page.x, 9.1)

        assert page.text() == r"by $\sqrt{n}$."


class TestFractionsInTheItalicOfTheText:
    """mathdesign, txfonts and kpfonts take the letters of a formula from the italic of the text, and only its signs from a font of their own:
    nothing in `2L/c` was of a formula, and it read `2Lc`."""

    @staticmethod
    def _fraction(page: _Sheet, over: str, under: str, font: str = "charter", up: float = 4.3, down: float = -9.4) -> _Sheet:
        left = page.x + 4
        length = max(len(over), len(under)) * 5
        page.put(over, font, up=2.5 + up, gap=4 + (length - len(over) * 5) / 2)
        page.put(under, font, up=2.5 + down, gap=-(len(over) + len(under)) * 2.5)
        page.x = left + length
        return page.rule(left, left + length, 2.5)

    @pytest.mark.parametrize("sign", ["ot1", "rtxr"])
    def test_beside_a_sign_of_formulas(self, sign):
        page = _Sheet().put("T", "charter").lowered("t", "charter").put("=", sign, gap=2.8)

        assert self._fraction(page, "2L", "c").text() == r"$T_t = \frac{2L}{c}$"

    def test_a_letter_of_the_text_between_the_sign_and_it(self):
        page = _Sheet().put("Z", "charter").put("=", "ot1", gap=2.8).put("N", "charter", gap=2.8)

        assert self._fraction(page, "2L", "c").text() == r"$Z = N \frac{2L}{c}$"

    def test_a_small_one_in_a_line(self):
        page = _Sheet().put("so ", "upright").put("x", "charter").put("=", "ot1", gap=2.8)
        left = page.x + 2.8
        page.put("k", "charter", 7, 4.8, 2.8).put("n", "charter", 7, -3.5, -3.5).rule(left, page.x, 2.5)

        assert page.put(" holds", "upright").text() == r"so $x = \frac{k}{n}$ holds"

    @pytest.mark.parametrize("under, written", [("det", r"\det"), ("kB", None)])
    def test_a_small_one_with_upright_letters(self, under, written):
        """The name of a function belongs to a formula; a word or a unit in upright letters may be a cell of a table."""
        page = _Sheet().put("so ", "upright").put("x", "charter").put("=", "ot1", gap=2.8)
        left, length = page.x + 2.8, len(under) * 3.5
        page.put("1", "upright", 7, 4.8, 2.8 + length / 2 - 1.75).put(under, "upright", 7, -3.5, -length / 2 - 1.75).rule(left, page.x, 2.5)
        text = page.put(" holds", "upright").text()

        assert (rf"\frac{{1}}{{{written}}}" in text) if written else "frac" not in text

    def test_letters_with_an_index_are_no_words(self):
        """`d_i - d_j a_i` seemed to hold the words `di`, `dj` and `ai`; the index raises it by a tenth of its size too."""
        page = _Sheet().put("d", "charter").put("=", "ot1", gap=2.8)
        left = page.x + 4
        page.put("d", "charter", up=7.6, gap=4).put("i", "charter", 7, 6.1).put("-", "ot1", up=7.6).put("d", "charter", up=7.6).put("j", "charter", 7, 6.1)
        right = page.x
        page.put("b", "charter", up=-6.9, gap=left - right + 6).put("c", "charter", up=-6.9)
        page.x = right

        assert page.rule(left, right, 2.5).text() == r"$d = \frac{d_i-d_j}{\text{bc}}$"

    def test_the_name_of_a_function_and_its_letter_are_no_word(self):
        page = _Sheet().put("L", "charter").put("=", "ot1", gap=2.8)
        left = page.x + 2.8
        page.put("ln", "upright", 7, 4.8, 2.8).put("y", "charter", 7, 4.8).put("+", "ot1", 7, 4.8).put("ln", "upright", 7, 4.8).put("z", "charter", 7, 4.8)
        right = page.x
        page.put("yz", "charter", 7, -3.5, left - right + 8.75)
        page.x = right

        assert r"\frac{\ln y+\ln z}{\text{yz}}" in page.rule(left, right, 2.5).text()

    def test_words_of_a_fraction_are_one_piece_of_text(self):
        """LaTeX sets `\\text{true} \\text{pairs}` without the space between them."""
        page = _Sheet().put("F", "charter").put("=", "ot1", gap=2.8)
        left = page.x + 4
        page.put("true", "upright", up=6.8, gap=4).put("pairs", "upright", up=6.8, gap=3.3)
        right = page.x
        page.put("all", "upright", up=-6.9, gap=(left - right) / 2 - 22).put("pairs", "upright", up=-6.9, gap=3.3)
        page.x = right

        assert page.rule(left, right, 2.5).text() == r"$F = \frac{\text{true pairs}}{\text{all pairs}}$"

    def test_the_letter_a_with_an_index_or_before_a_sign(self):
        """It was taken for the article wherever it stood: `a_1^2b` lost its index, and `a = b` its first letter."""
        page = _Sheet().put("x", "charter").put("=", "ot1", gap=2.8).put("a", "charter", gap=2.8).raised("2", "upright").lowered("1", "upright", back=3.5)

        assert page.put("b", "charter").put("+", "ot1", gap=2.2).put("a", "charter", gap=2.2).put("=", "ot1", gap=2.8).put("y", "charter", gap=2.8).text() == (
            "$x = a_1^2b + a = y$")

    def test_the_article_before_a_formula_is_a_word(self):
        page = _Sheet().put("is ", "slanted").put("a", "slanted").put("x", "italic", gap=3.3).lowered("i", "italic")

        assert page.put(" so", "slanted").text() == "is a $x_i$ so"

    def test_the_letter_of_an_item_is_no_formula(self):
        page = _Sheet().put("w", "italic").lowered("i", "italic").put(".", "slanted").put("(a)", "slanted", gap=3.3)

        assert page.put("N", "italic", gap=3.3).lowered("j", "italic").text() == "$w_i$. (a) $N_j$"

    def test_a_letter_after_a_word_of_the_sentence_is_a_word(self):
        page = _Sheet().put("x", "italic").lowered("i", "italic").put(" has ", "upright").put("Vitamin A", "slanted")

        assert "Vitamin A $= y_j$" in page.put("=", "ot1", gap=2.8).put("y", "italic", gap=2.8).lowered("j", "italic").text()

    def test_two_amounts_under_each_other_are_no_fraction(self):
        """An underlined amount of a table over the next one, beside a sign of formulas."""
        page = _Sheet().put("x", "charter").put("=", "ot1", gap=2.8)

        assert "frac" not in self._fraction(page, "1,234", "5,678").text()

    def test_without_a_sign_beside_it_a_word_over_a_rule_is_none(self):
        """The names of a table over the rule of their column, on a page that has formulas."""
        page = _Sheet().put("x", "italic").lowered("i", "italic").put(" is a name", "upright").line(40)

        assert "frac" not in self._fraction(page.put("total", "upright"), "price", "value").text()

    def test_cells_farther_from_the_rule_than_in_a_fraction_are_none(self):
        """An underlined value over the one of the next row, beside a cell that holds a sign of formulas."""
        page = _Sheet().put("x", "charter").put("=", "ot1", gap=2.8)

        assert "frac" not in self._fraction(page, "ab", "cd", up=2, down=-10).text()


class TestLimitsInAFontOfAllOfMathematics:
    """Cambria Math and Latin Modern Math have their large signs on the line, not hanging from over it. None was a sign with limits: those of
    a formula on a line of its own were lines of their own, the upper one before the formula."""

    def test_over_and_under_a_sum(self):
        page = _Sheet().put("y", "italic").put("=", "whole", gap=2.8).put("summation", "whole", gap=2.8)
        page.put("n", "whole", 7, 11, -4.5).put("i=1", "whole", 7, -10, -7)

        assert page.put("x", "italic", gap=1.7).lowered("i", "italic").text() == r"$y = \sum_{i=1}^n x_i$"

    def test_beside_an_integral_with_its_upright_d(self):
        page = _Sheet().put("y", "italic").put("=", "whole", gap=2.8).put("integral", "whole", gap=2.8)
        page.put("b", "italic", 7, 9).put("0", "whole", 7, -6, -3.5).put("x", "italic", gap=1.7).raised("2", "whole")

        assert page.put("d", "whole", gap=1).put("x", "italic").text() == r"$y = \int_0^b x^2dx$"

    def test_beside_a_sum_in_a_line_of_word(self):
        """Word sets them beside the sign there, by less than the limits of a formula on a line of its own."""
        page = _Sheet().put("so ").put("y", "italic").put("=", "whole", gap=2.8).put("summation", "whole", gap=2.8)
        page.put("n", "whole", 7, 3.5).put("j=1", "whole", 7, -2.8, -3.5).put("x", "italic", gap=1.7).lowered("j", "italic")

        assert page.put(" holds").text() == r"so $y = \sum_{j=1}^n x_j$ holds"

    @pytest.mark.parametrize("before", [True, False])
    def test_drawn_before_the_sign_or_after_the_formula(self, before):
        page = _Sheet().put("y", "italic").put("=", "whole", gap=2.8)
        at = page.x + 2.8

        def limits() -> None:
            rest, page.x = page.x, at
            page.put("i=1", "whole", 7, -10, 2.8).put("n", "whole", 7, 12, -7)
            page.x = rest
        if before:
            limits()
        page.put("summation", "whole", gap=7.8).put("x", "italic", gap=6)
        if not before:
            limits()

        assert page.text() == r"$y = \sum_{i=1}^n x$"

    def test_in_the_lower_part_of_a_fraction(self):
        """The sign stood over the rule when it was taken to hang from over its line."""
        page = _Sheet().put("y", "italic").put("=", "whole", gap=2.8)
        left = page.x + 4
        page.put("summation", "whole", up=-7, gap=4).put("n", "whole", 7, -3.5).put("j=1", "whole", 7, -9.8, -3.5).put("x", "italic", up=-7, gap=1.7)
        right = page.x
        page.put("z", "italic", up=6.8, gap=(left - right) / 2 - 2.5)
        page.x = right

        assert page.rule(left, right, 2.5).text() == r"$y = \frac{z}{\sum_{j=1}^n x}$"

    def test_the_indices_of_the_lines_over_and_under_a_sum_stay_where_they_are(self):
        """In running text the index of one line stands as high over the sum of the next as an upper limit would."""
        page = _Sheet().put("the cost of ").put("x", "italic").lowered("i", "italic").put(" is set").line(12)
        page.put("and the sum ").put("summation", "whole").put(" x is all").line(12)
        page.put("and so that ").put("y", "italic").raised("2", "whole").put(" is known")

        assert page.text() == "the cost of $x_i$ is set\nand the sum ∑ x is all\nand so that $y^2$ is known"

    def test_of_sums_under_each_other_each_has_its_own(self):
        """A limit between two lines was written at both sums."""
        page = _Sheet()
        for at in range(3):
            page.put("y", "italic").put("=", "whole", gap=2.8).put("summation", "whole", gap=2.8)
            page.put("n", "whole", 7, 11, -4.5).put("i=1", "whole", 7, -10, -7).put("x", "italic", gap=1.7).line(24)

        assert page.text().split("\n") == [r"$y = \sum_{i=1}^n x$"] * 3

    def test_of_two_sums_beside_each_other_each_has_its_own(self):
        """Drawn after both signs, as Word does, the limits stand as close as one line of letters."""
        page = _Sheet().put("y", "italic").put("=", "whole", gap=2.8).put("summation", "whole", gap=5.6)
        left = page.x
        page.put("summation", "whole", gap=7.2).put("x", "italic", gap=5)
        page.x = left
        page.put("i=1", "whole", 7, -10, -7.75).put("j=1", "whole", 7, -10, 1.7)

        assert page.text() == r"$y = \sum_{i=1} \sum_{j=1} x$"

    def test_a_limit_with_an_index_stands_higher(self):
        """Word lifts `N_b` by the depth of its index, past the height of other limits, and draws it after the formula."""
        page = _Sheet().put("y", "italic").put("=", "whole", gap=2.8).put("summation", "whole", gap=5.6)
        left = page.x
        page.put("x", "italic", gap=5).put("+", "whole", gap=2.8).put("z", "italic", gap=2.8)
        page.x = left
        page.put("N", "whole", 7, 16.5, -4.5).put("b", "whole", 5, 14.9).put("i=1", "whole", 7, -12, -8)

        assert page.text() == r"$y = \sum_{i=1}^{N_b}x + z$"

    def test_the_words_of_a_note_under_a_sum_are_no_limit(self):
        """Word for word apart as in a justified line: the two words under the sign were taken out of the note."""
        page = _Sheet().put("the whole of the cost is ").put("summation", "whole").put(" x")
        page.line(11)
        for word in "1 See the annual report of the whole bank for more of this".split():
            page.put(word, "text", 7, gap=5)

        assert "1 See the annual report of the whole bank for more of this" in page.text()

    @pytest.mark.timing
    def test_many_signs_over_each_other_take_no_letter_twice(self):
        """Each of 24 large sums within a winding band of small letters took all of them: the page grew to ten times its letters."""
        def page(sign: str) -> _Sheet:
            page = _Sheet()
            for number in range(2000):
                if number == 1250:  # in the middle of a line
                    for at in range(24):
                        page.x, page.y = 265 + at * 3.1, 600 + at % 5 * 2.1
                        page.put(sign, "whole", 100)
                row, at = divmod(number, 500)
                page.x, page.y = 20 + (499 - at if row % 2 else at) * 1.1, 495 + row * 1.4
                page.put("a", "text", 1)
            return page

        assert fastest(lambda: page("summation").text()) < 3 * fastest(lambda: page("x").text()) + 0.2

    def test_a_d_without_an_integral_is_text(self):
        page = _Sheet().put("x", "italic").raised("2", "whole").put("d", "upright").put("x", "italic")

        assert "x^2d" not in page.text()


class TestCalligraphicCapitalsOfStix:
    def test_letters_the_file_has_for_private_characters(self):
        """ACM sets `\\mathcal` in this font, whose capitals the file maps to U+E22D and on: `\\mathcal{H}^1` lost its letter."""
        name = "ABCDEF+STIXMathCalligraphy-Regular"

        assert [_read_as(chr(0xE22D + at), name)[0] for at in (0, 7, 15, 25)] == [r"\mathcal{A}", r"\mathcal{H}", r"\mathcal{P}", r"\mathcal{Z}"]
        assert _read_as(chr(0xE22D), "CharterBT-Roman")[1] is None


class TestCases:
    """TeX draws a brace, then line after line beside it: the value, the condition at one place in all lines."""

    def _page(self, *lines, brace="(", up=(7.2, -7.2), before=True) -> _Sheet:
        """`f =`, the brace, and the lines: each a list of `(text, font, x)`, `x` after the brace."""
        page = _Sheet()
        if before:
            page.put("f", "italic").put("=", gap=2.8).put("", gap=2.8)
        page.put(brace, "large", 10, 17.5)
        self.left = page.x
        for height, line in zip(up, lines, strict=True):
            for text, font, x in line:
                page.x = self.left + x
                page.put(text, font, up=height)
        return page

    _ONE = [("1", "text", 0), ("if", "text", 20), ("n", "italic", 33), ("is", "text", 41), ("odd,", "text", 54)]
    _OTHER = [("0", "text", 0), ("otherwise.", "text", 20)]

    def test_values_and_their_conditions(self):
        page = self._page(self._ONE, self._OTHER)
        page.x = 500
        page.put("(3)")

        assert page.text() == r"$f = \begin{cases} 1 & \text{if } n \text{ is odd}, \\ 0 & \text{otherwise}. \end{cases}$ (3)"

    def test_what_follows_at_the_middle_is_no_part(self):
        page = self._page(self._ONE, self._OTHER).put("where", gap=20).put("n", "italic", gap=3).put("=1", gap=3)

        assert page.text().endswith(r"\text{otherwise}. \end{cases}$ where $n =1$")

    def test_lines_without_a_second_column(self):
        """A system of equations; what stands at different places is no column."""
        page = self._page([("a", "italic", 0), ("=1", "text", 7), ("b", "italic", 40)], [("c", "italic", 0), ("=2", "text", 7), ("d", "italic", 52)])

        assert page.text() == r"$f = \begin{cases} a =1 b \\ c =2 d \end{cases}$"

    def test_a_number_on_the_left_is_no_part(self):
        page = self._page(self._ONE, self._OTHER)
        page.x = 40
        page.put("(3)")

        assert page.text() == r"(3) $f = \begin{cases} 1 & \text{if } n \text{ is odd}, \\ 0 & \text{otherwise}. \end{cases}$"

    def test_the_text_below_is_no_part(self):
        page = self._page(self._ONE, self._OTHER)
        page.y -= 24
        page.x = self.left + 5
        page.put("below")

        assert page.text().endswith("\\end{cases}$\nbelow")

    def test_the_line_before_says_where_the_base_is(self):
        """The brace of a font that is not as large as the letters does not stand at their middle."""
        page = _Sheet().put("f", "italic", up=-1.6).put("=", up=-1.6, gap=2.8).put("", gap=2.8).put("(", "large", 10, 17.5)
        left = page.x
        for text, up in (("a", 7.2), ("b", -7.2)):
            page.x = left
            page.put(text, "italic", up=up)

        assert page.text() == r"$f = \begin{cases} a \\ b \end{cases}$"

    @pytest.mark.parametrize("lines", [[_ONE, []], [[(text, font, x + 15) for text, font, x in line] for line in (_ONE, _OTHER)]])
    def test_one_line_and_lines_far_from_the_brace_are_none(self, lines):
        assert r"\begin" not in self._page(*lines).text()

    @pytest.mark.parametrize(("brace", "up", "high"), [("\x1a", 7.2, 14.5), ("uni007BFE02", 7.2, 17.5)])
    def test_the_other_braces(self, brace, up, high):
        """The next smaller one, and one named with its size."""
        page = _Sheet().put("f", "italic").put("=", gap=2.8).put("", gap=2.8).put(brace, "large", 10, high)
        left = page.x
        for text, at in (("a", up), ("b", -up)):
            page.x = left
            page.put(text, "italic", up=at)

        assert page.text() == r"$f = \begin{cases} a \\ b \end{cases}$"

    def test_words_after_a_sign_and_after_a_bar(self):
        page = self._page([("n", "italic", 0), ("element", "signs", 8), ("Set", "text", 16)], [("|n|", "text", 0), ("if", "text", 18), ("b", "italic", 31)])

        assert page.text() == r"$f = \begin{cases} n \in \text{Set} \\ |n| \text{ if } b \end{cases}$"

    @pytest.mark.parametrize("names", [("bracelefttp", "braceex", "braceleftmid", "braceex", "braceleftbt"),
                                       ("uni23A7", "braceex", "uni23A8", "braceex", "uni23A9")])
    def test_a_brace_of_pieces(self, names):
        """Three lines: TeX draws the brace in pieces, and a file names them by one of two sets of characters."""
        page = _Sheet().put("f", "italic").put("=", gap=2.8).put("", gap=2.8)
        left = page.x
        for name, up in zip(names, (25, 16, 11.5, -6.5, -11), strict=True):
            page.x = left
            page.put(name, "large", 10, up)
        for text, up in (("1", 14.4), ("2", 0), ("3", -14.4)):
            page.x = left + 5
            page.put(text, up=up).put("for", up=up, gap=12).put("n", "italic", up=up, gap=3)

        assert page.text() == r"$f = \begin{cases} 1 & \text{for } n \\ 2 & \text{for } n \\ 3 & \text{for } n \end{cases}$"

    def test_a_set_of_two_lines_is_none(self):
        page = self._page(self._ONE, self._OTHER).put(")", "large", 10, 17.5)

        assert r"\begin" not in page.text()

    def test_a_set_of_two_lines_in_braces_of_pieces_is_none(self):
        page = _Sheet().put("f", "italic").put("=", gap=2.8).put("", gap=2.8)
        for names, x in ((("bracelefttp", "braceleftmid", "braceleftbt"), 100), (("bracerighttp", "bracerightmid", "bracerightbt"), 150)):
            for name, up in zip(names, (20, 11.5, -6), strict=True):
                page.x = x
                page.put(name, "large", 10, up)
            if x == 100:
                for text, up in (("a", 7.2), ("b", -7.2)):
                    page.x = 105
                    page.put(text, "italic", up=up)

        assert r"\begin" not in page.text()

    def test_a_set_within_a_line(self):
        page = self._page([("n", "italic", 0), ("element", "signs", 7), ("n", "large", 14), ("1", "text", 21), ("o", "large", 27)], self._OTHER)

        assert page.text() == r"$f = \begin{cases} n \in \{ 1\} \\ 0 \text{ otherwise}. \end{cases}$"

    def test_cut_in_the_middle(self):
        """What comes back up within the lines, as after a fraction that was not read, would be left out."""
        page = self._page(self._ONE, self._OTHER)
        page.x = self.left + 20
        page.put("n", "italic").put("=3")

        assert r"\begin" not in page.text()

    @pytest.mark.parametrize(("size", "up"), [(7, -7.2), (10, -1.2)])
    def test_a_small_or_close_line_is_no_case(self, size, up):
        """The limit under a sign, and the lower part of a fraction that was not read."""
        page = self._page(self._ONE, [], up=(7.2, 0))
        page.x = self.left
        page.put("k", "italic", size, up)

        assert r"\begin" not in page.text()

    def test_cases_within_cases(self):
        """The inner brace first: its lines are one value of the outer one."""
        page = _Sheet().put("f", "italic").put("=", gap=2.8).put("", gap=2.8)
        left = page.x
        for name, up in zip(("bracelefttp", "braceex", "braceleftmid", "braceex", "braceleftbt"), (30, 21, 11.5, -6.5, -16), strict=True):
            page.x = left
            page.put(name, "large", 10, up)
        page.put("1", up=17)
        page.x = left + 5
        page.put("g", "italic", up=-10).put("(", "large", 10, 7.5)
        inner = page.x
        for text, up in (("a", -2.8), ("b", -17.2)):
            page.x = inner
            page.put(text, "italic", up=up)

        assert page.text() == r"$f = \begin{cases} 1 \\ g\begin{cases} a \\ b \end{cases} \end{cases}$"

    def test_a_sign_nobody_knows_leaves_the_lines(self):
        """They are written as they were, and so is what stands before the brace."""
        text = self._page([*self._ONE, ("x", "esint", 76)], [("a=", "italic", 0), ("b", "italic", 12)]).text()

        assert r"\begin" not in text and "$a= b$" in text

    def test_alone_it_keeps_its_place_over_the_text(self):
        """The box of the brace reaches down to the next line."""
        page = self._page(self._ONE, self._OTHER, before=False).line(30, 40).put("The next line of the page")

        assert page.text() == (r"$\begin{cases} 1 & \text{if } n \text{ is odd}, \\ 0 & \text{otherwise}. \end{cases}$" "\n\nThe next line of the page")


class TestMatrices:
    """TeX sets the lines of a matrix, and the two of a binomial, about the middle of the brackets, a line 1.2 sizes under the other.
    The codes of the font for round brackets used here are those of the space and of `!`, for square ones of `"` and `#`."""

    def _page(self, *lines, opens=" ", closes="!", up=(6, -6), size=10, high=14.1, rules=()) -> _Sheet:
        """`a =`, the bracket, the lines, each a list of `(text, font, x)`, `x` after the bracket, and the other bracket."""
        page = _Sheet().put("a", "italic").put("=", gap=2.8).put("", gap=2.8)
        page.put(opens, "large", 10, high)
        self.left = left = end = page.x
        for height, line in zip(up, lines, strict=True):
            for text, font, x in line:
                page.x = left + x
                page.put(text, font, size, height)
                end = max(end, page.x)
        for x0, x1, height in rules:
            page.rule(left + x0, left + x1, height)
        page.x = end
        return page.put(closes, "large", 10, high)

    _ROWS = [("b", "italic", 0), ("0", "text", 15)], [("1", "text", 0), ("c", "italic", 15)]

    def test_rows_and_columns(self):
        assert self._page(*self._ROWS).put("=1", gap=2.8).text() == r"$a = \begin{pmatrix} b & 0 \\ 1 & c \end{pmatrix} =1$"

    def test_square_brackets_and_a_cell_without_text(self):
        page = self._page(self._ROWS[0], self._ROWS[1][1:], opens='"', closes="#")

        assert page.text() == r"$a = \begin{bmatrix} b & 0 \\ & c \end{bmatrix}$"

    def test_a_gap_in_one_row_is_no_column(self):
        """The other line goes on there."""
        page = self._page([("b", "italic", 0), ("c", "italic", 15)], [("bcde", "italic", 0)])

        assert page.text() == r"$a = \begin{pmatrix} b c \\ bcde \end{pmatrix}$"

    def _high(self, *letters, width=28) -> _Sheet:
        """The same with brackets of pieces, as high as three lines; the letters are `(x, text, up)`."""
        page = _Sheet().put("a", "italic").put("=", gap=2.8).put("", gap=2.8)
        for side in ("left", "right"):
            left = page.x
            for name, height in ((f"paren{side}tp", 20.5), (f"paren{side}bt", 2.5)):
                page.x = left
                page.put(name, "large", 10, height)
            if side == "left":
                left = page.x
                for x, text, up in letters:
                    page.x = left + x
                    page.put(text, "italic" if text.isalpha() else "text", up=up)
                page.x = left + width
        return page

    _COLUMN = (0, "b", 12), (0, "c", 0), (0, "d", -12)

    def test_brackets_of_pieces_and_dots(self):
        """Three full stops, one under the other or down a slope, are one sign on the line of the last."""
        page = self._high((0, "b", 12), (15, "0", 12), (0, ".", 8), (0, ".", 4), (0, ".", 0), (15, ".", 7), (19, ".", 4), (23, ".", 1),
                          (0, "0", -12), (15, "c", -12))

        assert page.text() == r"$a = \begin{pmatrix} b & 0 \\ \vdots & \ddots \\ 0 & c \end{pmatrix}$"

    def test_dots_of_a_line_are_others(self):
        page = self._page([("b", "italic", 0), (".", "text", 5), (".", "text", 10), (".", "text", 15), ("c", "italic", 20)], [("c", "italic", 0)])

        assert page.text() == r"$a = \begin{pmatrix} b\ldots c \\ c \end{pmatrix}$"

    def test_what_is_raised_at_one(self):
        assert self._high(*self._COLUMN, width=5).put("T", "italic", 7, 16.6).text() == r"$a = \begin{pmatrix} b \\ c \\ d \end{pmatrix}^T$"
        assert self._page(*self._ROWS).put("T", "italic", 7, 10.2).text() == r"$a = \begin{pmatrix} b & 0 \\ 1 & c \end{pmatrix}^T$"

    def test_lines_beside_the_middle_of_high_brackets(self):
        assert r"\begin" not in self._high((0, "b", 14), (0, "c", 3), (0, "d", -9), width=5).text()

    def test_columns_near_each_other(self):
        """Half a size is enough; the spaces at a sign, one over the other, are less."""
        near = [("b", "italic", 0), ("0", "text", 10)], [("1", "text", 0), ("c", "italic", 10)]
        sums = [("b", "italic", 0), ("=", "text", 7.8), ("c", "italic", 15.6)], [("d", "italic", 0), ("=", "text", 7.8), ("e", "italic", 15.6)]

        assert self._page(*near).text() == r"$a = \begin{pmatrix} b & 0 \\ 1 & c \end{pmatrix}$"
        assert self._page(*sums).text() == r"$a = \begin{pmatrix} b = c \\ d = e \end{pmatrix}$"

    @pytest.mark.parametrize(("up", "first", "read"), [
        ((6, -6), [("b", "italic", 0), ("0", "text", 15)], r"\begin{pmatrix} b & 0 \\ \frac{1}{2} & c \end{pmatrix}"),
        ((6.8, -6.9), [("b", "italic", 0)], r"\begin{pmatrix} b \\ \frac{1}{2}c \end{pmatrix}")])
    def test_a_fraction_in_a_cell(self, up, first, read):
        """Its rule is its own, and it takes the two lines as far from each other as the parts of a binomial."""
        page = self._page(first, [("c", "italic", 15 if len(first) > 1 else 4)], up=up, rules=[(0, 3.5, up[1] + 2.5)])
        closing, end = page.out.pop(), page.x
        page.x = self.left
        page.put("1", size=7, up=up[1] + 3.9).put("2", size=7, up=up[1] - 3.4, gap=-3.5)
        page.out.append(closing)
        page.x = end

        assert page.text() == f"$a = {read}$"

    def test_a_bracket_that_is_not_as_high(self):
        page = self._page(*self._ROWS[:1], up=(6,))
        page.out.pop()
        page.x -= 20
        page.put("1", up=-6).put("c", "italic", up=-6, gap=10)

        assert r"\begin" not in page.put("!", "large", 10, 20).text()

    def test_letters_of_other_places(self):
        """A letter drawn between the two that stands before them."""
        assert r"\begin" not in self._page([("b", "italic", 0), ("0", "text", 15)], [("1", "text", -12), ("c", "italic", 15)]).text()

    _TWO = [("n", "italic", 0)], [("k", "italic", 0)]

    def test_a_binomial(self):
        """Its parts stand farther from each other than two rows."""
        assert self._page(*self._TWO, up=(6.8, -6.9)).text() == r"$a = \binom{n}{k}$"

    def test_a_small_binomial_in_a_line(self):
        page = self._page(*self._TWO, up=(4.3, -3.6), size=7, high=8.3).put("=1", gap=2.8)

        assert page.text() == r"$a = \binom{n}{k} =1$"

    def test_a_column_of_two_rows(self):
        assert self._page(*self._TWO).text() == r"$a = \begin{pmatrix} n \\ k \end{pmatrix}$"
        assert self._page(*self._TWO, opens='"', closes="#", up=(6.8, -6.9)).text() == r"$a = \begin{bmatrix} n \\ k \end{bmatrix}$"

    def test_a_rule_between_the_two_is_that_of_a_fraction(self):
        """Nothing else says it is no binomial: TeX sets both alike."""
        page = self._page([("m", "text", 0), ("x", "text", 9)], [("k", "text", 4)], up=(6.8, -6.9), rules=[(0, 14, 2.5)])

        assert r"\binom" not in page.text()

    def test_a_rule_that_is_no_fraction(self):
        text = self._page([("nmbc", "italic", 0)], [("kl", "italic", 0)], up=(6.8, -6.9), rules=[(12, 20, 1)]).text()

        assert r"\begin" not in self._page(*self._ROWS, rules=[(8, 13, 1)]).text() and r"\frac" not in text and r"\binom" not in text

    @pytest.mark.parametrize("up", [(9, -3), (4, -4)])
    def test_lines_not_about_the_middle_or_too_close(self, up):
        """The limit of a sum, or a set over two lines."""
        text = self._page(*self._ROWS, up=up).text()

        assert r"\begin" not in text and r"\binom" not in text

    def test_one_line_is_none(self):
        assert self._page([("b", "italic", 0)], up=(0,)).text() == "$a = (b)$"

    def test_a_letter_nobody_knows(self):
        """The lines stay as they were, and the formula in another cell is one."""
        text = self._page([("x", "esint", 0), ("0", "text", 15)], [("1", "text", 0), ("c", "italic", 15), ("=", "text", 22.8), ("b", "italic", 30.6)]).text()

        assert r"\begin" not in text and "$c = b$" in text

    def test_alone_it_keeps_its_place_over_the_text(self):
        """The box of the bracket reaches down to the next line."""
        page = _Sheet().put(" ", "large", 10, 14.1)
        left = page.x
        for text, up in (("b", 6), ("c", -6)):
            page.x = left
            page.put(text, "italic", up=up)
        page = page.put("!", "large", 10, 14.1).line(30, 40).put("The next line of the page")

        assert page.text() == "$\\begin{pmatrix} b \\\\ c \\end{pmatrix}$\n\nThe next line of the page"

    def test_one_in_another(self):
        page = _Sheet().put("a", "italic").put("=", gap=2.8).put(" ", "large", 10, 14.1, gap=2.8).put("x", "italic")
        page.put(" ", "large", 10, 14.1)
        left = page.x
        for text, up in (("b", 6), ("c", -6)):
            page.x = left
            page.put(text, "italic", up=up)

        assert page.put("!", "large", 10, 14.1).put("!", "large", 10, 14.1).text() == r"$a = (x\begin{pmatrix} b \\ c \end{pmatrix})$"


class TestHighBrackets:
    """A bracket put together of pieces, which stands at the middle of the formula."""

    def _bracket(self, page: _Sheet, side: str, up: float = 20.5) -> _Sheet:
        left = page.x
        for name, height in ((f"paren{side}tp", up), (f"paren{side}bt", up - 18)):
            page.x = left
            page.put(name, "large", 10, height)
        return page

    def test_around_a_sum(self):
        page = self._bracket(_Sheet().put("a", "italic").put("=", gap=2.8).put("", gap=2.8), "left").put("x", "italic").lowered("i", "italic")

        assert self._bracket(page, "right").raised("2").text() == r"$a = (x_i)^2$"

    @pytest.mark.parametrize(("closed", "read"), [(True, "$a = (x_i)$"), (False, "$a = (x_i$")])
    def test_lines_after_one(self, closed, read):
        """Its bracket stands as high as the one before and does not close it: read, the lines would be the one in the middle."""
        page = self._bracket(_Sheet().put("a", "italic").put("=", gap=2.8).put("", gap=2.8), "left").put("x", "italic").lowered("i", "italic")
        page = self._bracket(self._bracket(page, "right") if closed else page, "left")
        left = page.x
        for text, up in (("b", 14), ("c", 0), ("d", -9)):
            page.x = left
            page.put(text, "italic", up=up)
        text = self._bracket(page, "right").text()

        assert read in text and "(c" not in text and r"\begin" not in text

    def test_one_the_file_calls_a_space(self):
        """The code of the highest `(` of the font is that of the space: left out, the formula had only the other half."""
        page = _Sheet().put("a", "italic").put("=", gap=2.8).put(" ", "large", 10, 17.5, gap=2.8).put("x", "italic").put("!", "large", 10, 17.5)

        assert page.text() == "$a = (x)$"

    def test_one_around_another_as_high(self):
        """The inner one is closed first, and the outer is still open then."""
        page = self._bracket(_Sheet().put("a", "italic").put("=", gap=2.8).put("", gap=2.8), "left").put("b", "italic")
        page = self._bracket(self._bracket(page, "left").put("x", "italic").lowered("i", "italic"), "right")
        page = self._bracket(page, "right")
        for text, up in (("c", 14), ("d", 0), ("e", -14)):
            page.put(text, "italic", up=up)

        assert "$a = (b(x_i))" in page.text()

    def test_a_wide_limit_right_after_one(self):
        """It begins before the sign and, with a fraction in it, stands higher over it than others; nothing is raised at the bracket."""
        page = self._bracket(_Sheet().put("a", "italic").put("=", gap=2.8).put("", gap=2.8), "left")
        page.put("2", size=7, up=15).put("n", "italic", 7, 15).put("+1", size=7, up=15).put("X", "large", 10, 9.6, -9.5).put("x", "italic", gap=6)

        assert self._bracket(page, "right").text() == r"$a = ( \sum^{2n+1} x)$"

    def test_the_other_half_needs_nothing_after_it(self):
        """What is drawn next, a number far under it, does not say where the formula stands."""
        page = self._bracket(_Sheet().put("a", "italic").put("=", gap=2.8).put("", gap=2.8), "left").put("x", "italic").lowered("i", "italic")
        page = self._bracket(page, "right").line(40).put("The next line")

        assert page.text() == "$a = (x_i)$\n\nThe next line"

    @pytest.mark.parametrize("signs", [1, 5])
    def test_a_small_fraction_after_one(self, signs):
        """It is as large as the line of the bracket. The small letter before it, at the height of its rule by chance, does not say so, nor
        does the next letter of the line, far behind large signs."""
        page = self._bracket(_Sheet().put("k", "italic", 7, 0.75), "left")
        left = page.x
        page.put("1", size=7, up=4).put("2", size=7, up=-3.5, gap=-3.5).rule(left, page.x, 2.5)
        for _ in range(signs):
            page.put("X", "large", 10, 9.6, 2)

        assert rf"$\frac{{1}}{{2}} {' '.join([chr(92) + 'sum'] * signs)} x$" in self._bracket(page.put("x", "italic", gap=2), "right").text()

    def test_a_letter_nobody_knows_leaves_the_part_before(self):
        page = self._bracket(_Sheet().put("a", "italic").lowered("i", "italic").put("=", gap=2.8).put("b", "italic", gap=2.8), "left")
        page.put("x", "italic").put("y", "italic").put("circumflex", "abx", 7, 3.6)

        assert page.text().startswith("$a_i = b$")

    def test_one_outside_a_formula_is_written(self):
        """`f(x_1, y_1)` with a wide gap after the comma is two formulas, and the bracket closes after the second."""
        page = self._bracket(_Sheet().put("f", "italic"), "left").put("x", "italic").lowered("1").put(",").put("y", "italic", gap=6).lowered("1")

        assert self._bracket(page, "right").text() == "$f(x_1$, $y_1$)"

    def test_a_brace_at_the_height_of_a_fraction(self):
        """The upper part of the fraction is on the base the brace is known by: its line does not go on there."""
        page = _Sheet().put("f", "italic").put("=", gap=2.8).put("", gap=2.8)
        left = page.x
        for name, up in (("bracelefttp", 23), ("braceleftmid", 11.5), ("braceleftbt", -9)):
            page.x = left
            page.put(name, "large", 10, up)
        x = page.x
        page.put("1", up=10).put("2", up=-3.7, gap=-5).rule(x, page.x, 5.7).put("n", "italic", up=3.2, gap=3)
        page.x = x
        page.put("0", up=-13.7)

        assert page.text() == r"$f = \begin{cases} \frac{1}{2} n \\ 0 \end{cases}$"

    def test_a_root_of_a_fraction(self):
        page = _Sheet().put("a", "italic").put("=", gap=2.8).put("", gap=2.8).put("s", "large", 10, 18)
        left = page.x
        page.put("x", "italic", up=6.8).put("y", "italic", up=-7, gap=-5).rule(left, page.x, 2.5).rule(left, page.x + 0.5, 18.2)

        assert page.text() == r"$a = \sqrt{\frac{x}{y}}$"


class TestTheIntegralsOfEsint:
    """The font names its integral signs by the accents of a text: each stood on a line of its own, and the formula fell apart at it."""

    def test_in_a_formula_of_its_own(self):
        page = _Sheet().put("s", "italic").put("=", gap=2.8).put("circumflex", "esint", 10, 13.6, 2.8).lowered("R", "board").put("x", "italic", gap=1.7)

        assert page.text() == r"$s = \int_{\mathbb{R}} x$"

    def test_in_a_line(self):
        page = _Sheet().put("where ").put("acute", "esint", 10, 8.1).lowered("R", "board").put("x", "italic", gap=1.7).put(" is small")

        assert page.text() == r"where $\int_{\mathbb{R}} x$ is small"

    def test_a_sign_nobody_has_seen_is_not_guessed(self):
        assert _read_as("\u00b4", "ABCDEF+esint10")[0] == _read_as("\u02c6", "esint10")[0] == r"\int" and _read_as("`", "esint10")[0] == ""

    def test_an_accent_of_another_font_stays_one(self):
        assert _read_as("\u02c6", "CMR10")[0] != r"\int"


class TestLargeSignsWithTheirSize:
    """TeX of today writes a mark nobody sees after a large sign, for its size: the sign was unknown, and the formula fell apart at it."""

    @pytest.mark.parametrize(("text", "latex"), [
        ("\u2211\ufe01", r"\sum"), ("\u2211\ufe02", r"\sum"), ("\u221a\ufe04", r"\sqrt"), ("\u02c6\ufe01", r"\widehat"), ("(\ufe03", "("), ("{\ufe01", r"\{"),
        ("]\ufe01", "]"), ("x\ufe01", None)])
    def test_the_sign_is_meant_as_itself(self, text, latex):
        assert _in_latex(text, "large") == latex

    def test_a_sum_with_its_limits(self):
        page = _Sheet().put("s", "italic").put("=", gap=2.8).put("n", "italic", 7, 12, 6).put("uni2211FE01", "large", 10, 9.6, -6.5)
        page.put("k", "italic", 7, -8, -5).put("=1", size=7, up=-8).put("x", "italic", gap=3)

        assert page.text() == r"$s = \sum_{k=1}^n x$"

    def test_a_sign_left_alone_is_written_without_the_mark(self):
        page = _Sheet().put("The sign ").put("uni221AFE01", "large", 10, 9.6).line(40).put("x", "italic").lowered("i").put(" is a name")

        assert "\u221a" in page.text() and "\ufe01" not in page.text()


class TestSignsByTheirNames:
    """Names the fonts of TeX give their signs and the list of Adobe lacks: the sign was left out, and nothing said so."""

    def test_a_sentence_keeps_its_inequality(self):
        assert _Sheet().put("if p ").put("nequal", "further").put(" q holds").text() == "if p \u2260 q holds"

    def test_in_a_formula(self):
        page = _Sheet().put("x", "italic").lowered("1").put("nelement", "further", gap=2.8).put("Zbbb", "design", gap=2.8)

        assert page.text() == r"$x_1 \notin \mathbb{Z}$"

    def test_a_script_capital_is_one_of_its_font(self):
        page = _Sheet().put("x", "italic").lowered("1").put("element", "signs", gap=2.8).put("Ccal", "signs", gap=2.8)

        assert page.text() == r"$x_1 \in \mathcal{C}$"

    def test_an_arrow_over_a_letter(self):
        assert _Sheet().put("the ").put("vec", "further").put("x", "italic", gap=-4.8).lowered("1").put(" of").text() == r"the $\vec{x}_1$ of"

    def test_the_square_at_the_end_of_a_proof_is_left_out(self):
        assert "\u25a1" not in _Sheet().put("This proves it.").put("square", "further", gap=200).text()

    def test_names_the_list_of_adobe_has_keep_their_characters(self):
        from pdfminer.encodingdb import name2unicode

        assert name2unicode("nequal") == "\u2260" and name2unicode("notequal") == "\u2260" and name2unicode("A") == "A"
        assert all(len(sign) == 1 for sign in _NAMES_OF_SIGNS.values())

    def test_formulas_in_kpfonts(self):
        page = _Sheet().put("x", "kp").lowered("i", "kp").put("=", gap=2.8).put("2", gap=2.8)

        assert page.text() == "$x_i = 2$"


class TestSignsDrawnAsTwo:
    """TeX negates a sign with a stroke drawn before it on the same spot, and begins a "maps to" with its foot."""

    def test_an_inequality_in_a_sentence(self):
        assert _Sheet().put("if p ").put("negationslash", "signs").put("=", gap=-5).put(" q holds").text() == "if p \u2260 q holds"

    def test_a_stroke_without_a_name(self):
        """Read as `j = k`, the condition said the opposite."""
        assert _sign_by_number("CMSY10", 54) == "\u0338"
        assert _sign_by_number("CMSY10", 55) == "\u21a6"

    @pytest.mark.parametrize("stroke", ["negationslash", "6"])
    def test_in_a_formula(self, stroke):
        page = _Sheet().put("x", "italic").lowered("1").put(stroke, "signs", gap=2.8).put("=", gap=-5).put("0", gap=2.8)

        assert page.text() == r"$x_1 \ne 0$"

    def test_a_figure_six_before_an_equals_sign_is_one(self):
        assert _Sheet().put("so 6").put("=", gap=-5).put(" 6").text().startswith("so 6=")

    def test_a_stroke_beside_the_sign_is_not_its_own(self):
        text = _Sheet().put("if 2 ").put("negationslash", "signs").put("= 3 holds", gap=3).text()

        assert "\u2260" not in text and r"\ne" not in text

    def test_a_stroke_of_another_line(self):
        text = _Sheet().put("if 2 ").put("negationslash", "signs", up=4).put("= 3 holds", gap=-5).text()

        assert "\u2260" not in text and r"\ne" not in text

    def test_in_an_index_it_is_no_mark_of_the_letter_before(self):
        page = _Sheet().put("x", "italic").lowered("j", "italic").lowered("negationslash", "signs", back=0.5).lowered("=", back=3.5)

        assert page.lowered("i", "italic").text() == r"$x_{j\ne i}$"

    def test_a_relation_struck_out_joins_what_stands_beside_it(self):
        page = _Sheet().put("x", "italic").lowered("1").put("negationslash", "signs", gap=2.8).put("equivalence", "signs", gap=-5).put("0", gap=2.8)

        assert page.text() == r"$x_1 \not\equiv 0$"

    def test_maps_to(self):
        page = _Sheet().put("x", "italic").put("mapsto", "signs", gap=2.8).put("arrowright", "signs", gap=-5).put("x", "italic", gap=2.8).raised("2")

        assert page.text() == r"$x \mapsto x^2$"

    def test_a_long_maps_to(self):
        page = _Sheet().put("x", "italic").put("mapsto", "signs", gap=2.8).put("minus", "signs", gap=-5).put("arrowright", "signs", gap=-1)

        assert page.put("x", "italic", gap=2.8).raised("2").text() == r"$x \longmapsto x^2$"

    def test_maps_to_in_a_sentence(self):
        page = _Sheet().put("a ").put("mapsto", "signs").put("arrowright", "signs", gap=-5).put(" b and so on")

        assert page.text() == "a \u21a6 b and so on"

    def test_the_stroke_mathdesign_draws_under_its_letter(self):
        page = _Sheet().put("x", "italic").lowered("1").put("=", gap=2.8).put("hbar", "design", gap=2.8).put("h", "italic", gap=-4.9)

        assert page.text() == r"$x_1 = \hbar$"


class TestLimitsOfTwoLines:
    def _sum(self, *lines) -> str:
        page = _Sheet().put("X", "large", up=7)
        for text, x, up in lines:
            page.x = 72 + x
            page.put(text, "italic", 7, up)
        page.x = 88
        return page.put("x", "italic").lowered("j", "italic").text()

    def test_from_the_top(self):
        assert self._sum(("j=1", -2, -11), ("j<kn", -4, -18)) == r"$\sum_{\substack{j=1 \\ j<kn}} x_j$"

    def test_an_integral_has_one(self):
        page = _Sheet().put("R", "large", up=7)
        for text, x, up in (("a", 1, -11), ("b", -1, -15)):
            page.x = 72 + x
            page.put(text, "italic", 7, up)
        page.x = 88

        assert "substack" not in page.put("x", "italic").lowered("j", "italic").text()

    def test_one_line_is_one(self):
        assert self._sum(("j=1", -2, -11)) == r"$\sum_{j=1} x_j$"


class TestTheSpaceBeforeAFormula:
    _LONG = "=2+3+4+5+6+7+8+9+10+11+12+13+14+15+16"  # a formula as wide as that hides the gap before it from pdfminer

    def _columns(self) -> str:
        """Two columns 26 pt apart; the third line of the right one begins with a formula, level with the third of the left one."""
        page = _Sheet()
        for side, left in (("left", 72), ("right", 298)):
            for number in range(12):
                page.x, page.y = left, 700 - 12 * number
                if side == "right" and number == 2:
                    page.put("x", "italic").lowered("1").put("=", gap=2.8).put("2", gap=2.8).put(" and so on with the words", gap=0)
                else:
                    page.put(f"{side} {number:02} of a text with forty-two letters"[:42])
        return page.text()

    def test_none_from_the_other_column(self, monkeypatch):
        written = []
        as_one = _pdf_formulas._as_one
        monkeypatch.setattr(_pdf_formulas, "_as_one", lambda *args: written.append(as_one(*args)) or written[-1])
        text = self._columns()

        assert written and all(min(char["x0"] for char in one) >= 298 for one in written)
        assert "$x_1 = 2$ and so on" in text
        assert text.index("left 11") < text.index("right 00") < text.index("$x_1 = 2$") < text.index("right 03")

    def test_after_a_smaller_number(self):
        page = _Sheet().put("5:", size=6).put("x", "italic", gap=5).lowered("1").put(self._LONG)

        assert page.text() == f"5: $x_1{self._LONG}$"

    def test_none_after_a_letter_of_another_line_far_away(self, monkeypatch):
        """The last letter of the left column stood a little higher than the formula that begins the right one."""
        written = []
        as_one = _pdf_formulas._as_one
        monkeypatch.setattr(_pdf_formulas, "_as_one", lambda *args: written.append(as_one(*args)) or written[-1])
        _Sheet().put("the end", up=5).put("x", "italic", gap=20).lowered("1").put(self._LONG).text()

        assert [len(one) for one in written] == [1]

    def test_past_a_wide_gap_in_its_own_line(self):
        page = _Sheet().put("so that").put("x", "italic", gap=18).lowered("1").put(self._LONG)

        assert page.text() == f"so that $x_1{self._LONG}$"

    @pytest.mark.parametrize(("x", "up"), [(150, 12), (400, 0)])
    def test_in_a_table_drawn_in_another_order(self, monkeypatch, x, up):
        """Drawn before the formula: a cell over it that ends a little further right, or the last cell of its own row."""
        written = []
        as_one = _pdf_formulas._as_one
        monkeypatch.setattr(_pdf_formulas, "_as_one", lambda *args: written.append(as_one(*args)) or written[-1])
        page = _Sheet().put("so that")
        page.x = x
        page.put("cell", up=up).x = 72 + 7 * 5 + 18
        page.put("x", "italic").lowered("1").put(self._LONG).text()

        assert [len(one) for one in written] == [2]


class TestLettersTheFontSaysTwice:
    """Adobe's library writes the letters of Cambria Math twice into the list that says what each glyph is."""

    @staticmethod
    def _text(glyphs: list[str]) -> str:
        return convert(pdf_of_glyphs([(72, 700, 12, glyphs, False)]), "a.pdf", ConvertOptions(page_markers=False)).text.strip()

    def test_are_read_once(self):
        assert self._text([*"rate ", "\U0001d6fd" * 2, *" and ", "\U0001d7cf" * 2]) == "rate \U0001d6fd and \U0001d7cf"

    def test_two_glyphs_stay_two(self):
        assert self._text([*"rate ", "\U0001d465", "\U0001d465"]) == "rate \U0001d465\U0001d465"

    def test_a_ligature_stays(self):
        assert self._text([*"o", "ff", *"er a", "tt", *"ic"]) == "offer attic"


class TestTheSmallerSignsOfNewtx:
    @pytest.mark.parametrize(("number", "sign"), [(205, r"\sum"), (213, r"\sum"), (206, r"\prod"), (208, r"\bigcup"), (222, r"\coprod")])
    def test_by_number_and_by_character(self, number, sign):
        assert _read_as(f"(cid:{number})", "ABCDEF+txexs")[0] == _read_as(chr(number), "ABCDEF+txbexs")[0] == sign

    def test_other_fonts_have_none_there(self):
        assert _read_as("(cid:205)", "ABCDEF+CMEX10")[0] == ""

    def test_the_signs_of_tex_stay(self):
        assert _read_as("(cid:80)", "ABCDEF+txexs")[0] == r"\sum"


class TestBracketsOfNewtx:
    def test_a_bracket_the_font_names_is_no_union(self):
        assert _read_as("[", "ABCDEF+txsys")[0] == _read_as("[", "txbsys")[0] == "[" and _read_as("\u222a", "ABCDEF+txsys")[0] == r"\cup"

    def test_a_font_that_names_nothing_has_a_union_under_that_number(self):
        assert _read_as("[", "ABCDEF+txsy")[0] == r"\cup"


class TestNoWrongFormulas:
    """A formula that says something else than the page is worse than one in pieces."""

    def test_small_letters_on_the_line_are_not_lowered(self):
        """Small capitals after a letter of a formula, or a figure of another size after a minus."""
        page = _Sheet().put("the gene ").put("alpha", "italic").put("ACTIN", size=8).put(" and p").put("H", size=8).put(" of 7 at ")

        assert page.put("minus", "signs").put("5.3", size=8.5).text() == "the gene \u03b1ACTIN and pH of 7 at \u22125.3"

    def test_a_small_capital_after_a_letter_with_an_index(self):
        assert _Sheet().put("a ").put("x", "italic").lowered("0").put("X", size=8).text() == "a $x_0$X"

    def test_letters_raised_by_the_text_rise(self):
        """Their matrix gives the base of the line."""
        page = _Sheet().put("so ").put("x", "italic")
        for name, rise in (("i", -1.5), ("n", 3.6)):
            page.out.append(b"BT /italic 7 Tf %g Ts 1 0 0 1 %.2f %.2f Tm (%s) Tj 0 Ts ET" % (rise, page.x, page.y, name.encode()))
        page.x += 3.5

        assert page.put(" is").text() == "so $x_i^n$ is"

    def test_a_dollar_and_a_bar_of_the_text_beside_a_formula(self):
        """`$$x=5$` would open a formula of its own."""
        assert _Sheet().put("costs $").put("x", "italic").put("=").put("5").text() == "costs $x=5"
        assert _Sheet().put("a ").put("x", "italic").lowered("i").put(" | b").text() == "a $x_i$ | b"

    def test_a_raised_degree_is_none_of_a_formula(self):
        assert _Sheet().put("at 20").put("degree", "signs", 7, 3.6).put("C").text() == "at 20\u00b0C"

    def test_many_open_brackets_are_trimmed_once(self):
        run = [_pdf_formulas._Glyph("(", {}, None, 10, 0, x, x + 5) for x in range(0, 60_000, 5)]
        with pytest.MonkeyPatch.context() as patch:
            asked = []
            patch.setattr(_pdf_formulas, "_without_partner", lambda run: asked.append(1) or set(run))

            assert _pdf_formulas._trimmed(run) == [] and len(asked) == 1

    @pytest.mark.parametrize("around", ["frac", "sqrt", "overline"])
    def test_a_character_nobody_can_name_leaves_all_of_it_text(self, around):
        page = _Sheet().put("a", "italic").put("=", gap=2.8)
        page.put("radical", "signs", up=8.9, gap=2.8) if around == "sqrt" else page.put("", gap=5)
        left = page.x
        page.put("x", "italic", up=6.8 * (around == "frac")).put("\x7f", "signs", up=6.8 * (around == "frac"))
        page.put("y", "italic", up=6.8 * (around == "frac"))
        if around == "frac":
            page.put("abc", "italic", up=-6.9, gap=-15)
        result = page.rule(left, page.x, {"frac": 2.5, "sqrt": 9.1, "overline": 5.8}[around]).text()

        assert "\\frac" not in result and "\\sqrt" not in result and "\\overline" not in result

    @pytest.mark.parametrize("beside", [False, True])
    def test_numbers_underlined_in_a_table_are_no_fractions(self, beside):
        """The second best value of a table is underlined; the rule is as long as the number, over the next one."""
        page = _Sheet()
        for row, value in enumerate(("0.95", "0.93", "0.91")):
            page.line(x=72).put(f"Model{row}")
            for column in range(3):
                page.x = 160 + 70 * column
                left = page.x
                page.put(value).put("6", "signs", gap=2.2).put("0.02", gap=2.2)
                if row == 0 and (column == 1 or beside):
                    page.rule(left, page.x, -1.4)

        text = page.text()
        assert "frac" not in text and "| Model1 | 0.93" in text

    def test_the_rule_of_a_cell_is_no_fraction(self):
        page = _Sheet().put("power of each user (").put("P", "italic").lowered("m").put(")").rule(70, 230, -3.6)
        page.line(12).put("power of the station (").put("P", "italic").lowered("B").put(")").rule(70, 230, -3.6)

        assert page.text().splitlines() == ["power of each user $(P_m)$", "power of the station $(P_B)$"]

    def test_a_word_of_a_line_over_a_letter_is_no_numerator(self):
        page = _Sheet().put("it is so for ").put("x", "italic")
        page.rule(page.x - 5, page.x, -3.8).put(" and more").line(13, 72 + 65).put("y", "italic").put(" is not")

        assert "frac" not in page.text()

    def test_a_number_below_zero_in_the_next_cell_is_not_subtracted(self):
        page = _Sheet().put("0.52").raised("asteriskmath", "signs").put("minus", "signs", gap=9).put("0.31").raised("asteriskmath", "signs")

        assert page.text() == "$0.52^*$ $-0.31^*$"

    def test_a_minus_after_an_arrow_is_a_minus(self):
        NAMES = ("arrowleft", "minus")
        page = _Sheet().put("x", "italic").put(NAMES[0], "signs", gap=2.8).put(NAMES[1], "signs", gap=2.8).put("y", "italic").lowered("i")

        assert page.text() == r"$x \leftarrow -y_i$"

    def test_a_raised_minus_before_an_arrow_stays(self):
        page = _Sheet().put("x", "italic").raised("minus", "signs").put("arrowright", "signs", gap=2.8).put("y", "italic", gap=2.8)

        assert page.text() == r"$x^- \to y$"

    def test_an_arrow_drawn_as_two(self):
        page = _Sheet().put("x", "italic").put("minus", "signs", gap=2.8).put("arrowright", "signs", gap=-1.7).put("y", "italic", gap=2.8)

        assert page.text() == r"$x \longrightarrow y$"

    def test_two_lines_over_a_rule_are_no_numerator(self):
        page = _Sheet().put("a", "italic").put("=", gap=2.8)
        left = page.x + 4
        page.put("cd", "italic", 7, 13, 5).put("ab", "italic", up=6.8, gap=-7).put("yz", "italic", up=-6.9, gap=-10).rule(left, left + 10, 2.5)

        text = page.text()
        assert "frac" not in text and "cd" in text

    @pytest.mark.parametrize(("over", "under"), [("in an", "xy"), ("m", "(Ry")])
    def test_words_and_half_a_bracket_are_no_part_of_a_fraction(self, over, under):
        page = _Sheet().put("a", "italic").put("=", gap=2.8).put("", gap=5)
        middle, longer = page.x + 15, 2.5 * max(len(over), len(under))
        page.x = middle - 2.5 * len(over)
        page.put(over, up=5)
        page.x = middle - 2.5 * len(under)
        page.put(under[:-1], up=-6.9).put(under[-1], "italic", up=-6.9)

        assert "frac" not in page.rule(middle - longer, middle + longer, 0.7).text()

    def test_lowered_letters_of_two_lines_are_not_mixed(self):
        page = _Sheet().put("x", "italic").put("1,t", "italic", 7, -1.5).put("ab", "italic", 7, -3.4, -8).put(" is")

        assert "_{" not in page.text()

    def test_a_line_of_text_under_a_rule_is_not_overlined(self):
        page = _Sheet().put("power of ")
        left = page.x
        page.put("BS (").put("P", "italic").rule(left, page.x, 7.6).put(")").put("x", "italic", gap=8).lowered("i")

        assert "overline" not in page.text()

    def test_spaces_drawn_as_characters_go_with_the_formula(self):
        page = _Sheet().put("ages 5").put(" ").put("<", "italic").put(" ").put("10, 7").put(" ").put(">", "italic").put(" ").put("3 are")

        assert page.text() == "ages $5 < 10$, $7 > 3$ are"

    def test_a_page_of_too_many_letters_is_left(self, monkeypatch):
        monkeypatch.setattr(_pdf_formulas, "_GLYPHS_MAX", 5)

        assert "$" not in _Sheet().put("where ").put("x", "italic").lowered("i").text()


class TestWhereFormulasStand:
    def test_a_formula_on_a_line_of_its_own_is_a_paragraph(self):
        page = _Sheet().put("The error of the two estimates that were made of it is then").line()
        page.x += 60
        page.put("e", "italic").lowered("i").put("=", gap=2.8).put("x", "italic", gap=2.8).lowered("i").put(", (3)").line().put("and it is small enough for us")

        assert page.text() == "The error of the two estimates that were made of it is then\n\n$e_i = x_i$, (3)\n\nand it is small enough for us"

    def test_a_title_is_judged_by_its_words(self):
        """The ticks of an axis are no titles, and a title with a formula in it is one."""
        page = _Sheet().put("Bounds for ", "bold", 14).put("x", "italic", 14).put("n", "italic", 9.8, -2.1)
        ticks = page.line(30).put("2 ", size=14).put("periodcentered", "signs", 14).put(" 10", size=14).put("4", size=9.8, up=5).line(30)
        for _ in range(6):
            ticks.put("the text of the section goes on in lines that are long enough to be a body of text").line()

        text = ticks.text()
        assert "# Bounds for $x_n$" in text and "# $2" not in text

    def test_the_name_of_an_axis_is_no_title(self):
        page = _Sheet().put("q", "italic", 14).put("+", "text", 9.8, 5).put(" (GeV)", size=14).line(30)
        for _ in range(6):
            page.put("the text of the section goes on in lines that are long enough to be a body of text").line()

        assert page.text().startswith("$q^+$ (GeV)\n")

    def test_a_sentence_goes_on_with_a_formula(self):
        page = _Sheet().put("which is small whenever we have that").line().put("x", "italic").lowered("i").put("=").put("0").put(" holds for all of the values that were seen")

        assert page.text().count("\n\n") == 0

    def test_the_first_and_the_last_letter_of_a_line(self, formulas):
        formulas("$x_i$", r"$\mathbb{R}$", r"$\mathcal{L}(x)$", r"$\alpha$", r"$\Gamma$", "$2^k$", "$y^3$", r"$\|x\|$")

        small = ["$x_i$ is", r"$\alpha$ is", "a", r"$\\|x\\|$ in a cell"]
        assert [text for text in (*small, r"$\mathbb{R}$ is", r"$\mathcal{L}(x)$", r"$\Gamma$", "$2^k$ designs", "$5 million", "A", "") if _goes_on_small(text)] == small
        assert [_last_letter(text) for text in ("of $y^3$", "of $y^3$.", "$5 or a $", "word", "")] == ["3", ".", "$", "d", ""]
        assert _is_formula_alone("$x_i$, $y^3$ (3)") and not _is_formula_alone("$5$") and not _is_formula_alone("so $x_i$")

    def test_a_sentence_goes_on_after_a_formula(self):
        page = _Sheet().put("the text of the section goes on in lines that are long enough to be a body of text").line().put("we take for this the value ")
        page.put("y", "italic").raised("3").line().put("and the text goes on")

        assert "value $y^3$\nand the text" in page.text()

    def test_words_in_bold_around_a_formula(self):
        """A line of an algorithm: the letters of the formula are not bold, and count."""
        page = _Sheet()
        for _ in range(3):
            page.put("the text of the section goes on in lines that are long enough to be a body of text").line()
        page.line(20).put("if ", "bold").put("cost", "italic").put("<", "italic", gap=2.8).put("d", "italic", gap=2.8).put(" then", "bold").line(30)
        for _ in range(3):
            page.put("the text of the section goes on in lines that are long enough to be a body of text").line()

        assert "\n\nif $cost < d$ then\n\n" in page.text()

    @pytest.mark.parametrize("title", ["$5M to $10M", "$5-$10 and more"])
    def test_amounts_of_money_in_a_title_are_no_formula(self, title):
        page = _Sheet().put(title, "times", 16).line(30)
        for _ in range(6):
            page.put("the text of the section goes on in lines that are long enough to be a body of text", "times").line()

        assert page.text().startswith(f"# {title}\n")

    def test_the_labels_of_a_figure_stay_together(self):
        """A figure is a Form XObject: its lines are not mixed with those of the text beside it."""
        page, figure = _Sheet(), _Sheet()
        for number in range(6):
            page.put("body text of column ").put("x", "italic").lowered("i").put(" goes on").line()
            figure.line(12 if number else 6, 262).put(f"axis label {number}")

        text = page.text(figure)
        assert "$x_i$" in text and "\n".join(f"axis label {number}" for number in range(6)) in text

    def test_a_sign_of_a_deep_font_stays_on_its_line(self):
        page = _Sheet().put("the line over it has ").put("x", "italic").lowered("i").put(" in it, one").line()
        page.put("curvatures U, ").put("T", "signs").put(" and ").put("|", "signs").put(" satisfy the norm bound").line().put("for any of them")

        lines = page.text().split("\n")
        assert len(lines) == 3 and lines[1].startswith("curvatures U, ") and lines[1].endswith(" satisfy the norm bound")

    def test_a_page_without_the_fonts_of_tex_is_read_as_before(self):
        assert _Sheet().put("x", "times").put("2", "times", 7, 3.6).put(" = y", "times").text() == "x^2 = y"

    def test_the_signs_of_mathabx_in_the_text(self):
        page = _Sheet().put("from 3 ", "times").put("acute", "abx").put(" 2 and ", "times").put("x", "italic").put("P", "abx", gap=2.8).put("R", "board", gap=2.8)

        assert page.text() == "from 3 \u2212 2 and $x \\in \\mathbb{R}$"


class TestWhatIsSetOnAFormula:
    """Links, strikes, notes and bookmarks are found by the letters of the page, and written into lines that hold formulas."""

    def test_a_link_over_a_formula(self):
        page = _Sheet().put("see ")
        left = page.x
        page.put("the ").put("L", "italic").raised("2").put(" norm").link(left, page.x)

        assert page.put(" here").text() == "see [the $L^2$ norm](https://example.org/a) here"

    def test_a_link_over_a_part_of_a_formula_is_on_all_of_it(self):
        page = _Sheet().put("see ").put("x", "italic").put("=", gap=2.8).put("", gap=2.8)
        left = page.x
        page.put("y", "italic").link(left, page.x)

        assert page.put(" here").text() == "see [$x = y$](https://example.org/a) here"

    def test_a_link_over_a_sign_of_a_deep_font(self):
        """The sign stands on the line by its place in the formula, not by its box."""
        page = _Sheet().put("see ")
        left = page.x
        page.put("the ").put("x", "italic").put("element", "signs", gap=2.8).put("R", "board", gap=2.8).raised("n", "italic").put(" space").link(left, page.x)

        assert page.put(" here").text() == r"see [the $x \in \mathbb{R}^n$ space](https://example.org/a) here"

    def test_struck_text_drawn_twice(self):
        """An imitated bold: the lines hold one of the copies."""
        page = _Sheet().put("we ")
        left = page.x
        for shift in (0, 0.3):
            page.x = left + shift
            page.put("drop the ").put("L", "italic").raised("2").put(" norm")
        page.rule(left, page.x, 2.6)

        assert page.put(" now").text() == "we ~~drop the $L^2$ norm~~ now"

    def test_struck_text_with_a_formula(self):
        page = _Sheet().put("we ")
        left = page.x
        page.put("drop the ").put("L", "italic").raised("2").put(" norm").rule(left, page.x, 2.6)

        assert page.put(" now").text() == "we ~~drop the $L^2$ norm~~ now"

    def test_of_two_equal_formulas_the_struck_one_is_marked(self):
        page = _Sheet()
        for y in (0, 20, 40):
            page.out.append(b"72 %d 200 0.5 re f" % (690 - y + 20))
        for x in (72, 172, 272):
            page.out.append(b"%d 670 0.5 40 re f" % x)
        page.y = 697
        for struck in (False, True):
            for x in (80, 180):
                page.x = x
                page.put("x", "italic").put("=").put("5")
                if struck and x == 180:
                    page.rule(x, page.x, 2.6)
            page.line(20)

        assert page.text() == "| $x=5$ | $x=5$ |\n| --- | --- |\n| $x=5$ | ~~$x=5$~~ |"

    @staticmethod
    def _with_a_note(page: _Sheet) -> str:
        page.line().put("and the text goes on in one more line of it").line(500, 72)
        page.out.append(b"72 %.2f 120 0.5 re f" % (page.y + 12))
        return page.put("1", "text", 5, 3).put("The note on it.", "text", 8).text()

    def test_a_note_on_a_page_with_formulas(self):
        text = self._with_a_note(_Sheet().put("a claim").raised("1").put(" holds for ").put("x", "italic").raised("2").put(" always"))

        assert "a claim[^1] holds for $x^2$ always" in text and "[^1]: The note on it." in text

    def test_the_mark_of_a_note_after_a_formula(self):
        """TeX sets it as an exponent; it is one unless the note has no other mark."""
        text = self._with_a_note(_Sheet().put("a claim for ").put("x", "italic").lowered("i").put("=", gap=2.8).put("y", "italic", gap=2.8).raised("1"))
        assert "a claim for $x_i = y$[^1]" in text

        page = _Sheet().put("a claim").raised("1").put(" for ").put("x", "italic").lowered("i").put("=", gap=2.8).put("y", "italic", gap=2.8).raised("1")
        assert "a claim[^1] for $x_i = y^1$" in self._with_a_note(page)

    @pytest.mark.parametrize("over_the_mark", [False, True])
    def test_a_link_and_a_strike_on_a_formula_with_the_mark_of_a_note(self, over_the_mark):
        for struck in (False, True):
            page = _Sheet().put("we take ")
            left = page.x
            page.put("the ").put("f", "italic").put("=", gap=2.8).put("g", "italic", gap=2.8)
            right = page.x
            page.raised("1")
            right = page.x if over_the_mark else right
            page.rule(left, right, 2.6) if struck else page.link(left, right)
            text = self._with_a_note(page.put(" for all"))

            assert f"we take {'~~the $f = g$~~' if struck else '[the $f = g$](https://example.org/a)'}[^1] for all" in text
            assert "[^1]: The note on it." in text

    def test_a_link_and_a_strike_after_the_mark_of_a_note(self):
        """They stood where they were before the mark grew."""
        page = _Sheet().put("a claim").raised("1").put(" and ")
        left = page.x
        page.put("some words").rule(left, page.x, 2.6).put(" of ")
        left = page.x
        page.put("the site").link(left, page.x)

        assert "a claim[^1] and ~~some words~~ of [the site](https://example.org/a) here" in self._with_a_note(page.put(" here"))

    def test_a_link_over_a_sign_of_mathabx_beside_a_formula(self):
        page = _Sheet().put("x", "italic").raised("2").put(" in ")
        left = page.x
        page.put("paper on a ").put("acute", "abx").put(" b").link(left, page.x)

        assert page.put(" here").text() == "$x^2$ in [paper on a \u2212 b](https://example.org/a) here"

    def test_a_formula_as_small_as_a_raised_letter_beside_its_text(self):
        """0.88 of the size of the text, which no two letters of the file say with the same last digit."""
        page = _Sheet().put("the bound of the ").put("x", "italic", 8.8).put("i", "italic", 6.2, -1.3).put("element", "signs", 8.8, gap=2.4)
        page.put("R", "board", 8.8, gap=2.4).put("n", "italic", 6.2, 3.2)

        assert page.put(" in all cases").text() == r"the bound of the $x_i \in \mathbb{R}^n$ in all cases"

    def test_the_title_of_a_bookmark_is_the_formula_as_shown(self, formulas):
        formulas(r"$\alpha=1$", r"$\mathbb{R}^n$", r"$l(\ge 3)$", r"$\log x$")
        assert _squeezed(r"The case $\alpha=1$ over $\mathbb{R}^n$") == _squeezed("The case \u03b1=1 over Rn")
        assert _squeezed(r"$l(\ge 3)$-way and $\log x$") == _squeezed("l(\u22653)-way and log x")


class TestAmountsOfMoney:
    """A dollar sign typed in a text begins no formula: only what was written as one is."""

    def test_a_note_between_two_amounts(self):
        page = _Sheet().put("the price is $5", "times").put("1", "times", 7, 3.6).put(" and later $6 for all", "times")

        assert "the price is $5[^1] and later $6 for all" in TestWhatIsSetOnAFormula._with_a_note(page)

    def test_a_note_beside_an_amount_and_a_formula(self):
        page = _Sheet().put("costs $5 for ").put("x", "italic").raised("2").put(" and a claim").raised("1").put(" for ").put("y", "italic").raised("3")

        assert "costs $5 for $x^2$ and a claim[^1] for $y^3$" in TestWhatIsSetOnAFormula._with_a_note(page)

    def test_the_mark_of_a_note_after_a_ten(self):
        assert "see Table 10[^1] for" in TestWhatIsSetOnAFormula._with_a_note(_Sheet().put("see Table 10").raised("1").put(" for it"))

    def test_a_paragraph_that_begins_with_an_amount(self):
        page = _Sheet().put("The text of the section goes on in lines that are long enough to be a body of text", "times").line()
        page.put("A short one", "times").line().put("$12 per unit is the price that was paid for it", "times")

        assert "A short one\n\n$12 per unit" in page.text()


class TestFonts:
    @pytest.mark.parametrize(("name", "font"), [
        ("ABCDEF+CMMI10", "italic"), ("CMMIB7", "italic"), ("LMMathItalic10-Regular", "italic"), ("CMSY10", "signs"), ("CMEX10", "large"),
        ("MSBM10", "board"), ("EUFM10", "fraktur"), ("RSFS10", "script"), ("CambriaMath", "more"), ("STIXTwoMath-Regular", "more"),
        ("CMR10", None), ("CMTI10", None), ("Times-Italic", None), ("XCMMI10", None), ("Cambria", None)])
    def test_the_fonts_of_formulas(self, name, font):
        assert _formula_font(name) == font

    def test_an_upright_letter_of_a_font_of_formulas_is_text(self):
        assert _formula_font("CambriaMath", "m") is None and _formula_font("CambriaMath", "\U0001d45a") == "more"

    @pytest.mark.parametrize(("text", "font", "latex"), [
        ("\u03b1", "italic", r"\alpha"), ("\u03f5", "italic", r"\epsilon"), ("\u03b5", "italic", r"\varepsilon"), ("\u0393", "italic", r"\Gamma"),
        ("R", "board", r"\mathbb{R}"), ("L", "signs", r"\mathcal{L}"), ("g", "fraktur", r"\mathfrak{g}"), ("\u2212", "signs", "-"),
        ("(cid:88)", "large", r"\sum"), ("P", "large", r"\sum"), ("(cid:16)", "large", "("), ("(cid:200)", "large", None), ("(cid:7)", "signs", None),
        ("\U0001d465", "more", "x"), ("\U0001d53c", "more", r"\mathbb{E}"), ("%", None, r"\%"), ("\u1e58", "italic", r"\dot{R}")])
    def test_a_character_in_latex(self, text, font, latex):
        assert _in_latex(text, font) == latex

    def test_a_sign_by_its_number_in_the_fonts_of_tex(self):
        """Of a font that does not name its characters. Only the fonts whose numbers are known; elsewhere the number says nothing."""
        assert _sign_by_number("ABCDEF+CMMI10", 15) == "\u03f5" and _sign_by_number("CMSY7", 48) == "\u2032"
        assert _sign_by_number("CMSY10", 62) == "\u22a4" and _sign_by_number("CMMI10", 39) == "\u03c6"
        assert _sign_by_number("CMR10", 15) is None and _sign_by_number("CMMI10", 200) is None and _sign_by_number("XCMMI10", 15) is None

    def test_a_number_the_font_names_is_what_the_name_says(self):
        """A file may number the glyphs of a font anew."""
        assert _sign_by_number("CMSY10", 1, "G01") is None and _sign_by_number("CMSY10", 19, "prime") == "\u2032"
        page = _Sheet().put("one ").put("\x01", "signs").put(" two")
        page.names = b"1 /G01"
        assert page.text() == "one two"

    def test_the_backslash_of_a_font_of_signs_is_the_cap(self):
        page = _Sheet().put("A", "italic").put("\\", "signs").put("B", "italic").put("=").put("C", "italic")

        assert page.text() == r"$A\cap B=C$"

    def test_signs_of_mathabx(self):
        assert _as_meant("\u010f", "ABCDEF+TeX-matha10") == "\u2264"
        assert _as_meant("\u010f", "Times-Roman") == "\u010f"
        assert _as_meant("Z", "TeX-matha10") is None
