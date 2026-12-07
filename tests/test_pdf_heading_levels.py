"""The level of a PDF heading: the rank of its size, and the depth its decimal section number says."""

from io import BytesIO

from opendockit import convert


_BODY = [
    "The next step is to construct a model for the dynamics of the system as a whole, and",
    "the idea, which essentially goes back to Boltzmann, is that any given state at any",
    "given time is extremely likely to develop into a state with a higher entropy at the",
]


def _pdf(headings: list[tuple[str, float]]) -> bytes:
    """A PDF of the headings (text, size), each over three lines of body text at 10pt, as many to a page as fit."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    y = 80.0
    for text, size in headings:
        if y > 700:
            pdf.showPage()
            y = 80.0
        pdf.setFont("Helvetica", size)
        pdf.drawString(72, A4[1] - y, text)
        y += size * 1.6
        pdf.setFont("Times-Roman", 10)
        for line in _BODY:
            pdf.drawString(72, A4[1] - y, line)
            y += 12.5
        y += 16
    pdf.save()
    return buffer.getvalue()


def _headings(headings: list[tuple[str, float]]) -> list[str]:
    text = convert(_pdf(headings), "a.pdf").text
    return [line for line in text.splitlines() if line.startswith("#")]


class TestLevelsBySectionNumbers:
    def test_numbers_set_alike_are_as_deep_as_they_count(self):
        """'2' and '2.1' at one size were one level: the size is all the reader looked at."""
        assert _headings([("1 Introduction", 14), ("2 Method", 14), ("2.1 Data", 14), ("2.2 Model", 14),
                          ("2.2.1 Priors", 14), ("3 Results", 14)]) == [
            "# 1 Introduction", "# 2 Method", "## 2.1 Data", "## 2.2 Model", "### 2.2.1 Priors", "# 3 Results"]

    def test_the_fourth_size_is_not_the_third_level_again(self):
        """From the fourth heading size on every heading was `###`: '2.1', '2.1.1' and '2.1.1.1' in three sizes were
        one level under a title and a chapter."""
        assert _headings([("Annual Report", 26), ("1 Scope", 20), ("2 Terms", 20), ("2.1 Cover", 17),
                          ("2.1.1 Accident", 15), ("2.1.1.1 Definitions", 13), ("2.2 Cash", 17)]) == [
            "# Annual Report", "## 1 Scope", "## 2 Terms", "### 2.1 Cover", "#### 2.1.1 Accident",
            "##### 2.1.1.1 Definitions", "### 2.2 Cash"]

    def test_a_heading_without_a_number_set_like_the_numbered_ones_has_their_level(self):
        """'Summary' in the letters of '2.1' and '2.2' is their sister, and a smaller heading keeps its place under them."""
        assert _headings([("1 Scope", 18), ("2 Terms", 18), ("2.1 Cover", 15), ("Summary", 15), ("2.2 Cash", 15),
                          ("2.2.1 Limits", 15), ("Notes", 13), ("References", 18)]) == [
            "# 1 Scope", "# 2 Terms", "## 2.1 Cover", "## Summary", "## 2.2 Cash", "### 2.2.1 Limits", "### Notes",
            "# References"]

    def test_a_number_that_ends_in_zero_is_the_number_before_it(self):
        """A document that counts 1.0, 2.0, 2.1: '2.0' is section 2."""
        assert _headings([("1.0 Introduction", 14), ("2.0 Scope", 14), ("2.1 Limits", 14), ("3.0 Terms", 14)]) == [
            "# 1.0 Introduction", "# 2.0 Scope", "## 2.1 Limits", "# 3.0 Terms"]

    def test_the_level_of_the_shallowest_numbers_is_the_one_most_of_them_have(self):
        """One chapter set larger than the others does not lift every section with it, and no level is left empty:
        `#` is not followed by `###`."""
        assert _headings([("Handbook", 26), ("1 Start", 22), ("2 Use", 18), ("2.1 Daily", 15), ("3 Care", 18),
                          ("4 End", 18)]) == [
            "# Handbook", "## 1 Start", "## 2 Use", "### 2.1 Daily", "## 3 Care", "## 4 End"]

    def test_a_heading_without_a_number_follows_the_few_set_like_it_too(self):
        """'Notes' in the letters of '3 Care', the one chapter set smaller than the others."""
        assert _headings([("Handbook", 26), ("1 Start", 22), ("2 Use", 22), ("2.1 Daily", 15), ("3 Care", 18),
                          ("Notes", 18)]) == [
            "# Handbook", "## 1 Start", "## 2 Use", "### 2.1 Daily", "## 3 Care", "## Notes"]

    def test_the_times_of_a_programme_are_not_sections(self):
        """They count upwards as section numbers do, but '9.30' is no subsection of '9.00' and '10.15' has no '10'."""
        times = [("Programme", 20), ("9.00 Registration", 15), ("9.30 Welcome address", 15),
                 ("10.15 Coffee in the hall", 15), ("11.00 Keynote lecture", 15), ("12.30 Lunch", 15),
                 ("14.00 Workshops", 15)]
        assert _headings(times) == ["# Programme"] + [f"## {text}" for text, _ in times[1:]]

    def test_an_amount_among_numbered_titles_is_not_a_subsection(self):
        """'2.5' with no '2' over it, and '2.5' right after '2' with nothing between."""
        for titles in (["2.5 Million Users", "3 Key Takeaways", "5 Steps to Success"],
                       ["1 Prepare the dough", "2 Let it rest", "2.5 Hours later", "3 Bake"]):
            assert _headings([(text, 16) for text in titles]) == [f"# {text}" for text in titles]

    def test_two_documents_in_one_file_each_count_from_one(self):
        assert _headings([("1 Scope", 14), ("1.1 Limits", 14), ("2 Terms", 14), ("1 Scope", 14), ("1.1 Limits", 14),
                          ("1.2 Cover", 14), ("2 Terms", 14)]) == [
            "# 1 Scope", "## 1.1 Limits", "# 2 Terms", "# 1 Scope", "## 1.1 Limits", "## 1.2 Cover", "# 2 Terms"]

    def test_an_excerpt_whose_shallowest_numbers_have_two_parts(self):
        """'4.2' and '4.3' are the top of what the document holds; '4.3.1' stands under '4.3'."""
        assert _headings([("4.2 Main Results", 14), ("4.3 Ablation Studies", 14), ("4.3.1 Instruction Tuning", 14)]) == [
            "# 4.2 Main Results", "# 4.3 Ablation Studies", "## 4.3.1 Instruction Tuning"]

    def test_numbers_of_one_depth_change_nothing(self):
        assert _headings([("Guide", 20), ("1 Start", 16), ("2 Use", 16), ("3 Care", 13), ("4 End", 13)]) == [
            "# Guide", "## 1 Start", "## 2 Use", "### 3 Care", "### 4 End"]

    def test_two_numbered_headings_are_not_a_numbering(self):
        assert _headings([("Guide", 20), ("1 Start", 16), ("1.1 First", 16), ("Use", 16)]) == [
            "# Guide", "## 1 Start", "## 1.1 First", "## Use"]

    def test_numbers_that_do_not_count_upwards_are_not_section_numbers(self):
        """Dates and amounts in front of a heading: nothing follows the one before it."""
        assert _headings([("Programme", 20), ("12.05 Opening of the congress", 15), ("3.1 Coffee in the hall", 15),
                          ("11 Speakers of the day", 15), ("2.30 Closing words", 15), ("1 Dinner", 15)]) == [
            "# Programme", "## 12.05 Opening of the congress", "## 3.1 Coffee in the hall", "## 11 Speakers of the day",
            "## 2.30 Closing words", "## 1 Dinner"]
