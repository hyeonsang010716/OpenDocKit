"""Structure metrics for a converted document against a reference Markdown: reading order, tables, headings.

The three metrics are the ones the public PDF benchmark `opendataloader-bench` (Apache-2.0) defines, written here from
their definitions with the standard library, lxml and BeautifulSoup only, so that a score computed here can be set
beside the scores that benchmark publishes for other converters (`tests/test_evals_metrics.py` pins the definitions;
`evals/README.md` says how closely the published scores are reproduced).

- NID, reading order: `2 * LCS / (len(reference) + len(result))` over the characters of the whole text, tables written
  as HTML. NID-S is the same with the tables taken out.
- TEDS, tables: one minus the tree edit distance between the tables of each text, all under one root, over the larger
  number of elements. A cell renamed costs the edit distance of its text over the longer text. TEDS-S ignores the cell text.
- MHS, headings: one minus the tree edit distance between the two outlines — the headings in order, each holding the
  text under it as one node — over the larger number of nodes. MHS-S ignores the text.

One more is OpenDocKit's own and stays out of `overall`, which is the benchmark's:

- Words: `2 * shared / (words of the reference + words of the result)`, the words being the runs of letters and digits
  of each text and `shared` those the two have in common, each as often as both have it. NID compares characters and
  hardly sees a space: a word a line break cut in two ('산림 청과' for '산림청과') costs it one character in thousands,
  and costs this metric two wrong words and a missing one.

- Paragraphs (`paras`): of the paragraphs of the reference whose text the result holds, the share that begin where a
  block of the result begins and end where one ends, with no boundary in between. A block is what a blank line, a
  heading, a table or a list item sets apart. None of the three above sees a paragraph end: NID compares characters, and
  two paragraphs written as one cost it a line break. The mean of a card is over its paragraphs, not its documents
  (`paras_held` of each): a document of one paragraph would move a mean of documents by a hundredth.

A metric is `None` when the reference has nothing to measure it by (no text, no table, no heading, no paragraph of
`PARAGRAPH_LETTERS_MIN` letters that the result holds), and TEDS also when the tables are too large to compare
(`MAX_TABLE_ELEMENTS`).
"""

from bisect import bisect_right
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape, unescape
import re
import unicodedata

from bs4 import BeautifulSoup
from lxml import html as lxml_html


try:  # the same two lengths, some hundred times faster; without it the definitions below are used (a development dependency)
    from rapidfuzz.distance import LCSseq as _fast_lcs
    from rapidfuzz.distance import Levenshtein as _fast_edit
except ImportError:  # pragma: no cover - the fallback is what the tests of the definitions run
    _fast_lcs = _fast_edit = None


# Tables of more elements than this on either side are not measured: the tree edit distance compares every pair of them,
# and a sheet of 30,000 cells saved as a document took hours. No document of the benchmark comes near it.
MAX_TABLE_ELEMENTS = 4000
_SPACES = re.compile(r"\s+")
_HTML_TABLE = re.compile(r"<table[^>]*?>.*?</table>", re.IGNORECASE | re.DOTALL)
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BREAK = re.compile(r"<br\s*/?>")


@dataclass(frozen=True, slots=True)
class Scores:
    """The scores of one document. `overall` is the mean of the NID, TEDS and MHS that could be measured."""

    nid: float | None
    nid_s: float | None
    teds: float | None
    teds_s: float | None
    mhs: float | None
    mhs_s: float | None
    words: float | None = None
    paras: float | None = None
    # how many paragraphs of the reference the result holds, of how many asked about: the weight of `paras` in a mean
    paras_held: int = 0
    paras_asked: int = 0

    @property
    def overall(self) -> float | None:
        measured = [value for value in (self.nid, self.teds, self.mhs) if value is not None]
        return sum(measured) / len(measured) if measured else None

    def as_dict(self) -> dict[str, float | None]:
        return {"overall": self.overall, "nid": self.nid, "nid_s": self.nid_s, "teds": self.teds, "teds_s": self.teds_s,
                "mhs": self.mhs, "mhs_s": self.mhs_s, "words": self.words, "paras": self.paras,
                "paras_held": self.paras_held, "paras_asked": self.paras_asked}


