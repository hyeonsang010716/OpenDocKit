"""The rules of the `<style>` elements of a page that hide elements: `.hidden { display: none }`.

A page hides most of what it hides with a class, not with an inline style: the link farm of a hacked page, the trap field
of a form, the cookie notice, the dialog of the privacy statement, the notice for old browsers. Read without the rules,
all of it was body text. Only what is sure is taken: a rule whose selector is one element by its class or id (`.a`,
`div.a.b`, `#c`), at the top of a style sheet of the screen, that sets `display: none` — and that no other rule of the
page could undo for that element (`_shown_again`). Such an element is given the inline `display:none` the rule gives it
in a browser, before anything else looks at what is hidden: a folded answer is then kept as one hidden inline is, and an
element is removed as one hidden inline is (`_html_dom._drop_hidden`).

Wherever the reading is not sure it errs towards keeping: a rule that may not hold hides nothing and what it shows counts
as shown. Every step is linear in the page and the sheets, and past the limits below no rule hides anything
(docs/decisions/html.md, the row on the rules of a `<style>` element).
"""

import html
import re
from typing import Any

from bs4 import BeautifulSoup, Tag
from bs4.element import CData, NavigableString

from opendockit._compat import sum
from opendockit.extractors._html_base import (
    _COMPUTED_VALUE,
    _DROP_TAGS,
    _IMPORTANT,
    _KNOWN_VALUES,
    _is_main_content,
    _style_properties,
)
from opendockit.extractors._html_dom import _hidden_by_style


# What is read of the style elements of a page: so many elements, so much text, so many rules, and of the rules that set
# `display` so many selectors and so much text of selectors. Past any of them no rule hides anything: the page is read as
# it was before rules were. Each is several times the most among 2,300 pages of the web (212 elements, 1.0 MB, 8,488
# rules, 1,163 selectors, 78,710 characters)
# (Pinned by: test_html_style_rules.py::TestLimits).
_STYLES_MAX = 2_000
_CSS_CHARS_MAX = 2_000_000
_RULES_MAX = 50_000
_DISPLAY_SELECTORS_MAX = 10_000
_DISPLAY_SELECTOR_CHARS_MAX = 400_000
# Names and values of a style sheet are read whatever their case
_ALL = re.compile(r"\ball\s*(?::|/\*)", re.IGNORECASE)
_NONE = re.compile("none", re.IGNORECASE)
_DISPLAY = re.compile("display", re.IGNORECASE)
# A comment, a string or an escape of a style sheet, each read whole and from the left, so that what stands in one is not
# read as another (`content: "/*"`, `\"`). Each is written so that it matches at once however it ends: a string by its
# quote, the end of its line or the end of the sheet; its repeats give nothing back, so a string of a million escapes
# costs no memory.
_COMMENT_OR_STRING = re.compile(
    r"""/\*[\s\S]*?(?:\*/|\Z)|"(?:[^"\\\n\r\f]++|\\[\s\S])*+"?|'(?:[^'\\\n\r\f]++|\\[\s\S])*+'?"""
    r"""|[uU][rR][lL]\((?<![^ \t\n\r\f:,(;{}]....)(?![ \t\n\r\f]*+["'])(?:[^)\\]++|\\[\s\S])*+\)?|\\[\s\S]""")
