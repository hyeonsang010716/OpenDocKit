"""MathML and equations kept as pictures or scripts → LaTeX."""

import re
import unicodedata

from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from bs4.element import PageElement, PreformattedString

from opendockit.extractors._html_base import _BLOCK_TAGS, _HEADINGS, _Places, _replace
from opendockit.extractors._html_dom import _decompose_all, _text
from opendockit.extractors._mathml import MATH_IGNORED, base_child, binomials, has_bar, literal, mathml_structure, text_leaf


# MathML (`_put_math`): annotation encodings of the LaTeX the document wrote, the opening of Wikipedia's wrapper, script
# elements → marks, elements that are not text, and the maximum depth unfolded LaTeX-style (recursion).
_TEX_ENCODINGS = {"application/x-tex", "tex", "latex", "application/x-latex", "text/x-tex"}
_DISPLAY_STYLE = re.compile(r"\{\\displaystyle(?![A-Za-z])\s*")
_MAX_MATH_DEPTH = 50
# Page blocks that cannot appear inside an equation (`_maths_holding_page_blocks`).
_PAGE_BLOCKS_IN_MATH = [*_BLOCK_TAGS, *_HEADINGS, "table", "ul", "ol", "li", "pre"]


def _put_math(soup: BeautifulSoup) -> None:
    """Replaces MathML (`<math>`) with the same `$LaTeX$` notation as Office and Hangul (HWP) equations
    (`_omml.render_omml`). Joining only the characters read `r²π` as `r2π` and the fraction 3/4 as `34`
    (Pinned by: test_core_html.py::TestMathMl).

    The LaTeX the document wrote is used first: `<annotation encoding="application/x-tex">` (LaTeXML, MathJax) or, without it,
    `alttext` (Wikipedia's `{\\displaystyle …}` is stripped from either, `_unwrapped`) that is not a description in words. The
    whole element is replaced so that presentation MathML and the annotation text do not run together and give the same
    expression twice. With neither, the presentation MathML is unfolded LaTeX-style (`_mathml_latex`). The replacement method is
    the same as `_put_form_values` (in-place span, linear time).
    """
    for math in _maths_holding_page_blocks(soup):
        math.unwrap()
    # Equations inside an equation that was replaced: nothing of them is used. `clear()` only detaches the direct children, so
    # a `<math>` further down still had a parent and was converted again, each one walking everything below it
    # (Pinned by: test_audit_html_text.py::TestEquationsNestedInsideEquations)
    replaced: set[int] = set()
    for math in soup.find_all("math"):
        if id(math) in replaced:
            continue  # already replaced together with the outer equation
        replaced.update(id(inner) for inner in math.find_all("math"))
        latex = _math_source(math)
        if latex is None:
            latex = " ".join(_mathml_latex(math, 0).split())

        math.clear()
        math.attrs = {}
        math.name = "span"
        if latex:
            math.append(f"${latex}$")  # surrounding spacing stays as in the source (so no space appears before a comma)


# The classes MathJax 2 gives the element that shows a formula, or the display block around it, right before its
# `<script type="math/tex">`, as MathJax spells them (a page's own `mathjax` container is not one): the frames and display blocks
# of its HTML-CSS, SVG, CommonHTML, PreviewHTML and NativeMML outputs and the preview shown while it typesets. For a frame without
# the id MathJax gives it (`_mathjax_frame`).
_MATHJAX_FRAMES = frozenset({"MathJax", "MathJax_Display", "MathJax_SVG", "MathJax_SVG_Display", "MathJax_CHTML",
                             "MathJax_CHTML_Display", "mjx-chtml", "MJXc-display", "MathJax_PHTML", "MathJax_PHTML_Display",
                             "MJXp-display", "MathJax_MathML", "MathJax_Preview"})


