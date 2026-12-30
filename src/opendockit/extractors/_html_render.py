"""The prepared tree → Markdown: blocks and inline text, headings, code blocks, lists, definition lists, ARIA grids,
tables and the text of their cells.
"""

from contextvars import ContextVar
import re
import secrets
from urllib.parse import urljoin

from bs4 import NavigableString, PageElement, Tag

from opendockit._compat import sum
from opendockit.extractors._html_base import (
    _BLOCK_GAP,
    _BLOCK_TAGS,
    _CHECKED,
    _HEADER_PROBE_ROWS,
    _HEADINGS,
    _UNCHECKED,
    _WHITESPACE,
    FOLDED_VALUES,
    _Inline,
    _inline,
    _list_number,
    _omitted_rows,
    _Places,
    _replace,
    _table_room,
    style_sets,
)
from opendockit.extractors._html_tables import (
    STRIKE_KEY,
    _has_one_row_header,
    _header_row_count,
    _holds_blocks,
    _indent_depth,
    _inner_tables,
    _is_html_table,
    _is_layout_table,
    _is_one_column_box,
    _mostly_nested_tables,
    _names_values_in_pairs,
    _nearest,
    _own_captions,
    _row_cells,
    _row_span,
    _span,
    _table_rows,
)
from opendockit.extractors._inline import (
    BLOCK_INSIDE,
    BOLD_OFF,
    BOLD_ON,
    HIGHLIGHT_OFF,
    HIGHLIGHT_ON,
    ITALIC_OFF,
    ITALIC_ON,
    LINK_ON,
    InlineMark,
    link_off,
    link_target,
    resolve_inline,
)
from opendockit.extractors._lists import cell_level_mark, format_number, is_placeholder_only
from opendockit.extractors._package import decimal_int
from opendockit.markdown import (
    TableGrid,
    clean_characters,
    escape_unpaired_fences,
    render_table,
    restore_spans,
    spans_left,
    table_title,
    without_highlights,
)


# ARIA tables (`_render_aria_grid`): table/cell roles, real table elements (handled as tables even when a role is attached), and
# the maximum number of columns `aria-colindex` may skip.
_GRID_ROLES = {"grid", "table", "treegrid"}
_ARIA_CELL_ROLES = {"cell", "gridcell", "columnheader", "rowheader"}
_ARIA_SKIPPED_TAGS = {"table", "thead", "tbody", "tfoot", "tr", "td", "th", "ul", "ol", "dl", "pre"}
_MAX_ARIA_COLUMN_SKIP = 200
# Maximum nesting depth at which an ARIA table inside the cell of another one is drawn as a table. Deeper ones are descended
# as blocks (recursion limit; Pinned by: test_audit_html_text.py::TestDeeplyNestedAriaGrids).
_MAX_ARIA_GRID_DEPTH = 20
_aria_grid_depth: ContextVar[int] = ContextVar("aria_grid_depth", default=0)


# `type` of a numbered list → number shape (`_lists.format_number`). Case-sensitive.
_LIST_NUMBER_SHAPES = {"a": "LATIN_SMALL", "A": "LATIN_CAPITAL", "i": "ROMAN_SMALL", "I": "ROMAN_CAPITAL"}


_BLANK_LINES = re.compile(r"\n{2,}")
# Characters a browser removes from anywhere in an address before reading it (the URL standard: ASCII tab or newline).
_ADDRESS_BREAKS = re.compile("[\t\n\r]")
# Placeholder for a nested list detached while its list item is rendered (private-use characters — clean_text removes them
# if they are left in the body). A key of private-use characters drawn once per process sits after the opening character, so
# text of the same shape written in the document (`\ue0240\ue025`, or the entity `&#xe024;`) is never taken for a placeholder:
# it pointed at a list that did not exist and rejected the whole document with an IndexError
# (Pinned by: test_core_html.py::TestTextShapedLikeAListPlaceholder). The key never reaches the output — a placeholder left in
# the body is private-use characters around a number, as before.
_LIST_SLOT_OPEN = "\ue024" + "".join(chr(0xE100 + byte) for byte in secrets.token_bytes(8))
_LIST_SLOT_CLOSE = "\ue025"
_LIST_SLOT = re.compile(f"{re.escape(_LIST_SLOT_OPEN)}(\\d+){_LIST_SLOT_CLOSE}")


class _ListSlot(NavigableString):
    """The placeholder of a nested list detached while its item is rendered. `_render_nodes` takes it for the list it stands
    for: a list no link or emphasis span can hold (`_inline.BLOCK_INSIDE`). As plain text, `<a>Docs<ul>…</ul></a>` in an item
    was written as a link across the nested list, `[Docs\n  - Guide\n\n](url)`
    (Pinned by: test_inline_formatting.py::TestHtmlLinks::test_link_around_a_nested_list_of_an_item_stays_text)."""


# Maximum list indentation depth. Deeper lists are folded onto one line (a list 14,000 levels deep was rejected with a
# recursion-limit error) (Pinned by: test_text_html.py::TestDeepNesting).
_MAX_LIST_DEPTH = 20
# How many lists are being drawn inside one another (`_render_list`).
_list_nesting: ContextVar[int] = ContextVar("list_nesting", default=0)
# Maximum depth of stacked quote marks (`> `). Deeper quote blocks are only separated as blocks. The parser nests an unclosed
# `<blockquote>` one level per occurrence, and prefixing `> ` to the whole inner text again at every level is quadratic in the
# depth (4,500 levels, 58KB took 48 s and 2.9GB) (Pinned by: test_text_html.py::TestMalformedNesting).
_MAX_QUOTE_DEPTH = 20
# The fence line of a code block written here (`_render_code_block`): ``` and a key of private-use characters drawn once per
# process, which no text of a document can hold (as for `_LIST_SLOT_OPEN`). While a document is rendered the key tells the
# fences of real code blocks from text that only looks like one — a paragraph that is "```", a line of a list item that starts
# with "```js"; `_settle_fences` takes it off at the end.
_CODE_FENCE = "```\ue026" + "".join(chr(0xE100 + byte) for byte in secrets.token_bytes(8))


# Maximum nesting depth at which a layout table is unfolded into blocks. Deeper layout tables are folded onto one line inside
# the cell like data tables (recursion limit).
_MAX_LAYOUT_DEPTH = 20
_layout_depth: ContextVar[int] = ContextVar("layout_depth", default=0)
# Maximum nesting depth at which a table inside a cell is handed over as a one-line HTML table. Deeper tables are flattened
# to their text on one line (recursion limit).
_MAX_EMBED_DEPTH = 20
_embed_depth: ContextVar[int] = ContextVar("embed_depth", default=0)


# Whether the text of a table cell is being rendered (`_cell_text`). Headings and code blocks inside a cell stay as lines,
# without the `#`/``` marks.
_in_cell: ContextVar[bool] = ContextVar("in_cell", default=False)


# Whether the text of a heading or table caption is being rendered: a title keeps its links but is not emphasized (`_title_text`).
_in_heading: ContextVar[bool] = ContextVar("in_heading", default=False)


_MAX_INDENT_RANK = 5
_NUMBER_TEXT = re.compile(r"[-+−▲▼△(]?\s*[₩$€¥£]?\s*\d[\d,]*(?:\.\d+)?\s*%?\)?")


# Definition lists (`_render_definitions`): maximum characters of a description kept on one `term: description` line, and the
# maximum nesting depth rendered as `term: description`.
_DEFINITION_CHARS = 200
_MAX_DEFINITION_DEPTH = 20
_definition_depth: ContextVar[int] = ContextVar("definition_depth", default=0)


_QUOTE_END = object()  # where a quote block ends on the stack of `_render_nodes`
_CODE_END = object()  # where an inline code element ends on the stack of `_render_nodes`
# Bold and italic elements (`ConvertOptions.keep_emphasis`). Deliberately only these four: `<cite>`, `<var>`, `<dfn>` and CSS
# `font-weight` / `font-style` are how a page is styled, and following them would mark navigation, captions and whole pages.
_EMPHASIS_MARKS = {"b": (BOLD_ON, BOLD_OFF), "strong": (BOLD_ON, BOLD_OFF), "i": (ITALIC_ON, ITALIC_OFF), "em": (ITALIC_ON, ITALIC_OFF)}
# Inline code. The text inside is not emphasized — `*` is a character of the code there.
_CODE_TAGS = {"code", "kbd", "samp", "tt"}
# Leaf blocks no link or emphasis span can hold (`_inline.BLOCK_INSIDE`). A heading is a single line and may sit inside a link.
_BLOCK_LEAVES = {"table", "pre", "ul", "ol"}