# Where a comment stood: it parts two names as white space does not (`.a/**/b` is no selector), so it is kept apart
_COMMENT = "\ue880"
_EDGE = " \t\n\r\f\ue880"
_NAMESPACE = re.compile(r"@namespace|@[-\w]*\\", re.IGNORECASE)  # or an at-rule with an escaped name
# A whole block with no block, escape or open bracket in it — nearly every rule of a real sheet — is one of them: read
# mark by mark, the sheets of a page took twice as long. Its repeats give nothing back.
_SHAPE = re.compile(r"\\[\s\S]|\{(?:[^{}()\[\]\\]++|\([^{}()\[\]\\]*+\))*+\}|[{};()\[\]]")
_LIST_MARK = re.compile(r"\\[\s\S]|[,;()\[\]]")
# One element by its name, classes and id, and nothing else: `div.a.b`, `.a`, `p#c`
_IDENT = r"-?[_a-zA-Z\u0080-\U0010ffff][-_a-zA-Z0-9\u0080-\U0010ffff]*"
_ONE_ELEMENT = re.compile(rf"([a-zA-Z][a-zA-Z0-9]*)?((?:[.#]{_IDENT})+)$")
_NAME = re.compile(rf"([.#])({_IDENT})")
# A selector every browser reads: names, classes, ids, plain attribute tests and the pseudo-classes and pseudo-elements
# all of them know, joined by combinators. A rule with any other selector in its list hides nothing: a browser that
# cannot read one selector drops the whole rule, and what it can read is not told apart here (`:nonsense`, `.1b`, `.b >`).
_WS = " \t\n\r\f"
_SIMPLE = (rf"(?:\*|[a-zA-Z][a-zA-Z0-9-]*+)?(?:[.#]{_IDENT}|\[[a-zA-Z_][\w-]*+(?:[~|^$*]?=(?:\"\"|{_IDENT}))?\]"
           r"|:(?:hover|focus|active|visited|link|first-child|last-child|only-child|first-of-type|last-of-type"
           r"|checked|disabled|enabled|empty|target|root)(?![-\w(]))*+")
_READ_BY_ALL = re.compile(rf"(?=[^{_WS}>+~]){_SIMPLE}(?:(?:[{_WS}]*+[>+~][{_WS}]*+|[{_WS}]++)(?=[^{_WS}>+~]){_SIMPLE})*+\Z")
_ELEMENT_NAME = re.compile(r"[a-zA-Z][a-zA-Z0-9]*")
_COMBINATORS = frozenset(" \t\n\r\f>+~")
# A part of a selector that is not a name, a class or an id: `[…]` (one never closed takes the rest) or `:pseudo`
_OTHER_PART = re.compile(r"\[[^\]]*(?:\]|$)|::?[-\w]*")
# `\:` and `\3A ` in a name of a selector: the character it stands for (`.md\:block` is the class `md:block`)
_ESCAPE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})[ \t\n\r\f]?|(.))", re.DOTALL)
# Where an escaped ASCII character of a name is kept while its selector is taken apart, so that it is not read as a mark
# of the selector: the private-use characters from this one on
_ESCAPED_BASE = 0xE800
# A page that writes one of those characters itself is not read for its rules
_KEPT_APART = re.compile("[\ue800-\ue880]")
# The name and the value of a declaration; only the white space of a style sheet is white space (U+3000 is a name)
_DECLARATION = re.compile(r"[ \t\n\r\f]*([-a-zA-Z0-9_]+)[ \t\n\r\f]*:(.*)", re.DOTALL)
_CSS_WORDS = re.compile(r"[^ \t\n\r\f]+")
_STYLE_TYPES = {"", "text/css"}
# A class name longer than this is not asked what it says (`_SHOWN_BY_CLASS`)
_CLASS_NAME_MAX = 200
_MEDIA_OF_A_SCREEN = {"", "all", "screen"}
_PAGE_ROOTS = {"html", "body", "head"}
# The elements that hold the main content of a page, with those of a `role` that says so (`_is_main_content`)
_CONTENT_NAMES = {"h1", "main", "article"}
# Elements whose text is not written (`_DROP_TAGS`) or may not be (a side menu), for measuring how much text a page has
_UNWRITTEN = frozenset(_DROP_TAGS) | {"aside", "select", "option", "optgroup"}
_UNKNOWN: Any = object()
# Characters that are not seen: a page of them has no text
_NO_TEXT = re.compile("[\u0000-\u001f\u007f-\u009f\ue000-\uf8ff\ufff9-\ufffb\U000e0000-\U000e007f"
                      "\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f"
                      "\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0]+")