def _put_tex_scripts(soup: BeautifulSoup) -> None:
    """Replaces the TeX of `<script type="math/tex">` (also `; mode=display`) with the same `$LaTeX$` notation, before scripts
    are removed. It is the input form of MathJax 2 and what kramdown (Jekyll, GitHub Pages) writes for `$…$` and `$$…$$`: in a
    page MathJax has not rendered, the formula is nowhere else, and it vanished with the scripts, with no warning
    (Pinned by: test_core_html.py::TestMathMl::test_tex_in_a_mathjax_script_is_the_formula). A formula that opens a fragment
    is taken out of the head the parser put it in (`_formulas_out_of_the_head`).

    A page saved after MathJax 2 ran has the rendered formula right before the script (`_mathjax_frame`). When it holds MathML
    (the assistive copy), it is replaced by that MathML, from which the formula is read; when it holds only the drawn glyphs,
    it is replaced by the TeX, which reads better than the glyphs one by one. Either way the script is dropped and the formula
    is read once: the glyphs beside the MathML were read as well unless the page marked them hidden (Pinned by:
    test_core_html.py::TestMathMl::test_mathjax_frame_is_found_by_its_id).

    The scripts of frames are removed together at the end (`_decompose_all`): removed one by one, each looked up its place among
    its siblings, and a paragraph of 20,000 formulas took 14 seconds where 10,000 took 3 (Pinned by:
    test_core_html.py::TestMathMl::test_many_mathjax_formulas_take_linear_time).
    """
    scripts = [script for script in soup.find_all("script", type=True)
               if str(script["type"]).strip().lower().startswith("math/tex")]
    _formulas_out_of_the_head(soup, scripts)
    framed: list[Tag] = []
    for script in scripts:
        tex = " ".join(_tex_without_comments(script.get_text()).split())
        frame = _mathjax_frame(script)
        math = None
        if frame is not None:
            framed.append(script)
            math = frame.find("math")
            if math is not None:
                math.extract()  # out of the frame, which then holds it alone
        target = script if frame is None else frame
        target.clear()
        target.attrs = {}
        # A display block MathJax writes as a `<div>` stays a block: as a span its formula ran into the text after it (Pinned
        # by: test_core_html.py::TestMathMl::test_mathjax_display_block_stays_a_block)
        target.name = "div" if target.name == "div" else "span"
        if math is not None:
            target.append(math)
        elif tex:
            target.append(f"${tex}$")
    _decompose_all(framed)


# What a page that has its formulas typeset names: MathJax or KaTeX, or one of MathJax 3's components (`tex-mml-chtml.js`), in
# the address or the id of a script (a saved page can have lost the address) or in an address a script of the page loads, the
# style sheet of KaTeX, or the settings and calls of either in a script of the page
_TYPESETTERS = ("mathjax", "katex", "tex-mml-", "tex-chtml", "tex-svg", "rendermathinelement")
_LOADERS = re.compile(r"<!--.*?(?:-->|\Z)|<script\b([^>]*+)(?:>|\Z)(.*?)(?:</script|\Z)|<link\b([^>]*+)(?:>|\Z)", re.DOTALL)
_TYPESETTER_NAME = re.compile(r"mathjax|katex|(?<![a-z])tex-(?:mml-|chtml|svg)")
_TYPESETTER_STYLES = re.compile(r"\bhref\s*=\s*[\"']?[^\"'\s>]*katex[^\"'\s>]*\.css")
_TYPESETTER_CALL = re.compile(r"\bmathjax\s*=(?!=)|\bmathjax\.hub\b|\brendermathinelement\s*\("
                              r"|(?:mathjax|katex)[\w./@-]{0,200}\.js\b")
# What opens a formula, or a backslash with the character it escapes: in `\\[2pt]` the bracket opens nothing
_TEX_OPENS = re.compile(r"\\begin\{(?P<name>[^{}]*)\}|\$\$|\\(?P<sign>.)", re.DOTALL)
_CLOSING_MARKS = (",", ".", ";", ":", ")", "!", "?")
_TEX_TOKEN = re.compile(r"\\.|[{}]", re.DOTALL)
_TEX_CLOSES = {"\\(": "\\)", "\\[": "\\]"}
# Openings without an end that are looked at in one stretch of text, each to its end (`_typed_formulas`)
_UNCLOSED_FORMULAS = 20
# The elements whose text MathJax and KaTeX leave as it is, and the classes with which a page tells MathJax to
_NOT_TYPESET = frozenset({"script", "noscript", "style", "textarea", "pre", "code", "math", "annotation", "annotation-xml",
                          "select", "option"})
_IGNORE_CLASSES = frozenset({"tex2jax_ignore", "mathjax_ignore"})
_PROCESS_CLASSES = frozenset({"tex2jax_process", "mathjax_process"})


