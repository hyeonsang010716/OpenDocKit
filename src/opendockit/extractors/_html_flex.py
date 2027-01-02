"""Inline elements that the style of a page sets apart and its markup does not: `<span>Total</span><span>52</span>` in a row
(`display: flex`) read `Total52`.

Without a space between them two inline elements are one word (`<b>re</b>open`), and so they are read. In a row or a grid each child is
a box of its own, and so is a child with `display: block`, and one of two with `inline-block` and a margin, a padding or a width: a name
and its value, the number and the title of a section. A space is put between them, but not where one value is written in pieces (`$`,
`19.99`). Nothing else is done with the style, so a rule read wrongly costs a space: the selectors are read simply (names, classes and
ids, one inside another), a rule inside `@media` counts as any other unless it is for every element of a name, and rules are not weighed
against one another (docs/decisions/html.md, the row on inline elements in a row).
"""

from itertools import islice
import re

from bs4 import BeautifulSoup, Tag
from bs4.element import NavigableString, PageElement

from opendockit._compat import sum
from opendockit.extractors._html_base import _BLOCK_TAGS


# What is read of the style elements of a page, as in `_html_css`, and how many elements are held against its rules. Past any of them no
# space is put in (Pinned by: test_html_flex.py::TestLimits)
_CSS_CHARS_MAX = 2_000_000
_SELECTORS_MAX = 10_000
_STEPS_MAX = 400_000
# How many children the elements have together in which a space is put, each counted once for every space: a space is put in by walking them
_CHILDREN_WALKED_MAX = 1_000_000
# How far up the elements a selector names first are looked for
_ANCESTORS_MAX = 40
# How many things inside an element are looked at for its words
_LOOKED_AT_MAX = 60
# An element with a `display` of its own that may set it apart, in the source of a page in small letters: a page without one and without
# rules is not walked. (A quote or a colon written as a character reference is not seen)
STYLED_IN_PLACE = re.compile(r"style\s*=[^<>]{0,400}?display\s*:\s*[-\w]*(?:flex|grid|block)")
_COMMENT = re.compile(r"/\*[\s\S]*?(?:\*/|\Z)")
_DISPLAY = re.compile(r"(?<![-\w])display\s*:\s*(?:-webkit-|-ms-)?((?:inline-)?)([-\w]+)", re.IGNORECASE)
# What keeps the children of a row apart for the eye: then its loose words are parted from the elements beside them too
_SPACED = re.compile(r"(?<![-\w])(?:(?:column-)?gap\s*:\s*(?:0{0,4}\.?0{0,4}[1-9]|[a-z])|justify-content\s*:\s*space-)", re.IGNORECASE)
# What keeps an `inline-block` from the letters beside it. One without is a phrase that is not to be broken over lines, as Japanese pages
# write their titles, and its sentence goes on
_WITH_ROOM = re.compile(r"(?<![-\w])(?:(?:margin|padding)(?:-(?:left|right|inline)(?:-\w+)?)?|(?:min-)?width)\s*:[^;:]{0,80}[1-9]", re.IGNORECASE)
_FLOATS = re.compile(r"(?<![-\w])float\s*:\s*(?:left|right|inline)", re.IGNORECASE)
_COMPOUND = r"(?:[a-zA-Z][\w-]*(?:[.#][\w-]+)*|(?:[.#][\w-]+)+)"
# (the space between two names is asked for once: with every part of it optional a run of twenty took minutes)
_SELECTOR = re.compile(rf"{_COMPOUND}(?:(?:\s*>\s*|\s+){_COMPOUND})*")
_NAME = re.compile(r"([.#]?)([\w-]+)")
# Elements that stand on lines or in cells of their own in any case, and those whose text is no running text
_APART = frozenset(_BLOCK_TAGS) | {"h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "dl", "table", "tr", "td", "th", "thead", "tbody", "tfoot",
                                   "pre", "br", "hr", "script", "style", "template", "head", "title", "option", "select"}