# How deep blocks are read inside one another, and how many times an element is held against a rule or a class on one
# page. Past either nothing is hidden by a rule: the page is read as it was before rules were
# (Pinned by: test_html_style_rules.py::TestLimits).
_NESTING_MAX = 5
_MATCHES_MAX = 2_000_000
# A class beside the one that hides which says the element is shown after all, by a rule this page may keep in a style
# sheet of its own file, which is not read: `d-none d-md-block`, `hidden md:flex`, `hidden md:table-cell`, `md:!block`,
# `veil reveal-md-inline`, `hide show-for-large`, `uk-hidden uk-visible@m`. A value of `display` counts as the last part
# of a name with parts before it (`grid_6` is a column); the other words stand alone between the marks that join the
# parts of a name.
_SHOWN_BY_CLASS = re.compile(
    r"[-_:@!](?:inline-)?(?:block|flex|grid|contents|list-item|flow-root|inline"
    r"|table(?:-(?:cell|row|caption|column|row-group|header-group|footer-group|column-group))?)$"
    r"|(?:^|[-_:@!])(?:show|shown|visible|reveal)(?:[-_:@]|$)", re.IGNORECASE)
# A class a script takes off when the page has loaded (`ng-cloak`, `v-cloak`, `x-cloak`): what it hides is on the page
_CLOAK = re.compile(r"(?:^|[-_])cloak$", re.IGNORECASE)

# What a selector asks of the element it ends at (name, classes, id) and whether its rule is `!important`. A rule that
# shows is kept only when it could win over a rule that hides by a class or an id: when it is `!important`, or when it
# names a class, an id, an attribute or a pseudo-class anywhere (`_display_rules`).
_Asked = tuple[str, frozenset[str], str]
_Rule = tuple[_Asked, bool]


def hide_by_style_rules(soup: BeautifulSoup) -> None:  # noqa: C901
    """Give each element a rule of a `<style>` element hides (module docstring) the inline `display:none` of that rule.

    Not hidden: html, body and head; an element whose inline style sets `display` itself (it wins over a rule); an
    element that holds the main content (main, article or the h1) or as much text as the page has outside the elements
    its rules name — a page whose body waits for a script to show it, and read without it nothing was left; an element one of whose other classes
    says it is shown (`_SHOWN_BY_CLASS`) or is taken off by a script (`_CLOAK`). What stands inside a hidden element goes
    with it and is not looked at.
    (Pinned by: test_html_style_rules.py)"""
    # One walk of the page for its style elements and for the elements a rule could name: a search for each cost as much
    # again
    styles: list[Tag] = []
    named: list[Tag] = []
    content: list[Tag] = []
    for tag in soup.descendants:
        attrs = getattr(tag, "attrs", None)
        if attrs is None:
            continue
        name = tag.name
        if name == "style":
            styles.append(tag)
            continue
        if name in _CONTENT_NAMES or (attrs and "role" in attrs and _is_main_content(tag)):
            content.append(tag)
        if attrs and ("class" in attrs or "id" in attrs) and name not in _PAGE_ROOTS:
            named.append(tag)
    if not styles or len(styles) > _STYLES_MAX:
        return
    sheets = [sheet for sheet in map(_sheet, styles) if sheet is not None]
    # `@namespace` changes which elements a selector means: not read
    if any(_KEPT_APART.search(css) or _NAMESPACE.search(css) for css, _ in sheets):
        return
    if sum(len(css) for css, _ in sheets) > _CSS_CHARS_MAX or not any(_NONE.search(css) for css, hides in sheets if hides):
        return
    rules = _display_rules(sheets)
    if rules is None or not rules[0]:
        return
    hiding, showing = rules
    by_class: dict[str, list[_Rule]] = {}
    by_id: dict[str, list[_Rule]] = {}
    for rule in hiding:
        _, names, ident = rule[0]
        if ident:
            by_id.setdefault(ident, []).append(rule)
        else:
            by_class.setdefault(min(names), []).append(rule)
    left = _MATCHES_MAX
    found: list[tuple[Tag, frozenset[str], frozenset[str]]] = []
    for tag in named:
        attrs = tag.attrs
        own = attrs.get("class")
        ident = attrs.get("id")
        if own and not isinstance(own, list):
            own = str(own).split()
        candidates: list[_Rule] = []
        if ident and ident in by_id:
            candidates += by_id[ident]
        if own:
            left -= len(own)
            for name in own:
                if name in by_class:
                    candidates += by_class[name]
        if not candidates:
            continue
        names = frozenset(own or ())
        left -= len(candidates) + len(showing)
        if left < 0:
            return
        hides = [rule for rule in candidates if _matches(tag, names, rule[0])]
        if hides and not _shown_again(tag, names, any(important for _, important in hides), showing):
            found.append((tag, names, frozenset().union(*(rule[0][1] for rule in hides))))
    if not found:
        return
    sizes, holders, outside = _measured(soup, {id(tag) for tag, _, _ in found}, content)
    hidden: set[int] = set()
    inside: dict[int, bool] = {}
    for tag, names, hiding_names in found:
        if _inside(tag, hidden, inside):
            continue
        style = str(tag.get("style", ""))
        if style:
            properties = _style_properties(style)
            if "display" in properties or _ALL.search(style) is not None or "\\" in style:
                continue
        if any(len(name) <= _CLASS_NAME_MAX and (_CLOAK.search(name) or (_SHOWN_BY_CLASS.search(name) and name not in hiding_names))
               for name in names):
            continue
        # As much text as the page has outside every element a rule names: the page waits for a script to show it
        if sizes.get(id(tag), 0) >= outside or id(tag) in holders or _is_main_content(tag):
            continue
        hidden.add(id(tag))
        tag["style"] = f"{style};display:none" if style.strip(_WS) else "display:none"


