"""The levels of the headings of a PDF whose outline names some of them (`_pdf_paragraphs._levels_beside_the_outline`):
the title that stands over the outline is the first level and the outline is counted from under it, and a heading the
outline does not name has the level of the headings it is set like. An outline that holds the title, or whose depths
are not set in the order of their sizes, is not counted from under anything."""

from io import BytesIO

import pytest

from opendockit import convert
from opendockit.extractors._pdf_model import _Line, _Paragraph
from opendockit.extractors._pdf_paragraphs import _levels_beside_the_outline, _style


_BODY = "The body text goes on here for a while, as the text of a paper does, with no heading in it at all."

# A heading of the page: its text, its size, whether it is bold, and the depth the outline gives it (None: not named)
_Head = tuple[str, float, bool, int | None]
# In the place of a heading: what follows begins a new page
_NEW_PAGE: _Head = ("", 0, False, None)


def _document(heads: list[_Head]) -> bytes:
    """Pages with each heading over three lines of text at 10 pt; the outline names those with a depth (0 is its first).
    A heading of size 0 is an entry of the outline that no page holds."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    y = 780.0
    for number, (text, size, bold, depth) in enumerate(heads):
        if y < 140 or not text:
            pdf.showPage()
            y = 780.0
        if depth is not None:
            pdf.bookmarkPage(f"place{number}")
            pdf.addOutlineEntry(text, f"place{number}", level=depth)
        if not size:
            continue
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        pdf.drawString(72, y, text)
        y -= max(18, size + 6)
        pdf.setFont("Helvetica", 10)
        for _ in range(3):
            pdf.drawString(72, y, _BODY)
            y -= 12
        y -= 16
    pdf.save()
    return buffer.getvalue()


def _headings(heads: list[_Head]) -> list[str]:
    text = "\n\n".join(section.text for section in convert(_document(heads), "a.pdf").sections)
    return [line for line in text.split("\n") if line.startswith("#")]


_TITLE: _Head = ("Rivers of the northern plain", 18, False, None)


class TestTheTitleOverTheOutline:
    def test_the_outline_is_counted_from_under_the_title(self):
        heads = [_TITLE, ("1 Introduction", 12, True, 0), ("1.1 Sources", 11, True, 1), ("2 Method", 12, True, 0)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Introduction", "### 1.1 Sources", "## 2 Method"]

    def test_without_a_title_the_outline_keeps_its_depths(self):
        heads = [("1 Introduction", 12, True, 0), ("1.1 Sources", 11, True, 1), ("2 Method", 12, True, 0)]

        assert _headings(heads) == ["# 1 Introduction", "## 1.1 Sources", "# 2 Method"]

    def test_a_title_the_outline_names_is_where_the_outline_has_it(self):
        heads = [(*_TITLE[:3], 0), ("Introduction", 12, True, 1), ("Sources", 11, True, 2), ("Method", 12, True, 1)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## Introduction", "### Sources", "## Method"]

    def test_a_title_the_outline_names_beside_its_sections_stays_beside_them(self):
        heads = [(*_TITLE[:3], 0), ("Introduction", 12, True, 0), ("Method", 12, True, 0), ("Results", 12, True, 0)]

        assert _headings(heads) == ["# Rivers of the northern plain", "# Introduction", "# Method", "# Results"]

    def test_headings_only_the_outline_makes_are_counted_from_under_the_title_too(self):
        heads = [_TITLE, ("Introduction", 10, False, 0), ("Sources", 10, False, 1), ("Method", 10, False, 0)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## Introduction", "### Sources", "## Method"]

    def test_the_pages_after_the_first_are_counted_from_under_the_title_too(self):
        heads = [_TITLE, *[(f"Part {number} of the work", 12, True, 0) for number in range(1, 13)]]

        assert _headings(heads) == ["# Rivers of the northern plain", *[f"## Part {number} of the work" for number in range(1, 13)]]

    def test_a_larger_heading_after_the_first_entry_is_no_title(self):
        heads = [("Introduction", 12, True, 0), ("Rivers of the northern plain", 18, False, None), ("Method", 12, True, 0)]

        assert _headings(heads) == ["# Introduction", "# Rivers of the northern plain", "# Method"]

    def test_a_heading_no_larger_than_the_entries_is_no_title(self):
        heads = [("Summary of the work", 12, True, None), ("Introduction", 12, True, 0), ("Method", 12, True, 0)]

        assert _headings(heads) == ["# Summary of the work", "# Introduction", "# Method"]

    def test_a_larger_heading_further_on_leaves_the_title_on_the_first_level(self):
        heads = [_TITLE, ("Introduction", 12, True, 0), ("Method", 12, True, 0), ("Supplementary material", 20, False, None),
                 ("Further figures", 12, True, 0)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## Introduction", "## Method",
                                    "# Supplementary material", "## Further figures"]

    def test_the_sixth_depth_stays_the_sixth_level(self):
        heads = [_TITLE, *[(f"Part of depth {depth}", 12, True, depth) for depth in range(6)], ("The second part", 12, True, 0)]

        assert [len(line.split(" ")[0]) for line in _headings(heads)] == [1, 2, 3, 4, 5, 6, 6, 2]


class TestHeadingsTheOutlineDoesNotName:
    def test_one_set_like_the_sections_stands_level_with_them(self):
        heads = [_TITLE, ("1 Introduction", 12, True, 0), ("1.1 Sources", 11, True, 1), ("2 Method", 12, True, 0),
                 ("References", 12, True, None)]

        assert _headings(heads)[-2:] == ["## 2 Method", "## References"]

    def test_one_set_like_the_sections_without_a_title(self):
        heads = [("Introduction", 12, True, 0), ("Sources", 11, True, 1), ("Method", 12, True, 0), ("References", 12, True, None)]

        assert _headings(heads) == ["# Introduction", "## Sources", "# Method", "# References"]

    def test_one_set_like_the_subsections_stands_level_with_them(self):
        heads = [_TITLE, ("Introduction", 12, True, 0), ("Sources", 11, True, 1), ("Method", 12, True, 0),
                 ("Funding", 11, True, None)]

        assert _headings(heads)[-1] == "### Funding"

    @pytest.fixture
    def in_times(self, monkeypatch):
        """Set in Times; a heading of size 10.01 is slanted."""
        from reportlab.pdfgen import canvas

        draw = canvas.Canvas.setFont
        names = {"Helvetica-Bold": "Times-Bold", "Helvetica": "Times-Roman"}
        monkeypatch.setattr(canvas.Canvas, "setFont", lambda pdf, name, size: draw(
            pdf, "Times-Italic" if size == 10.01 else names.get(name, name), 10 if size == 10.01 else size))

    @pytest.mark.parametrize("depths", [(1, 1, 1), (1, 1, None), (None, None, None)])
    def test_one_set_like_the_sections_over_slanted_subsections(self, in_times, depths: tuple):
        """Bold sections and slanted subsections, all at the size of the text, and more of the subsections: all of them, some
        or none named by the outline."""
        heads = [_TITLE, ("1. Introduction", 10, True, 0), ("2. Method", 10, True, 0), ("2.1. System Model", 10.01, False, depths[0]),
                 ("2.2. Notation", 10.01, False, depths[1]), ("2.3. Operators", 10.01, False, depths[2]), ("3. End", 10, True, 0),
                 ("References", 10, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1. Introduction", "## 2. Method", "### 2.1. System Model",
                                    "### 2.2. Notation", "### 2.3. Operators", "## 3. End", "## References"]

    def test_a_slanted_one_stands_level_with_the_slanted_ones(self, in_times):
        heads = [_TITLE, ("I. INTRODUCTION", 10, True, 0), ("A. System Model", 10.01, False, 1), ("B. Operators", 10.01, False, 1),
                 ("C. Notation", 10.01, False, None), ("II. END", 10, True, 0), ("REFERENCES", 10, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## I. INTRODUCTION", "### A. System Model", "### B. Operators",
                                    "### C. Notation", "## II. END", "## REFERENCES"]

    def test_under_roman_numbers_the_outline_names(self, in_times):
        """The sections stand where the outline has them, and what it leaves out under them; 'III. END' and 'A. Data' are headings
        by the outline alone."""
        heads = [_TITLE, ("I. INTRODUCTION", 10, False, 0), ("II. MODEL", 10, False, 0), ("A. Data", 10.01, False, 1),
                 ("1) Units", 10.01, False, None), ("B. Operators", 10.01, False, 1), ("C. Notation", 10.01, False, None),
                 ("III. END", 10, False, 0), ("1) Other Units", 10.01, False, None), ("IV. DISCUSSION", 10, False, 0)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## I. INTRODUCTION", "## II. MODEL", "### A. Data", "#### 1) Units",
                                    "### B. Operators", "### C. Notation", "## III. END", "### 1) Other Units", "## IV. DISCUSSION"]

    def test_a_smaller_size_of_its_own_stands_under_the_sections(self):
        heads = [_TITLE, ("Introduction", 13, True, 0), ("Method", 13, True, 0), ("Funding of the work", 12, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## Introduction", "## Method", "### Funding of the work"]

    def test_a_size_between_the_title_and_the_sections_stands_level_with_the_sections(self):
        heads = [_TITLE, ("A study of forty years", 15, False, None), ("Introduction", 12, True, 0), ("Method", 12, True, 0)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## A study of forty years", "## Introduction", "## Method"]

    def test_a_size_between_two_depths_of_the_outline_stands_between_them(self):
        heads = [_TITLE, ("Introduction", 14, True, 0), ("A note on the sources", 13, True, None), ("Sources", 12, True, 1),
                 ("Method", 14, True, 0)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## Introduction", "### A note on the sources", "### Sources",
                                    "## Method"]


class TestSectionNumbersBesideTheOutline:
    def test_a_numbered_section_the_outline_leaves_out_stands_where_the_named_ones_stand(self):
        heads = [_TITLE, ("1 Introduction", 12, True, 0), ("1.1 Sources", 12, True, 1), ("2 Method", 12, True, 0),
                 ("2.1 Data", 12, True, 1), ("3 Results", 12, True, None), ("3.1 Rainfall", 12, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Introduction", "### 1.1 Sources", "## 2 Method",
                                    "### 2.1 Data", "## 3 Results", "### 3.1 Rainfall"]

    def test_the_same_without_a_title(self):
        heads = [("1 Introduction", 12, True, 0), ("1.1 Sources", 12, True, 1), ("2 Method", 12, True, 0),
                 ("2.1 Data", 12, True, 1), ("3 Results", 12, True, None), ("3.1 Rainfall", 12, True, None)]

        assert _headings(heads) == ["# 1 Introduction", "## 1.1 Sources", "# 2 Method", "## 2.1 Data", "# 3 Results",
                                    "## 3.1 Rainfall"]


    def test_one_the_outline_leaves_out_stands_with_its_neighbours_though_the_chapters_have_no_numbers(self):
        # the lines of the contents are numbered like chapters and are no chapters: where the shallowest numbers stand is
        # said by the sections the outline names, '1.1' at its second depth. The lines of the contents, set smaller than
        # the chapters, keep the level of their style
        heads = [_TITLE, ("1 Introduction", 11, True, None), ("2 Method", 11, True, None), ("3 Results", 11, True, None), _NEW_PAGE,
                 ("Introduction", 14, True, 0), ("1.1 Sources", 12, True, 1), ("1.2 Data", 12, True, 1), ("Method", 14, True, 0),
                 ("2.1 Models", 12, True, 1), ("2.2 Fits", 12, True, None), ("Results", 14, True, 0), ("3.1 Rainfall", 12, True, 1)]

        assert _headings(heads) == ["# Rivers of the northern plain", "#### 1 Introduction", "#### 2 Method", "#### 3 Results",
                                    "## Introduction", "### 1.1 Sources", "### 1.2 Data", "## Method", "### 2.1 Models",
                                    "### 2.2 Fits", "## Results", "### 3.1 Rainfall"]

    def test_numbered_chapters_the_outline_leaves_out_stand_over_the_sections_it_names(self):
        # the chapters are set like the preface the outline names; the lines of the contents, more of them, are not
        heads = [_TITLE, ("Preface", 14, True, 0), ("1 Introduction 3", 11, True, None), ("2 Method 9", 11, True, None),
                 ("3 Results 14", 11, True, None), ("4 Outlook 20", 11, True, None), _NEW_PAGE, ("1 Introduction", 14, True, None),
                 ("1.1 Sources", 12, True, 1), ("1.2 Data", 12, True, 1), ("2 Method", 14, True, None), ("2.1 Models", 12, True, 1),
                 ("2.2 Fits", 12, True, 1), ("3 Results", 14, True, None), ("3.1 Rainfall", 12, True, 1)]

        assert _headings(heads) == ["# Rivers of the northern plain", "# Preface", "### 1 Introduction 3", "### 2 Method 9",
                                    "### 3 Results 14", "### 4 Outlook 20", "# 1 Introduction", "## 1.1 Sources", "## 1.2 Data",
                                    "# 2 Method", "## 2.1 Models", "## 2.2 Fits", "# 3 Results", "## 3.1 Rainfall"]

    def test_the_running_head_of_a_section_is_not_level_with_the_sections(self):
        # it begins with the number of its section and is set smaller than the sections: it keeps the level of its style,
        # and the subsection the outline leaves out stands with its neighbours
        heads = [_TITLE, ("1 Sources of the rivers", 16, True, 0), ("1.1 Springs", 14, True, 1), ("1.1.1 Gauges", 12, True, 2),
                 _NEW_PAGE, ("1.1 Springs", 11, True, None), ("1.1.2 Floods", 12, True, None), ("1.2 Lakes", 14, True, 1),
                 ("1.2.1 Depths", 12, True, 2), ("1.2.2 Shores", 12, True, 2), ("2 Mouths of the rivers", 16, True, 0)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Sources of the rivers", "### 1.1 Springs",
                                    "#### 1.1.1 Gauges", "#### 1.1 Springs", "#### 1.1.2 Floods", "### 1.2 Lakes", "#### 1.2.1 Depths",
                                    "#### 1.2.2 Shores", "## 2 Mouths of the rivers"]

    def test_a_numbered_line_set_like_the_sections_is_not_level_with_the_chapters(self):
        # '2 Fits' is as large as the sections and smaller than the chapters: it stands with what it is set like
        heads = [_TITLE, ("1 Introduction", 14, True, 0), ("1.1 Sources", 12, True, 1), ("1.2 Data", 12, True, 1),
                 ("2 Fits", 12, True, None), ("1.3 Models", 12, True, 1), ("3 Results", 14, True, 0), ("3.1 Rainfall", 12, True, 1)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Introduction", "### 1.1 Sources", "### 1.2 Data",
                                    "### 2 Fits", "### 1.3 Models", "## 3 Results", "### 3.1 Rainfall"]

    def test_the_items_of_a_numbered_list_set_bold_are_not_level_with_the_chapters(self):
        heads = [_TITLE, ("1 Introduction", 14, True, 0), ("1.1 Sources", 12, True, 1), ("1.2 Data", 12, True, 1),
                 ("1. Precision", 11, True, None), ("2. Header line", 11, True, None), ("3. Separator", 11, True, None),
                 ("2 Method", 14, True, 0), ("2.1 Models", 12, True, 1), ("2.2 Fits", 12, True, 1),
                 ("1. Missing values", 11, True, None), ("2. Encodings", 11, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Introduction", "### 1.1 Sources", "### 1.2 Data",
                                    "#### 1. Precision", "#### 2. Header line", "#### 3. Separator", "## 2 Method",
                                    "### 2.1 Models", "### 2.2 Fits", "#### 1. Missing values", "#### 2. Encodings"]

    def test_a_line_as_large_as_the_headings_of_its_level_is_one_of_them(self):
        # the same items set like the chapters: nothing tells them from chapters the outline leaves out
        heads = [_TITLE, ("1 Introduction", 14, True, 0), ("1.1 Sources", 12, True, 1), ("1.2 Data", 12, True, 1),
                 ("2 Method", 14, True, None), ("2.1 Models", 12, True, 1), ("2.2 Fits", 12, True, 1), ("3 Results", 14, True, 0)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Introduction", "### 1.1 Sources", "### 1.2 Data",
                                    "## 2 Method", "### 2.1 Models", "### 2.2 Fits", "## 3 Results"]

    def test_sections_as_large_as_the_one_the_outline_names_are_sections_though_it_names_few_of_them(self):
        # chapters and sections are set alike, and the outline names one section of three: the two it leaves out are
        # as large as the headings of their level, which is enough
        heads = [_TITLE, ("1 Introduction", 14, True, 0), ("1.1 Sources", 14, True, 1), ("1.2 Data", 14, True, None),
                 ("1.3 Models", 14, True, None), ("2 Method", 14, True, 0), ("3 Results", 14, True, 0)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Introduction", "### 1.1 Sources", "### 1.2 Data",
                                    "### 1.3 Models", "## 2 Method", "## 3 Results"]

    def test_a_section_set_like_most_sections_of_its_face_that_the_outline_names_is_one_of_them(self):
        # the sections named after a command are set smaller than the others, in a face of their own; the outline names
        # two of the three, and the third stands with them, not under them
        heads = [_TITLE, ("1 Introduction", 14, True, 0), ("1.1 Sources", 12, True, 1), ("1.2 Data", 12, True, 1),
                 ("1.3 Models", 12, True, 1), ("2 Commands", 14, True, 0), ("2.1 survey list", 11, True, 1),
                 ("2.2 survey find", 11, True, 1), ("2.3 survey help", 11, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Introduction", "### 1.1 Sources", "### 1.2 Data",
                                    "### 1.3 Models", "## 2 Commands", "### 2.1 survey list", "### 2.2 survey find",
                                    "### 2.3 survey help"]

    def test_such_a_section_does_not_take_the_lines_without_a_number_that_are_set_like_it_with_it(self):
        # 'Synopsis' is set in the face of the command sections and is none of them: it stays where its style has it
        heads = [_TITLE, ("1 Introduction", 14, True, 0), ("1.1 Sources", 12, True, 1), ("1.2 Data", 12, True, 1),
                 ("1.3 Models", 12, True, 1), ("2 Commands", 14, True, 0), ("2.1 survey list", 11, True, 1),
                 ("Synopsis", 11, True, None), ("2.2 survey find", 11, True, 1), ("Synopsis", 11, True, None),
                 ("2.3 survey help", 11, True, None), ("Synopsis", 11, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Introduction", "### 1.1 Sources", "### 1.2 Data",
                                    "### 1.3 Models", "## 2 Commands", "### 2.1 survey list", "#### Synopsis",
                                    "### 2.2 survey find", "#### Synopsis", "### 2.3 survey help", "#### Synopsis"]

    def test_headings_the_outline_names_at_another_level_than_their_numbers_say_tell_nothing_of_a_line_set_like_them(self):
        # '4 Notes' and '5 Notes' stand at the second depth of the outline though their numbers are those of chapters:
        # '6 Table' set like them is no chapter by them, and keeps the level of its style
        heads = [_TITLE, ("1 Introduction", 14, True, 0), ("1.1 Sources", 12, True, 1), ("1.2 Data", 12, True, 1),
                 ("2 Method", 14, True, 0), ("4 Notes on the gauges", 12, True, 1), ("5 Notes on the floods", 12, True, 1),
                 ("6 Table of the gauges", 12, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Introduction", "### 1.1 Sources", "### 1.2 Data",
                                    "## 2 Method", "### 4 Notes on the gauges", "### 5 Notes on the floods",
                                    "### 6 Table of the gauges"]

    def test_headings_the_outline_names_over_the_level_their_numbers_say_tell_nothing_either(self):
        # '3.1' and '3.2' stand at the first depth of the outline: it and the numbers do not agree about the lines set
        # like them, and '3.3' keeps the level of its style
        heads = [_TITLE, ("1 Introduction", 14, True, 0), ("1.1 Sources", 12, True, 1), ("1.2 Data", 12, True, 1),
                 ("2 Method", 14, True, 0), ("2.1 Models", 12, True, 1), ("3.1 Notes on the gauges", 11, True, 0),
                 ("3.2 Notes on the floods", 11, True, 0), ("3.3 Notes on the lakes", 11, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Introduction", "### 1.1 Sources", "### 1.2 Data",
                                    "## 2 Method", "### 2.1 Models", "## 3.1 Notes on the gauges", "## 3.2 Notes on the floods",
                                    "#### 3.3 Notes on the lakes"]

    def test_a_running_head_the_outline_was_found_on_does_not_take_the_others_with_it(self):
        # the entry of '1.3' was found on the running head of its page: as many lines set like it are not named, which is
        # not most of them, and the head of the next page keeps the level of its style
        heads = [_TITLE, ("1 Sources of the rivers", 16, True, 0), ("1.1 Springs", 14, True, 1), ("1.2 Lakes", 14, True, 1),
                 _NEW_PAGE, ("1.3 Shores", 11, True, 1), _NEW_PAGE, ("1.3 Shores", 11, True, None),
                 ("2 Mouths of the rivers", 16, True, 0)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Sources of the rivers", "### 1.1 Springs",
                                    "### 1.2 Lakes", "### 1.3 Shores", "#### 1.3 Shores", "## 2 Mouths of the rivers"]

    def test_a_running_head_set_like_the_subsections_is_not_level_with_the_sections(self):
        # the lines set like it that the outline names are subsections: none has a number of its depth
        heads = [_TITLE, ("1 Sources of the rivers", 16, True, 0), ("1.1 Springs", 14, True, 1), ("1.1.1 Gauges", 12, True, 2),
                 ("1.1.2 Floods", 12, True, 2), _NEW_PAGE, ("1.1 Springs", 12, True, None), ("1.1.3 Droughts", 12, True, 2),
                 ("1.2 Lakes", 14, True, 1), ("2 Mouths of the rivers", 16, True, 0)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Sources of the rivers", "### 1.1 Springs",
                                    "#### 1.1.1 Gauges", "#### 1.1.2 Floods", "#### 1.1 Springs", "#### 1.1.3 Droughts",
                                    "### 1.2 Lakes", "## 2 Mouths of the rivers"]

    def test_sections_under_an_outline_of_the_chapters_alone_stand_where_their_numbers_say(self):
        # no depth of the outline is set at their level, and none of them is named: a larger style between them and the
        # chapters does not put them a level further down
        heads = [_TITLE, ("1 Introduction", 14, True, 0), ("1.1 Sources", 11, True, None), ("1.2 Data", 11, True, None),
                 ("Remarks", 12, True, None), ("2 Method", 14, True, 0), ("2.1 Models", 11, True, None), ("2.2 Fits", 11, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Introduction", "### 1.1 Sources", "### 1.2 Data",
                                    "### Remarks", "## 2 Method", "### 2.1 Models", "### 2.2 Fits"]

    def test_the_title_of_the_document_is_no_section_by_the_number_it_begins_with(self):
        heads = [("3 Tools of the trade", 18, False, None), ("1 Introduction", 14, True, 0), ("1.1 Sources", 12, True, 1),
                 ("2 Method", 14, True, 0), ("2.1 Models", 12, True, 1), ("2.2 Fits", 12, True, None)]

        assert _headings(heads) == ["# 3 Tools of the trade", "## 1 Introduction", "### 1.1 Sources", "## 2 Method", "### 2.1 Models",
                                    "### 2.2 Fits"]

    def test_an_outline_nothing_is_told_from_does_not_say_where_the_numbers_stand(self):
        # the first depth is set smaller than the second (`TestDepthsOutOfTheOrderOfTheirSizes`): the numbers are read
        # as they are without the rule, by the headings of the shallowest numbers alone
        heads = [_TITLE, ("1 Alpha", 11, True, None), ("2 Beta", 11, True, None), ("3 Gamma", 11, True, None), _NEW_PAGE,
                 ("Introduction", 12, True, 0), ("1.1 Sources", 14, True, 1), ("1.2 Data", 14, True, 1), ("Method", 12, True, 0),
                 ("2.1 Models", 14, True, 1), ("2.2 Fits", 14, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "### 1 Alpha", "### 2 Beta", "### 3 Gamma", "# Introduction",
                                    "## 1.1 Sources", "## 1.2 Data", "# Method", "## 2.1 Models", "#### 2.2 Fits"]

    def test_under_an_outline_of_one_depth_the_shallowest_numbers_stand_on_the_first_level(self):
        # '1.1.1' at the first depth of the outline does not put '1' over the first level
        heads = [("1 Introduction", 14, True, 0), ("1.1 Sources", 12, True, 0), ("1.1.1 Gauges", 11, True, 0),
                 ("1.1.2 Floods", 11, True, 0), ("1.1.3 Droughts", 11, True, 0), ("1.2 Data", 12, True, 0), ("2 Method", 14, True, None),
                 ("2.1 Models", 12, True, None), ("A note on the gauges", 13, True, None)]

        assert _headings(heads) == ["# 1 Introduction", "# 1.1 Sources", "# 1.1.1 Gauges", "# 1.1.2 Floods", "# 1.1.3 Droughts",
                                    "# 1.2 Data", "# 2 Method", "## 2.1 Models", "# A note on the gauges"]

    def test_the_sections_the_outline_leaves_out_do_not_say_where_the_chapters_stand(self):
        # four sections by their size against two chapters by the outline: the chapters stand where the outline has them
        heads = [_TITLE, ("1 Introduction", 14, True, 0), ("1.1 Sources", 11, True, None), ("1.2 Data", 11, True, None),
                 ("2 Method", 14, True, 0), ("2.1 Models", 11, True, None), ("2.2 Fits", 11, True, None), ("3 Results", 14, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## 1 Introduction", "### 1.1 Sources", "### 1.2 Data",
                                    "## 2 Method", "### 2.1 Models", "### 2.2 Fits", "## 3 Results"]


class TestOutlinesThatSayLittle:
    def test_an_outline_with_no_heading_of_its_first_depth_changes_nothing(self):
        heads = [_TITLE, ("A part no page holds", 0, False, 0), ("Introduction", 14, True, None), ("Sources", 12, True, 1),
                 ("Method", 14, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## Introduction", "## Sources", "## Method"]

    def test_a_document_without_an_outline_is_ranked_by_its_sizes(self):
        heads = [_TITLE, ("Introduction", 14, True, None), ("Sources", 12, True, None), ("Method", 14, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## Introduction", "### Sources", "## Method"]


class TestAnOutlineThatHoldsTheTitle:
    """One heading at the first depth of the outline and the others under it: the title of an article, as its publisher
    writes the outline. The name of the journal set larger over it is not the title."""

    _ARTICLE: list[_Head] = [("Rivers of the northern plain", 15, False, 0), ("Introduction", 12, True, 1), ("Sources", 11, True, 2),
                             ("Method", 12, True, 1)]

    def test_the_title_is_not_put_under_the_name_of_the_journal(self):
        heads = [("Journal of Northern Studies", 16, False, None), *self._ARTICLE]

        assert _headings(heads) == ["# Journal of Northern Studies", "# Rivers of the northern plain", "## Introduction",
                                    "### Sources", "## Method"]

    def test_a_larger_line_on_an_earlier_page_is_the_title(self):
        # the cover of a guide, and its one chapter with its sections
        heads = [("A guide to the northern plain", 16, False, None), _NEW_PAGE, *self._ARTICLE]

        assert _headings(heads) == ["# A guide to the northern plain", "## Rivers of the northern plain", "### Introduction",
                                    "#### Sources", "### Method"]

    def test_two_headings_at_the_first_depth_stand_under_the_larger_line(self):
        heads = [("Journal of Northern Studies", 16, False, None), *self._ARTICLE, ("Lakes of the southern hills", 15, False, 0)]

        assert _headings(heads) == ["# Journal of Northern Studies", "## Rivers of the northern plain", "### Introduction",
                                    "#### Sources", "### Method", "## Lakes of the southern hills"]

    def test_an_outline_of_one_depth_stands_under_the_larger_line(self):
        heads = [_TITLE, ("Summary of the findings", 12, True, 0), ("Funding of the work", 11, True, None)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## Summary of the findings", "### Funding of the work"]


class TestDepthsOutOfTheOrderOfTheirSizes:
    """The entries of a depth were found on other lines than its headings (the name of the chapter in the foot of the
    page): the sizes of the depths say nothing, and the levels are what they are without the rule."""

    def test_nothing_is_told_from_a_first_depth_set_smaller_than_the_second(self):
        heads = [_TITLE, ("Chapter one of the report", 10, False, 0), ("Sources", 14, True, 1), ("A note in between", 12, True, None),
                 ("Chapter two of the report", 10, False, 0), ("Data", 14, True, 1)]

        assert _headings(heads) == ["# Rivers of the northern plain", "# Chapter one of the report", "## Sources",
                                    "### A note in between", "# Chapter two of the report", "## Data"]

    def test_the_same_depths_in_the_order_of_their_sizes(self):
        heads = [_TITLE, ("Chapter one of the report", 15, False, 0), ("Sources", 14, True, 1), ("A note in between", 12, True, None),
                 ("Chapter two of the report", 15, False, 0), ("Data", 14, True, 1)]

        assert _headings(heads) == ["# Rivers of the northern plain", "## Chapter one of the report", "### Sources",
                                    "#### A note in between", "## Chapter two of the report", "### Data"]


class TestTheSizesUnderTheOutline:
    def test_they_keep_their_order_under_an_outline_of_one_depth(self):
        # the manual of a package: the outline names its index alone
        heads = [("Package rivers", 20, False, None), ("Contents of the manual", 14, False, None), ("Usage", 10, True, None),
                 ("Index", 25, False, 0)]

        assert _headings(heads) == ["## Package rivers", "### Contents of the manual", "### Usage", "# Index"]

    def test_what_is_set_like_an_odd_small_entry_is_not_level_with_its_depth(self):
        # 'Literature' is set like the titles of the boxes, among sections set larger
        heads = [("Introduction", 13, True, 0), ("The gauges of the plain", 10, True, None), ("Method", 13, True, 0),
                 ("The floods of the year", 10, True, None), ("Results", 13, True, 0), ("Literature", 10, True, 0)]

        assert _headings(heads) == ["# Introduction", "## The gauges of the plain", "# Method", "## The floods of the year", "# Results",
                                    "# Literature"]

    def test_a_size_over_an_odd_small_entry_is_not_level_with_its_depth_either(self):
        heads = [("Introduction", 13, True, 0), ("A note on the gauges", 12, True, None), ("Method", 13, True, 0),
                 ("Results", 13, True, 0), ("Literature", 10, True, 0)]

        assert _headings(heads) == ["# Introduction", "## A note on the gauges", "# Method", "# Results", "# Literature"]


class TestTheLevelsOfTheKeys:
    """`_levels_beside_the_outline` on the headings of a document as `_heading_levels` lists them."""

    @staticmethod
    def _levels(styles: list, shift: int | None = None, marks: dict | None = None) -> dict:
        """The levels of the keys of `styles` (key, depth, size, and the page where it is not the first). `shift`: how
        many levels the outline stands under its own depths; `marks`: the sizes of its headings by level, as returned."""
        styles = [(*style, 0) if len(style) == 3 else style for style in styles]
        ranked = sorted({key for key, *_ in styles if key is not None}, key=lambda key: (-key[0], key[1]))
        levels = {key: min(rank, 3) for rank, key in enumerate(ranked, start=1)}
        found = _levels_beside_the_outline(styles, ranked, levels)
        assert shift is None or min(found, default=1) - 1 == shift
        assert marks is None or found == marks
        return levels

    def test_no_outline_leaves_the_ranks(self):
        styles = [((18.0, False), 0, 18.0), ((12.0, False), 0, 12.0), ((11.0, False), 0, 11.0)]

        assert self._levels(styles, marks={}) == {(18.0, False): 1, (12.0, False): 2, (11.0, False): 3}

    def test_the_first_depth_is_the_size_most_of_its_entries_have(self):
        # one entry of the first depth set as large as the heading before the outline: that heading is no title
        styles = [((14.0, False), 0, 14.0), ((14.0, False), 1, 14.0), ((12.0, False), 1, 12.0), ((12.0, False), 1, 12.0)]

        assert self._levels(styles, marks={2: 12.0}) == {(14.0, False): 1, (12.0, False): 2}

    def test_of_two_sizes_as_common_the_larger_is_the_first_depth(self):
        # so the heading of 13 pt before the outline is no title, and stands under the depth
        styles = [((13.0, False), 0, 13.0), ((14.0, False), 1, 14.0), ((12.0, False), 1, 12.0)]

        assert self._levels(styles, marks={1: 14.0}) == {(14.0, False): 1, (13.0, False): 2, (12.0, False): 3}

    def test_the_size_of_a_depth_is_the_size_most_of_its_entries_have(self):
        styles = [((14.0, False), 1, 14.0), ((12.0, False), 2, 12.0), ((12.0, False), 2, 12.0), (None, 2, 10.0),
                  ((11.0, False), 0, 11.0)]

        assert self._levels(styles, marks={1: 14.0, 2: 12.0}) == {(14.0, False): 1, (12.0, False): 2, (11.0, False): 3}

    def test_a_key_has_the_depth_most_of_its_named_headings_have(self):
        styles = [((12.0, False), 1, 12.0), ((11.0, False), 3, 11.0), ((11.0, False), 3, 11.0), ((11.0, False), 2, 11.0),
                  ((11.0, False), 0, 11.0)]

        assert self._levels(styles, shift=0) == {(12.0, False): 1, (11.0, False): 3}

    def test_a_deeper_depth_set_larger_than_a_shallower_one_leaves_the_ranks(self):
        styles = [((18.0, False), 0, 18.0), ((14.0, False), 1, 14.0), ((13.0, False), 3, 13.0), ((12.0, False), 2, 12.0),
                  ((11.0, False), 0, 11.0)]

        assert self._levels(styles, marks={}) == {(18.0, False): 1, (14.0, False): 2, (13.0, False): 3, (12.0, False): 3,
                                                  (11.0, False): 3}

    def test_a_first_depth_set_smaller_than_the_second_leaves_the_ranks(self):
        styles = [((18.0, False), 0, 18.0), (None, 1, 10.0), ((14.0, False), 2, 14.0), ((12.0, False), 0, 12.0)]

        assert self._levels(styles, marks={}) == {(18.0, False): 1, (14.0, False): 2, (12.0, False): 3}

    def test_a_second_depth_set_larger_than_the_first_leaves_the_ranks_though_the_third_is_in_order(self):
        styles = [((18.0, False), 0, 18.0), ((12.0, False), 1, 12.0), ((14.0, False), 2, 14.0), ((11.0, False), 3, 11.0)]

        assert self._levels(styles, marks={}) == {(18.0, False): 1, (14.0, False): 2, (12.0, False): 3, (11.0, False): 3}

    def test_two_depths_of_one_size_are_in_order(self):
        styles = [((18.0, False), 0, 18.0), ((14.0, False), 1, 14.0), ((14.0, False), 1, 14.0), ((14.0, False), 2, 14.0),
                  ((12.0, False), 0, 12.0)]

        assert self._levels(styles, shift=1) == {(18.0, False): 1, (14.0, False): 2, (12.0, False): 4}

    def test_a_key_named_at_a_depth_set_smaller_keeps_that_depth(self):
        # the depths are in order (14, 12, 12): the key of 13 pt is named at the third, and is no smaller than its size
        styles = [((14.0, False), 1, 14.0), ((13.0, False), 3, 13.0), (None, 3, 12.0), (None, 3, 12.0), ((12.0, False), 2, 12.0),
                  ((13.0, False), 0, 13.0)]

        assert self._levels(styles, shift=0) == {(14.0, False): 1, (13.0, False): 3, (12.0, False): 2}

    def test_a_larger_heading_after_a_deeper_entry_is_no_title(self):
        # the outline has begun, with an entry of its second depth
        styles = [((11.0, False), 2, 11.0), ((18.0, False), 0, 18.0), ((12.0, False), 1, 12.0), ((12.0, False), 1, 12.0)]

        assert self._levels(styles, shift=0) == {(18.0, False): 1, (12.0, False): 1, (11.0, False): 2}

    def test_of_two_depths_as_common_the_shallower_is_the_keys(self):
        styles = [((12.0, False), 1, 12.0), ((11.0, False), 3, 11.0), ((11.0, False), 2, 11.0)]

        assert self._levels(styles, shift=0) == {(12.0, False): 1, (11.0, False): 2}

    def test_a_heading_only_the_outline_makes_one_counts_for_the_first_depth(self):
        # the entries of the first depth are set at the size of the text and have no key
        styles = [((14.0, False), 0, 14.0), (None, 1, 10.0), (None, 1, 10.0), ((12.0, False), 0, 12.0)]

        assert self._levels(styles, shift=1) == {(14.0, False): 1, (12.0, False): 2}

    def test_the_sizes_under_every_depth_stand_one_level_under_the_deepest(self):
        styles = [((14.0, False), 1, 14.0), ((13.0, False), 2, 13.0), ((12.0, False), 0, 12.0), ((11.0, False), 0, 11.0),
                  ((10.0, True), 0, 10.0)]

        assert self._levels(styles, shift=0) == {(14.0, False): 1, (13.0, False): 2, (12.0, False): 3, (11.0, False): 3,
                                                 (10.0, True): 3}

    def test_under_an_outline_of_three_depths_they_stand_level_with_the_deepest(self):
        # a slide of 30 pt among slides of 32 pt that the outline names at its third depth
        styles = [((44.0, False), 1, 44.0), ((36.0, False), 2, 36.0), ((32.0, False), 3, 32.0), ((30.0, False), 0, 30.0)]

        assert self._levels(styles, shift=0) == {(44.0, False): 1, (36.0, False): 2, (32.0, False): 3, (30.0, False): 3}

    def test_under_an_outline_of_four_depths_too(self):
        styles = [((44.0, False), 1, 44.0), ((36.0, False), 2, 36.0), ((32.0, False), 4, 32.0), ((30.0, False), 0, 30.0)]

        assert self._levels(styles, shift=0) == {(44.0, False): 1, (36.0, False): 2, (32.0, False): 4, (30.0, False): 4}

    def test_under_a_title_the_three_depths_are_counted_from_under_it(self):
        styles = [((50.0, False), 0, 50.0), ((44.0, False), 1, 44.0), ((36.0, False), 2, 36.0), ((30.0, False), 0, 30.0),
                  ((28.0, False), 0, 28.0), ((44.0, False), 1, 44.0)]

        assert self._levels(styles, shift=1) == {(50.0, False): 1, (44.0, False): 2, (36.0, False): 3, (30.0, False): 4,
                                                 (28.0, False): 4}

    def test_an_odd_small_entry_of_a_depth_says_nothing(self):
        # the entries of the first depth come in two sizes: the larger is the size of the depth. What is set like the
        # smaller one, or between the two, stands under the depth
        styles = [((14.0, False), 1, 14.0), ((14.0, False), 1, 14.0), ((12.0, False), 1, 12.0), ((13.0, False), 0, 13.0),
                  ((12.0, False), 0, 12.0)]

        assert self._levels(styles, shift=0) == {(14.0, False): 1, (13.0, False): 2, (12.0, False): 3}

    def test_a_key_as_large_as_its_depth_is_the_depths(self):
        styles = [((14.0, False), 1, 14.0), ((12.0, False), 2, 12.0), (None, 2, 12.0), ((12.0, False), 0, 12.0)]

        assert self._levels(styles, shift=0) == {(14.0, False): 1, (12.0, False): 2}

    def test_a_key_larger_than_its_depth_is_the_depths(self):
        # most entries of the second depth are set smaller, without a key
        styles = [((14.0, False), 1, 14.0), ((12.0, False), 2, 12.0), (None, 2, 10.0), (None, 2, 10.0), ((12.0, False), 0, 12.0),
                  ((11.0, False), 0, 11.0)]

        assert self._levels(styles, shift=0) == {(14.0, False): 1, (12.0, False): 2, (11.0, False): 2}

    def test_a_heading_at_the_size_of_entries_without_a_key_has_their_depth(self):
        # the title is named by the outline and the sections under it are set at the size of the text: only the outline
        # makes them headings ('Highlights' in bold beside them is level with them)
        styles = [(None, 1, 14.5), ((10.0, True), 0, 10.0), (None, 2, 10.0), (None, 2, 10.0), (None, 3, 10.0),
                  ((17.0, False), 0, 17.0)]

        assert self._levels(styles, shift=0) == {(17.0, False): 1, (10.0, True): 2}

    def test_the_sixth_level_is_the_deepest(self):
        styles = [((18.0, False), 0, 18.0), ((14.0, False), 1, 14.0), ((13.0, False), 6, 13.0), ((12.0, False), 0, 12.0),
                  ((14.0, False), 1, 14.0)]

        assert self._levels(styles, shift=1) == {(18.0, False): 1, (14.0, False): 2, (13.0, False): 6, (12.0, False): 6}

    def test_a_larger_size_is_never_under_a_smaller_one_the_outline_names(self):
        styles = [((14.0, False), 1, 14.0), ((13.0, False), 0, 13.0), ((12.5, False), 0, 12.5), ((12.0, False), 0, 12.0),
                  ((11.0, False), 2, 11.0)]

        assert self._levels(styles, shift=0) == {(14.0, False): 1, (13.0, False): 2, (12.5, False): 2, (12.0, False): 2,
                                                 (11.0, False): 2}

    def test_the_sizes_under_an_outline_of_one_depth_keep_their_order(self):
        styles = [((14.0, False), 1, 14.0), ((12.0, False), 0, 12.0), ((11.0, False), 0, 11.0), ((10.0, True), 0, 10.0)]

        assert self._levels(styles, shift=0) == {(14.0, False): 1, (12.0, False): 2, (11.0, False): 3, (10.0, True): 3}

    def test_under_a_title_they_keep_it_too(self):
        styles = [((18.0, False), 0, 18.0), ((14.0, False), 1, 14.0), ((12.0, False), 0, 12.0), ((11.0, False), 0, 11.0),
                  ((10.0, True), 0, 10.0)]

        assert self._levels(styles, shift=1) == {(18.0, False): 1, (14.0, False): 2, (12.0, False): 3, (11.0, False): 4,
                                                 (10.0, True): 4}

    def test_one_heading_at_the_first_depth_on_the_page_of_the_larger_line_is_the_title(self):
        styles = [((16.0, False), 0, 16.0), ((15.0, False), 1, 15.0), ((12.0, False), 2, 12.0), ((12.0, False), 2, 12.0)]

        assert self._levels(styles, shift=0) == {(16.0, False): 1, (15.0, False): 1, (12.0, False): 2}

    def test_on_a_later_page_it_stands_under_the_larger_line(self):
        styles = [((16.0, False), 0, 16.0, 0), ((15.0, False), 1, 15.0, 1), ((12.0, False), 2, 12.0, 1), ((12.0, False), 2, 12.0, 2)]

        assert self._levels(styles, shift=1) == {(16.0, False): 1, (15.0, False): 2, (12.0, False): 3}

    def test_the_page_is_that_of_the_last_line_so_large(self):
        # the name of the journal on the cover sheet and again over the article
        styles = [((16.0, False), 0, 16.0, 0), ((16.0, False), 0, 16.0, 1), ((15.0, False), 1, 15.0, 1), ((12.0, False), 2, 12.0, 1)]

        assert self._levels(styles, shift=0) == {(16.0, False): 1, (15.0, False): 1, (12.0, False): 2}

    def test_a_smaller_line_on_the_page_of_the_title_does_not_count(self):
        # the largest line is on the cover; a line larger than the title, but smaller than that, stands on its page
        styles = [((18.0, False), 0, 18.0, 0), ((16.0, False), 0, 16.0, 1), ((15.0, False), 1, 15.0, 1), ((12.0, False), 2, 12.0, 1)]

        assert self._levels(styles, shift=1) == {(18.0, False): 1, (16.0, False): 2, (15.0, False): 2, (12.0, False): 3}

    def test_one_heading_at_the_first_depth_with_none_under_it_stands_under_the_larger_line(self):
        styles = [((16.0, False), 0, 16.0), ((15.0, False), 1, 15.0), ((12.0, False), 0, 12.0)]

        assert self._levels(styles, shift=1) == {(16.0, False): 1, (15.0, False): 2, (12.0, False): 3}

    def test_two_headings_at_the_first_depth_stand_under_the_larger_line(self):
        styles = [((16.0, False), 0, 16.0), ((15.0, False), 1, 15.0), ((12.0, False), 2, 12.0), ((15.0, False), 1, 15.0)]

        assert self._levels(styles, shift=1) == {(16.0, False): 1, (15.0, False): 2, (12.0, False): 3}


class TestTheSizeOfAHeading:
    """`_style`: what `_levels_beside_the_outline` is told of a heading."""

    @staticmethod
    def _paragraph(*sizes: float, depth: int = 1) -> _Paragraph:
        return _Paragraph([_Line(top=10.0 + 12 * place, bottom=20.0 + 12 * place, x0=72, x1=300, text="Scope of the work",
                                 size=size, outline_level=depth) for place, size in enumerate(sizes)])

    def test_a_heading_by_its_key_has_the_size_of_the_key(self):
        assert _style((14.5, False), self._paragraph(14.3, depth=0), 3) == ((14.5, False), 0, 14.5, 3)

    def test_a_heading_only_the_outline_makes_has_the_size_of_its_largest_line(self):
        assert _style(None, self._paragraph(9.9, 10.3, depth=2), 0) == (None, 2, 10.5, 0)

    def test_a_size_that_is_no_number_is_not_counted(self):
        assert _style(None, self._paragraph(float("nan"), 10.0), 0) == (None, 1, 10.0, 0)
        assert _style(None, self._paragraph(float("inf"), 10.0), 0) == (None, 1, 10.0, 0)

    def test_a_heading_without_a_size_tells_nothing_of_its_depth(self):
        styles = [((14.0, False), 0, 14.0, 0), _style(None, self._paragraph(float("nan")), 0), ((12.0, False), 1, 12.0, 0)]
        levels = {(14.0, False): 1, (12.0, False): 2}

        assert styles[1] == (None, 1, 0.0, 0)
        assert _levels_beside_the_outline(styles, [(14.0, False), (12.0, False)], levels) == {2: 12.0}
        assert levels == {(14.0, False): 1, (12.0, False): 2}

    def test_an_outline_of_headings_without_a_size_changes_nothing(self):
        styles = [((14.0, False), 0, 14.0, 0), _style(None, self._paragraph(float("nan")), 0)]
        levels = {(14.0, False): 1}

        assert _levels_beside_the_outline(styles, [(14.0, False)], levels) == {}