def _render_children(node: Tag, list_depth: int) -> str:
    return _render_nodes(node.contents, list_depth)


def _render(node: object, list_depth: int) -> str:
    return _render_nodes([node], list_depth)


def _render_nodes(nodes: list, list_depth: int) -> str:
    """Render the nodes in document order. Elements that only wrap (div, span, font, b …) and quote blocks are descended with a stack
    instead of recursion.

    Unclosed inline tags (a repeated `<font>line<br>`) are nested one level deeper per line by the parser. Recursing per element hit the
    recursion limit at around 330 levels and the document was rejected as a 'corrupted document'. Besides nodes, the stack holds the blank
    line for the spot where a block ends (str) and the spot where a quote block ends (`_QUOTE_END`)
    (Pinned by: test_text_html.py::TestDeepGenericNesting).

    Links and emphasis (`_inline`): `<a href>` and `<b>` / `<strong>` / `<i>` / `<em>` put an `InlineMark` before and after
    their content, and each frame is written out by `_inline.resolve_inline`, which decides what becomes `[text](url)` and
    `**bold**` (one block only, whitespace outside, a block that is bold throughout left unmarked …). The document tree is not
    touched, so everything that measures the text of an element (layout tables, name cells, folded answers) sees what it saw
    before. A span never reaches into a table, list, code block or quote block: those are rendered on their own, and
    `BLOCK_INSIDE` tells the resolver that a span around one is not written
    (Pinned by: test_inline_formatting.py::TestHtmlLinks, TestHtmlEmphasis).
    """
    inline = _inline.get()
    emphasis = inline is not None and inline.emphasis and not _in_heading.get()
    code_depth = 0  # inline code elements we are inside of: their text is not emphasized
    frames: list[list[str | InlineMark]] = [[]]  # the last one is where we are writing now. One is pushed per quote block
    stack: list[object] = list(reversed(nodes))

    while stack:
        node = stack.pop()
        if isinstance(node, NavigableString):
            if inline is not None and isinstance(node, _ListSlot):
                frames[-1].append(BLOCK_INSIDE)
            frames[-1].append(_WHITESPACE.sub(" ", str(node)))
        elif node is _QUOTE_END:
            inner = _single_blank_lines(_frame_text(frames.pop(), inline).strip())
            quoted = "\n".join(f"> {line}" if line.strip() else ">" for line in inner.split("\n"))
            if inline is not None:
                frames[-1].append(BLOCK_INSIDE)
            frames[-1].append(f"{_BLOCK_GAP}{quoted}{_BLOCK_GAP}")
        elif node is _CODE_END:
            code_depth -= 1
        elif isinstance(node, (str, InlineMark)):
            frames[-1].append(node)
        elif isinstance(node, Tag):
            name = node.name
            definitions = _render_definitions(node) if name == "dl" else None
            if definitions is not None:
                if inline is not None:
                    frames[-1].append(BLOCK_INSIDE)
                frames[-1].append(definitions)
                continue
            if name in _LEAF_RENDERERS:
                if inline is not None and name in _BLOCK_LEAVES:
                    frames[-1].append(BLOCK_INSIDE)
                frames[-1].append(_LEAF_RENDERERS[name](node, list_depth))
                continue
            grid = _render_aria_grid(node) if _roles(node) & _GRID_ROLES and name not in _ARIA_SKIPPED_TAGS else None
            if grid is not None:
                if inline is not None:
                    frames[-1].append(BLOCK_INSIDE)
                frames[-1].append(f"\n\n{grid}\n\n")
                continue
            if name == "blockquote" and len(frames) <= _MAX_QUOTE_DEPTH:
                frames.append([])
                stack.append(_QUOTE_END)
            elif name in _BLOCK_TAGS or name == "li":  # a quote block past the limit is treated as a block too
                frames[-1].append(_BLOCK_GAP)
                stack.append(_BLOCK_GAP)
            elif inline is not None:
                if name == "a":
                    url = _link_address(node, inline)
                    if url is not None:
                        frames[-1].append(LINK_ON)
                        stack.append(link_off(url))
                elif name in _CODE_TAGS:
                    code_depth += 1
                    stack.append(_CODE_END)
                elif emphasis and not code_depth and name in _EMPHASIS_MARKS:
                    opening, closing = _EMPHASIS_MARKS[name]
                    frames[-1].append(opening)
                    stack.append(closing)
                elif name == "mark" and inline.highlights and not code_depth and not _in_heading.get():
                    frames[-1].append(HIGHLIGHT_ON)
                    stack.append(HIGHLIGHT_OFF)
            stack.extend(reversed(node.contents))
    return _frame_text(frames[0], inline)


def _frame_text(frame: list[str | InlineMark], inline: _Inline | None) -> str:
    """The pieces of one frame of `_render_nodes` as text, with its link and emphasis spans written as Markdown."""
    return "".join(frame) if inline is None else resolve_inline(frame)


_HAS_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")   # an address that needs no base, written as it stands


def _link_address(anchor: Tag, inline: _Inline) -> str | None:
    """The address `<a href>` is written with, or None when it stays text: links are not kept, the address is not an `http`,
    `https` or `mailto` one (`#fragment`, `javascript:`, empty ones, and relative addresses unless the page itself says where they start: nothing
    is resolved against the address of the page, which a saved file does not have), or the element may be cut at the end of
    the front part of a large document."""
    if not inline.links or id(anchor) in inline.cut:
        return None
    address = anchor.get("href")
    # Tabs and line breaks in an address are removed first, as a browser does when it parses it: `https://e.com/\nfoo` was
    # written with `%0A` in it (Pinned by: test_core_html.py::TestLineBreaksInALinkAddress).
    if not isinstance(address, str):
        return None
    address = _ADDRESS_BREAKS.sub("", address).strip()
    if inline.base is not None and address and not address.startswith("#") and not _HAS_SCHEME.match(address):
        # The page says where its relative addresses start: 4,610 links on 81 of 2,300 saved pages were written as text
        # (Pinned by: test_core_html.py::TestRelativeLinksOfAPageWithABase)
        try:
            address = urljoin(inline.base, address)
        except ValueError:   # `//[`
            return None
    return link_target(address)


def _single_blank_lines(text: str) -> str:
    """Collapse consecutive blank lines into one. The inside of code blocks (`_CODE_FENCE` lines) is left alone.

    A quote block prefixes every line of its inner text with `>`, so several blank lines at block boundaries (between `<div><br></div>`
    paragraphs) became 3–8 empty `>` lines that `clean_text` cannot collapse (1.6x the character count of a quoted Gmail reply;
    Pinned by: test_core_html_blocks.py::TestBlankLinesInsideAQuote).
    """
    lines: list[str] = []
    fenced = False

    for line in text.split("\n"):
        # Only the fence of a real code block opens or closes one: a paragraph that is "```" switched the collapsing off for
        # the rest of the quote, and on again inside the code block that followed it
        # (Pinned by: test_text_html.py::TestTextThatLooksLikeAFence::test_fence_paragraph_in_a_quote_does_not_reach_into_the_code_block).
        if _is_code_fence(line):
            fenced = not fenced
        elif not fenced and not line.strip() and lines and not lines[-1].strip():
            continue
        lines.append(line)
    return "\n".join(lines)


def _roles(node: Tag) -> set[str]:
    return set(str(node.get("role", "")).lower().split())