def score(reference: str, result: str) -> Scores:
    """Score a converted `result` against the `reference` Markdown of the same document."""
    reference, result = tables_as_html(reference), tables_as_html(result)
    return Scores(*reading_order(reference, result), *tables(reference, result), *headings(reference, result),
                  words(reference, result), *paragraphs(reference, result))


# Sequences ----------------------------------------------------------------------------------------------------------

def _positions(text: str) -> dict[str, int]:
    """For each character of `text`, the positions it stands at as the bits of an integer."""
    masks: dict[str, int] = {}
    for index, character in enumerate(text):
        masks[character] = masks.get(character, 0) | (1 << index)
    return masks


def lcs_length(first: str, second: str, *, fast: bool = True) -> int:
    """The length of the longest common subsequence, a row of the table at a time in one integer (Hyyrö 2004)."""
    if not first or not second:
        return 0
    if fast and _fast_lcs is not None:
        return _fast_lcs.similarity(first, second)
    if len(first) > len(second):
        first, second = second, first
    masks, full = _positions(first), (1 << len(first)) - 1
    row = full
    for character in second:
        match = row & masks.get(character, 0)
        row = ((row + match) | (row - match)) & full
    return len(first) - row.bit_count()


def edit_distance(first: str, second: str, *, fast: bool = True) -> int:
    """The Levenshtein distance, a column of the table at a time in two integers (Myers 1999, as Hyyrö 2003 writes it)."""
    if first == second:
        return 0
    if not first or not second:
        return len(first) or len(second)
    if fast and _fast_edit is not None:
        return _fast_edit.distance(first, second)
    masks, full, last = _positions(first), (1 << len(first)) - 1, 1 << (len(first) - 1)
    up, down, distance = full, 0, len(first)
    for character in second:
        equal = masks.get(character, 0) | down
        diagonal = (((equal & up) + up) ^ up) | equal
        right = (down | ~(diagonal | up)) & full
        left = diagonal & up
        if right & last:
            distance += 1
        if left & last:
            distance -= 1
        right = ((right << 1) | 1) & full
        left = (left << 1) & full
        up = (left | ~(diagonal | right)) & full
        down = right & diagonal
    return distance


def _text_cost(first: str, second: str) -> float:
    """What it costs to turn one text into the other, from 0 (the same) to 1."""
    if first == second:
        return 0.0
    return edit_distance(first, second) / max(len(first), len(second), 1)


def _squeeze(text: str) -> str:
    return _SPACES.sub(" ", text).strip()


# Trees --------------------------------------------------------------------------------------------------------------

@dataclass(slots=True, eq=False)
class Node:
    """A node of an ordered tree: a table, a row, a cell; a document, a heading, the text under it."""

    tag: str
    text: str = ""
    spans: tuple[int, int] = (1, 1)
    children: list["Node"] = field(default_factory=list)

    def size(self) -> int:
        total, stack = 0, [self]
        while stack:
            node = stack.pop()
            total += 1
            stack.extend(node.children)
        return total


def _post_order(root: Node) -> tuple[list[Node], list[int], list[int]]:
    """The nodes in post-order, the leftmost leaf under each, and the key roots (Zhang and Shasha 1989)."""
    nodes: list[Node] = []
    leftmost: list[int] = []
    stack: list[tuple[Node, int, int]] = [(root, 0, -1)]  # node, next child, index of its leftmost leaf
    while stack:
        node, child, first = stack.pop()
        if child < len(node.children):
            stack.append((node, child + 1, first))
            stack.append((node.children[child], 0, -1))
            continue
        index = len(nodes)
        nodes.append(node)
        leftmost.append(first if first >= 0 else index)
        if stack:
            parent, next_child, parent_first = stack.pop()
            stack.append((parent, next_child, leftmost[index] if parent_first < 0 else parent_first))
    highest: dict[int, int] = {}
    for index, leaf in enumerate(leftmost):
        highest[leaf] = index
    return nodes, leftmost, sorted(highest.values())


