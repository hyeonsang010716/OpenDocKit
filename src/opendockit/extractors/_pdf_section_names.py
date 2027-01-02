"""The names papers give their sections, where one stands alone over text set smaller than the body: 'Abstract' over the
abstract, 'Funding' at the end (`_named_sections`)."""

from collections import Counter
import re
from typing import NamedTuple

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _Line, _Page, _Paragraph


# The names of an abstract
_ABSTRACT_NAME = re.compile(
    r"(?i:abstract|a b s t r a c t|summary|résumé|resumen|resumo|riassunto|zusammenfassung|kurzfassung|аннотация|резюме)"
    r"|초\s*록|요\s*약|국문\s*초록|摘\s*要|要\s*旨|概\s*要")
# The names of what stands after the last section of a paper
_END_NAME = re.compile(
    r"(?i:acknowledge?ments?|references|bibliography|literature cited|références|literatur|referencias|referências"
    r"|funding(?: (?:information|statement|sources?))?|disclosures?|declarations?"
    r"|author(?:s|['\u2019]s|s['\u2019])? contributions?(?: statement)?"
    r"|(?:competing|conflicts? of|declaration of competing) interests?(?: statement)?"
    r"|(?:data|code|data and code) availability(?: statement)?|availability of data(?: and materials?)?"
    r"|ethic(?:s|al) (?:statement|approval|considerations?)|ethics approval and consent to participate"
    r"|consent (?:for publication|to participate)|suppl[ée]mentary (?:information|materials?|data)|supporting information"
    r"|authors?['\u2019]? (?:details|information)|publisher['\u2019]s note)"
    r"|참\s*고\s*문\s*헌|감사의\s*글|参\s*考\s*文\s*献|參\s*考\s*文\s*獻|謝\s*辞|致\s*谢")
# The smallest a name may be set, in the size of the body (7.5 pt at the end of a paper in 10 pt), and how much larger
# than it the text under it may be, in points
_NAME_MIN_RATIO = 0.7
_UNDER_LARGER_MAX = 0.3
# The farthest the text under a name may begin, in the size of the name
_UNDER_GAP_MAX = 4.0
# How a line that is a text of its own ends, and the characters of one that is the beginning of a text however it ends
_LONG = 40
_ENDS_A_SENTENCE = re.compile(r"[.!?。．！？다][)\"'\u201d\u2019\]]*\s*$")


_A_NUMBER = re.compile(r"\d{1,2}[.\s|]+")
# The names of the sections between them, which tell the level sections have
_BODY_NAME = re.compile(r"(?i:introduction|background|(?:materials? and )?methods?|results(?: and discussion)?|discussion|conclusions?)")


def _names_a_section(text: str) -> bool:
    """Whether a heading is one of the names papers give their sections, its number apart."""
    text = _A_NUMBER.sub("", text.strip())
    return any(pattern.fullmatch(text) for pattern in (_BODY_NAME, _ABSTRACT_NAME, _END_NAME))


class _Named(NamedTuple):
    """A paragraph that is the name of a section over smaller text, in the order of the document; the paragraphs of its
    page after it; whether it names what stands at the end of a paper."""

    page: _Page
    paragraph: _Paragraph
    rest: list[_Paragraph]
    ends: bool


def _named_sections(page: _Page, paragraphs: list[_Paragraph], text: frozenset[int], body_size: float) -> list[_Named]:
    """The paragraphs of a page that hold nothing but the name of a section (`_ABSTRACT_NAME`, `_END_NAME`), in bold, set
    smaller than the body, right over text that is no larger. `text`: the places of the paragraphs that are neither
    headings nor labels. Which of them are headings is for the headings of the whole document to say (`_level_of_names`).

    Deliberate: the size of a bold heading is measured against the body (`_is_bold_heading`), and the abstract of a paper
    is set smaller than it, its title with it: LaTeX sets both in 10 pt over a body in 11. Of 1,534 papers 209 had
    'Abstract' as a paragraph of text. Measured against the text under them every small bold line of a figure or a form
    would be a heading; the names are a closed list, and a name that text follows on its line ('Funding: none') is none.
    What is under it is running text, not one line that is bold or ends no sentence: the next box of a diagram, the next
    entry of a list, 'n = 20' under the label of a figure (Pinned by: test_pdf_section_names.py)."""
    found = []
    for index in sorted(text):
        paragraph = paragraphs[index]
        line = paragraph.lines[0]
        if (index + 1 in text and len(paragraph.lines) == 1 and line.bold
                and body_size * _NAME_MIN_RATIO <= line.size < body_size
                and (_ABSTRACT_NAME.fullmatch(line.text.strip()) or _END_NAME.fullmatch(line.text.strip()))
                and _stands_over(paragraph, paragraphs[index + 1]) and _running(paragraphs[index + 1]) and not _one_of_a_row(line, page)):
            found.append(_Named(page, paragraph, paragraphs[index + 1:], _END_NAME.fullmatch(line.text.strip()) is not None))
    return found


