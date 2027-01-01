"""The title of a paper, which may be longer than a heading (`_title_of_the_paper`)."""

from collections.abc import Sequence
from math import isfinite
import re
from urllib.parse import urlsplit

from opendockit._compat import sum
from opendockit.extractors._pdf_bylines import _LARGER_BY, _OVER_SLACK, _listed_with_marks, _opening_of_the_text, _read_names
from opendockit.extractors._pdf_model import _HEADING_SIZE_RATIO, _Line, _Paragraph


# The title of a paper is this many lines and this many characters long at most
_TITLE_LINES_MAX = 6
_TITLE_CHARS_MAX = 250
# A line of the name of a journal is this many words long at most
_JOURNAL_WORDS_MAX = 4
_JOURNAL_CHARS_MAX = 40
# The path of the address of a journal says that it is one
_JOURNAL_PATH = re.compile(r"journal|revista|rivista|revue|zeitschrift", re.I)
# A line that cites an article of a journal: its name, then a volume with its year, issue or pages, or a DOI
_CITES_A_JOURNAL = re.compile(
    r"([^\W\d].{1,88}?)(?:\s*[,|:;\u2022\u00b7]\s*|\s+(?:[|\u2022\u00b7\u2013-]\s+)?)"
    r"(?:(?:https?://)?(?:dx\.)?doi(?:\.org|:|\s)|vol(?:ume|\.)?\s*\d{1,4}\b.{0,20}?\d|\d{1,4}\s*\((?:19|20)\d\d\)\s*\w"
    r"|\d{1,4}\s*\(\d{1,3}\)\s*[:,]\s*\w|\((?:19|20)\d\d\)\s*\d{1,4}\s*[:,(]|(?:19|20)\d\d\s*[,;]\s*\d{1,4}\s*[:,(])", re.I)
# A longer name than `_JOURNAL_WORDS_MAX` words says what it is
_JOURNAL_WORD = re.compile(r"journal|bulletin|review|annals|archives|transactions|proceedings|letters|magazine|acta\b|"
                           r"revista|rivista|revue|zeitschrift", re.I)
_CITED_LINE_MAX = 200