_NOT_READ_INSIDE = frozenset({"pre", "code", "math", "svg", "textarea", "select", "head", "samp", "kbd", "ruby"})
_TYPESET = re.compile(r"^(?:katex|MathJax|mjx)", re.IGNORECASE)
_SCRIPTS = frozenset({"sub", "sup"})
# Marks written right behind what is before them, and right before what follows
_CLOSING = frozenset(",.;:!?)]}%\u3001\u3002\uff0c\uff1a\uff1b\uff01\uff1f\uff09\u300b\u300d\u300f\u3011\u2019\u201d\u00bb\u060c\u061b\u061f")
_OPENING = frozenset("([{\uff08\u300a\u300c\u300e\u3010\u2018\u201c\u00ab\u00bf\u00a1")
# Pieces of one value in a row without a gap: a price, a date, a time, an address, a counter
_SIGN_IN_A_VALUE = re.compile(r"[-\u2013/:.@#$\u20ac\u00a3\u00a5\u20a9&+=~'_]{1,3}"
                              r"|[\u5e74\u6708\u65e5\u6642\u65f6\u5206\u79d2\u5186\u5143\ub144\uc6d4\uc77c\uc2dc\ubd84\ucd08\uc6d0]")
_JOINED_TO_THE_NEXT = re.compile(r"(?:\d:|[/@])\Z")

_Compound = tuple[str, frozenset[str], str]   # the name, the classes and the id asked of an element
Rules = dict[str, list[tuple[list[_Compound], str]]]


def part_what_a_row_sets_apart(soup: BeautifulSoup, rules: Rules) -> None:
    """Puts a space between inline elements that stand side by side without one and are boxes of their own (module docstring). `rules` are
    those of the page (`rows_and_blocks`), read while its style elements were in it; what is not shown is out of it by now.
    (Pinned by: test_html_flex.py)"""
    parents: dict[int, Tag] = {}
    for tag in soup.descendants:  # (read straight: asked of every element, `find_all` takes several times as long)
        if isinstance(tag, Tag) and _is_styled(tag, rules):
            parents[id(tag)] = tag
            if tag.parent is not None and tag.name not in _APART:
                parents[id(tag.parent)] = tag.parent
    budget = _Budget(_STEPS_MAX)
    walked = _CHILDREN_WALKED_MAX
    for parent in parents.values():
        if not _holds_glued(parent):
            continue
        row = _display(parent, rules, budget)
        if budget.left < 0:
            return
        # (an element without a word, as the icon behind a link, is no box of the text)
        children = [child for child in parent.children if not isinstance(child, Tag) or child.name in _APART or _has_text(child)]
        glued = [(one, other) for one, other in zip(children, children[1:], strict=False) if _touch(one, other)]
        if not glued or _is_no_running_text(parent):
            continue
        if row == "spaced":
            apart = glued
        elif row == "row":
            apart = [(one, other) for one, other in glued if _are_two_elements(one, other) and not _is_one_value(one, other)]
        else:
            made = {id(child): _display(child, rules, budget) for pair in glued for child in pair if isinstance(child, Tag)}
            apart = [(one, other) for one, other in glued if _stand_apart(one, other, made)]
        if not apart or _is_spelled_out(children):
            continue
        for one, other in apart:
            if not _goes_on(one, other):
                walked -= len(parent.contents)
                if walked < 0:
                    return
                one.insert_after(NavigableString(" "))


class _Budget:
    """How many more elements are held against the rules."""

    def __init__(self, left: int) -> None:
        self.left = left


def _has_text(tag: Tag) -> bool:
    """Whether the element has a word among the first things in it; one that goes on past them is taken for one that has."""
    seen = 0
    for seen, node in enumerate(islice(tag.descendants, _LOOKED_AT_MAX), 1):
        if isinstance(node, NavigableString) and not node.isspace() and node:
            return True
    return seen == _LOOKED_AT_MAX