def _sheet(style: Tag) -> tuple[str, bool] | None:
    """(the text of a style element, whether its rules may hide), or None for one that is no style sheet. The rules of a
    sheet for another medium (`media="print"`) or for a page without scripts (inside `<noscript>`) do not hold on a screen:
    they hide nothing, and what they show counts as shown, as a rule inside `@media` does."""
    if str(style.get("type") or "").lower() not in _STYLE_TYPES:
        return None
    # a style element with a title may be an alternate sheet that is not in force
    hides = str(style.get("media") or "").strip(_WS).lower() in _MEDIA_OF_A_SCREEN and not style.get("title")
    foreign = False
    for parent in style.parents:
        if parent.name == "template" or parent.name == "math":
            return None
        if parent.name == "svg":
            # a sheet of the page all the same, read as XML: its character references stand for their characters
            hides, foreign = False, True
        if parent.name == "noscript":
            hides = False
    return html.unescape(style.get_text()) if foreign else style.get_text(), hides


def _inside(tag: Tag, hidden: set[int], inside: dict[int, bool]) -> bool:
    """Whether `tag` stands inside an element of `hidden`. What is found on the way up is kept in `inside` for the elements
    passed, so that a page is climbed once however deep it is."""
    path: list[int] = []
    answer = False
    node = tag.parent
    while node is not None:
        key = id(node)
        known = inside.get(key)
        if known is not None:
            answer = known
            break
        if key in hidden:
            answer = True
            break
        path.append(key)
        node = node.parent
    for key in path:
        inside[key] = answer
    return answer