def _render_aria_grid(node: Tag) -> str | None:
    """Draw a table built from ARIA roles (`role=grid|table|treegrid` > `row` > cells) as a grid, like a real table. Only when there are at
    least two rows and some row has at least two cells; otherwise None — it is descended as blocks as before.

    div tables with no `<table>` (AG Grid, list screens of in-house systems) were scattered into one paragraph per cell, and the columns
    shifted when a cell was empty (Pinned by: test_core_html.py::TestAriaGridTables). Rows are the nearest `row` descendants, cells the
    nearest cell descendants of that row, and an empty cell still counts as a cell. With `aria-colindex` (1-based) the cell goes in that
    column (cells left out by virtual scrolling). Spans (`aria-colspan`) are not considered.
    """
    if _aria_grid_depth.get() >= _MAX_ARIA_GRID_DEPTH:
        return None
    rows = _role_descendants(node, wanted={"row"})
    cells = [_role_descendants(row, wanted=_ARIA_CELL_ROLES) for row in rows]
    if len(rows) < 2 or max(map(len, cells)) < 2:
        return None

    grid = TableGrid()
    token = _aria_grid_depth.set(_aria_grid_depth.get() + 1)
    try:
        for row_index, row_cells in enumerate(cells):
            col = 0
            for cell in row_cells:
                index = decimal_int(str(cell.get("aria-colindex", "")).strip(), 0)
                if col < index <= col + _MAX_ARIA_COLUMN_SKIP:
                    col = index - 1
                grid.place(row_index, col, _cell_text(cell))
                col += 1
    finally:
        _aria_grid_depth.reset(token)

    omitted = _omitted_rows.get()
    rendered = grid.render()
    if omitted is not None:
        omitted.append(grid.omitted_rows())
    return rendered


def _role_descendants(node: Tag, *, wanted: set[str]) -> list[Tag]:
    """The nearest elements under `node` whose role is in `wanted`, in document order. Does not descend into a found element or into inner
    tables (`<table>`, ARIA tables) (with a stack, like `_nearest`)."""
    found: list[Tag] = []
    stack = list(reversed(node.contents))
    while stack:
        child = stack.pop()
        if not isinstance(child, Tag):
            continue
        roles = _roles(child)
        if roles & wanted:
            found.append(child)
        elif child.name != "table" and not roles & _GRID_ROLES:
            stack.extend(reversed(child.contents))
    return found


def _render_definitions(node: Tag) -> str | None:
    """Render a definition list (`<dl>`) as `term: description` lines. Several descriptions are joined with `; `. When a description is a
    block (multiple lines) or long (`_DEFINITION_CHARS`), the description blocks follow the term line. Terms and descriptions used to
    become separate paragraphs, blurring the pairing of '시행일' (effective date) and '2024-07-01'
    (Pinned by: test_text_html.py::TestDefinitionLists).

    None when there is text or an element outside dt / dd (and the divs wrapping them), when there is a folded answer (`display:none` dd —
    `_folded_answers`), or when the definition list is nested deeper than `_MAX_DEFINITION_DEPTH` levels — it is descended as blocks as
    before (question / answer paragraphs of a folded FAQ, the recursion limit in deep nesting).
    """
    entries = _definition_entries(node)
    if entries is None or _definition_depth.get() >= _MAX_DEFINITION_DEPTH:
        return None

    groups: list[tuple[list[str], list[str]]] = []  # (terms, descriptions). A term after a description opens a new group

    token = _definition_depth.set(_definition_depth.get() + 1)
    try:
        for entry in entries:
            text = _render_children(entry, list_depth=0).strip()
            if not groups or (entry.name == "dt" and groups[-1][1]):
                groups.append(([], []))
            if text:
                groups[-1][0 if entry.name == "dt" else 1].append(text)
    finally:
        _definition_depth.reset(token)

    blocks = []
    for terms, details in groups:
        inline = (len(terms) == 1 and details and "\n" not in terms[0] and not any("\n" in detail for detail in details)
                  and sum(map(len, details)) <= _DEFINITION_CHARS)
        if inline:
            separator = " " if without_highlights(terms[0]).endswith((":", "：")) else ": "
            blocks.append(f"{terms[0]}{separator}{'; '.join(details)}")
        else:
            blocks.extend([*terms, *details])
    return f"{_BLOCK_GAP}{_BLOCK_GAP.join(blocks)}{_BLOCK_GAP}"


def _definition_entries(node: Tag) -> list[Tag] | None:
    """The dt / dd of a definition list in document order (including pairs wrapped in a div). None when there is other text or another
    element, a folded dd, or no dt."""
    entries: list[Tag] = []
    for child in node.contents:
        for item in (child.contents if isinstance(child, Tag) and child.name == "div" else [child]):
            if isinstance(item, NavigableString):
                if str(item).strip():
                    return None
            elif item.name not in ("dt", "dd") or (item.name == "dd" and style_sets(str(item.get("style", "")), FOLDED_VALUES)):
                return None
            else:
                entries.append(item)
    return entries if any(entry.name == "dt" for entry in entries) else None


def _title_text(node: Tag) -> str:
    """One-line text of a heading or a table caption (`_inline_text`). A title keeps its links but is not emphasized:
    `<h2><b>제목</b></h2>` is still just a heading, and headings and captions are often bold or italic as a whole
    (Pinned by: test_inline_formatting.py::TestHtmlEmphasis::test_heading_and_caption_are_not_emphasized)."""
    token = _in_heading.set(True)
    try:
        return _inline_text(node)
    finally:
        _in_heading.reset(token)


def _render_heading(node: Tag, list_depth: int) -> str:
    title = _title_text(node)
    if not title:
        return ""
    if _in_cell.get():
        return f"\n{title}\n"  # `## ` was left in the cell text (`_cell_text`)
    if is_placeholder_only(title):
        # A heading holding nothing but a picture is a paragraph of that picture, as in DOCX and HWP/HWPX: taken for a heading,
        # the picture became a block of its own under a bare '#' (Pinned by: test_text_html.py::TestHeadingHoldingOnlyAPicture).
        return f"\n\n{title}\n\n"
    return f"\n\n{'#' * _HEADINGS[node.name]} {title}\n\n"


# A line inside code that starts with ```. The indentation is kept and a `\` is inserted before the first backtick.
_CODE_FENCE_LINE = re.compile(r"^([ \t]*)(?=```)", re.MULTILINE)
# Leading indentation of a code line inside a table cell (`_indent_entities`) and the number of columns one tab takes up.
_CODE_INDENT = re.compile(r"^[ \t]+(?=\S)", re.MULTILINE)
_TAB_WIDTH = 4


def _indent_entities(match: re.Match) -> str:
    """Turn the leading spaces / tabs of a code line inside a table cell into that many `&nbsp;`. Whitespace in cell text is trimmed and
    collapsed per line (`render_table`, `clean_text`), which destroyed the block structure of Python code (`def f():<br>if x:<br>return 1`).
    Deliberate: whitespace-like characters (NBSP, full-width space) are collapsed as well, so it is kept in HTML notation like the cell
    line break `<br>` (Pinned by: test_core_header_tables_cell_code_and_terminal_codes.py::TestIndentedCodeInsideATableCell)."""
    return "&nbsp;" * len(match.group().expandtabs(_TAB_WIDTH))


def _render_code_block(node: Tag, list_depth: int) -> str:
    """Render `<pre>` as a ``` code block. A ``` line inside the code is neutralized by inserting a backslash before the backticks.

    Deliberate: it is not wrapped in a longer fence (````). When this was decided `clean_text` paired fences by counting the lines
    that start with ``` regardless of fence length, so an inner ``` line looked like it closed the block, the whitespace of the code
    after it was collapsed, and the neutralizing of the unpaired line broke the outer closing fence
    (Pinned by: test_text_html.py::TestCodeBlockWithFenceInside). The neutralized notation is the same as `clean_text`'s unpaired
    fence. The fence lines carry a key until the document is rendered (`_CODE_FENCE`, `_settle_fences`).

    The lines of the code are looked at as `clean_text` will leave them (`_escaped_fence_lines`).
    """
    places: _Places = {}
    for line_break in node.find_all("br"):
        _replace(line_break, "\n", places)  # it has no text, so it vanished in get_text and the lines ran together
    code = node.get_text().strip(chr(10))
    if _in_cell.get():
        code = _CODE_FENCE_LINE.sub(r"\1\\", code)
        return f"\n{_CODE_INDENT.sub(_indent_entities, code)}\n"  # the fence was left in the cell text, mixed with `<br>` (`_cell_text`)
    return f"\n\n{_CODE_FENCE}\n{_escaped_fence_lines(code)}\n{_CODE_FENCE}\n\n"


# What ends a line of code once the text is cleaned: a line break, and the controls `clean_text` turns into one.
_CODE_LINE_END = re.compile("([\n\x0b\x0c\x85])")
_BACKTICK = re.compile("[`\u1fef]")  # a backtick, or the Greek varia, which NFC turns into one


