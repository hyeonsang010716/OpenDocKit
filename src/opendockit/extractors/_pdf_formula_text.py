"""The formulas in the text of the lines (`_pdf_formulas`), for the rules that read a line by its letters. Only what was written as a
formula of the document is one: `$5 now and $6` in an ordinary text is two amounts (pinned by: test_pdf_formulas.py::TestAmountsOfMoney)."""

from collections.abc import Callable
from contextvars import ContextVar
import re

from opendockit.extractors._pdf_formula_fonts import _shown


# The formulas written into the lines of the document being read, without their spaces; set by `pdf._extract_pdf`
_FORMULAS: ContextVar[set[str] | None] = ContextVar("pdf_formulas", default=None)
_BARS = re.compile(r"\\+\|")  # escaped once more in a cell of a table
_BETWEEN_DOLLARS = re.compile(r"\$[^$\n]+\$")
# The first letter or digit of a formula, past the commands that draw none
_FIRST_IN_A_FORMULA = re.compile(r"\\(?:math[a-z]+|text|operatorname|d?frac|sqrt|overline|sum|prod|o?int|"
                                 r"big[a-z]+|[a-z]*hat|[a-z]*tilde|bar|vec|d?dot)(?![a-z])|\\?([A-Za-z])|(\d)")


def _key(formula: str) -> str:
    return _BARS.sub("|", "".join(formula.split()))


def _note_formula(formula: str) -> None:
    formulas = _FORMULAS.get()
    if formulas is not None:
        formulas.add(_key(formula))


def _formula_spans(text: str) -> list[tuple[int, int]]:
    """Where the formulas stand in the text."""
    formulas = _FORMULAS.get()
    spans: list[tuple[int, int]] = []
    if not formulas:
        return spans
    start = text.find("$")
    while start >= 0:
        match = _BETWEEN_DOLLARS.match(text, start)
        if match and _key(match[0]) in formulas:
            spans.append(match.span())
            start = text.find("$", match.end())
        else:
            start = text.find("$", start + 1)
    return spans


def _with_formulas_as(text: str, instead: Callable[[str], str]) -> str:
    """The text with what `instead` makes of each formula in its place."""
    pieces, position = [], 0
    for start, end in _formula_spans(text):
        pieces += [text[position:start], instead(text[start:end])]
        position = end
    return "".join([*pieces, text[position:]]) if pieces else text


def _without_formulas(text: str) -> str:
    """The text with a space for each character of its formulas."""
    return _with_formulas_as(text, lambda formula: " " * len(formula))


def _as_shown(text: str) -> str:
    """The text with the letters of its formulas as the page shows them: `the case α=1` for `the case $\\alpha=1$`."""
    return _with_formulas_as(text, lambda formula: _shown(formula[1:-1]))


_NUMBER_OF_AN_EQUATION = re.compile(r"[.,;\s]*(?:\([\w.]{1,8}\)\s*)?")


def _is_formula_alone(text: str) -> bool:
    """Whether a line is a formula, or several, with the number of the equation and nothing else."""
    spans = _formula_spans(text)
    return bool(spans) and spans[0][0] == 0 and _NUMBER_OF_AN_EQUATION.fullmatch(_with_formulas_as(text, lambda _: "").lstrip()) is not None


def _goes_on_small(text: str) -> bool:
    """Whether a line begins with a small letter, as one within a sentence does; where a formula begins it, that is what the formula
    begins with (Pinned by: test_pdf_formulas.py::TestWhereFormulasStand::test_a_sentence_goes_on_with_a_formula)."""
    text = text.lstrip()
    spans = _formula_spans(text) if text[:1] == "$" else ()
    if not spans or spans[0][0]:
        return text[:1].islower()
    first = next((found for found in _FIRST_IN_A_FORMULA.finditer(text, 0, spans[0][1]) if found[1] or found[2]), None)
    return first is not None and (first[1] or "").islower()


def _last_letter(text: str) -> str:
    """The last character of a line; of a formula at its end, the last letter or digit in it."""
    spans = _formula_spans(text) if text[-1:] == "$" else ()
    if not spans or spans[-1][1] != len(text):
        return text[-1:]
    return next((letter for letter in reversed(text[spans[-1][0]:]) if letter.isalnum()), "")