def _measured(soup: BeautifulSoup, found: set[int], content: list[Tag]) -> tuple[dict[int, int], set[int], int]:
    """(the characters of text under each element of `found`, those of them that hold one of `content` — the main, article
    and h1 elements of the page —, the characters of text of the body outside every element of `found`). Text that is
    never written — inside a script, a `<noscript>`, a menu (`_UNWRITTEN`), an element hidden by its own attributes
    (`_html_dom._hidden_by_style`) — is
    not text of the page. One pass over the strings of the page and one climb from each: measuring every element by itself
    read a page of elements one inside another once for each of them."""
    # id of an element → the nearest element of `found` it stands in (itself included), or None; False under what is not written
    nearest: dict[int, Tag | None | bool] = {}

    def holder(node: Tag | None) -> Tag | None | bool:
        # Up to an element whose answer is known, then down again: each element on the way is answered once, and a page
        # of elements one inside another is climbed without a call for each
        path: list[Tag] = []
        answer: Tag | None | bool = None
        while node is not None:
            known = nearest.get(id(node), _UNKNOWN)
            if known is not _UNKNOWN:
                answer = known
                break
            path.append(node)
            node = node.parent
        for passed in reversed(path):
            if answer is not False:
                if passed.name in _UNWRITTEN or _hidden_by_style(passed):
                    answer = False
                elif id(passed) in found:
                    answer = passed
            nearest[id(passed)] = answer
        return answer

    own: dict[int, int] = {}
    tags: dict[int, Tag] = {}
    outside = 0
    for body in soup.find_all("body"):
        for string in body.descendants:
            if type(string) is not NavigableString and type(string) is not CData:
                continue
            joined = "".join(string.split())
            length = len(_NO_TEXT.sub("", joined)) if _NO_TEXT.search(joined) else len(joined)
            if not length:
                continue
            above = holder(string.parent)
            if above is None:
                outside += length
            elif above is not False:
                own[id(above)] = own.get(id(above), 0) + length
                tags[id(above)] = above
    holders: set[int] = set()
    for element in content:
        above = holder(element.parent)
        while isinstance(above, Tag) and id(above) not in holders:
            holders.add(id(above))
            above = holder(above.parent)
    # The text of an element is its own and that of the found elements inside it: handed up from the innermost
    parents: dict[int, int] = {}
    pending = list(tags.values())
    order: list[int] = []
    while pending:
        tag = pending.pop()
        if id(tag) in parents:
            continue
        above = holder(tag.parent)
        parents[id(tag)] = id(above) if isinstance(above, Tag) else 0
        order.append(id(tag))
        if isinstance(above, Tag):
            pending.append(above)
            tags[id(above)] = above
    depth: dict[int, int] = {0: 0}

    def level(key: int) -> int:
        path = []
        while key not in depth:
            path.append(key)
            key = parents[key]
        base = depth[key]
        for step, passed in enumerate(reversed(path), 1):
            depth[passed] = base + step
        return depth[path[0]] if path else base

    sizes = dict(own)
    for key in sorted(order, key=level, reverse=True):
        above = parents[key]
        if above:
            sizes[above] = sizes.get(above, 0) + sizes.get(key, 0)
    return sizes, holders, outside


def _display_of(body: str) -> tuple[str, bool] | None:
    """(the value of `display` a block of declarations sets, whether by an `!important` declaration), as a browser reads
    it: the last valid declaration wins unless an earlier one is `!important` and it is not; an invalid one is dropped,
    `!important` or not. `none` is taken only as the whole value (`none \\9` and `none !ie` are dropped); any other value
    that could be valid counts as one that shows. A block that sets `all` sets `display` too: to something that is not
    `none`."""
    found: tuple[str, bool] | None = None
    for declaration in _split(body, ";"):
        if "\\" in declaration:
            # an escape in the name of the property is read (`d\\69splay`); one in a value makes it another value
            name, colon, value = declaration.partition(":")
            # `none \\9` is no `none`; any other escaped value may be one that shows
            if "\\" in value:
                if value.lstrip(_WS).lower().startswith("none"):
                    value = "none \\"
                else:
                    value = "block !important" if "!" in value else "block"  # `!\\69mportant` is `!important`
            declaration = _ESCAPE.sub(_escaped_name_character, name) + colon + value
        match = _DECLARATION.match(declaration)
        if match is None:
            continue
        name = match.group(1).lower()
        if name != "display" and name != "all":
            continue
        value = match.group(2)
        marked = _IMPORTANT.search(value)
        if marked is not None:
            value = value[:marked.start()]
        elif found is not None and found[1]:
            continue
        words = _CSS_WORDS.findall(value)
        word = words[0].lower() if words else ""
        if name == "all" or "(" in value:
            word = "revert"  # `var(…)` may be anything, and beside `none` it is nothing: the value falls back to one that shows
        elif word == "none":
            if len(words) != 1:
                continue
        elif "!" in value or (word not in _KNOWN_VALUES["display"] and not _COMPUTED_VALUE.match(word)):
            continue
        found = (word, marked is not None)
    return found


