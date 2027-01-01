"""The title of a paper, which may be longer than a heading (`_title_of_the_paper`)."""

from math import isfinite

from opendockit._compat import sum
from opendockit.extractors._pdf_bylines import _LARGER_BY, _OVER_SLACK, _listed_with_marks, _opening_of_the_text, _read_names
from opendockit.extractors._pdf_model import _HEADING_SIZE_RATIO, _Paragraph


# The title of a paper is this many lines and this many characters long at most
_TITLE_LINES_MAX = 6
_TITLE_CHARS_MAX = 250


def _title_of_the_paper(paragraphs: list[_Paragraph], body_size: float) -> _Paragraph | None:
    """The title of a paper among the paragraphs of a page, None where the page has none that can be told. Where it is
    longer than a heading may be it is one all the same (`_pdf_paragraphs._mark_the_title`). All of this is asked of
    the title:

    - it stands over the line that opens the abstract (`_pdf_bylines._ABSTRACT_OPENER`, the first of the page), or where
      the page has none over the title of the first section (`_pdf_bylines._FIRST_SECTION`), by their heights on the page;
    - it is set larger than every other paragraph over that line, by `_LARGER_BY` at least, and larger than the text
      of the document (`_HEADING_SIZE_RATIO`);
    - its lines are of one size, `_TITLE_LINES_MAX` of them at most and `_TITLE_CHARS_MAX` characters together, and
      it does not end in a full stop (a notice or a sentence of a slide set large; two titles of 345 do);
    - it stands over the abstract from side to side too: some of it is right over some of that line or of the
      paragraph after it;
    - it is not the names of people (`_names`), nor a heading of the author's own outline (`_Line.outline_level`),
      which is one already: marked, its size would be a heading size of the document and move the other headings.

    Deliberate, each a case that is left as it was (Pinned by: test_pdf_paper_title.py::TestParagraphsThatStayText,
    test_pdf_paper_title.py::TestTellingTheTitle):

    - No abstract and no first section on the page: a long paragraph set large on a cover, a flyer or a slide is a sentence as often as a
      title (`_TITLE_SIZE_RATIO`).
    - Another paragraph as large or larger over the abstract (the name of the journal, a second title): the authors
      and their affiliations are long paragraphs set larger than the text too, and only the largest is told from them.
    - Lines of two sizes: a title with its authors in one paragraph.
    - A paragraph over the other column: a quotation set large at the head of the column beside the abstract.
    - Names: where the title is no text of the page (a picture, or a line that went as the header of every page),
      the authors are the largest paragraph over the abstract, with their affiliations a long one. Of 18 such
      paragraphs in 540 papers with their title taken away, 15 are told."""
    opener = _opening_of_the_text(paragraphs)
    if opener is None or not body_size > 0:
        return None
    limit = paragraphs[opener].top + _OVER_SLACK
    above = [paragraph for paragraph in paragraphs if max(line.bottom for line in paragraph.lines) <= limit]
    if not above:
        return None
    sizes = [max((line.size for line in paragraph.lines if isfinite(line.size)), default=0.0) for paragraph in above]
    largest = max(sizes)
    title = above[sizes.index(largest)]
    if largest < body_size * _HEADING_SIZE_RATIO or sum(size > largest - _LARGER_BY for size in sizes) > 1:
        return None
    if not all(line.size > largest - _LARGER_BY for line in title.lines):
        return None
    text = " ".join(line.text for line in title.lines).rstrip()
    if len(title.lines) > _TITLE_LINES_MAX or len(text) > _TITLE_CHARS_MAX or text.endswith("."):
        return None
    if _names(title) or all(line.outline_level for line in title.lines):
        return None
    # the line that opens the abstract and the paragraph after it, the text of the abstract
    abstract = [line for paragraph in paragraphs[opener:opener + 2] for line in paragraph.lines]
    if min(line.x0 for line in title.lines) >= max(line.x1 for line in abstract):
        return None
    if max(line.x1 for line in title.lines) <= min(line.x0 for line in abstract):
        return None
    return title


def _names(paragraph: _Paragraph) -> bool:
    """Whether a paragraph is the names of people: the whole of it reads as names (`_pdf_bylines._read_names`, loosely
    too), or its first line is a list of short things with the mark of a note after one of them (`_listed_with_marks`:
    the names over their affiliations).

    Deliberate (Pinned by: test_pdf_paper_title.py::TestTellingTheTitle::test_a_title_is_no_names):

    - A first line that reads as names with no mark is the first line of a title set in capitals word by word
      ('Denoising Models Develop Human-Like', 'Automated Dysarthria Severity'): 3 of 99 long titles.
    - The whole of the paragraph is not asked as such a list: a title ends with the mark of its thanks ('Monetary
      Policy, Asset Prices, and the Rows of Tables*')."""
    first = " ".join(paragraph.lines[0].text.split())
    whole = " ".join(" ".join(line.text for line in paragraph.lines).split())
    return _read_names(whole).loosely or _listed_with_marks(first)