def _escaped_fence_lines(code: str) -> str:
    """`code` with a backslash before the backticks of every line that will start with ``` once the text is cleaned
    (`markdown.clean_characters`). The code itself is left as written.

    Only lines that start with ``` as written were neutralized: a code line that is ``` behind a zero-width space, a
    private-use character or a wide space, or after a form feed, was no fence line here, and once `clean_text` had removed
    the character (or made it a line break) the line closed the block and the code after it lost its whitespace
    (Pinned by: test_text_html.py::TestCodeBlockWithFenceInside::test_fence_line_behind_a_character_that_cleaning_removes).
    """
    if "```" not in code and "```" not in clean_characters(code):
        return code
    lines = _CODE_LINE_END.split(code)
    for index in range(0, len(lines), 2):
        backtick = _BACKTICK.search(lines[index])
        if backtick is not None and clean_characters(lines[index]).lstrip().startswith("```"):
            lines[index] = lines[index][:backtick.start()] + "\\" + lines[index][backtick.start():]
    return "".join(lines)


def _is_code_fence(line: str) -> bool:
    """Is this rendered line the fence of a code block written here: the key, after nothing but quote marks
    (Pinned by: test_text_html.py::TestTextThatLooksLikeAFence::test_line_that_only_ends_with_the_key_of_a_fence_is_text)."""
    return line.endswith(_CODE_FENCE) and not line[:-len(_CODE_FENCE)].strip("> \t")


# A closing strikethrough mark put right against an opening one (`_settle_strikes`): the key of the closing mark, the emphasis
# marks and the end of a link (`](address)`; an address holds no parenthesis or whitespace, `_inline.link_target`) that its
# tildes were moved out of, the four tildes, the start of a link and the emphasis marks that the opening tildes were moved out
# of, and the key of the opening mark.
_STRUCK_JOINT = re.compile(
    re.escape(STRIKE_KEY) + r"((?:\*|\]\([^()\s]*\))*)~~~~((?:\[|\*)*)" + re.escape(STRIKE_KEY))
# A lone backslash of the text right before an opening strikethrough mark, which it would escape (`C:\~~old~~`, as
# `_inline.before_mark` for the other formats) (Pinned by:
# test_inline_formatting.py::TestTextRightBeforeAMark::test_struck_text_after_a_backslash).
_BACKSLASH_BEFORE_STRIKE = re.compile(r"(?<!\\)(?:\\\\)*+\\(?=~~[\[*]*" + re.escape(STRIKE_KEY) + ")")


def _settle_strikes(text: str) -> str:
    """The rendered text with the key taken off its strikethrough marks (`STRIKE_KEY`), and a closing mark that the rendering
    put right against an opening one (`~~a~~~~b~~`) joined into one pair (`~~ab~~`). Four tildes in a row are not a
    strikethrough in GFM, and whether anything is written between two runs is only known once they are rendered: a heading,
    list item or paragraph with nothing in it, or one drawn inline (in a heading, a table cell, an `<ol>` that holds it
    directly), puts no break between the runs around it (Pinned by:
    test_audit_web_fixes.py::TestStrikethroughAroundBlocks::test_runs_with_nothing_rendered_between_them_are_one_pair,
    test_struck_blocks_never_leave_marks_against_each_other). The key tells these marks from tildes of the document.

    The tildes of a mark need not sit against its key: half of a pair at the edge of an emphasis or link span is moved out of
    it (`_inline._without_edge_strike`) while the key stays inside, so the emphasis marks and the end of a link that the
    rendering wrote between them (`_STRUCK_JOINT`) are kept and only the tildes go. A struck italic link and the struck text
    after it gave `~~*old* [*terms*](https://e.com/)~~~~2023~~`
    (Pinned by: test_audit_web_fixes.py::TestAdjacentStruckRuns::test_runs_joined_around_the_end_of_a_link_or_emphasis).
    """
    if STRIKE_KEY not in text:
        return text
    text = _STRUCK_JOINT.sub(r"\1\2", text)
    return _BACKSLASH_BEFORE_STRIKE.sub(r"\g<0>\\", text).replace(STRIKE_KEY, "")


def _settle_fences(text: str) -> str:
    """The rendered text of a document with the key taken off the fences of its code blocks (`_CODE_FENCE`), and with the
    backtick lines of its text that open a fence which is never closed neutralized (`markdown.escape_unpaired_fences`) —
    looked for only in the text between the code blocks, so no line of text is ever paired with the fence of a real block.
    The text comes back with its characters cleaned as `clean_text` will clean them, so both see the same fence lines.

    `clean_text` cannot tell a paragraph that is "```" from the fence of a `<pre>`: it paired the paragraph with the opening
    fence of the code block after it, so the code lost its whitespace and the closing fence was neutralized as the unpaired
    one — the same inside a quote (Pinned by: test_text_html.py::TestTextThatLooksLikeAFence). Text fences that pair with each
    other between two code blocks stay a code block, as in every other format (docs/decisions/core.md). The two fences of
    a code block are the same line (the same quote marks before the key); a fence line whose next fence line is not —
    none is written so, but a block may be folded onto one line — is text like the rest
    (Pinned by: test_text_html.py::TestTextThatLooksLikeAFence::test_fence_line_left_without_its_pair_is_text).
    A document without a code block is settled too: it may be one body part of a mail, and its unpaired line was paired
    with the fence of the code block of the next part once the parts were joined
    (Pinned by: test_text_html.py::TestTextThatLooksLikeAFence::test_fence_paragraph_of_one_mail_part_before_the_code_block_of_the_next).
    The strikethrough marks are settled first (`_settle_strikes`).
    """
    lines = _settle_strikes(text).split("\n")
    fences = [index for index, line in enumerate(lines) if _is_code_fence(line)]
    settled: list[str] = []
    start = 0  # where the text after the last code block starts
    position = 0
    while position < len(fences):
        opening = fences[position]
        closing = fences[position + 1] if position + 1 < len(fences) else None
        if closing is None or lines[closing] != lines[opening]:
            position += 1
            continue
        settled += escape_unpaired_fences(lines[start:opening])
        settled += lines[opening:closing + 1]
        start = closing + 1
        position += 2
    settled += escape_unpaired_fences(lines[start:])
    return "\n".join(settled).replace(_CODE_FENCE, "```")


# Elements that render themselves without being descended into. For elements not listed here `_render_nodes` descends into the children.
_LEAF_RENDERERS = {
    "br": lambda node, list_depth: "\n",
    "img": lambda node, list_depth: "",
    "table": lambda node, list_depth: f"\n\n{_render_table(node)}\n\n",
    "pre": _render_code_block,
    "ul": lambda node, list_depth: f"\n\n{_render_list(node, list_depth)}\n\n",
    "ol": lambda node, list_depth: f"\n\n{_render_list(node, list_depth)}\n\n",
    **dict.fromkeys(_HEADINGS, _render_heading),
}


def _render_list(node: Tag, list_depth: int) -> str:
    # The lists being drawn inside one another count too, not only the indentation: a list inside a quote block of an item is
    # drawn by the quote at the item's own depth, and `<ul><li>a<blockquote>` repeated 800 times (unclosed) hit the recursion
    # limit (Pinned by: test_core_html.py::TestListInsideAQuoteInsideAnItem::test_deeply_nested_quotes_and_lists_stay_bounded).
    if list_depth >= _MAX_LIST_DEPTH or _list_nesting.get() >= _MAX_LIST_DEPTH:
        return f"{_list_indent(list_depth)}- {' '.join(node.get_text(' ').split())}"
    token = _list_nesting.set(_list_nesting.get() + 1)
    try:
        return _render_list_items(node, list_depth)
    finally:
        _list_nesting.reset(token)


def _list_indent(list_depth: int) -> str:
    """What stands before the marker of a list line: two spaces per level, and inside a table cell, whose leading spaces are
    removed, the level mark DOCX, PPTX, HWP/HWPX and ODF write there (`_lists.cell_level_mark`, `└ `): the levels of a list in a
    cell were all one, `1. Design<br>1. Schema review<br>2. API draft<br>2. Build`
    (Pinned by: test_core_html.py::TestNestedListInsideATableCell::test_levels_of_a_list_in_a_cell_are_marked)."""
    return cell_level_mark(list_depth) if _in_cell.get() else "  " * list_depth