def _escaped_name_character(match: re.Match[str]) -> str:
    character = _escaped_character(match)
    return character if character.isalnum() or character in "-_" else "\ufffd"


def _escaped_character(match: re.Match[str]) -> str:
    code = int(match.group(1), 16) if match.group(1) else ord(match.group(2))
    return chr(code) if 0 < code <= 0x10FFFF and not 0xD800 <= code <= 0xDFFF else "\ufffd"


def _display_rules(sheets: list[tuple[str, bool]]) -> tuple[list[_Rule], list[_Rule]] | None:
    """(the rules that hide one element by its class or id at the top of a style sheet that may hide, the rules anywhere
    that could show an element such a rule hides), each as `_Rule`, one for each thing asked of an element.
    None when the style sheets are past what is read (`_RULES_MAX`, `_DISPLAY_SELECTORS_MAX`,
    `_DISPLAY_SELECTOR_CHARS_MAX`, `_NESTING_MAX`).

    Rules are not weighed against one another. A rule that sets `display` to something else is taken to win over one
    that hides whenever it could: when it is `!important`, or when it is not and neither is the hiding rule and it names a
    class, an id, an attribute or a pseudo-class anywhere, or is nested in a rule. Only a rule of element names alone
    cannot: it weighs less than any class or id. Weighing them as a browser does was tried and went wrong three times
    over (`:not(#id)`, rules nested two deep, `@media` in a nested rule), each time removing an element a browser shows."""
    hiding: dict[_Asked, bool] = {}
    showing: dict[_Asked, bool] = {}
    base = 0
    selectors_left, chars_left = _DISPLAY_SELECTORS_MAX, _DISPLAY_SELECTOR_CHARS_MAX
    for css, hides in sheets:
        if _DISPLAY.search(css) is None and _ALL.search(css) is None and "\\" not in css:
            continue  # a sheet that sets neither hides nor shows
        rules, opened = _rules(css, _RULES_MAX - base)
        if rules is None:
            return None
        base += opened
        for _, prelude, body, sure, around in rules:
            display = _display_of(body)
            if display is None:
                continue
            value, important = display
            selectors = _split(prelude, ",")
            selectors_left -= len(selectors)
            chars_left -= len(prelude)
            if selectors_left < 0 or chars_left < 0:
                return None
            selectors = [_unescaped(selector.strip(_EDGE)) for selector in selectors]
            if value == "none":
                # A browser drops the whole rule for one selector it cannot read
                if hides and sure and all(_READ_BY_ALL.match(selector) and _COMMENT not in selector for selector in selectors):
                    for selector in selectors:
                        match = _ONE_ELEMENT.match(selector)
                        if match is not None and match.group(2).count("#") < 2:  # two ids are no element (`#a#b`)
                            asked = _asked(match.group(1) or "", match.group(2))
                            hiding[asked] = hiding.get(asked, False) or important
                continue
            for selector in selectors:
                selector = selector.replace(_COMMENT, " ")
                if not selector:
                    continue
                plain, others = _plain(selector)
                if not (important or around or others or _NAME.search(plain) is not None):
                    continue  # element names alone
                last = _last_element(plain)
                name = _ELEMENT_NAME.match(last)
                asked = _asked(name.group() if name else "", last)
                showing[asked] = showing.get(asked, False) or important
    return list(hiding.items()), list(showing.items())


def _unescaped(selector: str) -> str:
    """A selector with each escape of a name as the character it stands for, an ASCII one kept apart (`_ESCAPED_BASE`) so
    that it is not read as a mark of the selector; `_asked` puts it back."""
    if "\\" not in selector:
        return selector

    def character(match: re.Match[str]) -> str:
        if match.group(2) and match.group(2) in "\n\r\f":
            return "\\"  # no escape: the selector is not one
        escaped = _escaped_character(match)
        if _KEPT_APART.match(escaped):
            return "\\"  # it would be taken for a character kept apart here
        return chr(_ESCAPED_BASE + ord(escaped)) if ord(escaped) < 0x80 else escaped

    return _ESCAPE.sub(character, selector)