def _holds_glued(parent: Tag) -> bool:
    """Whether two things stand side by side in the element without a space, its elements without a word aside."""
    before = None
    for child in parent.children:
        if isinstance(child, Tag) and child.name not in _APART and not _has_text(child):
            continue
        if before is not None and _touch(before, child):
            return True
        before = child
    return False


def _is_styled(tag: Tag, rules: Rules) -> bool:
    """Whether a style may make something of the element: a `display` of its own, or a rule that ends at its name, class or id."""
    attrs = tag.attrs
    if not attrs:
        return tag.name in rules
    style = attrs.get("style")
    return (bool(style) and "display" in str(style).lower()
            or bool(rules) and (tag.name in rules or f"#{attrs.get('id')}" in rules or any(f".{name}" in rules for name in _classes(tag))))


def _touch(one: object, other: object) -> bool:
    for node, edge in ((one, -1), (other, 0)):
        if isinstance(node, Tag):
            if node.name in _APART:
                return False
        elif not isinstance(node, NavigableString) or not node or node[edge].isspace():
            return False
    return isinstance(one, Tag) or isinstance(other, Tag)


def _are_two_elements(one: object, other: object) -> bool:
    return isinstance(one, Tag) and isinstance(other, Tag) and one.name not in _SCRIPTS and other.name not in _SCRIPTS


def _stand_apart(one: object, other: object, made: dict[int, str | None]) -> bool:
    """Whether one of two neighbours outside a row is a box of its own. A `block` stands on a line of its own; an `inline-block` stands in
    its sentence (`<kbd>Ctrl</kbd>+`), and only beside another element is it an entry of a row."""
    shown = (made.get(id(one)), made.get(id(other)))
    if "block" in shown:
        return not _is_an_initial(one, other)
    return "box" in shown and _are_two_elements(one, other)


def _is_an_initial(one: object, other: object) -> bool:
    """Whether the first letter of a word stands by itself: an initial over two lines."""
    before, after = _text_of(one), _text_of(other)
    return len(before) == 1 and before.isalpha() and after[:1].islower()


def _is_one_value(one: object, other: object) -> bool:
    """Whether two neighbours of a row without a gap are pieces of one value: `$` and `19.99`, `12:` and `30`."""
    before, after = _text_of(one), _text_of(other)
    return bool(_SIGN_IN_A_VALUE.fullmatch(before) or _SIGN_IN_A_VALUE.fullmatch(after) or _JOINED_TO_THE_NEXT.search(before)
                or after[:1] in "/@" or len(before) == len(after) == 1 and before.isdecimal() and after.isdecimal())


def _text_of(node: object) -> str:
    """The words of a node; of an element with much in it, those of its first and of its last part."""
    if not isinstance(node, Tag):
        return str(node).strip()
    first = list(islice(node.descendants, _LOOKED_AT_MAX))
    words = "".join(part for part in first if isinstance(part, NavigableString))
    if len(first) == _LOOKED_AT_MAX:
        last: PageElement | None = node
        for _ in range(_LOOKED_AT_MAX):
            if not isinstance(last, Tag) or not last.contents:
                break
            last = last.contents[-1]
        words += " " + (str(last) if isinstance(last, NavigableString) else "")
    return words.strip()


def _goes_on(one: object, other: object) -> bool:
    """Whether a mark between the two is written without a space: a comma, a bracket."""
    return _text_of(other)[:1] in _CLOSING or _text_of(one)[-1:] in _OPENING


def _is_spelled_out(children: list) -> bool:
    """Whether a word is written one letter to an element, or nearly so, as for one that moves."""
    texts = [_text_of(child) for child in children[:40] if isinstance(child, Tag)]
    return len(texts) > 2 and sum(len(text) == 1 and text.isalpha() for text in texts) * 2 > len(texts)


def _is_no_running_text(tag: Tag) -> bool:
    """Whether the element stands in code, a formula or a drawing."""
    node: Tag | None = tag
    for _ in range(_ANCESTORS_MAX):
        if node is None:
            return False
        if node.name in _NOT_READ_INSIDE or any(_TYPESET.match(name) for name in _classes(node)):
            return True
        node = node.parent
    return False