def typesets_formulas(text: str) -> bool:
    """Whether the page holds `\\(` or `\\[` and loads MathJax or KaTeX, which take what stands between those and `\\)` or
    `\\]` for a formula (`_put_typed_formulas`). Asked of the whole page: the script is often at its end, which the front part
    of a large page (`html._extract_front`) does not have."""
    if "\\(" not in text and "\\[" not in text:
        return False
    lowered = text.lower()
    return any(name in lowered for name in _TYPESETTERS) and any(map(_loads_a_typesetter, _LOADERS.finditer(lowered)))


def _loads_a_typesetter(found: re.Match[str]) -> bool:
    """Whether a script or a link of a page (`_LOADERS`) loads or calls MathJax or KaTeX. Not one that only speaks of them: the
    address of an article, the headline in its JSON-LD, a script in a comment."""
    script, code, link = found.groups()
    if link is not None:
        return _TYPESETTER_STYLES.search(link) is not None
    if script is None:
        return False
    return _TYPESETTER_NAME.search(script) is not None or ("json" not in script and _TYPESETTER_CALL.search(code) is not None)


def _put_typed_formulas(soup: BeautifulSoup) -> None:
    """Replaces the formulas typed as `\\( … \\)` and `\\[ … \\]` with the same `$LaTeX$` notation as the others, in a page that
    has them typeset (`typesets_formulas`). In Markdown a backslash before a bracket only escapes it, so a formula was read
    as text in brackets, its `\\\\` and `\\,` lost too. In a page without such a library the same characters are text (`\\[credits\\]`
    of a wiki, a regular expression).

    What is a formula is what MathJax 3 takes for one: within one stretch of text, which a `<br>` or a comment does not end and
    any other element does, up to the first end outside braces, and not in the elements and classes it leaves alone. What
    stands between `$$` or in an environment (`\\begin{equation}`) is a formula already and is left as it is. Deliberate: an
    opening followed by another before its end is text, where MathJax reads on to the end; a displayed formula is set apart
    by spaces, as the page shows it on a line of its own; an empty one shows nothing
    (Pinned by: test_core_html.py::TestTypedFormulas)."""
    settled: dict[int, bool] = {}
    seen: set[int] = set()
    places: _Places = {}
    broken: list[PageElement] = []
    for text in soup.find_all(string=lambda node: "\\(" in node or "\\[" in node):
        if id(text) in seen or not _is_typeset(text.parent, settled):
            continue
        stretch: list[PageElement] = []
        node: PageElement | None = text
        while node is not None and (type(node) in (NavigableString, Comment) or (isinstance(node, Tag) and node.name == "br")):
            stretch.append(node)
            seen.add(id(node))
            node = node.next_sibling
        pieces = ["\n" if isinstance(piece, Tag) else "" if isinstance(piece, Comment) else str(piece) for piece in stretch]
        formulas = _typed_formulas("".join(pieces))
        if formulas:
            _write_formulas(stretch, pieces, formulas, places, broken)
    _decompose_all(broken)


def _write_formulas(stretch: list[PageElement], pieces: list[str], formulas: list[tuple[int, int, str]], places: _Places,
                    broken: list[PageElement]) -> None:
    """Puts each formula (start, end, what is written) in the text it starts in, and takes its characters out of that text and
    the ones after it. The line breaks and comments inside a formula are added to `broken`."""
    at = 0      # where the piece starts in the stretch
    current = 0  # the first formula that does not end before it
    for node, piece in zip(stretch, pieces, strict=True):
        end = at + len(piece)
        written: list[str] = []
        done = at
        inside = False
        while current < len(formulas) and formulas[current][0] < end:
            start, stop, formula = formulas[current]
            inside = True
            if start >= at:
                written += [piece[done - at:start - at], formula]
            done = min(stop, end)
            if stop > end:
                break
            current += 1
        if inside and type(node) is not NavigableString:
            broken.append(node)
        elif inside:
            written.append(piece[done - at:])
            _replace(node, NavigableString("".join(written)), places)
        at = end