def tree_edit_distance(first: Node, second: Node, rename: Callable[[Node, Node], float]) -> float:
    """The least cost of turning one ordered tree into the other: 1 to add or take out a node, `rename` to relabel one."""
    nodes_a, left_a, keys_a = _post_order(first)
    nodes_b, left_b, keys_b = _post_order(second)
    distance = [[0.0] * len(nodes_b) for _ in nodes_a]
    for key_a in keys_a:
        start_a = left_a[key_a]
        rows = key_a - start_a + 2
        for key_b in keys_b:
            start_b = left_b[key_b]
            columns = key_b - start_b + 2
            forest = [[0.0] * columns for _ in range(rows)]
            for row in range(1, rows):
                forest[row][0] = forest[row - 1][0] + 1
            top = forest[0]
            for column in range(1, columns):
                top[column] = top[column - 1] + 1
            for row in range(1, rows):
                index_a = start_a + row - 1
                whole_a = left_a[index_a] == start_a
                node_a, current, above = nodes_a[index_a], forest[row], forest[row - 1]
                for column in range(1, columns):
                    index_b = start_b + column - 1
                    best = min(above[column], current[column - 1]) + 1
                    if whole_a and left_b[index_b] == start_b:
                        relabelled = above[column - 1] + rename(node_a, nodes_b[index_b])
                        if relabelled < best:
                            best = relabelled
                        distance[index_a][index_b] = best
                    else:
                        split = forest[left_a[index_a] - start_a][left_b[index_b] - start_b] + distance[index_a][index_b]
                        if split < best:
                            best = split
                    current[column] = best
    return distance[-1][-1]


# Tables -------------------------------------------------------------------------------------------------------------

def _row_cells(line: str) -> list[str] | None:
    line = line.strip()
    if not line or "|" not in line:
        return None
    cells = line.split("|")
    if line.startswith("|"):
        cells = cells[1:]
    if cells and line.endswith("|"):
        cells = cells[:-1]
    return [cell.strip() for cell in cells] or None


def _is_rule(cells: list[str]) -> bool:
    return bool(cells) and all(cell.replace(" ", "") and set(cell.replace(" ", "")) <= {"-", ":"} for cell in cells)


def _fit(cells: list[str], width: int) -> list[str]:
    if len(cells) == width:
        return cells
    if len(cells) == 3 and width > 3:  # a middle title over several columns
        return [cells[0]] + [cells[1]] * (width - 2) + [cells[2]]
    return (cells + [""] * (width - len(cells)))[:width]


def tables_as_html(markdown: str) -> str:
    """Write each pipe table of `markdown` as one line of HTML, so both kinds of table are compared alike."""
    lines = markdown.splitlines(keepends=True)
    out: list[str] = []
    index = 0
    while index < len(lines):
        head = _row_cells(lines[index])
        rule = _row_cells(lines[index + 1]) if head and index + 1 < len(lines) else None
        if not head or not rule or not _is_rule(rule):
            out.append(lines[index])
            index += 1
            continue
        width = max(len(head), len(rule))
        head = _fit(head, width)
        body: list[list[str]] = []
        after = index + 2
        while after < len(lines) and (cells := _row_cells(lines[after])):
            body.append(_fit(cells, width))
            after += 1
        if body and not any(head):
            head = body.pop(0)
        rows = "<tr>" + "".join(f"<th>{escape(cell)}</th>" for cell in head) + "</tr>"
        rows += "".join("<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>" for row in body)
        ending = lines[index][len(lines[index].rstrip("\r\n")):]
        out.append(f"<table>{rows}</table>{ending}")
        index = after
    return "".join(out)


def _span(element: object, name: str) -> int:
    try:
        return int(element.get(name, "1"))  # type: ignore[attr-defined]
    except ValueError:
        return 1


def _cell_tokens(element: object, parts: list[str], *, outer: bool) -> None:
    """The text of a cell with the tags inside it written out, as the reference metric reads a cell."""
    if not outer:
        parts.append(f"<{element.tag}>")  # type: ignore[attr-defined]
    parts.append(element.text or "")  # type: ignore[attr-defined]
    for child in element:  # type: ignore[attr-defined]
        if isinstance(child.tag, str):
            _cell_tokens(child, parts, outer=False)
    if not outer:
        parts.append(f"</{element.tag}>")  # type: ignore[attr-defined]
        if element.tag != "td":  # type: ignore[attr-defined]
            parts.append(element.tail or "")  # type: ignore[attr-defined]