def _render_list_items(node: Tag, list_depth: int) -> str:
    lines = []
    ordered = node.name == "ol"
    entries = _list_entries(node)
    # Numbers follow the source: `start`, the counting-down `reversed` (starting at the item count), an item's `value`, and the letter /
    # Roman numeral `type` (Pinned by: test_text_html.py::TestOrderedListNumbers).
    step = -1 if ordered and node.has_attr("reversed") else 1
    number = _list_number(node.get("start"))
    if number is None:
        number = sum(1 for item in entries if isinstance(item, Tag) and item.name == "li") if step < 0 else 1
    shape = _LIST_NUMBER_SHAPES.get(str(node.get("type", "")).strip())
    # Items of a Confluence checklist (li class="checked") and a Notion to-do list (div.checkbox-on / checkbox-off in the li) carry their
    # done state as the same symbols as form checkboxes — the done state used to be lost
    # (Pinned by: test_core_html.py::TestConfluenceTaskList, test_core_html_blocks.py::TestNotionToDoList)
    classes = node.get_attribute_list("class")
    task_list = "inline-task-list" in classes
    to_do_list = "to-do-list" in classes
    for item in entries:
        if isinstance(item, str):
            lines.append(f"{_list_indent(list_depth)}- {item}")  # text outside the items. No number is written
            continue
        if item.name in {"ul", "ol"}:
            lines.append(_render_list(item, list_depth + 1))
            continue
        if item.name != "li":
            lines.append(f"\n{_render(item, list_depth).strip()}\n")  # a table or code block outside the items
            continue

        # Nested lists belonging to this item: not only direct children but also ones wrapped in div / p. Missing a wrapped one merges it
        # into the item text as the single line "- 하위 1 - 하위 2" (sub 1, sub 2). Lists of deeper items and lists inside table cells are
        # handled when those are rendered.
        # Each nested list is detached leaving a placeholder in its place, the item text is drawn, and the text is then split at the
        # placeholders to put the lists back in source order.
        # The detached lists are restored after drawing — a table with tables inside its cells draws the same cell twice
        # (`_render_table`), and the second drawing saw only the placeholder text and rejected the whole document with an IndexError
        # (Pinned by: test_core_html.py::TestNestedListInsideATableCell).
        # A list inside a quote block of the item stays in the quote, which draws it (Pinned by:
        # test_core_html.py::TestListInsideAQuoteInsideAnItem).
        nested = _nearest(item, wanted={"ul", "ol"}, stop={"li", "table", "blockquote"})
        slots = [_ListSlot(f"{_LIST_SLOT_OPEN}{index}{_LIST_SLOT_CLOSE}") for index in range(len(nested))]
        # Swapped through `_replace` (one position lookup per parent): `replace_with` per list took 6.4 seconds for one item
        # with 20,000 lists (Pinned by: test_audit_html_text.py::TestManyListsOrTablesSetAsideWhileTheirParentIsRendered)
        places: _Places = {}
        for child, slot in zip(nested, slots, strict=True):
            _replace(child, slot, places)
        try:
            pieces = _item_pieces(_item_blocks(_render_children(item, list_depth)), len(nested))
        finally:
            for child, slot in zip(nested, slots, strict=True):
                _replace(slot, child, places)
        # A code block, table or quote block of several lines opens the item on the line below. Text that only starts like one
        # (`| a | b |`, `` ```js ``) is a single line and stays on the bullet line, a fence escaped — it was moved under an empty bullet
        # (Pinned by: test_core_html.py::TestItemTextStartingLikeABlock). The text is looked at as it will be cleaned: behind a
        # zero-width space the fence was not seen (Pinned by: test_text_html.py::TestTextThatLooksLikeAFence::
        # test_item_text_that_starts_with_a_fence_behind_a_character_that_cleaning_removes).
        first = pieces.pop(0) if pieces and isinstance(pieces[0], str) and not _is_drawn_block(pieces[0]) else ""
        # A table drawn as HTML that opens a nested item stays on its bullet line, on one line: the bullet left empty is
        # stripped of its indentation as a bare marker, and the nested item came out as one of the outer list (`- a\n-`) with
        # the table outside both (Pinned by: test_core_html.py::TestItemTextStartingLikeABlock::
        # test_html_table_opening_a_nested_item_stays_in_it).
        if not first and list_depth and pieces and isinstance(pieces[0], str) and _is_html_drawn_table(pieces[0]):
            first = " ".join(pieces.pop(0).split("\n"))
        if "`" in first and clean_characters(first).lstrip().startswith("```"):
            first = "\\" + first

        # Markdown numbered lists use digits only. A letter number is written after a bullet — it has to stay a list line for the nested
        # indentation to be kept.
        marker = "-"
        if ordered:
            number = _list_number(item.get("value"), number)
            marker = f"- {format_number(number, shape)}." if shape else f"{number}."
        if task_list:
            marker += f" {_CHECKED if 'checked' in item.get_attribute_list('class') else _UNCHECKED}"
        elif to_do_list and (box := item.find(class_=["checkbox-on", "checkbox-off"], recursive=False)) is not None:
            marker += f" {_CHECKED if 'checkbox-on' in box.get_attribute_list('class') else _UNCHECKED}"
        if marker == "-" and not first and not pieces and not nested:
            # An item with nothing to write: an icon link, a separator, a slot a script fills. Its lone `-` said nothing (2,800
            # on 527 of 2,300 saved pages). A number or a check box says something by itself and stays
            # (Pinned by: test_core_html_blocks.py::TestItemsWithNothingToWrite)
            continue
        lines.append(_item_text(f"{_list_indent(list_depth)}{marker} {first}".rstrip(), pieces, nested, list_depth))
        number += step
    return "\n".join(line for line in lines if line.strip()).rstrip("\n")  # leading whitespace is the indentation of nested lists


def _is_drawn_block(block: str) -> bool:
    """Is this item block a code block, table or quote block (`_item_blocks`), which takes more than one line, not a line of text
    that starts with a fence or `|`. A quote of several lines on the bullet line kept only its first line in the item: the
    second line (`> second`) started a quote outside the list and split it
    (Pinned by: test_core_html.py::TestItemTextStartingLikeABlock::test_quote_of_several_lines_at_the_start_of_an_item_goes_below).
    A table drawn as HTML (`<table>`, for merged cells) is one too, and only one so drawn (`_is_html_drawn_table`)."""
    return "\n" in block and (block.startswith(_DRAWN_BLOCK_STARTS) or _is_html_drawn_table(block))


def _item_pieces(blocks: list[str], nested_count: int) -> list[str | int]:
    """Split the item blocks at the nested-list placeholders into text blocks (str) and nested-list indices (int), in source order. A
    placeholder inside a code block or table does not split the block; it goes after that block. Lists whose placeholder vanished while
    drawing go last (the old order)."""
    pieces: list[str | int] = []

    for block in blocks:
        if _is_drawn_block(block):
            pieces.append(_LIST_SLOT.sub("", block))
            pieces.extend(int(found) for found in _LIST_SLOT.findall(block))
            continue
        for position, part in enumerate(_LIST_SLOT.split(block)):
            if position % 2:
                pieces.append(int(part))
            elif part.strip():
                pieces.append(part.strip())

    seen = {piece for piece in pieces if isinstance(piece, int)}
    pieces.extend(index for index in range(nested_count) if index not in seen)
    return pieces


def _item_text(line: str, pieces: list[str | int], nested: list[Tag], list_depth: int) -> str:
    """Append the text blocks and nested lists after the item line, in source order.

    Previously, after the nested lists were detached, all the remaining text was drawn as the item line and blocks and the nested lists
    were appended last, so text after a nested list ('작성 후 서명합니다.' — "fill in, then sign.") moved ahead of the sub-items
    (Pinned by: test_core_text_and_mail.py::TestTextAfterANestedList). A second paragraph, code block or table inside an item is placed
    under the item as a block set off by a blank line — merged into one line, a multi-line command gets joined with spaces. A nested list
    goes on the line right below an item line or a list, and after a blank line when it follows a block. An item that ends with a block is
    set off from the next item by a blank line.
    """
    text, previous = line, "line"

    for piece in pieces:
        if isinstance(piece, int):
            rendered = _render_list(nested[piece], list_depth + 1)
            if not rendered.strip():
                continue
            text += ("\n" if previous in ("line", "list") else "\n\n") + rendered
            previous = "list"
        else:
            text += "\n\n" + piece
            previous = "block"
    return text + "\n" if previous == "block" else text