def _plain(selector: str) -> tuple[str, int]:
    """(a selector without its `[…]`, `:pseudo` and `:pseudo(…)` parts, how many of them it had). One pass: a part that is
    never closed takes the rest."""
    if "[" not in selector and ":" not in selector:
        return selector, 0
    pieces: list[str] = []
    others = 0
    at = 0
    size = len(selector)
    while True:
        part = _OTHER_PART.search(selector, at)
        if part is None:
            pieces.append(selector[at:])
            break
        pieces.append(selector[at:part.start()])
        others += 1
        at = part.end()
        if selector.startswith("(", at) and selector[part.start()] == ":":
            depth = 0
            while at < size:
                character = selector[at]
                at += 1
                if character == "(":
                    depth += 1
                elif character == ")":
                    depth -= 1
                    if not depth:
                        break
    return "".join(pieces), others


def _last_element(plain: str) -> str:
    """What a selector asks of the element it ends at: what follows its last combinator."""
    for position in range(len(plain) - 1, -1, -1):
        if plain[position] in _COMBINATORS:
            return plain[position + 1:]
    return plain


def _asked(name: str, compound: str) -> tuple[str, frozenset[str], str]:
    names = [(kind, _put_back(value)) for kind, value in _NAME.findall(compound)]
    return (name.lower(), frozenset(value for kind, value in names if kind == "."),
            next((value for kind, value in names if kind == "#"), ""))


def _put_back(name: str) -> str:
    if all(not _ESCAPED_BASE <= ord(character) < _ESCAPED_BASE + 0x80 for character in name):
        return name
    return "".join(chr(ord(character) - _ESCAPED_BASE) if _ESCAPED_BASE <= ord(character) < _ESCAPED_BASE + 0x80 else character
                   for character in name)


def _split(text: str, mark: str) -> list[str]:
    """`text` split at each `mark` (a comma, a semicolon) that stands in no bracket and is not escaped."""
    if "(" not in text and "[" not in text and "\\" not in text:
        return text.split(mark)
    pieces: list[str] = []
    start = depth = 0
    for found in _LIST_MARK.finditer(text):
        character = found.group()
        if character == mark:
            if not depth:
                pieces.append(text[start:found.start()])
                start = found.end()
        elif character in "([":
            depth += 1
        elif character in ")]":
            depth = max(depth - 1, 0)
    pieces.append(text[start:])
    return pieces