def _table_tree(element: object, *, with_text: bool) -> Node:
    tag = "td" if element.tag == "th" else element.tag  # type: ignore[attr-defined]
    if tag == "td":
        parts: list[str] = []
        if with_text:
            _cell_tokens(element, parts, outer=True)
        return Node("td", _squeeze(_BREAK.sub("\n", unescape("".join(parts)))), (_span(element, "colspan"), _span(element, "rowspan")))
    return Node(tag, children=[_table_tree(child, with_text=with_text) for child in element if isinstance(child.tag, str)])  # type: ignore[attr-defined]


def table_markup(text: str) -> str:
    """The tables of `text` without the text between them, in which the '<' of 'if a<b, then' opens a tag for an HTML
    parser and takes the table after it along. A table that is never closed is kept to the end, as a parser reads it."""
    spans = _table_spans(text)
    rest = text[spans[-1][1] if spans else 0:]
    unclosed = re.search(r"<table\b", rest, re.IGNORECASE)
    return "\n".join([*(text[start:end] for start, end in spans), *([rest[unclosed.start():]] if unclosed else [])])


def _table_forest(text: str) -> object | None:
    """Every table of `text` under one root, so a document's tables are compared together and in order.

    The reference metric gets there by wrapping the tables twice and letting the HTML parser nest them in the outer
    table; the same string is built here, so that the same parser gives the same tree.
    """
    found = [str(table) for table in BeautifulSoup(table_markup(text), "html.parser").find_all("table")]
    if not found:
        return None
    source = "<html><body><table><html><body>\n" + "\n".join(found) + "\n</body></html></table></body></html>"
    for wrapper in ("<thead>", "</thead>", "<tbody>", "</tbody>"):
        source = source.replace(wrapper, "")
    parsed = lxml_html.fromstring(source, parser=lxml_html.HTMLParser(remove_comments=True, encoding="utf-8"))
    roots = parsed.xpath("body/table")
    return roots[0] if roots else None


def _rename_cell(first: Node, second: Node) -> float:
    if first.tag != second.tag or first.spans != second.spans:
        return 1.0
    return _text_cost(first.text, second.text) if first.tag == "td" else 0.0


def tables(reference: str, result: str) -> tuple[float | None, float | None]:
    """TEDS and TEDS-S of the tables of each text taken together (both with their pipe tables already written as HTML)."""
    expected = _table_forest(reference)
    if expected is None:
        return None, None
    found = _table_forest(result)
    if found is None:
        return 0.0, 0.0
    # The elements under the table, the tags inside its cells among them, as the reference metric counts them.
    elements = max(len(expected.xpath(".//*")), len(found.xpath(".//*")), 1)  # type: ignore[attr-defined]
    if elements > MAX_TABLE_ELEMENTS:
        return None, None
    scores = []
    for with_text in (True, False):
        distance = tree_edit_distance(_table_tree(found, with_text=with_text), _table_tree(expected, with_text=with_text), _rename_cell)
        scores.append(1.0 - distance / elements)
    return scores[0], scores[1]


# Reading order ------------------------------------------------------------------------------------------------------

def _ratio(first: str, second: str) -> float:
    total = len(first) + len(second)
    return 2 * lcs_length(first, second) / total if total else 1.0


def reading_order(reference: str, result: str) -> tuple[float | None, float | None]:
    """NID and NID-S (both texts with their pipe tables already written as HTML)."""
    whole = _squeeze(reference)
    if not whole:
        return None, None
    return (_ratio(whole, _squeeze(result)),
            _ratio(_squeeze(_HTML_TABLE.sub(" ", reference)), _squeeze(_HTML_TABLE.sub(" ", result))))


# Words --------------------------------------------------------------------------------------------------------------

# A tag of HTML is known by its name and the form of its attributes, not by its brackets: a text holds 'p<0.05 … q>0.1',
# 'if a<b and c>d', '<https://example.org>' and '<user name>' too. Taking whatever stands between a '<' and the next '>'
# for a tag once lost pages of text on one side of a comparison and not on the other.
_TAG_NAMES = ("a|abbr|b|blockquote|br|caption|center|code|col|colgroup|dd|del|div|dl|dt|em|figcaption|figure|font|h[1-6]|hr|i|img|ins|kbd|li|"
              "mark|ol|p|pre|q|s|samp|section|small|span|strike|strong|sub|sup|table|tbody|td|tfoot|th|thead|tr|tt|u|ul|var")