def _list_entries(node: Tag) -> list[Tag | str]:
    """The contents of a list in document order: items (li), nested lists / tables / code blocks placed directly outside the items, and
    text outside the items (consecutive text is one chunk).

    Reading only the direct `<li>` children silently lost the nested list in `<ul><li>상위</li><ul>…</ul></ul>` (상위 = parent), items
    wrapped in `<div>`, and text outside the items (common in old editors and hand-written HTML). Wrapping elements are unwrapped. A stack
    is used instead of recursion (same reason as `_nearest`)
    (Pinned by: test_text_html.py::TestListContentOutsideItems).
    """
    entries: list[Tag | str] = []
    loose: list[str] = []

    def flush() -> None:
        text = " ".join("".join(loose).split())
        loose.clear()
        if text:
            entries.append(text)

    stack: list[object] = list(reversed(node.contents))
    while stack:
        child = stack.pop()
        if child is None:  # the spot where a block ended. Break here so it does not join the text that follows
            flush()
        elif isinstance(child, NavigableString):
            loose.append(str(child))
        elif isinstance(child, Tag):
            if child.name in {"li", "ul", "ol", "table", "pre"}:
                flush()
                entries.append(child)
            else:
                if child.name in _BLOCK_TAGS or child.name == "br":
                    flush()
                    stack.append(None)
                stack.extend(reversed(child.contents))
    flush()
    return entries


def _split_at_fenced(text: str) -> list[str]:
    """The text split at its code blocks: text, block, text, block …, text. A block is a code block written here (from a
    line that is `_CODE_FENCE` to the next such line) or lines of text that read as one (from a line that is "```" to the next
    line that starts with "```") — what splitting with the lazy pattern `(```\\n.*?\\n```)` gave, except that:

    - lines of text are never paired with the fence of a code block or across one: "```" before a `<pre>` took the opening
      fence of the block for its closing line
      (Pinned by: test_text_html.py::TestTextThatLooksLikeAFence::test_fence_text_in_a_list_item_next_to_a_code_block);
    - a fence is looked for at the start of a line only: the opening fence of a code block inside a quote (`> ```) was
      taken, without its quote mark, with the lines down to the next code block of the item, and the quote and that block
      came out in pieces
      (Pinned by: test_text_html.py::TestTextThatLooksLikeAFence::test_code_block_in_a_quote_in_a_list_item_before_another_code_block).

    The pattern read on to the end of the text for every opening that has no closing: 20,000 of them in one list item
    (156KB) took 6 seconds. Once an opening finds no closing before the next code block, no later one before that block can
    (Pinned by: test_audit_html_text.py::TestListItemWithManyUnpairedFenceLines).
    """
    pieces: list[str] = []
    position = 0
    block = _line_start(text, f"{_CODE_FENCE}\n", 0)  # the next code block written here
    plain = _line_start(text, "```\n", 0)  # the next line of text that may open a block

    while block >= 0 or plain >= 0:
        if 0 <= plain and (block < 0 or plain < block):
            limit = block if block >= 0 else len(text)
            end = text.find("\n```", plain + 4, limit)
            if end < 0:
                plain = _line_start(text, "```\n", limit)
                continue
            start, stop = plain, end + 4
        else:
            end = text.find(f"\n{_CODE_FENCE}", block + len(_CODE_FENCE))
            if end < 0:
                break
            start, stop = block, end + 1 + len(_CODE_FENCE)
        if start < position:
            break  # both are looked for from `position` on; a piece that starts before it would never let the loop end
        pieces += [text[position:start], text[start:stop]]
        position = stop
        # Looked for again only when the last one found lies behind: none found (-1) stays none. Looked for again after every
        # code block, one item of 40,000 `<pre>` blocks and no fence line of text (507 KB) read on to its end 40,000 times, 21 s
        # (Pinned by: test_audit_html_text.py::TestListItemWithManyUnpairedFenceLines::test_many_code_blocks_take_linear_time).
        if 0 <= block < position:
            block = _line_start(text, f"{_CODE_FENCE}\n", position)
        if 0 <= plain < position:
            plain = _line_start(text, "```\n", position)
    pieces.append(text[position:])
    return pieces


def _line_start(text: str, mark: str, position: int) -> int:
    """Where `mark` is next found at the start of a line, from `position` on; -1 if nowhere."""
    while True:
        found = text.find(mark, position)
        if found <= 0 or text[found - 1] == "\n":
            return found
        position = found + 1


# The first characters of the item blocks drawn on several lines (`_is_drawn_block`, `_item_blocks`): a code block, a Markdown
# table, a quote block. A table drawn as HTML is told by its whole shape (`_is_html_drawn_table`).
_DRAWN_BLOCK_STARTS = ("```", "|", ">")


def _is_html_drawn_table(paragraph: str) -> bool:
    """Is this paragraph a table drawn as HTML (`TableGrid.render`, for merged cells): a `<table>` line, `<tr>…</tr>` lines, a
    `</table>` line, as nothing but the drawing writes them (the text of its cells is escaped and holds no line break). Taken
    by its first characters, item text that starts with the words `<table>` or `<tablet>` (`&lt;table&gt;`) was moved under an
    empty bullet with its lines kept, and so inside a table cell (Pinned by: test_core_html.py::TestItemTextStartingLikeABlock::
    test_item_text_that_starts_with_a_table_tag_stays_on_the_bullet_line)."""
    if not paragraph.startswith("<table>\n") or not paragraph.endswith("\n</table>"):
        return False
    rows = paragraph[len("<table>\n"):-len("\n</table>")].split("\n")
    return all(row.startswith("<tr>") and row.endswith("</tr>") for row in rows)


def _item_blocks(text: str) -> list[str]:
    """Split a list item's content into blocks. Code blocks, tables and quote blocks (every line starting with `>`) keep their
    line structure; in other paragraphs whitespace is collapsed to single spaces. A quote block in an item was folded onto one
    line, its nested list and all (`> - b > - c`) (Pinned by: test_core_html.py::TestListInsideAQuoteInsideAnItem). So was a
    table drawn as HTML, onto the bullet line when it opened the item
    (Pinned by: test_core_html.py::TestItemTextStartingLikeABlock::test_html_table_in_an_item_keeps_its_lines)."""
    blocks = []
    for position, part in enumerate(_split_at_fenced(text)):
        if position % 2:
            blocks.append(part)
            continue
        for paragraph in _BLANK_LINES.split(part):
            if paragraph.strip():
                kept = (paragraph.lstrip().startswith("|") or _is_html_drawn_table(paragraph.strip())
                        or all(line.lstrip().startswith(">") for line in paragraph.strip().split("\n")))
                blocks.append(paragraph.strip() if kept else " ".join(paragraph.split()))
    return blocks


def _is_name_cell(cell: Tag) -> bool:
    """Whether a cell is written as the name of a column: a th, or a td whose whole text is bold."""
    if cell.name == "th":
        return True
    text = cell.get_text(strip=True)
    return bool(text) and any(bold.get_text(strip=True) == text for bold in cell.find_all(["b", "strong"], limit=4))