def _one_of_a_row(name: _Line, page: _Page) -> bool:
    """Whether another bold line of the size of the name stands on its height: the names of the columns of a table."""
    return any(line is not name and line.bold and abs(line.top - name.top) <= 1 and abs(line.size - name.size) <= _UNDER_LARGER_MAX
               for line in page.lines)


def _running(paragraph: _Paragraph) -> bool:
    """Whether a paragraph is running text: several lines, or one that is not bold and is long or ends a sentence."""
    first = paragraph.lines[0]
    return len(paragraph.lines) > 1 or (not first.bold and (len(first.text) >= _LONG or _ENDS_A_SENTENCE.search(first.text) is not None))


def _stands_over(name: _Paragraph, under: _Paragraph) -> bool:
    """Whether `under` begins right under `name`, in the same column, in letters no larger."""
    above, below = name.lines[0], under.lines[0]
    return (0 < below.top - above.top <= above.size * _UNDER_GAP_MAX + above.size and below.size <= above.size + _UNDER_LARGER_MAX
            and below.x0 < above.x1 and above.x0 < max(line.x1 for line in under.lines))


class _Titled(NamedTuple):
    """A heading of the document as it is written: its page, paragraph, the parts of its number and its level."""

    page: _Page
    paragraph: _Paragraph
    parts: int
    level: int


def _level_of_names(named: list[_Named], titles: list[_Titled], last: int) -> list[tuple[_Named, int]]:
    """Which of the names (`_named_sections`) are headings beside the headings of the document, and the level of them all:
    the one most sections have, which are the headings with a number of one part and those that are such a name themselves
    ('Introduction', 'References'). Without one (a paper in Turkish) it is the first level that two headings after the
    first, the title, have; else `last`, the one the next smaller size would have.

    The title is no section by the number it begins with ('25 Years of Stone Bridges'): alone on its level it put the
    names there too, and the sections after 'Abstract' stood under it. Nor are the steps of a manual ('### 1. Open the
    valve') sections where titles stand over them. A document without a heading is given none.

    Deliberate: no heading where the level is not known to be right. A name met twice, or one that is a heading too, is
    that of a chapter or of one paper of several ('References' after each) or the head of its page; one over the next
    subsection ('2.2. Exercises') ends the chapter and not the book. A name of the end counts only after a page with a
    section or an abstract, or two with headings: on the first page 'Funding information' is a note on the authors beside the text,
    and the first page of a paper may stand behind a cover with its title (Pinned by: test_pdf_section_names.py)."""
    if not named or not titles:
        return []
    alone = sum(title.level == titles[0].level for title in titles) == 1 and not _names_a_section(titles[0].paragraph.lines[0].text)
    sections = [title for title in titles[alone:] if title.parts == 1 or _names_a_section(title.paragraph.lines[0].text)]
    votes = Counter(title.level for title in sections)
    shared = Counter(title.level for title in titles[1:])
    level = (min(votes, key=lambda depth: (-votes[depth], depth)) if votes
             else min((depth for depth, times in shared.items() if times > 1), default=last))
    if not any(_names_a_section(title.paragraph.lines[0].text) for title in sections):
        level = min((depth for depth, times in shared.items() if times > 1 and min(title.level for title in titles) < depth < level),
                    default=level)
    begun = {title.page.number for title in sections} | {name.page.number for name in named if not name.ends}
    begun |= set(sorted({title.page.number for title in titles})[1:2])
    met = Counter(_plain(name.paragraph) for name in named) + Counter(_plain(title.paragraph) for title in titles)
    return [(name, level) for name in named
            if met[_plain(name.paragraph)] == 1 and (not name.ends or any(number < name.page.number for number in begun))
            and not _inside_a_chapter(name, titles, level)]


def _plain(paragraph: _Paragraph) -> str:
    return "".join(paragraph.lines[0].text.split()).casefold()


def _inside_a_chapter(name: _Named, titles: list[_Titled], level: int) -> bool:
    """Whether the next heading after a name is a numbered subsection, deeper than the name would be."""
    rest = {id(paragraph) for paragraph in name.rest}
    after = next((title for title in titles if title.page.number > name.page.number
                  or (title.page.number == name.page.number and id(title.paragraph) in rest)), None)
    return after is not None and after.parts > 1 and after.level > level
