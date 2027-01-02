"""Inline elements that the style of a page sets apart and its markup does not: `<span>Total</span><span>52</span>` in a row
(`display: flex`) read `Total52`.

Without a space between them two inline elements are one word (`<b>re</b>open`), and so they are read. In a row or a grid each child is
a box of its own, and so is a child with `display: block`, or `inline-block` with a margin, a padding or a width: a name and its value,
the number and the title of a section. A space is put between them. Nothing else is done with the style, so a rule read wrongly costs a
space: the selectors are read simply (names, classes and ids, one inside another), a rule inside `@media` counts as any other, and rules
are not weighed against one another (docs/decisions/html.md, the row on inline elements in a row).
"""

from collections.abc import Iterable
import re

from bs4 import BeautifulSoup, Tag
from bs4.element import NavigableString, PageElement, PreformattedString

from opendockit._compat import sum
from opendockit.extractors._html_base import _BLOCK_TAGS


# What is read of the style elements of a page, as in `_html_css`, and how often an element is held against a rule. Past any of them no
# space is put in (Pinned by: test_html_flex.py::TestLimits)
_CSS_CHARS_MAX = 2_000_000
_SELECTORS_MAX = 10_000
_MATCHES_MAX = 200_000
# How far up the elements a selector names first are looked for
_ANCESTORS_MAX = 40
_COMMENT = re.compile(r"/\*[\s\S]*?(?:\*/|\Z)")
_DISPLAY = re.compile(r"(?<![-\w])display\s*:\s*(?:-webkit-|-ms-)?((?:inline-)?)([-\w]+)", re.IGNORECASE)
# What keeps the children of a row apart for the eye: then its loose words are parted from the elements beside them too
_SPACED = re.compile(r"(?<![-\w])(?:(?:column-)?gap\s*:\s*(?:0*\.?0*[1-9]|[a-z])|justify-content\s*:\s*space-)", re.IGNORECASE)
# What keeps an `inline-block` from the letters beside it. One without is a phrase that is not to be broken over lines, as Japanese pages
# write their titles, and its sentence goes on
_WITH_ROOM = re.compile(r"(?<![-\w])(?:(?:margin|padding)(?:-(?:left|right|inline)(?:-\w+)?)?|(?:min-)?width)\s*:\s*[^;]*[1-9]", re.IGNORECASE)
_SELECTOR = re.compile(r"(?:[a-zA-Z][\w-]*)?(?:[.#][\w-]+)*(?:\s*[\s>]\s*(?:[a-zA-Z][\w-]*)?(?:[.#][\w-]+)*)*")
_NAME = re.compile(r"([.#]?)([\w-]+)")
# Elements that stand on lines or in cells of their own in any case, and those whose text is no running text
_APART = frozenset(_BLOCK_TAGS) | {"h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "dl", "table", "tr", "td", "th", "thead", "tbody", "tfoot",
                                   "pre", "br", "hr", "script", "style", "template", "head", "title", "option", "select"}
_NOT_READ_INSIDE = frozenset({"pre", "code", "math", "svg", "textarea", "select", "head", "samp", "kbd", "ruby"})
_TYPESET = re.compile(r"^(?:katex|MathJax|mjx)", re.IGNORECASE)
_SCRIPTS = frozenset({"sub", "sup"})
_CLOSING = frozenset(",.;:!?)]}\u3001\u3002\uff0c\uff1a\uff1b\uff01\uff1f\uff09\u300d\u300f\u3011%")

_Compound = tuple[str, frozenset[str], str]   # the name, the classes and the id asked of an element


def part_what_a_row_sets_apart(soup: BeautifulSoup) -> None:
    """Puts a space between inline elements that stand side by side without one and are boxes of their own (module docstring).
    (Pinned by: test_html_flex.py)"""
    parents = {id(tag.parent): tag.parent for tag in soup.find_all(_is_glued) if tag.parent is not None}
    if not parents:
        return
    rules = _rules(soup)
    left = _MATCHES_MAX
    for parent in parents.values():
        row, left = _display(parent, rules, left)
        children = [child for child in parent.children if not isinstance(child, PreformattedString)]
        if left < 0:
            return
        if row != "row" and row != "spaced" and not rules and not any(isinstance(child, Tag) and child.get("style") for child in children):
            continue
        glued = [(one, other) for one, other in zip(children, children[1:], strict=False) if _touch(one, other)]
        if not glued or _is_no_running_text(parent):
            continue
        if row in ("row", "spaced"):
            apart = [(one, other) for one, other in glued if row == "spaced" or _are_two_boxes(one, other)]
        else:
            blocks: set[int] = set()
            for child in {id(child): child for pair in glued for child in pair if isinstance(child, Tag)}.values():
                display, left = _display(child, rules, left)
                if display == "block":
                    blocks.add(id(child))
            apart = [(one, other) for one, other in glued if id(one) in blocks or id(other) in blocks]
        if row != "spaced" and _is_spelled_out(children):
            continue
        for one, other in apart:
            if not _closes_what_is_before(other):
                one.insert_after(NavigableString(" "))