def _is_typeset(element: Tag | None, settled: dict[int, bool]) -> bool:
    """Whether the text of `element` is looked at for formulas. `settled` keeps the answers, so that each element is asked once."""
    asked: list[int] = []
    answer = True
    while element is not None:
        if id(element) in settled:
            answer = settled[id(element)]
            break
        asked.append(id(element))
        classes = {str(name) for name in element.get("class") or ()}
        if element.name in _NOT_TYPESET or classes & _IGNORE_CLASSES:
            answer = False
            break
        if classes & _PROCESS_CLASSES:
            break
        element = element.parent
    settled.update(dict.fromkeys(asked, answer))
    return answer


def typed_formulas_written(text: str) -> str:
    """`text` with its typed formulas as `$LaTeX$`: the title of a page, which is compared with its first lines."""
    done = 0
    written: list[str] = []
    for start, end, formula in _typed_formulas(text):
        written += [text[done:start], formula]
        done = end
    return " ".join(("".join(written) + text[done:]).split()) if written else text


def _typed_formulas(text: str) -> list[tuple[int, int, str]]:
    """The formulas between `\\(` and `\\)`, `\\[` and `\\]` in `text`: where each starts and ends, and what is written for it."""
    found: list[tuple[int, int, str]] = []
    unclosed = index = last = 0
    after_dollar = False  # whether what is written up to `last` ends with a dollar
    while unclosed < _UNCLOSED_FORMULAS and (opening := _TEX_OPENS.search(text, index)) is not None:
        start, index = opening.span()
        if opening["sign"] is None:   # `$$` or `\begin{…}`: on after its end
            ends = "$$" if opening["name"] is None else f"\\end{{{opening['name']}}}"
            end = text.find(ends, index)
            if end < 0:
                unclosed += 1
            else:
                index = end + len(ends)
            continue
        closes = _TEX_CLOSES.get(opening.group())
        if closes is None:
            continue
        end = _formula_end(text, index, closes)
        if end is None:
            unclosed += 1
            continue
        if not text.startswith(closes, end):
            index = end  # another opening: this one has no end
            continue
        tex = " ".join(_tex_without_comments(text[index:end]).split())
        after_dollar = after_dollar if start == last else text[start - 1] == "$"
        index = last = end + len(closes)
        formula = ""
        if tex:   # two dollars side by side would be another delimiter
            display = closes == "\\]"
            before = " " if display or after_dollar else ""
            after = " " if text.startswith("$", index) or (display and not text.startswith(_CLOSING_MARKS, index)) else ""
            formula = f"{before}${tex}${after}"
            after_dollar = not after
        found.append((start, index, formula))
    return found


def _formula_end(text: str, index: int, closes: str) -> int | None:
    """Where the formula whose TeX starts at `index` ends: at `closes` outside braces, or at another opening before it. None
    when neither comes."""
    depth = 0
    for token in _TEX_TOKEN.finditer(text, index):
        sign = token.group()
        if sign == "{":
            depth += 1
        elif sign == "}":
            depth -= depth > 0
        elif not depth and (sign == closes or sign in _TEX_CLOSES):
            return token.start()
    return None


# What stands only in the head of a page (`_formulas_out_of_the_head`).
_HEAD_ONLY = frozenset({"title", "meta", "link", "base", "style"})


def _formulas_out_of_the_head(soup: BeautifulSoup, scripts: list[Tag]) -> None:
    """Moves the formula scripts among `scripts` that the parser put in the head to the start of the body. A fragment that opens
    with a `<script type="math/tex">` has it put in the head, as everything before the first text or block, and the head is
    removed: the formula was lost, where with a `<body>` written it was read (Pinned by:
    test_core_html.py::TestMathMl::test_a_formula_that_opens_a_fragment_is_kept). Only the scripts that come after nothing
    that stands only in a head (`_HEAD_ONLY`): after a title or a meta element the head is the page's own."""
    head = soup.head
    if head is None or not scripts:
        return
    formulas = {id(script) for script in scripts}
    moved: list[PageElement] = []
    for child in head.contents:
        if isinstance(child, Tag) and child.name in _HEAD_ONLY:
            break
        # with the white space after a formula, which keeps it apart from the text after it (`$E$ is`, not `$E$is`)
        if id(child) in formulas or (moved and type(child) is NavigableString and not child.strip()):
            moved.append(child)
    if not moved:
        return
    body = soup.body
    if body is None:
        body = soup.new_tag("body")
        head.insert_after(body)
    _decompose_all(moved, detach_only=True)
    for node in reversed(moved):
        body.insert(0, node)