def _classes(tag: Tag) -> list[str]:
    found = (tag.attrs or {}).get("class") or ()
    return str(found).split() if not isinstance(found, (list, tuple)) else list(found)


def _what(style: str) -> str | None:
    """What a block of declarations makes of an element by its last `display`: `row`, `spaced` (a row with a gap), `block`, or `box`
    (`inline-block` with room around it)."""
    last = None
    for last in _DISPLAY.finditer(style):
        pass
    inline, value = (part.lower() for part in last.group(1, 2)) if last is not None else ("", "")
    if value in ("flex", "grid"):
        return "spaced" if _SPACED.search(style) else "row"
    if value != "block":
        return None
    if inline:
        return "box" if _WITH_ROOM.search(style) else None
    return None if _FLOATS.search(style) else "block"


def rows_and_blocks(soup: BeautifulSoup) -> Rules:
    """The rules of the page that make rows and blocks, by a class (`.a`), an id (`#a`) or the name of the element they end at."""
    sheets = [style.get_text() for style in soup.find_all("style")]
    if sum(map(len, sheets)) > _CSS_CHARS_MAX:
        return {}
    found: Rules = {}
    left = _SELECTORS_MAX
    for css in sheets:
        if _DISPLAY.search(css) is None:
            continue
        depth = 0
        for block in (_COMMENT.sub(" ", css) if "/*" in css else css).split("}"):
            head, brace, body = block.rpartition("{")
            depth += block.count("{") - 1
            what = _what(body) if brace else None
            if what is None:
                continue
            for selector in head.rpartition("{")[2].rpartition(";")[2].split(","):
                left -= 1
                if left < 0:
                    return {}
                selector = selector.strip()
                if _SELECTOR.fullmatch(selector) is None:
                    continue
                compounds = [_compound(part) for part in re.split(r"[\s>]+", selector)]
                name, classes, ident = compounds[-1]
                # Every element of a name is meant by no rule this reads: `span { display: block }` is for a narrow screen (`@media`), for
                # what is inside another rule, or taken back for most of them by the next
                if not classes and not ident and (depth > 0 or len(compounds) == 1) and what in ("block", "box"):
                    continue
                found.setdefault(f"#{ident}" if ident else f".{min(classes)}" if classes else name, []).append((compounds, what))
            depth = max(depth, 0)
    return found


def _compound(text: str) -> _Compound:
    names = _NAME.findall(text)
    return (next((name.lower() for kind, name in names if not kind), ""), frozenset(name for kind, name in names if kind == "."),
            next((name for kind, name in names if kind == "#"), ""))


def _display(tag: Tag, rules: Rules, budget: _Budget) -> str | None:
    """What the style makes of an element (`_what`); None past the budget."""
    style = (tag.attrs or {}).get("style")
    what = _what(str(style)) if style else None
    if what is not None or not rules:
        return what
    for key in (tag.name, f"#{(tag.attrs or {}).get('id')}", *(f".{name}" for name in _classes(tag))):
        for compounds, made in rules.get(key, ()):
            if budget.left < 0:
                return None
            if what != "spaced" and _asks_for(tag, compounds, budget):
                what = made if what is None or made == "spaced" else what
    return what


def _asks_for(tag: Tag, compounds: list[_Compound], budget: _Budget) -> bool:
    budget.left -= 1
    if not _is(tag, compounds[-1]):
        return False
    wanted = len(compounds) - 2
    node = tag.parent
    for _ in range(_ANCESTORS_MAX):
        if wanted < 0 or node is None:
            break
        budget.left -= 1
        if _is(node, compounds[wanted]):
            wanted -= 1
        node = node.parent
    return wanted < 0


def _is(tag: Tag, compound: _Compound) -> bool:
    name, classes, ident = compound
    return (not name or name == tag.name) and (not ident or (tag.attrs or {}).get("id") == ident) and (not classes or classes <= set(_classes(tag)))