def _is_glued(tag: Tag) -> bool:
    """Whether an inline element has another thing of the line right behind it or before it, without a space."""
    return tag.name not in _APART and (_touch(tag, _but_comments(tag.next_siblings)) or _touch(_but_comments(tag.previous_siblings), tag))


def _but_comments(siblings: Iterable[PageElement]) -> PageElement | None:
    return next((node for node in siblings if not isinstance(node, PreformattedString)), None)


def _touch(one: object, other: object) -> bool:
    for node, edge in ((one, -1), (other, 0)):
        if isinstance(node, Tag):
            if node.name in _APART:
                return False
        elif not isinstance(node, NavigableString) or not node or node[edge].isspace():
            return False
    return isinstance(one, Tag) or isinstance(other, Tag)


def _are_two_boxes(one: object, other: object) -> bool:
    return isinstance(one, Tag) and isinstance(other, Tag) and one.name not in _SCRIPTS and other.name not in _SCRIPTS


def _closes_what_is_before(node: object) -> bool:
    """Whether what follows begins with a mark that is written without a space: a comma, a closing bracket."""
    text = str(node) if not isinstance(node, Tag) else next((text for text in node.strings if text.strip()), "")
    return text.lstrip()[:1] in _CLOSING and bool(text)


def _is_spelled_out(children: list) -> bool:
    """Whether a word is written one letter to an element, as for one that moves."""
    texts = [child.get_text(strip=True) for child in children[:40] if isinstance(child, Tag)]
    return len(texts) > 2 and all(len(text) < 2 for text in texts)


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
    """`row`, `spaced` or `block`: what a block of declarations makes of an element, by its last `display`."""
    last = None
    for last in _DISPLAY.finditer(style):
        pass
    inline, value = last.group(1, 2) if last is not None else ("", "")
    if value.lower() not in ("flex", "grid"):
        return "block" if value.lower() == "block" and (not inline or _WITH_ROOM.search(style)) else None
    return "spaced" if _SPACED.search(style) else "row"


def _rules(soup: BeautifulSoup) -> dict[str, list[tuple[list[_Compound], str]]]:
    """The rules that make rows and blocks, by a class (`.a`), an id (`#a`) or the name of the element they end at."""
    sheets = [style.get_text() for style in soup.find_all("style")]
    if sum(map(len, sheets)) > _CSS_CHARS_MAX:
        return {}
    found: dict[str, list[tuple[list[_Compound], str]]] = {}
    left = _SELECTORS_MAX
    for css in sheets:
        if _DISPLAY.search(css) is None:
            continue
        for block in (_COMMENT.sub(" ", css) if "/*" in css else css).split("}"):
            head, brace, body = block.rpartition("{")
            what = _what(body) if brace else None
            if what is None:
                continue
            for selector in head.rpartition("{")[2].rpartition(";")[2].split(","):
                left -= 1
                if left < 0:
                    return {}
                selector = selector.strip()
                if not selector or _SELECTOR.fullmatch(selector) is None:
                    continue
                compounds = [_compound(part) for part in re.split(r"[\s>]+", selector) if part]
                name, classes, ident = compounds[-1]
                found.setdefault(f"#{ident}" if ident else f".{min(classes)}" if classes else name, []).append((compounds, what))
    return found


def _compound(text: str) -> _Compound:
    names = _NAME.findall(text)
    return (next((name.lower() for kind, name in names if not kind), ""), frozenset(name for kind, name in names if kind == "."),
            next((name for kind, name in names if kind == "#"), ""))


def _display(tag: Tag, rules: dict[str, list[tuple[list[_Compound], str]]], left: int) -> tuple[str | None, int]:
    """(what the style makes of an element, how many more times an element may be held against a rule)."""
    style = (tag.attrs or {}).get("style")
    what = _what(str(style)) if style else None
    if what is not None or not rules:
        return what, left
    keys = [tag.name, f"#{(tag.attrs or {}).get('id')}", *(f".{name}" for name in _classes(tag))]
    for key in keys:
        for compounds, made in rules.get(key, ()):
            left -= 1
            if left < 0:
                return None, left
            if what != "spaced" and _asks_for(tag, compounds):
                what = made if what is None or made == "spaced" else what
    return what, left


def _asks_for(tag: Tag, compounds: list[_Compound]) -> bool:
    if not _is(tag, compounds[-1]):
        return False
    wanted = len(compounds) - 2
    node = tag.parent
    for _ in range(_ANCESTORS_MAX):
        if wanted < 0 or node is None:
            break
        if _is(node, compounds[wanted]):
            wanted -= 1
        node = node.parent
    return wanted < 0


def _is(tag: Tag, compound: _Compound) -> bool:
    name, classes, ident = compound
    return (not name or name == tag.name) and (not ident or (tag.attrs or {}).get("id") == ident) and (not classes or classes <= set(_classes(tag)))