def _mathjax_frame(script: Tag) -> Tag | None:
    """The element MathJax 2 shows the formula of `script` in, or the display block around it, right before the script (white
    space and comments between); None when there is none. MathJax gives the frame the id of the script followed by `-Frame` and
    puts a displayed formula in a block of its own, so that element is the frame when it has that id or holds only the element
    that has it; otherwise when its class is one MathJax gives its frames (`_MATHJAX_FRAMES`). The display block of the
    CommonHTML output (`mjx-chtml MJXc-display`) was not among those classes, and a displayed formula came out twice, as its
    MathML and as its TeX (Pinned by: test_core_html.py::TestMathMl::test_mathjax_frame_is_found_by_its_id). Only that element:
    any earlier sibling whose class held the letters 'mathjax' was taken for the frame, and a container of paragraphs was
    replaced by the formula (Pinned by: test_core_html.py::TestMathMl::test_only_the_mathjax_frame_right_before_the_script_is_replaced)."""
    before = script.previous_sibling
    while isinstance(before, NavigableString) and (isinstance(before, Comment) or not before.strip()):
        before = before.previous_sibling
    if not isinstance(before, Tag):
        return None
    name = str(script.get("id") or "").strip()
    if name:
        frame = f"{name}-Frame"
        if before.get("id") == frame:
            return before
        inside = [child for child in before.contents if isinstance(child, Tag) or (not isinstance(child, Comment) and child.strip())]
        if len(inside) == 1 and isinstance(inside[0], Tag) and inside[0].get("id") == frame:
            return before
    return before if any(str(kind) in _MATHJAX_FRAMES for kind in before.get("class") or ()) else None


def _tex_without_comments(tex: str) -> str:
    """`tex` without its comments: from a `%` that is not escaped (`\\%` is a percent sign) to the end of its line. kramdown wraps
    a displayed formula in `% <![CDATA[` and `%]]>`; once the lines of the TeX were joined, the `%` of the wrapper made all of
    the formula a comment, and a comment inside a formula took the lines after it along (`x % note` and `+ y` as `x % note + y`)
    (Pinned by: test_core_html.py::TestMathMl::test_comments_in_the_tex_of_a_script_are_left_out).

    A `%` in the argument of a command that takes text (`\\text{Growth 5%}`, the address of `\\href{a%20b}{…}`, `\\url`,
    `_TEX_TEXT_COMMANDS`) is no comment: MathJax reads that argument as it is written. Taken for one, it cut the formula in the
    middle of the group, `$\\text{Growth 5$` (Pinned by: test_core_html.py::TestMathMl::
    test_a_percent_sign_inside_braces_is_no_comment). Anywhere else a `%` is a comment, inside braces too, since MathJax
    reads the argument of `\\frac` or of a group as TeX again: kept, `\\frac{a % numerator` and `+ 1}{b}` joined into one line
    made the rest a comment (Pinned by: test_core_html.py::TestMathMl::test_a_comment_inside_braces_is_left_out). A comment
    inside braces ends at the end of its line or at the brace that closes the group, as the argument MathJax reads again
    ends there, so the braces stay paired. Escaped characters (`\\{`, `\\}`, `\\%`, `\\\\`) and the text of a `\\verb` count
    for nothing."""
    if "%" not in tex:
        return tex
    kept: list[str] = []
    groups: list[bool] = []  # the groups open at this point: True for the argument of a command that takes text
    text_brace = -1  # where the argument of a command that takes text opens
    start = index = 0
    while (special := _TEX_SPECIAL.search(tex, index)) is not None:
        index = special.start()
        character = tex[index]
        if character == "\\":
            verb = _TEX_VERB.match(tex, index)
            command = _TEX_COMMAND.match(tex, index) if verb is None else None
            if verb is not None:
                index = verb.end()
            elif command is not None:
                if command.group(1) in _TEX_TEXT_COMMANDS and command.group(2):
                    text_brace = command.start(2)
                index = command.end(1)
            else:
                index += 2
        elif character == "{":
            groups.append(index == text_brace or bool(groups and groups[-1]))
            index += 1
        elif character == "}":
            if groups:
                groups.pop()
            index += 1
        elif groups and groups[-1]:
            index += 1  # a percent sign of text
        else:
            kept.append(tex[start:index])
            start = index = _comment_end(tex, index, inside=bool(groups))
    kept.append(tex[start:])
    return "".join(kept)