_ATTRIBUTE = r"""\s+[a-z][a-z0-9:_-]*\s*=\s*(?:"[^"<>]*"|'[^'<>]*'|[^\s"'=<>`]+)"""
TAG = re.compile(rf"<!--.*?-->|</?(?:{_TAG_NAMES})(?:{_ATTRIBUTE})*\s*/?>", re.IGNORECASE | re.DOTALL)
_WORD = re.compile(r"[^\W_]+")
# The marks of emphasis, strikethrough and code, which stand inside a word as often as around one ('**장관**은')
_INLINE_MARKS = re.compile(r"\*+|~~|`")


def _words_of(text: str) -> Counter[str]:
    """The words of a text: its runs of letters and digits, the tags of its tables taken for spaces and its inline marks
    for nothing — '**장관**은' is the word '장관은', as it is in a text written without emphasis."""
    return Counter(_WORD.findall(_INLINE_MARKS.sub("", _in_characters(unescape(TAG.sub(" ", text))))))


# A formula between dollar signs, and a command of LaTeX wherever it stands: many references write formulas without the signs
_FORMULA = re.compile(r"\$([^$\n]+)\$")
_LATEX_COMMAND = re.compile(r"\\([A-Za-z]+)")


def _in_characters(text: str) -> str:
    """`text` with its formulas as a page shows them, for one reader writes 'r1 < β' and another '$r_1 < \\beta$': the name of a Greek
    letter is that letter, that of a function a word, a command for a sign or for how a formula looks is nothing, and
    what is raised or lowered stands in its word."""
    if "\\" not in text and "$" not in text:
        return text
    # The commands inside a formula go before its braces do: `\dot{q}` without them is `\dotq`
    text = _FORMULA.sub(lambda formula: re.sub(r"[{}_^]", "", _without_commands(formula.group(1)).replace("}{", " ")), text)
    return _without_commands(text)


# Names of functions are words on the page too; the commands for how something looks and for signs, which are no letters, are nothing.
# Any other name after a backslash stays: it may be a path ('C:\\Users')
_FUNCTIONS = frozenset("log ln exp sin cos tan cot sec csc sinh cosh tanh max min sup inf lim det dim ker deg arg Pr gcd"
                       .split())
_LOOKS = frozenset("""
    frac dfrac tfrac sqrt overline underline hat widehat tilde widetilde bar dot ddot vec check breve text textbf textit textrm mathrm mathbf
    mathit mathsf mathtt mathbb mathcal mathfrak mathscr boldsymbol bm operatorname left right big Big bigg Bigg bigl bigr Bigl Bigr limits
    displaystyle quad qquad begin end sum prod coprod int oint iint bigcup bigcap bigoplus bigotimes bigwedge bigvee partial nabla infty prime
    in notin ni subset supset subseteq supseteq cup cap setminus emptyset forall exists neg wedge vee to leftarrow rightarrow leftrightarrow
    Rightarrow Leftarrow Leftrightarrow longrightarrow longleftarrow Longrightarrow Longleftrightarrow mapsto hookrightarrow uparrow downarrow
    le leq ge geq ne neq equiv approx simeq cong sim propto ll gg prec succ preceq succeq pm mp times div cdot cdots ldots dots vdots ddots circ
    bullet star ast otimes oplus ominus odot dagger ddagger perp top langle rangle lfloor rfloor lceil rceil mid parallel not""".split())


def _without_commands(text: str) -> str:
    return _LATEX_COMMAND.sub(lambda command: _in_letters(command.group(1)), text)


def _in_letters(command: str) -> str:
    if command in _FUNCTIONS:
        return f" {command} "
    return "" if command in _LOOKS else _greek_letter(command) or "\\" + command


def _greek_letter(name: str) -> str:
    size = "CAPITAL" if name[0].isupper() else "SMALL"
    try:
        return unicodedata.lookup(f"GREEK {size} LETTER {name.removeprefix('var').upper().replace('LAMBDA', 'LAMDA')}")
    except KeyError:
        return ""