def _rules(css: str, rules_left: int) -> tuple[list[tuple[int, str, str, bool, str]] | None, int]:  # noqa: C901
    """((its place among the rules of the sheet, the selectors, the declarations, whether the rule is sure to hold as
    written, the selectors of the rule it is nested in) for each rule of a style sheet that may set `display`, in the
    order they open; how many rules the sheet holds). One pass over the sheet, its comments taken out and its strings emptied first.

    A rule inside another block — `@media`, `@supports`, a rule nested in a rule — is not sure to hold; the declarations a
    conditional block holds for the rule around it are that rule's, not sure either. Nor is any rule after something a
    browser would not read as written: a bracket that is not closed or was never opened, a `}` too many, a `;` that ends
    no statement, a string that is not closed. No rules (None) when blocks stand deeper inside one another than
    is read (`_NESTING_MAX`) or the sheet holds more than `rules_left` rules."""
    broken = False

    def cleaned(match: re.Match[str]) -> str:
        nonlocal broken
        text = match.group()
        first = text[0]
        if first == "/":
            return _COMMENT
        if first == "\\":
            return text
        if first in "uU":
            if text[-1] != ")":
                broken = True
            return "url()"
        if len(text) < 2 or text[-1] != first or (len(text) > 2 and text[-2] == "\\" and not _closes(text)):
            broken = True
        return '""'

    if "/*" in css or '"' in css or "'" in css or "(" in css:
        css = _COMMENT_OR_STRING.sub(cleaned, css)
    hides = not broken
    # Open blocks: [selectors, declarations before the blocks inside it, sure, place in the order, where what is left of
    # its own declarations starts]
    stack: list[list] = []
    done: list[tuple[int, str, str, bool, str]] = []
    opened = 0
    start = depth = 0
    for mark in _SHAPE.finditer(css):
        character = css[mark.start()]
        if character == "{" and mark.end() - mark.start() > 1:
            # a block read whole: opened and closed at once
            if depth:
                depth, hides = 0, False
            opened += 1
            if len(stack) >= _NESTING_MAX or opened > rules_left:
                return None, opened
            if stack:
                stack[-1][1].append(css[stack[-1][4]:start])
            stack.append([css[start:mark.start()].strip(_EDGE), [css[mark.start() + 1:mark.end() - 1]], hides and not stack, opened, 0])
            start = mark.end()
            _close(stack, done, hides)
            if stack:
                stack[-1][4] = start
        elif character == ";":
            if not depth:
                if not stack and not css[start:mark.start()].lstrip(_EDGE).startswith("@"):
                    hides = False
                start = mark.end()
        elif character == "(" or character == "[":
            depth += 1
        elif character == ")" or character == "]":
            depth -= 1
            if depth < 0:
                depth, hides = 0, False
        elif character == "{":
            if depth:
                depth, hides = 0, False
            opened += 1
            if len(stack) >= _NESTING_MAX or opened > rules_left:
                return None, opened
            if stack:
                # what the block around it declared so far ends where the selectors of this one start
                stack[-1][1].append(css[stack[-1][4]:start])
            stack.append([css[start:mark.start()].strip(_EDGE), [], hides and not stack, opened, mark.end()])
            start = mark.end()
        elif character == "}":
            if depth:
                depth, hides = 0, False
            start = mark.end()
            if not stack:
                hides = False
                continue
            stack[-1][1].append(css[stack[-1][4]:mark.start()])
            _close(stack, done, hides)
            if stack:
                stack[-1][4] = start
    if stack:
        stack[-1][1].append(css[stack[-1][4]:])
        while stack:
            _close(stack, done, hides)
    done.sort()
    return done, opened


def _closes(text: str) -> bool:
    """Whether the last quote of a string ends it: it does unless an odd number of backslashes stand before it."""
    backslashes = len(text) - 1 - len(text[:-1].rstrip("\\"))
    return backslashes % 2 == 0


def _close(stack: list[list], done: list[tuple[int, str, str, bool, str]], hides: bool) -> None:
    prelude, pieces, sure, place, _ = stack.pop()
    body = ";".join(pieces)
    if _COMMENT in body:
        body = body.replace(_COMMENT, " ")
    if len(pieces) == 1:
        if "isplay" not in body and "\\" not in body and _DISPLAY.search(body) is None and _ALL.search(body) is None:
            return  # nearly every rule: it neither hides nor shows
    around = next((outer[0] for outer in reversed(stack) if not outer[0].startswith("@")), "") if stack else ""
    if not prelude.startswith("@"):
        done.append((place, prelude, body, sure and hides, around))
    elif around and body.strip(_WS):
        # The declarations of `@media` standing in a rule are the declarations of that rule, when the block holds
        done.append((place, around, body, False, ""))


def _matches(tag: Tag, names: frozenset[str], asked: tuple[str, frozenset[str], str]) -> bool:
    name, classes, ident = asked
    if name and name != tag.name:
        return False
    if ident and tag.attrs.get("id") != ident:
        return False
    return classes <= names


def _shown_again(tag: Tag, names: frozenset[str], hidden_importantly: bool, showing: list[_Rule]) -> bool:
    """Whether a rule that could show `tag` again (`_display_rules`) ends at an element like it: what stands before its
    last element — `.js .panel`, `.tabs.open > .pane` — is taken to hold, and so is its `@media`. A rule that is not
    `!important` does not show what is hidden by one that is."""
    return any((important or not hidden_importantly) and _matches(tag, names, asked) for asked, important in showing)