def _comment_end(tex: str, index: int, *, inside: bool) -> int:
    """Where the comment that starts at `index` ends: at the end of its line, or, `inside` braces, at the brace that closes the
    group, if that comes first (`_tex_without_comments`)."""
    depth = 0
    while (special := _TEX_COMMENT_END.search(tex, index)) is not None:
        index = special.start()
        character = tex[index]
        if character == "\n":
            return index
        if character == "\\":
            index += 2
            continue
        if character == "}" and inside and not depth:
            return index
        depth += 1 if character == "{" else -1 if depth else 0
        index += 1
    return len(tex)


# What `_tex_without_comments` looks at, a command, a `\verb` with the text between its two delimiters, what ends a comment,
# and the commands whose argument in braces MathJax reads as text, not as TeX (`\href` the first only, which the second
# brace does not follow directly).
_TEX_SPECIAL = re.compile(r"[\\{}%]")
_TEX_COMMAND = re.compile(r"\\([A-Za-z]+)\s*(\{)?")
_TEX_VERB = re.compile(r"\\verb\*?([^\sA-Za-z*])[^\n]*?\1")
_TEX_COMMENT_END = re.compile(r"[\\{}\n]")
_TEX_TEXT_COMMANDS = frozenset(("text", "textrm", "textbf", "textit", "textsf", "texttt", "textup", "textnormal", "textmd",
                                "textsl", "textsc", "mbox", "hbox", "href", "url"))


def _maths_holding_page_blocks(soup: BeautifulSoup) -> list[Tag]:
    """`<math>` elements holding page blocks such as paragraphs, tables and lists (except inside annotation-xml). That is the
    body after an unclosed `<math>` having landed inside it, not an equation — it is unwrapped and read as ordinary text.
    Turning it into an equation collected only the text of MathML elements, so `<math>abc<p>after</p>` became `$after$` (abc
    lost, the whole body after it a one-line equation) (Pinned by: test_core_round45.py::TestLimitOnBrokenHtml). Each block
    walks upwards and stops at an element already visited, so it is linear time."""
    holding: list[Tag] = []
    seen: set[int] = set()

    for block in soup.find_all(_PAGE_BLOCKS_IN_MATH):
        node = block.parent
        while isinstance(node, Tag) and id(node) not in seen and node.name != "annotation-xml":
            seen.add(id(node))
            if node.name == "math":
                holding.append(node)
            node = node.parent
    return holding


def _math_source(math: Tag) -> str | None:
    """The LaTeX of the equation as the document wrote it. None if there is none, or only a description in words of a formula
    the MathML itself gives."""
    for annotation in math.find_all("annotation"):
        if str(annotation.get("encoding", "")).strip().lower() in _TEX_ENCODINGS:
            text = " ".join(_text(annotation).split())
            if text:
                return _unwrapped(text)

    text = " ".join(str(math.get("alttext", "")).split())
    if _WORDS.search(text) and not _TEX_SIGN.search(text) and _shows_something(math):
        return None  # words for a screen reader, not LaTeX: the MathML is the formula
    return _unwrapped(text) if text else None


# An `alttext` in words: two words side by side and no sign of TeX. A maker that has no text for a formula writes the same
# sentence for every one, and a book of 10,283 formulas read `$Alternative text not available$` for each of them
# (Pinned by: test_core_html.py::TestMathMl::test_alttext_in_words_is_not_the_formula).
# Two letters on each side say as much as whole words: those took 26 seconds for one word of 80,000 letters, tried again from
# each of them (Pinned by: test_core_html.py::TestMathMl::test_time_of_a_long_word_in_the_alttext).
_WORDS = re.compile(r"[^\W\d_]{2} [^\W\d_]{2}")
_TEX_SIGN = re.compile(r"[\\^_{}]")
_LEAVES = ["mi", "mn", "mo", "mtext", "ms"]