def words(reference: str, result: str) -> float | None:
    """How far the two texts are made of the same words, whatever their order (both with their tables written as HTML)."""
    wanted = _words_of(reference)
    if not wanted:
        return None
    found = _words_of(result)
    return 2 * sum((wanted & found).values()) / (sum(wanted.values()) + sum(found.values()))


# Paragraphs ---------------------------------------------------------------------------------------------------------

# A paragraph of fewer letters is not asked about: a label, a page number or a date stands in a text more than once, and
# where it was found would be chance.
PARAGRAPH_LETTERS_MIN = 40
# How many places a paragraph is looked for in before the first is taken: a sentence a form repeats on every page
_PLACES_MAX = 20
_TABLE_TAG = re.compile(r"<table\b[^>]*>|</table\s*>", re.IGNORECASE)
# What opens a list item: the marks of Markdown and a number with '.' or ')' …
_LIST_MARK = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+")
# … and a bullet of the document's own before a space: a dash, a symbol ('□', '➢', a glyph of a symbol font) or one of
# the points and marks writers set before an item. An arrow, a sign of money or of arithmetic, a quotation mark and the
# marks of a sentence open no item: a wrapped line begins with one as readily ('→ 26.1~10월', '$ 5 million', '… and').
_BULLET_CATEGORIES = frozenset({"Pd", "So", "Co"})
_BULLET_POINTS = frozenset("•‣·∙※⁃・")
_THEMATIC_BREAK = re.compile(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_PICTURE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_GONE = "\x00"  # stands where a comment or a picture was, so that a line holding nothing else is no blank line


def _letters(text: str) -> str:
    """The letters and digits of `text`, in the form two readers of one document agree on (NFKC, lower case)."""
    return "".join(character for character in unicodedata.normalize("NFKC", _in_characters(text)).lower() if character.isalnum())


def _item_text(line: str) -> str | None:
    """The text of `line` after the mark that opens a list item, or None when it opens none. The mark is no part of the
    item: one converter numbers the items of a list and another writes '-'."""
    mark = _LIST_MARK.match(line)
    if mark:
        return line[mark.end():]
    stripped = line.lstrip()
    if len(stripped) > 1 and stripped[1].isspace() and (
            stripped[0] in _BULLET_POINTS or unicodedata.category(stripped[0]) in _BULLET_CATEGORIES):
        return stripped[1:]
    return None


def _table_spans(markdown: str) -> list[tuple[int, int]]:
    """Where the HTML tables of `markdown` begin and end, a table inside a cell being part of the one around it."""
    spans, depth, start = [], 0, 0
    for tag in _TABLE_TAG.finditer(markdown):
        if tag.group(0)[1] != "/":
            if depth == 0:
                start = tag.start()
            depth += 1
        elif depth:
            depth -= 1
            if depth == 0:
                spans.append((start, tag.end()))
    return spans


def blocks(markdown: str) -> list[tuple[str, str]]:
    """The blocks of `markdown` (its tables already written as HTML) in order, each with its kind (`paragraph`, `item`,
    `heading`, `table`) and its letters. A blank line or a rule ends a block, a heading is a block of its own, and
    inside a block a line that opens a list item starts a new one, which holds the lines after it. The mark of an item
    is no part of it, pictures and comments are no text and no blank line, a link is its text, and the tags and
    character references of HTML are read as `words` reads them."""
    markdown = _LINK.sub(r"\1", _PICTURE.sub(_GONE, _COMMENT.sub(_GONE, markdown)))
    found: list[list[str]] = []
    position = 0
    for start, end in [*_table_spans(markdown), (len(markdown), len(markdown))]:
        current: list[str] | None = None
        for line in markdown[position:start].splitlines():
            line = unescape(TAG.sub(" ", line))
            if not line.replace(_GONE, "").strip():
                if _GONE not in line:
                    current = None  # a blank line
                continue
            heading = _HEADING.match(line)
            item = None if heading else _item_text(line)
            if heading:
                found.append(["heading", heading.group(2)])
                current = None
            elif _THEMATIC_BREAK.match(line):
                current = None
            elif item is not None:
                current = ["item", item]
                found.append(current)
            elif current is None:
                current = ["paragraph", line]
                found.append(current)
            else:
                current[1] += " " + line
        if start < end:
            found.append(["table", unescape(TAG.sub(" ", markdown[start:end]))])
        position = end
    return [(kind, letters) for kind, letters in ((kind, _letters(text)) for kind, text in found) if letters]


def paragraph_fates(reference: str, result: str) -> list[tuple[str, str]]:
    """Each paragraph and list item of `reference` of `PARAGRAPH_LETTERS_MIN` letters or more with what became of it in
    `result`: `exact` (it begins and ends with a block of text and holds no boundary), `joined` (a neighbour is in its
    block), `split` (a boundary falls inside it), `split and joined`, `heading` or `table` (it lies in one), `absent`
    (the result does not hold its letters in a row). A paragraph is looked for after the one before it first, so a
    sentence a document repeats is found where it stands, and among the text before the headings and the tables: a
    title that is also the first sentence under it is the sentence."""
    text, starts, ends, kinds = "", [], set(), []
    for kind, letters in blocks(result):
        starts.append(len(text))
        text += letters
        ends.add(len(text))
        kinds.append(kind)
    begins = set(starts)

    def holder(place: int) -> str:
        return kinds[bisect_right(starts, place) - 1]

    def place_of(letters: str, after: int) -> int:
        first = -1
        for origin in (after, 0):
            place = text.find(letters, origin)
            for _ in range(_PLACES_MAX):
                if place < 0:
                    break
                if first < 0:
                    first = place
                if holder(place) in ("paragraph", "item"):
                    return place
                place = text.find(letters, place + 1)
        return first

    fates, after = [], 0
    for kind, letters in blocks(reference):
        if kind not in ("paragraph", "item") or len(letters) < PARAGRAPH_LETTERS_MIN:
            continue
        start = place_of(letters, after)
        if start < 0:
            fates.append((letters, "absent"))
            continue
        end = after = start + len(letters)
        inside = bisect_right(starts, start)
        cut = inside < len(starts) and starts[inside] < end
        whole = start in begins and end in ends
        if holder(start) in ("heading", "table"):
            fate = holder(start)
        elif cut:
            fate = "split" if whole else "split and joined"
        else:
            fate = "exact" if whole else "joined"
        fates.append((letters, fate))
    return fates


def paragraphs(reference: str, result: str) -> tuple[float | None, int, int]:
    """Of the paragraphs of the reference that the result holds, the share written as one block of their own; how many
    it holds; and how many were asked about (both texts with their pipe tables already written as HTML)."""
    fates = [fate for _, fate in paragraph_fates(reference, result)]
    held = len(fates) - fates.count("absent")
    return (fates.count("exact") / held if held else None), held, len(fates)


# Headings -----------------------------------------------------------------------------------------------------------

def outline(markdown: str) -> Node:
    """The headings of `markdown` in order, every level alike, each holding the text up to the next as one node."""
    root = Node("document")
    holder, pending = root, []

    def flush() -> None:
        text = _squeeze(" ".join(pending))
        if text:
            holder.children.append(Node("content", text))
        pending.clear()

    for line in markdown.splitlines():
        match = _HEADING.match(line)
        if match:
            flush()
            holder = Node("heading", _squeeze(match.group(2)))
            root.children.append(holder)
        elif line.strip():
            pending.append(_squeeze(line))
    flush()
    return root


def headings(reference: str, result: str) -> tuple[float | None, float | None]:
    """MHS and MHS-S (both texts with their pipe tables already written as HTML)."""
    expected = outline(reference)
    if not any(child.tag == "heading" for child in expected.children):
        return None, None
    found = outline(result)
    if not any(child.tag == "heading" for child in found.children):
        return 0.0, 0.0
    nodes = max(expected.size(), found.size(), 1)
    costs: dict[tuple[int, int], float] = {}

    def with_text(first: Node, second: Node) -> float:
        if first.tag != second.tag:
            return 1.0
        key = (id(first), id(second))
        if key not in costs:
            costs[key] = _text_cost(first.text, second.text)
        return costs[key]

    def structure(first: Node, second: Node) -> float:
        return 0.0 if first.tag == second.tag else 1.0

    return tuple(min(1.0, max(0.0, 1.0 - tree_edit_distance(expected, found, rename) / nodes))  # type: ignore[return-value]
                 for rename in (with_text, structure))