def _render_table(table: Tag) -> str:
    caption_text = "\n\n".join(text for caption in _own_captions(table) if (text := _title_text(caption)))
    rows = _table_rows(table)
    if (_is_one_column_box(rows) or _is_layout_table(rows)) and _layout_depth.get() < _MAX_LAYOUT_DEPTH:
        rendered = _render_layout_table(rows)
        return f"{caption_text}\n\n{rendered}" if caption_text else rendered
    header_count = _header_row_count(table, rows)
    marks = _indent_marks(rows, header_count)

    spans = spans_left()
    grid, header, placed_rows = _table_grid(rows, header_count, embedding=False, marks=marks)
    # A table drawn into a cell of another table is not cut: the cell text is reworked there.
    room = None if _in_cell.get() else _table_room.get()
    # A header that says nothing (cells for an icon each, a row of empty th kept for the widths) names no column: the table
    # is drawn without one. The empty rows are left out of the drawing, so the first row of data was written as the
    # names of the columns: `| Kim | 90 |` over `| Lee | 80 |` (Pinned by:
    # test_text_html.py::TestHeaderRowsOfThOnlyTables::test_a_header_without_text_names_no_column).
    # Only a header with a cell for more than one column: one empty cell across the table is a gap over a title row or a
    # row of links, read as before (a real page: the title stayed a line over its table).
    header_cells = header.rows() if header_count and any(len(_row_cells(row)) > 1 for row in rows[:header_count]) else []
    blank_header = bool(header_cells) and not any(value and value.strip() for row in header_cells for value in row)
    if blank_header:
        # The names of the columns may stand in the row under an empty one (a row of empty th for the widths, an empty
        # thead, then the names as th or in bold): that row is the header, as before.
        below = next((row for row in rows[header_count:] if any(cell.get_text(strip=True) for cell in _row_cells(row))), None)
        blank_header = below is None or not all(_is_name_cell(cell) for cell in _row_cells(below))
    if blank_header:
        header_count = 0
    titles = _header_titles(grid.rows(), rows, header_count, placed_rows) if header_count > 1 else []
    if header_count - len(titles) <= 1 < header_count:
        # When the header rows are just a title row + one row, there is nothing to merge. The grid drawing (`render_table`, `TableGrid`)
        # moves the title out as a paragraph above the table.
        header_count = 1
    if header_count > 1:
        # Join a multi-row header ("요금" (rate) above "정가" / "할인가" (list price / discount price)) top to bottom per column into one
        # row, so the LLM reads each column's meaning in one go.
        # In this case it is a Markdown table (horizontal spans in the body go in the first cell only).
        # The table title rows at the very top (`_header_titles`) are not merged but moved out as paragraphs above the table — the title
        # used to be attached to every column name
        # (Pinned by: test_text_html.py::TestTitleRowInsideMultiRowHeader).
        columns = zip(*header.rows()[len(titles):], strict=False)
        merged = [" ".join(dict.fromkeys(value for value in column if value)) for column in columns]
        # The grid is built without the rows that have no cells at all (an empty tr in thead). The header rows must be counted on the grid
        # as well, or the first data row gets cut off with them
        # (Pinned by: test_quality.py::test_html_empty_header_row_does_not_swallow_the_first_data_row).
        header_rows = sum(1 for index in range(header_count) if index in placed_rows)
        rendered = "\n\n".join([*titles, render_table([merged, *grid.rows()[header_rows:]], room=room)])
        drawn = grid
    else:
        headless = blank_header or (header_count == 0 and _names_values_in_pairs(rows))
        rendered, drawn = grid.render(headless=headless, room=room), grid  # an HTML table if horizontal spans remain (markdown.TableGrid)
        if any(_inner_tables(cell) for row in rows for cell in _row_cells(row)) and (
                _is_html_table(rendered) or _mostly_nested_tables(rows)):
            # If it is already an HTML table, tables inside cells are kept as one-line HTML tables (`TableGrid.embed`, same shape as
            # HWP / HWPX / DOCX). A Markdown table cannot hold a table in a cell, so the whole outer table would have to become HTML;
            # it is flattened into cell text as before instead — the shape of infoboxes and wiki tables is not changed. But in a
            # name | value table whose text is at least half inner tables (`_is_layout_table`) the inner table is the main content and
            # flattening it into one line loses most of the rows and columns, so it is switched to an HTML table
            # (Pinned by: test_text_html.py::TestLayoutTables::
            # test_tables_inside_the_cells_of_an_html_form_keep_their_rows_and_columns,
            # test_data_table_with_a_small_nested_table_in_one_cell_stays_a_table,
            # test_name_value_table_whose_text_is_mostly_a_nested_table_keeps_both_structures).
            # The grid is built again with its inner tables, and the first one is dropped: its spans are given back to the
            # conversion's span budget first, so the table is charged once (Pinned by:
            # test_core_html.py::TestSpanBudgetOfFrontParts::test_a_table_is_charged_once)
            restore_spans(spans)
            drawn = _table_grid(rows, header_count, embedding=True, marks=marks)[0]
            rendered = drawn.render(headless=headless, room=room)

    # Rows dropped by the grid cell limit are warned about once at the end of the document, with the same wording as the other formats
    # (`_notation.omitted_rows_warning`) — the lower rows of an 'Excel download' HTML with very many rows vanished without a warning
    # (Pinned by: test_core_html.py::TestRowsLeftOutByTheGridLimit).
    omitted = _omitted_rows.get()
    if omitted is not None:
        omitted.append(drawn.omitted_rows())
    return f"{caption_text}\n\n{rendered}" if caption_text else rendered


def _header_titles(grid_rows: list[list[str]], rows: list[Tag], header_count: int, placed_rows: set[int]) -> list[str]:
    """Text of the table title rows at the top of a multi-row header. Only rows without vertical spans are considered, and the decision is
    `markdown.table_title` (same rules as grid drawing: a row with a single filled cell, a unit / basis note row, and in a two-column
    table only when what is below is a header or numbers). The last header row is never a title.
    Deliberate: in a two-column table only multi-word text is a title — a single word ('요금', rate) is merged as the parent header of
    '정가 | 할인가' (list price | discount price)
    (Pinned by: test_text_html.py::TestLayoutTables::test_name_value_table_whose_nested_table_has_a_two_row_header_stays_a_layout,
    TestTitleRowInsideMultiRowHeader::test_two_column_table_with_a_spanning_title_row)."""
    placed = [index for index in range(len(rows)) if index in placed_rows]  # grid row position → table row index
    keep = [col for col, column in enumerate(zip(*grid_rows, strict=False)) if any(cell.strip() for cell in column)]
    titles: list[str] = []

    for position, index in enumerate(placed[:min(header_count - 1, len(grid_rows) - 1)]):
        if index >= header_count - 1 or any(_row_span(cell, rows, index) > 1 for cell in _row_cells(rows[index])):
            break
        below = [[row[col] for col in keep] for row in grid_rows[position + 1:position + 2 + _HEADER_PROBE_ROWS]]
        title = table_title([grid_rows[position][col] for col in keep], below)
        if title is None or (len(keep) == 2 and " " not in title.strip()):
            break  # a one-word cell ('요금') in a two-column table is the parent header of the two cells below ('정가', '할인가'), so it is merged
        titles.append(title)
    return titles


def _indent_marks(rows: list[Tag], header_count: int) -> dict[int, str]:
    """First-column cell of a body row (`id`) → indent level mark (`└ `, `└─ `, `_lists.cell_level_mark` — the same marks as list levels
    inside a table cell).

    Financial statements and budgets show sub-accounts by indenting with `&nbsp;` or padding, but leading whitespace in cell text is
    stripped when the table is built, so '매출원가' (cost of sales) and its sub-account '재료비' (materials) read as the same level. The
    leading `&nbsp;` / full-width spaces and the inline CSS indentation (padding-left, text-indent, margin-left) of the first-column cells
    are measured, and only cells deeper than the shallowest cell in that column are marked, by depth rank — a table that gives every cell
    the same padding is unchanged. Cells that look like numbers are not touched
    (Pinned by: test_text_html.py::TestIndentedLabelsInTables).

    A one-column table, a cell spanning all columns and a cell holding blocks (a heading, a list, two or more paragraphs) are layout
    boxes, not label cells, so they are not measured — a mail body cell that differed only in padding became '└ ## 결재 요청 알림'
    (Pinned by: test_core_html_layout_cells.py::TestIndentMarksOnlyForLabelCells).
    """
    width = max((sum(_span(cell, "colspan") for cell in _row_cells(row)) for row in rows), default=0)
    if width < 2:
        return {}
    depths: dict[int, float] = {}
    covered_until = 0  # last row whose first column is covered by a rowspan from a row above, + 1

    for index, row in enumerate(rows):
        cells = _row_cells(row)
        if not cells or index < covered_until:
            continue
        first = cells[0]
        covered_until = index + _row_span(first, rows, index)
        if index < max(header_count, 1) or _span(first, "colspan") >= width or _holds_blocks(first):
            continue  # with no header row the first row is the header (`render_table`)
        text = " ".join(first.get_text(" ").split())
        if text and not _NUMBER_TEXT.fullmatch(text):
            depths[id(first)] = _indent_depth(first)
    if not depths:
        return {}

    base = min(depths.values())
    deeper = sorted({round(depth - base) for depth in depths.values() if depth - base >= 2})
    ranks = {depth: rank for rank, depth in enumerate(deeper, start=1)}
    return {key: cell_level_mark(min(ranks[round(depth - base)], _MAX_INDENT_RANK))
            for key, depth in depths.items() if round(depth - base) in ranks}