def _title_of_the_paper(paragraphs: list[_Paragraph], body_size: float, cited: frozenset[str] = frozenset()) -> _Paragraph | None:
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
    - Another paragraph as large or larger over the abstract (a second title, the name of a journal that is not
      told as one: `_is_the_journal`): the authors
      and their affiliations are long paragraphs set larger than the text too, and only the largest is told from them.
    - Lines of two sizes: a title with its authors in one paragraph.
    - A paragraph over the other column: a quotation set large at the head of the column beside the abstract.
    - Names: where the title is no text of the page (a picture, or a line that went as the header of every page),
      the authors are the largest paragraph over the abstract, with their affiliations a long one. Of 18 such
      paragraphs in 540 papers with their title taken away, 15 are told."""
    return _title_without(paragraphs, body_size, _journals_over_the_title(paragraphs, body_size, cited))


def _title_without(paragraphs: list[_Paragraph], body_size: float, cited: frozenset[str]) -> _Paragraph | None:
    """The title (`_title_of_the_paper`) with the names of journals set aside (`_is_the_journal`)."""
    opener = _opening_of_the_text(paragraphs)
    if opener is None or not body_size > 0:
        return None
    above = [paragraph for paragraph in _over_the_abstract(paragraphs) if not _is_the_journal(paragraph, cited)]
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


def _journals_cited(lines: Sequence[_Line]) -> frozenset[str]:
    """The names of journals a page cites an article of, in lines that begin with the name ('PLOS ONE | https://doi.org/...',
    'BMC Medicine (2024) 22:277'), folded (`_folded`): an article names its journal so at its head or foot. Asked of the lines
    before those repeated on every page are taken away."""
    found = (_CITES_A_JOURNAL.match(line.text[:_CITED_LINE_MAX].strip()) for line in lines)
    names = (match[1] for match in found if match)
    return frozenset(_folded(name) for name in names if len(name.split()) <= _JOURNAL_WORDS_MAX or _JOURNAL_WORD.search(name)) - {""}


def _folded(text: str) -> str:
    return "".join(char for char in text.casefold() if char.isalnum())


def _journals_over_the_title(paragraphs: Sequence[_Paragraph], body_size: float, cited: frozenset[str]) -> frozenset[str]:
    """The names of `cited` where the title of a paper can be told with the paragraphs of these names set aside, else none.

    Deliberate (Pinned by: test_pdf_paper_title.py::TestTheNameOfTheJournalThePageCites): a page may cite the paper itself by
    its title. Set aside, it leaves the names of the authors, which are no title, and then it is the title."""
    if not cited or not any(_is_the_journal(paragraph, cited) for paragraph in paragraphs):
        return frozenset()
    return cited if _title_without(list(paragraphs), body_size, cited) else frozenset()


def _is_the_journal(paragraph: _Paragraph, cited: frozenset[str]) -> bool:
    """Whether a paragraph is the name of the journal a paper is in: a link to it (`_names_a_journal`), or a name the page cites
    with a volume or a DOI (`_journals_cited`)."""
    return _names_a_journal(paragraph) or bool(cited) and _folded("".join(line.text for line in paragraph.lines)) in cited


def _names_a_journal(paragraph: _Paragraph) -> bool:
    """Whether a paragraph is the name of a journal: each of its lines is a link as a whole, all to one web address whose path
    says that it is a journal (`_JOURNAL_PATH`) and has no digit, and is `_JOURNAL_WORDS_MAX` words and `_JOURNAL_CHARS_MAX`
    characters long at most.

    Deliberate (Pinned by: test_pdf_paper_title.py::TestTheNameOfTheJournal): the title of a paper may be a link as a whole
    too, to the page of its project, whose address says nothing of a journal, or to the article itself, whose address has
    its number ('/articles/11-455/v2'). Taken for a name, the title was text and the affiliation under it the heading."""
    addresses = set()
    for line in paragraph.lines:
        if len(line.links) != 1 or len(line.text.split()) > _JOURNAL_WORDS_MAX or len(line.text) > _JOURNAL_CHARS_MAX:
            return False
        text, address, _ = line.links[0]
        if "".join(text.split()) != "".join(line.text.split()):
            return False
        addresses.add(address)
    if len(addresses) != 1:
        return False
    return _leads_to_a_journal(addresses.pop())


def _leads_to_a_journal(address: str) -> bool:
    """Whether the path of a web address says that it is of a journal (`_JOURNAL_PATH`), and has no digit of an article."""
    try:
        parts = urlsplit(address)
    except ValueError:
        return False
    return (parts.scheme in ("http", "https") and _JOURNAL_PATH.search(parts.path) is not None
            and not any(char.isdigit() for char in parts.path + parts.query))


def _names_of_the_journal(paragraphs: Sequence[_Paragraph], body_size: float, cited: frozenset[str] = frozenset()) -> frozenset[int]:
    """The places of the paragraphs that name the journal at the head of a paper (`_is_the_journal`): no headings. Asked
    over the line that opens the abstract only, and where a paragraph set larger than the text (`_HEADING_SIZE_RATIO`), which
    may be the title, stands between the two: the name stays a heading where it is the only one."""
    cited = _journals_over_the_title(paragraphs, body_size, cited)
    named = [index for index, paragraph in enumerate(paragraphs) if _is_the_journal(paragraph, cited)]
    if not named or not body_size > 0:
        return frozenset()
    lowest = max((paragraph.top for paragraph in _over_the_abstract(paragraphs) if not _is_the_journal(paragraph, cited)
                  and any(line.size >= body_size * _HEADING_SIZE_RATIO for line in paragraph.lines)), default=float("-inf"))
    return frozenset(index for index in named if max(line.bottom for line in paragraphs[index].lines) <= lowest + _OVER_SLACK)


def _over_the_abstract(paragraphs: Sequence[_Paragraph]) -> list[_Paragraph]:
    """The paragraphs that stand over the opening of the text (`_pdf_bylines._opening_of_the_text`); none where the page has none."""
    opener = _opening_of_the_text(paragraphs)
    if opener is None:
        return []
    limit = paragraphs[opener].top + _OVER_SLACK
    return [paragraph for paragraph in paragraphs if max(line.bottom for line in paragraph.lines) <= limit]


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