def _shows_something(math: Tag) -> bool:
    """Whether the presentation MathML holds a character to see: the empty parts of a fraction, an invisible operator or a
    replacement character say less than the words. The fences an author wrote are seen, also around nothing: the empty set."""
    shown = [_text(leaf) for leaf in math.find_all(_LEAVES)]
    shown += [str(fence.get(side, "")) for fence in math.find_all("mfenced") for side in ("open", "close")]
    return (any(unicodedata.category(char)[0] not in "CZ" and char != "\ufffd" for text in shown for char in text)
            and bool(_mathml_latex(math, 0).strip()))


def _unwrapped(latex: str) -> str:
    """`latex` without the `{\\displaystyle …}` group Wikipedia wraps every formula in, in its alttext and in its TeX
    annotation alike (the annotation came out as `${\\displaystyle E=mc^{2}}$`). Only a group that holds the whole formula is
    taken off: in `{\\displaystyle a}+{\\displaystyle b}` the first group closes before the end, and the text stays as it is
    (Pinned by: test_core_html.py::TestMathMl::test_display_style_wrapper_of_wikipedia_is_taken_off)."""
    opening = _DISPLAY_STYLE.match(latex)
    if opening is None:
        return latex
    depth = 0
    index = 0
    while index < len(latex):
        character = latex[index]
        if character == "\\":
            index += 2  # an escaped character (`\\{`, `\\}`) opens and closes nothing
            continue
        depth += {"{": 1, "}": -1}.get(character, 0)
        index += 1
        if depth == 0:
            break
    # The group must close on the last character: before it, the group holds only part of the formula
    return latex[opening.end():-1].strip() if depth == 0 and index == len(latex) else latex


def _mathml_latex(node: object, depth: int) -> str:
    """Presentation MathML as one LaTeX-style line. The aim is not complete LaTeX but making the structure (scripts,
    fractions, radicals, upper/lower limits) readable (the same as `_omml.omml_to_latex`). Unknown elements have their
    children joined in order. Deeper than `_MAX_MATH_DEPTH`, only the characters are joined."""
    if isinstance(node, NavigableString):
        return "" if isinstance(node, PreformattedString) else literal(str(node).strip())
    if not isinstance(node, Tag):
        return ""
    name = node.name
    if name in MATH_IGNORED:
        return ""
    if depth >= _MAX_MATH_DEPTH:
        return literal("".join(_text(node).split()))

    children = [child for child in node.children if isinstance(child, Tag)]
    parts = [_mathml_latex(child, depth + 1) for child in children]

    if name == "semantics":
        return parts[0] if parts else ""  # the first child is presentation, the rest are annotations
    if name == "mspace":
        return " "
    fence = (node.get("open", "("), str(node.get("separators", ",")).strip()[:1], node.get("close", ")")) if name == "mfenced" else None
    elements = [base_child(child, _tag_name, _child_tags) for child in children]
    structure = mathml_structure(name, parts, fence, elements,  # scripts, fractions, radicals, fences, matrices (`_mathml`)
                                 bar=has_bar(node.get("linethickness")))
    if structure is not None:
        return structure
    if not children:
        if name == "mtext":
            return text_leaf(_text(node))
        return literal(" ".join(_text(node).split()))  # mi·mn·mo·ms
    # Unknown elements have their child elements and the text between them joined in order. Joining only the elements lost the
    # `-` of `<math>- <span>…</span></math>`
    # (Pinned by: test_core_round45.py::TestLimitOnBrokenHtml::test_text_beside_elements_inside_math_is_kept).
    # The text counts for a binomial coefficient too: in `(x n over k y)` the parentheses are not those of the fraction, and
    # taken from the elements alone they were dropped, `x\binom{n}{k}y`
    # (Pinned by: test_core_html.py::TestMathMl::test_text_between_the_parentheses_and_a_fraction_keeps_them).
    tag_parts = iter(parts)
    pieces = [next(tag_parts) if isinstance(child, Tag) else _mathml_latex(child, depth + 1) for child in node.children]
    return "".join(binomials([piece for piece in pieces if piece]))


def _tag_name(tag: Tag) -> str:
    return tag.name


def _child_tags(tag: Tag) -> list[Tag]:
    return [child for child in tag.children if isinstance(child, Tag)]