def _table_grid(rows: list[Tag], header_count: int, *, embedding: bool,
                marks: dict[int, str] | None = None) -> tuple[TableGrid, TableGrid, set[int]]:
    """The table's grid, a grid of the header rows only (horizontally spanned cells filled in as well), and the indices of the rows that
    have cells placed in them. With `embedding`, tables inside cells are handed to the grid.
    `marks` maps a cell (`id`) → the indent level mark to put before the cell text (`_indent_marks`)."""
    grid = TableGrid()
    header = TableGrid()
    placed_rows: set[int] = set()
    for row_index, row in enumerate(rows):
        for cell in _row_cells(row):
            # A rowspan longer than the table's remaining rows is cut at the end of the table, as browsers do. `rowspan=99` produced 97
            # empty rows (Pinned by: test_text_html.py::test_html_rowspan_longer_than_the_table_does_not_add_empty_rows). It is cut
            # at the end of its row group too (`_row_span`): a body cell reached into the tfoot total row
            # (Pinned by: test_audit_web_fixes.py::TestRowspanStopsAtItsRowGroup).
            text, col_span = _cell_text(cell, embed_into=grid if embedding else None), _span(cell, "colspan")
            if marks and id(cell) in marks and text:
                text = marks[id(cell)] + text
            row_span = _row_span(cell, rows, row_index)
            grid.place_next(row_index, text, row_span=row_span, col_span=col_span)
            placed_rows.update(range(row_index, row_index + row_span))
            if row_index < header_count:
                # The header grid is a second drawing of the header rows (for joining them), not more spans of the
                # document: it does not use up the conversion's span budget
                left = spans_left()
                header.place_next(row_index, text, row_span=min(row_span, header_count - row_index), col_span=col_span,
                                  fill_horizontal=True)
                restore_spans(left)
    return grid, header, placed_rows


def _embedded_grid(table: Tag) -> TableGrid | None:
    """Grid of a table to be handed to a cell. None for what cannot be drawn as a one-line HTML table inside the outer cell (caption,
    multi-row header, layout table, deep nesting) — only the text is flattened into one line as before."""
    rows = _table_rows(table)
    if _embed_depth.get() >= _MAX_EMBED_DEPTH or not _has_one_row_header(table, rows) or _is_layout_table(rows):
        return None
    header_count = _header_row_count(table, rows)

    token = _embed_depth.set(_embed_depth.get() + 1)
    try:
        return _table_grid(rows, header_count, embedding=True)[0]
    finally:
        _embed_depth.reset(token)


def _render_layout_table(rows: list[Tag]) -> str:
    """Layout table: flatten the cells into blocks in top-to-bottom, left-to-right order; inner tables are each rendered as tables."""
    token = _layout_depth.set(_layout_depth.get() + 1)
    try:
        cells = [_render_children(cell, list_depth=0).strip()
                 for row in rows for cell in row.find_all(["td", "th"], recursive=False)]
    finally:
        _layout_depth.reset(token)
    return "\n\n".join(cell for cell in cells if cell)


def _cell_text(cell: Tag, *, embed_into: TableGrid | None = None) -> str:
    """Text of a cell. A line break inside a cell (`<br>`) is emitted by `_render` as a newline and written as `<br>` by `render_table`.
    Turning it into a newline character here beforehand lets the whitespace cleanup of text nodes collapse it into a space
    (`A-100<br>B-200` → `A-100 B-200`)
    (Pinned by: test_text_html.py::TestHtmlInlineRendering::test_line_break_inside_a_table_cell_is_kept).

    Headings and code blocks inside a cell (`<h2>`, `<pre>`) are kept as text and line breaks, without the `#` / ``` marks (`_in_cell`).
    Left with their marks they became `| ## 칸제목 |` (칸제목 = cell heading) and ```` ```<br>x=1 ````
    (Pinned by: test_core_word_lists_cell_blocks_and_mail_lines.py::TestHeadingAndCodeInsideATableCell).

    A table inside the cell becomes a placeholder handed to that grid when `embed_into` is given; when it is not given, or the table
    cannot be handed over, only its text is kept on one line. The document tree is restored after drawing — it must be possible to draw
    the same cell twice (flattened, and embedded) (`_render_table`).
    """
    stand_ins: list[tuple[NavigableString, Tag]] = []
    places: _Places = {}  # swapped through `_replace`, like the nested lists of a list item (`_render_list`)
    for nested in _nearest(cell, wanted={"table"}, stop=set()):
        grid = _embedded_grid(nested) if embed_into is not None and len(_table_rows(nested)) > 1 else None
        placeholder = embed_into.embed(grid) if embed_into is not None and grid is not None else ""
        stand_in = NavigableString(placeholder or _apart_from_the_text_beside(_flat_table_text(nested), nested, cell))
        _replace(nested, stand_in, places)
        stand_ins.append((stand_in, nested))
    token = _in_cell.set(True)
    try:
        return _render_children(cell, list_depth=0).strip()
    finally:
        _in_cell.reset(token)
        for stand_in, nested in stand_ins:
            _replace(stand_in, nested, places)


def _apart_from_the_text_beside(text: str, table: Tag, cell: Tag) -> str:
    """The one line of a flattened table with a space where text of the cell runs up to the table (a table flattened before it
    included): the line ran into it, `Total:<table>…in1…` → `Total:in1`, `<table>…</table>units` → `in2units`. Only where that text
    is not already apart — a space at the end of the cell or of a strikethrough would be left inside the mark
    (Pinned by: test_core_html_layout_cells.py::TestNestedTableFlattenedIntoACell::test_text_beside_the_table_stays_apart)."""
    if not text:
        return text
    inside = table.find_all(string=True)
    before = _visible_text_beside(table, cell, backwards=True)
    after = _visible_text_beside(inside[-1] if inside else table, cell, backwards=False)
    if before[-1:].strip() and text[:1].strip():
        text = " " + text
    if after[:1].strip() and text[-1:].strip():
        text += " "
    return text


def _visible_text_beside(node: PageElement, cell: Tag, *, backwards: bool) -> str:
    """The nearest text of the cell before or after `node` that is not only strikethrough marks (`_html_dom` puts them in the
    tree as text), with those marks taken out; empty at the edge of the cell."""
    while (node := node.find_previous(string=True) if backwards else node.find_next(string=True)) is not None:
        # By identity: `in` compares tags by their whole content, which recursed through deeply nested tables
        if not any(parent is cell for parent in node.parents):
            return ""
        visible = str(node).replace("~~" + STRIKE_KEY, "").replace(STRIKE_KEY + "~~", "")
        if visible:
            return visible
    return ""


def _flat_table_text(table: Tag) -> str:
    """Turn an inner table that cannot be handed to the cell into one line of text: the caption and every cell, rendered inline the same
    way as a heading (`_inline_text`), joined with spaces.

    `get_text(" ")` inserts a space at every text node, so `매출 1<b>2</b>,345원` became `매출 1 2 ,345원` and `CO<sub>2</sub>` became
    `CO _2` (Pinned by: test_core_html_layout_cells.py::TestNestedTableFlattenedIntoACell).
    """
    parts = [_inline_text(caption) for caption in table.find_all("caption", recursive=False)]
    parts.extend(_inline_text(cell) if cell.find([*_HEADINGS, "blockquote"]) is None else " ".join(cell.get_text(" ").split())
                 for row in _table_rows(table) for cell in _row_cells(row))  # keeps heading / quote marks (`#`, `>`) out of the one line
    return " ".join(part for part in parts if part)


def _inline_text(node: Tag) -> str:
    """Text of a heading or table caption on one line. Uses the same inline rendering as body paragraphs — inserting a space at every text
    node split words and scripts at inline tags (`H<sub>2</sub>O` → `H _2 O`, `인사<em>발령</em>` → `인사 발령`). For a heading that
    holds a table, list or code block only the text is collected, so that Markdown syntax does not get mixed into the one line
    (Pinned by: test_text_html.py::TestHtmlInlineRendering::test_heading_and_caption_use_the_same_inline_rendering_as_paragraphs)."""
    if node.find(["table", "ul", "ol", "pre"]) is not None:
        return " ".join(node.get_text(" ").split())
    return " ".join(_render_children(node, list_depth=0).split())
