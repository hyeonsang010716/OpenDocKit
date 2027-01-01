"""The names papers give their sections, where one stands alone over text set smaller than the body: 'Abstract' over the
abstract, 'Funding' at the end (`_named_sections`)."""

import re
from typing import NamedTuple

from opendockit.extractors._pdf_model import _Page, _Paragraph


# The names of an abstract
_ABSTRACT_NAME = re.compile(
    r"(?i:abstract|a b s t r a c t|summary|résumé|resumen|resumo|riassunto|zusammenfassung|kurzfassung|аннотация|резюме)"
    r"|초\s*록|요\s*약|국문\s*초록|摘\s*要|要\s*旨|概\s*要")
# The names of what stands after the last section of a paper
_END_NAME = re.compile(
    r"(?i:acknowledge?ments?|references|bibliography|literature cited|références|literatur|referencias|referências"
    r"|funding(?: (?:information|statement|sources?))?|disclosures?|abbreviations|declarations?"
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


# The names of the sections between them, which tell the level sections have
_BODY_NAME = re.compile(r"(?i:introduction|background|(?:materials? and )?methods?|results(?: and discussion)?|discussion|conclusions?)")


def _names_a_section(text: str) -> bool:
    """Whether a heading is one of the names papers give their sections."""
    return any(pattern.fullmatch(text.strip()) for pattern in (_BODY_NAME, _ABSTRACT_NAME, _END_NAME))


class _Named(NamedTuple):
    """A paragraph that is the name of a section over smaller text, in the order of the document."""

    page: _Page
    paragraph: _Paragraph


def _named_sections(page: _Page, paragraphs: list[_Paragraph], text: frozenset[int], body_size: float, *, late: bool) -> list[_Named]:
    """The paragraphs of a page that hold nothing but the name of a section (`_ABSTRACT_NAME`, `_END_NAME`), in bold, set
    smaller than the body, right over text that is no larger. `text`: the places of the paragraphs that are neither
    headings nor labels. `late`: whether the page comes after the one the headings of the document begin on.

    Deliberate: the size of a bold heading is measured against the body (`_is_bold_heading`), and the abstract of a paper
    is set smaller than it, its title with it: LaTeX sets both in 10 pt over a body in 11. Of 1,534 papers 209 had
    'Abstract' as a paragraph of text. Measured against the text under them every small bold line of a figure or a form
    would be a heading; the names are a closed list, and a name that text follows on its line ('Funding: none') is none.
    A name of the end counts only after the first page with headings: on it 'Funding information' is a note on the
    authors beside the text (Pinned by: test_pdf_section_names.py)."""
    found = []
    for index in sorted(text):
        paragraph = paragraphs[index]
        line = paragraph.lines[0]
        if (index + 1 in text and len(paragraph.lines) == 1 and line.bold
                and body_size * _NAME_MIN_RATIO <= line.size < body_size
                and (_ABSTRACT_NAME.fullmatch(line.text.strip()) or (late and _END_NAME.fullmatch(line.text.strip())))
                and _stands_over(paragraph, paragraphs[index + 1])):
            found.append(_Named(page, paragraph))
    return found


def _stands_over(name: _Paragraph, under: _Paragraph) -> bool:
    """Whether `under` begins right under `name`, in the same column, in letters no larger."""
    above, below = name.lines[0], under.lines[0]
    return (0 < below.top - above.top <= above.size * _UNDER_GAP_MAX + above.size and below.size <= above.size + _UNDER_LARGER_MAX
            and below.x0 < above.x1 and above.x0 < max(line.x1 for line in under.lines))
