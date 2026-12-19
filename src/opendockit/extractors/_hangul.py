"""Paragraph rules shared by HWP and HWPX, the binary and the XML file format of Hangul.

The two extractors read different containers and arrive at the same things for a paragraph: a head (number or bullet), a
style name, a left margin, and text pieces with tables and text boxes between them. What is done with those is decided
here once, so the two formats cannot drift apart.
"""

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
import re
from typing import TypeVar

from opendockit._compat import sum
from opendockit.extractors._hancom_symbols import hancom_symbols
from opendockit.extractors._inline import (
    LINK_OPEN,
    emphasis_marks,
    link_close,
    link_target,
    merge_emphasis_marks,
    plain_inline,
    resolve_inline,
    resolve_scripts,
    resolve_strikes,
)
from opendockit.extractors._lists import _OBJECT_PLACEHOLDERS, BulletNesting, is_placeholder_only, paragraph_head
from opendockit.extractors._notation import COMMENT_TARGET_MAX
from opendockit.markdown import TableGrid, escape_block_marks, render_table
from opendockit.models import ConvertOptions


def hangul_options(options: ConvertOptions) -> ConvertOptions:
    """Expand the structure option only in the Hangul readers."""
    if options.preserve_hangul_structure:
        return replace(options, include_headers_footers=True, preserve_table_structure=True)
    return options


def note_label(number: int, endnote: bool, structured: bool) -> str:
    """Keep one counter across note types, including notes in a header that may be rolled back."""
    prefix = ("en" if endnote else "fn") if structured else ""
    return f"[^{prefix}{number}]"


def marked_margin(text: str, header: bool, index: int) -> str:
    """The index distinguishes repeated and empty controls (Pinned by:
    test_hwp_headers.py::TestHeadersByDefault::test_structure_mode_keeps_repeated_and_empty_margins)."""
    tag = "header" if header else "footer"
    return f'<{tag} data-index="{index}">\n{text}\n</{tag}>'


Cell = TypeVar("Cell")


# Hangul's "개요 1" to "개요 7" (Outline 1-7) paragraph styles are the chapter/section structure of the document. They become Markdown headings.
OUTLINE_STYLE = re.compile(r"^(?:개요|Outline)\s*([1-9])$")
# A paragraph longer than this stays body text, not a heading, even with an outline style (some documents write body text in outline styles).
HEADING_MAX_CHARS = 120
# Table cell marks in the preview text (HWP `PrvText`, HWPX `Preview/PrvText.txt`). A preview with nothing but these has no text.
PREVIEW_CELL_MARKS = str.maketrans("", "", "<>")
_WORD_CHARACTER = re.compile(r"[^\W_]")


class CommentRanges:
    """The body text of the comments (memos) not yet closed, gathered for their `on "range"` (`_notation.comment_line`), the same in
    HWP and HWPX.

    Only as much as will be shown is gathered (limit + 1 characters even without one trailing space, so that exceeding
    `COMMENT_TARGET_MAX` can be noticed), and a comment that has gathered enough stops gathering. A whitespace-only piece (between
    paragraphs) is not appended at the start of a range or after whitespace. Recounting the gathered characters for every piece and
    appending between-paragraph spaces without limit, a single comment without an end took time quadratic in the number of
    paragraphs (Pinned by: test_hwp.py::TestMemo::test_hwpx_memos_without_an_end_take_linear_time). A whitespace piece scans only
    the comments that will take it — scanning all open comments for every paragraph was quadratic when many comments were open
    with an empty range (Pinned by: test_hwp.py::TestMemo::test_many_hwpx_memos_over_empty_paragraphs_take_linear_time)."""

    def __init__(self) -> None:
        self._open: dict[object, list[str]] = {}    # comment key → range pieces
        self._lengths: dict[object, int] = {}       # comment key → number of characters gathered
        self._unspaced: dict[object, None] = {}     # comments with a non-empty range not ending in whitespace

    def open(self, key: object) -> list[str]:
        """Start gathering the range of a comment; the list it returns fills as body text comes."""
        target: list[str] = []
        self._open[key], self._lengths[key] = target, 0
        self._unspaced.pop(key, None)
        return target

    def add(self, text: str) -> None:
        """Add a piece of body text to the ranges of the open comments. Empty text does not extend a range."""
        if not text or not self._open or type(text) is _LinkMark:
            return
        for key in list(self._unspaced if text.isspace() else self._open):
            self._open[key].append(text)
            self._lengths[key] += len(text)
            if self._lengths[key] > COMMENT_TARGET_MAX + 1:
                self.close(key)
            elif text[-1:].isspace():
                self._unspaced.pop(key, None)
            else:
                self._unspaced[key] = None

    def close(self, key: object) -> None:
        self._open.pop(key, None)
        self._lengths.pop(key, None)
        self._unspaced.pop(key, None)


def form_caption(caption: str) -> str:
    """The caption of a Hangul check box or radio button as Hangul shows it: `&&` is one `&` (the Windows convention for a label
    with a mnemonic), so `R&&D 자율성트랙` reads `R&D 자율성트랙` in Hancom's PDF of the form (Pinned by:
    test_hwp.py::TestHwpFormObjects::test_double_ampersand_of_a_caption_is_one). A caption with a single `&` was not found in
    public Hangul files, so what Hangul does with one is not known and it is kept."""
    return caption.replace("&&", "&")


def preview_has_words(preview: str) -> bool:
    """Whether the preview text holds a letter or digit outside its cell marks. A preview of nothing but marks, punctuation and
    blanks is a document without text: empty tables with a `.` in a text box gave `<.<><><>` as the body (Pinned by:
    test_hwp.py::TestPreviewFallback)."""
    return bool(_WORD_CHARACTER.search(preview.translate(PREVIEW_CELL_MARKS)))

# The temporary link marks of `_inline` (U+000E–U+0014). Document text never holds them in a paragraph that has a link: the text
# of a control (ruby text, composed characters) is read from a binary HWP as it is, and could otherwise forge a link.
_WITHOUT_INLINE_MARKS = str.maketrans("", "", "".join(map(chr, range(0x0E, 0x15))))
# The address of a hyperlink field command: the part before the first `;` that is not escaped (`http\://a.example;1;0;0;`).
_COMMAND_ADDRESS = re.compile(r"(?:[^\\;]|\\.)*", re.DOTALL)
_COMMAND_ESCAPE = re.compile(r"\\(.)", re.DOTALL)


# ---- Letter-spaced labels ----------------------------------------------------------------------------------------

# A line this long or shorter can be a letter-spaced label (`unspaced_label`)
_SPACED_LABEL_MAX_CHARS = 30
# The number of syllables of a letter-spaced label (`담   당   자`): a longer row of one-syllable words is no label, and nor is
# a pair — two one-syllable words spaced wide are as often choices (`남    여`, `갑   을`, `유   무`) as a label (`성   명`)
_SPACED_LABEL_SYLLABLES = range(3, 7)
# One Hangul syllable, and the units of a blank date or time in a form (`년   월   일`, `시   분`), which are spaced for writing in,
# not for looks
_SYLLABLE = re.compile(r"[가-힣]")
_DATE_UNITS = frozenset("년월일시분초")
# One-syllable words of a sentence that are no syllable of a label: the conjunctions `및`, `또` (`수  및  양`)
_JOINING_WORDS = frozenset(("및", "또"))
# The syllables of the choices and scales of a form (`상   중   하`, `대   중   소`, `갑   을   병`, `월   화   수   목   금`,
# `유   무`): a row whose syllables all come from one of these groups — weekdays, the parties of a contract, a scale — is choices
# to tick, not a label, and joined they could not be told apart again; `수정일`, `예정일` mix the groups and are labels
_CHOICE_GROUPS = (frozenset("월화수목금토일"), frozenset("갑을병정무"), frozenset("상중하대소유무남여찬반"))
# A case particle that ends a phrase, never a label (`이   름   을`, `주   소   는`); not 과, 로, 의, which end labels (`결과`,
# `경로`, `협의`)
_LAST_PARTICLES = frozenset("을를은는")
# A list mark in front of a label: a bullet, `1.`, `가.`, `(1)`, `①`
_LABEL_LEAD = re.compile(r"(?:[-•·○●◦▪□■◇◆※*]|\(?\d{1,3}[.)]|\(?[가-힣][.)]|[①-⑳]) +")
# The gaps between the words of a label
_LABEL_GAP = re.compile(r" +")
# Whitespace other than a plain space (a tab, an ideographic space): it separates a label from its value (`성   명<tab>홍길동`),
# so each part between is looked at on its own and the whitespace is kept
_LABEL_SEPARATOR = re.compile(r"([^\S ]+)")


def unspaced_label(line: str) -> str:
    """A letter-spaced label with the spaces between its syllables taken out: `담   당   자` → `담당자`, `성   명` → `성명`; a list
    mark in front stays with one space (`□ 추   진   배   경` → `□ 추진배경`). It is applied to the written line, after links and
    emphasis: a cell that is bold throughout is a label like any other.

    Korean forms space the syllables of a label to fill the width of its cell. Read as written, the label is a row of one-syllable
    words that a search for `담당자` or `성명` does not find, and an LLM reading the form sees broken words. A line is a spaced
    label only when it looks like nothing else: two to six words, each one Hangul syllable, with gaps of the same two or more
    spaces between them. One space between one-syllable words is ordinary Korean as often (`수 및 양`, `할 수 있는 일`, the
    choices `남 여`, `상 중 하`, a label and its value `성 명 홍 길 동`), and joining it cannot be undone, so `기 관 명` stays as
    written. A blank date or time (`년   월   일`, `시   분`) is not a label either. A tab or an ideographic space separates a
    label from its value (`성   명<tab>홍 길 동` → `성명<tab>홍 길 동`): only plain spaces are taken out, each part between other
    whitespace on its own (Pinned by: test_hwp_spaced_labels.py).
    """
    if len(line.strip()) > _SPACED_LABEL_MAX_CHARS or "  " not in line:
        return line
    parts = _LABEL_SEPARATOR.split(line)
    if len(parts) > 1:
        return "".join(part if index % 2 else _unspaced_part(part) for index, part in enumerate(parts))
    return _unspaced_part(line)


def _unspaced_part(line: str) -> str:
    """`unspaced_label` for text whose only whitespace is plain spaces."""
    stripped = line.strip(" ")
    lead = _LABEL_LEAD.match(stripped)
    head, rest = (stripped[:lead.end()].rstrip(" ") + " ", stripped[lead.end():]) if lead else ("", stripped)
    words = rest.split(" ")
    words = [word for word in words if word]
    gaps = set(_LABEL_GAP.findall(rest))
    if len(words) not in _SPACED_LABEL_SYLLABLES or len(gaps) != 1 or len(next(iter(gaps))) < 2:
        return line
    if (not all(_SYLLABLE.fullmatch(word) for word in words) or all(word in _DATE_UNITS for word in words)
            or any(word in _JOINING_WORDS for word in words) or any(all(word in group for word in words) for group in _CHOICE_GROUPS)
            or words[-1] in _LAST_PARTICLES):
        return line
    return line[:len(line) - len(line.lstrip(" "))] + head + "".join(words) + line[len(line.rstrip(" ")):]


class _LinkMark(str):
    """A link or emphasis mark in the text pieces of a paragraph, told apart from the text of the document
    (`ParagraphPieces.flush`)."""

    __slots__ = ()


def emphasis_pieces(text: str, bold: bool, italic: bool) -> list[str]:
    """The text pieces of a bold and/or italic run: the text between its marks. Whitespace-only text is left unmarked, as by
    `_inline.mark_emphasis`. The marks are pieces of their own, so the text of the document cannot forge one
    (Pinned by: test_hwp_emphasis.py)."""
    if not (bold or italic) or not text.strip():
        return [text]
    opening, closing = emphasis_marks(bold, italic)
    return [_LinkMark(opening), text, _LinkMark(closing)]


def link_start() -> str:
    """The piece that starts a hyperlink in a paragraph (`ParagraphPieces`); `link_end` ends it."""
    return _LinkMark(LINK_OPEN)


def link_end(url: str) -> str:
    """The piece that ends a hyperlink started with `link_start`. `url` must come from `command_link`."""
    return _LinkMark(link_close(url))


# The guide of a click-here field (누름틀) in its command: `Clickhere:set:44:Direction:wstring:2:날짜 HelpState:…`, the length
# of the text in characters before it.
_CLICK_HERE_GUIDE = re.compile(r"Direction:wstring:(\d{1,5}):")


def click_here_guide(command: str) -> str | None:
    """The guide text of a click-here field from its command (HWP the `%clk` field control, HWPX the `Command` parameter of
    `hp:fieldBegin type="CLICK_HERE"`), or None when there is none."""
    found = _CLICK_HERE_GUIDE.search(command)
    if found is None:
        return None
    # The guide is compared with the text of the field, whose Hancom symbols are written out (`_hancom_symbols`): kept as they
    # are, an unfilled guide with a seal mark (`(인) 서명`) no longer matched and stayed (Pinned by:
    # test_hwp.py::TestClickHereFields::test_unfilled_guide_with_a_hancom_symbol_is_dropped)
    guide = hancom_symbols(command[found.end():found.end() + int(found.group(1))])
    return guide.strip() or None


def drop_unfilled_guide(pieces: list[str], start: int, guide: str | None, *, mark: bool = False) -> None:
    """Remove the pieces from `start` on when they are nothing but the guide text of a click-here field that was not filled in.

    Hangul shows the guide of an empty field (`이곳을 마우스로 누르고 내용을 입력하세요`, or a word such as `날짜`) in its place
    on screen and does not print it, and it was read as the content of the form (Pinned by:
    test_hwp.py::TestClickHereFields). What a person typed into the field stays, as does a field that ends in another paragraph.
    """
    if guide is None or not 0 <= start <= len(pieces):
        return
    if "".join(piece for piece in pieces[start:] if type(piece) is not _LinkMark).strip() == guide:
        del pieces[start:]
        if mark:
            pieces.append(f"[Unfilled field] {guide}")


def has_text(pieces: list[str]) -> bool:
    """Whether the text pieces hold anything but whitespace and link marks."""
    return any(type(piece) is not _LinkMark and piece.strip() for piece in pieces)


def holds_words(pieces: list[str]) -> bool:
    """Whether the text pieces hold anything but whitespace, link marks and object placeholders."""
    return any(type(piece) is not _LinkMark and _OBJECT_PLACEHOLDERS.sub("", piece).strip() for piece in pieces)


class AfterTheText:
    """The blocks of the floating objects of one paragraph piece, written after its text (`floating_among_the_words`), and
    whether the piece holds a word yet. `flush` is the paragraph's flush to hand on in its place: the text of the piece, then
    these blocks, so a table that splits the paragraph later does not come between a picture and its sentence (an
    independent review). The pieces of the buffer are read for a word once each: read again at every object, a paragraph of
    20,000 floating shapes after blanks took 35 s (an independent review). Pieces taken out of the buffer and others put in
    their place (a passed-over `hp:switch` branch, the guide of a click-here field) can leave a word unseen: the object then
    stays where it stands."""

    def __init__(self, buffer: list[str], flush: Callable[[], None], blocks: list[str]) -> None:
        self.blocks: list[str] = []
        self._buffer, self._paragraph_flush, self._paragraph_blocks = buffer, flush, blocks
        self._read = 0
        self._word: tuple[int, str] | None = None  # where the first piece with a word stands, and that piece

    def flush(self) -> None:
        self._paragraph_flush()
        if self.blocks:
            self._paragraph_blocks.extend(self.blocks)
            self.blocks.clear()
        self._read, self._word = 0, None

    def has_words(self) -> bool:
        buffer = self._buffer
        if self._word is not None:
            at, piece = self._word
            if at < len(buffer) and buffer[at] is piece:
                return True
            # Pieces leave the buffer only from its end (`drop_unfilled_guide`, a passed-over branch): the ones before the word
            # are the ones read before, none a word. Read from 0 again, a paragraph of 20,000 unfilled click-here fields each
            # holding a floating shape took 50 s (an independent review).
            self._read, self._word = min(at, len(buffer)), None
        for at in range(min(self._read, len(buffer)), len(buffer)):
            if holds_words(buffer[at:at + 1]):
                self._word = (at, buffer[at])
                return True
        self._read = len(buffer)
        return False


def floating_among_the_words(render: Callable[[list[str], list[str], Callable[[], None]], None], buffer: list[str],
                             after_text: list[str]) -> None:
    """Read an object that is not treated as a character and stands between words of its paragraph (`render` is handed a
    buffer, blocks and flush of its own). When it gives blocks of its own — a caption, the paragraphs of a text box, a chart —
    they go to `after_text`, which is written after the text of the paragraph; anything else it gives stays where it stands.

    The text flows around such an object, so where its control stands among the characters says nothing about where it is
    read: the caption under a picture set in the middle of a sentence cut the sentence in two ('… 사과, 배' / picture /
    caption / '과수원에서 …'). A picture without a caption already goes under its line (the converter). The object is read
    where it stands, so the numbers of pictures and captions keep the order of the document
    (Pinned by: test_hwp_captions.py::TestFloatingObjectsAmongTheWords)."""
    own = ParagraphPieces(lambda text, plain, heading: text)
    render(own.buffer, own.blocks, own.flush)
    if own.blocks:
        own.flush()
        after_text.extend(own.blocks)
    else:
        buffer.extend(own.buffer)


def command_link(command: str) -> str | None:
    """The vetted address (`_inline.link_target`: http, https and mailto only) of a Hangul hyperlink field, from its command —
    HWP the command string of the `%hlk` field control, HWPX the `Command` parameter of `hp:fieldBegin type="HYPERLINK"`. The
    command is `address;…` with `:` and `;` of the address escaped by a backslash (`http\\://a.example/;1;0;0;`). A link to a
    bookmark, a file or another document gives None, and its text stays plain."""
    return link_target(_COMMAND_ESCAPE.sub(r"\1", _COMMAND_ADDRESS.match(command).group()))


# The number of a numbered title: its kind ('.', ')' or 'decimal') and its parts ((2,) of '2.', (2, 1) of '2.1')
SectionNumber = tuple[str, tuple[int, ...]]


class _SizeCandidate(str):
    """A top-level paragraph that may be a heading by its character size (`SizeHeadings`). Its value is the paragraph as body text;
    `heading` is the same paragraph written as a heading (the number without a list bullet), `size` its character size,
    `marked` whether it is a section head by its mark at any size (`section_mark_title`), `raised` whether it is one by its
    mark when set a little larger than the text (`raised_mark_kind`: the kind of its mark, or None), `numbered` its section number
    when it reads as a numbered title (`numbered_title`). (A `str` subclass cannot have
    `__slots__` that hold values.)"""

    heading: str
    size: int
    marked: bool
    raised: str | None
    numbered: SectionNumber | None


# The head of a section of a Korean report written in 개조식: the square, a short title, a line of its own ('□ 추진 배경',
# '□ 행사 개요'), set at the size of the text under it; and the word over the addenda of a statute ('부칙', '부 칙').
_SECTION_MARK = "□"
_BOX_MARKS = "□■☐☑☒"
_SECTION_TITLE = re.compile(rf"{_SECTION_MARK}\s*(?P<title>\S.*)")
_SECTION_TITLE_MAX_CHARS = 20
_ADDENDA = re.compile(r"부\s*칙")
_ENDS_IN_A_NUMBER = re.compile(r"\s(?:p\.?\s*)?\d[\d,]*\s*(?:쪽|면|부)?$")
# A day of a month ('3월 19일', '11. 30.'): the line says when something is or begins. An amount is no such sign: a head
# may hold one ('□ 하루 평균 수출액 42.3억 달러' heads its chart, by the judged pages)
_DAY = re.compile(r"\d\s*월\s*\d+\s*일|\d{1,2}\.\s*\d{1,2}\.|\([월화수목금토일]\)")
# What a line of a form holds and the title of a section does not: a telephone number ('02)123-4567', '044.123.4567'),
# a blank to fill in ('기타 (   )', '성명 ____')
_FORM_FIELD = re.compile(r"\d{2,4}\s*[)\-.]\s*\d{3,4}\s*[\-.]\s*\d{4}|\(\s*\)|_{2,}")


def section_mark_title(plain: str) -> bool:
    """Whether a paragraph is the head of a section by its mark alone: '□' and a title of a few words with nothing after
    it, or '부칙'. Such a line is set at the size of the text and often not bold, so neither its size nor its weight says
    what it is, and a release of a Korean ministry came out with the bar of its attachment as its last heading and the
    five sections under it as text. Read against the pages of 134 Korean documents judged twice
    (`docs/decisions/hwp.md`), a line of at most `_SECTION_TITLE_MAX_CHARS` characters with its square was a heading 58
    times and text once, '부칙' alone 31 times and never text; a longer paragraph that begins with the square was a
    heading 15 times and text 146.

    Deliberate, each read in real documents: no item with its value ('□ 일시 : 11. 30.', '□ (시기) 분기별 시행'), no
    line that states a day ('□ 2020년 3월 19일 대출취급분부터 적용', '□ 10.15(수) 개최'), no line broken in two by hand
    and no value after a tab, no blank to fill in ('□ 기타 (   )'), no
    line that goes on in the next ('□ 이번 인사는'), no sentence, no entry of a contents list ('□ 통계표 48'), no choice
    of a form ('□ 동의함 □ 동의하지 않음'), no contact, signature or addressee line ('□ 문의 02-123-4567',
    '□ 신청인 (인)'), and nothing without a Korean word of two syllables ('□ 예'). The reader of each format asks it only of a
    paragraph of its own in the body and leaves a row of such lines as the items they are (`SizeHeadings.resolve`,
    `_pdf_paragraphs._marked_headings`).
    Pinned by: test_hwp_section_marks.py::TestSectionMarkTitles."""
    text = " ".join(plain.split())
    if _ADDENDA.fullmatch(text):
        return True
    match = _SECTION_TITLE.fullmatch(text)
    if match is None or len(text) > _SECTION_TITLE_MAX_CHARS:
        return False
    title = match.group("title")
    if any(char in plain.strip()[1:].lstrip() for char in "\n\t"):
        return False  # two lines broken by hand, or a value after a tab ('□ 장소<tab>세종컨벤션센터'): no line of its own
    if title[0] in "(（" or title[-1] in ".,;는은" or any(char in title for char in ":：" + _BOX_MARKS):
        return False
    if _ENDS_IN_A_NUMBER.search(title) or _DAY.search(title) or sum("가" <= char <= "힣" for char in title) < 2:
        return False
    if _CONTACT.search(title) or _SIGNATURE.search(title) or _ADDRESSEE.search(title) or _FORM_FIELD.search(title):
        return False
    return not korean_sentence_end(title)


# The mark a Korean section title begins with when a PDF sets it a little larger than its text: a symbol of the
# Hancom fonts without a Unicode character (a number in a square, read as a private use character from a PDF and as a
# circled number from the Hangul formats), a circled number, a Roman number,
# an article ('제3조', '3조.'), a section number ('1.', '2)', '2.1', '(2)', '가.'), or the label of an attachment
# ('붙임1', '첨부'); or the whole title in brackets ('<시험 후>', '( 금리 인하 )').
# A number is a section number only before its title: not the integer part of '3.5%' or of a version ('2.0'), not a
# count ('10 개 기관',
# '3 개월간'), not '00'; a Roman number not a grade ('Ⅱ급'); the letters of a list are the fourteen of its order, not every
# syllable ('주) 단위 백만원' is a note under a table)
_RAISED_MARK = re.compile(
    r"(?:[\ue000-\uf8ff\U000f0000-\U0010fffd①-⑳❶-❿]|[Ⅰ-Ⅹ](?:\s*\.|(?=\s))|제\s*\d{1,3}\s*조(?:\s*의\s*\d{1,2})?|\d{1,3}\s*조\s*\."
    r"|(?!0)\d{1,2}(?:\.[1-9]\d?){0,2}(?:[.)](?!\d)|(?=\s+\S\S)(?!\s+개월))|\(\s*\d{1,2}\s*\)|[가나다라마바사아자차카타파하][.)]"
    r"|(?:붙\s*임|첨\s*부|참\s*고)\s*\d{0,2}(?=\s))"
    r"\s*(?P<title>\S.*)")
# A mark inside the title: the choices of a form ('① 예 ② 아니오')
_MARK_INSIDE = re.compile(r"[\ue000-\uf8ff\U000f0000-\U0010fffd①-⑳❶-❿]")
# What a page says of itself and not of a section: '(이하 여백)', '(삭제)', '(단위 백만원)', '(예시)', '(뒷면)'
_PAGE_NOTE = re.compile(r"(?:이하\s*여백|삭\s*제|단\s*위|예\s*시|뒷\s*면|앞\s*면)")
_RAISED_BRACKETS = re.compile(r"[<〈\[【(（]\s*(?P<title>[^<>〈〉\[\]【】()（）]+?)\s*[>〉\]】)）]")
_RAISED_TITLE_MAX_CHARS = 45
# The words of a time ('’20. 7월 말', '2026년 상반기'): a title of these alone says when, not what
_TIME_WORDS = re.compile(r"’?\d{2,4}\s*[.년]\s*|\d{1,2}\s*(?:월|일)\s*(?:말|초|중순|하순|상순)?|상반기|하반기|분기")
# How much larger than the body such a line is set, at least: a line one point over the text of 10 to 20 points, not a size
# read a little off
_RAISED_SIZE_RATIO = 1.05


# The kinds of the marks of a raised title (`raised_mark_kind`): titles of one kind in a row are the items of a list, while
# 'Ⅰ. 사업 개요' over '1. 추진 배경' is a title over the first title under it. A symbol of a Hancom font that the PDF reads as
# a private use character is the circled number the readers of the Hangul formats write for it.
_MARK_KINDS = ((re.compile(r"[\ue000-\uf8ff\U000f0000-\U0010fffd①-⑳❶-❿]"), "circled"), (re.compile(r"[Ⅰ-Ⅹ]"), "roman"),
               (re.compile(r"제\s*\d|\d{1,3}\s*조"), "article"), (re.compile(r"\d"), "number"), (re.compile(r"\(\s*\d"), "bracketed number"),
               (re.compile(r"[가-힣][.)]"), "letter"), (re.compile(r"붙\s*임|첨\s*부|참\s*고"), "attachment"))


def raised_mark_kind(plain: str) -> str | None:
    """The kind of mark (`_MARK_KINDS`, or 'brackets') of a line that is a Korean section title by its mark, where the PDF
    sets it a little larger than the text, and None for any other line
    (asked of a line set between `_RAISED_SIZE_RATIO` and 1.15 times the body size: `_pdf_paragraphs._raised_heads`,
    `SizeHeadings._raised`; written at `_SECTION_MARK_LEVEL`, as a head by its square is): a mark of
    `_RAISED_MARK` or brackets around it, and a title of at most `_RAISED_TITLE_MAX_CHARS` characters with a Korean
    word of two syllables. A Hangul document is often printed to PDF with its section titles one or two points over the
    text ('Ⅰ. 개요' at 11.4 over 10, a number in a square and '인공지능 데이터센터의 기준' at 15 over 14), too little for a heading size.
    Read against the Korean documents judged twice (`docs/decisions/pdf.md`), on the half the rule was found on, such a line
    was a heading 114 times; it was text only as an attachment label without its title ('붙임1') and as an item with
    its value ('4. 기타 문의사항 : …'). The same refusals as for a head by its square (`section_mark_title`): no value,
    day, count at the end, contact, signature, blank, or sentence; and no note ('(※ …)') and no time alone ('(’20. 7월
    말)'), the two lines of that half the rule first made headings and the truth has as text
    (Pinned by: test_pdf_section_marks.py::TestRaisedMarks)."""
    text = " ".join(plain.split())
    if len(text) > _RAISED_TITLE_MAX_CHARS:
        return None
    match = _RAISED_BRACKETS.fullmatch(text) or _RAISED_MARK.fullmatch(text)
    if match is None:
        return None
    title = match.group("title").strip()
    if not title or title[0] in "※*" or title[-1] in ".,;는은" or any(char in title for char in ":：" + _BOX_MARKS):
        return None  # a note ('(※ 표지에 성명은 기재하지 않음)'), a line that goes on, a value
    if _MARK_INSIDE.search(title) or _PAGE_NOTE.match(title):
        return None
    syllables = sum("가" <= char <= "힣" for char in _TIME_WORDS.sub("", title))
    if _ENDS_IN_A_NUMBER.search(title) or _DAY.search(title) or syllables < 2:
        return None  # an entry of a contents list, a day, a time alone ('(’20. 7월 말)')
    if _CONTACT.search(title) or _SIGNATURE.search(title) or _ADDRESSEE.search(title) or _FORM_FIELD.search(title):
        return None
    if korean_sentence_end(title):
        return None
    if match.re is _RAISED_BRACKETS:
        return "brackets"
    return next(kind for pattern, kind in _MARK_KINDS if pattern.match(text))


def raised_alone(raised: list[str | None]) -> list[int]:
    """The places of the lines that are a raised title (`raised_mark_kind` at its size, or None) with no other of the same
    kind right before or after them. A head stands over its text: two or more of one kind in a row are the items of a list
    set a little larger ('① 국비 지원 확대' / '② 지방비 매칭 추진'), the cells of a row ('1. 성명', '2. 주소') or the choices
    of a form; a title of another kind under it is the first title of its section ('Ⅰ. 사업 개요' / '1. 추진 배경')."""
    return [index for index, kind in enumerate(raised)
            if kind and not (index and raised[index - 1] == kind) and not (index + 1 < len(raised) and raised[index + 1] == kind)]


# The numbered title of a section of a Korean report or notice at the size of its text ('1. 사업개요', '2) 신청 방법',
# '2.1 실험 방법'): a number of one or two digits, a title that begins with a Korean word
_NUMBERED_TITLE = re.compile(r"(?P<n>\d{1,2})(?P<kind>[.)])\s+(?P<title>\S.*)|(?P<decimal>\d{1,2}(?:\.\d{1,2}){1,2})\.?\s+(?P<under>\S.*)")
_NUMBERED_TITLE_MAX_CHARS = 30
_SECTION_NUMBER_MAX = 20
_ENDS_IN_A_COUNT = re.compile(r"\d[\d,]*\s*(?:쪽|면|부|개|명|건|원|매|통|%)?$")
# How a sentence of a report written in 개조식 ends, where a title does not ('… 운영하고 있음', '… 개최할 예정임')
_ENDS_AS_A_NOTE = re.compile(r"(?:있음|없음|였음|했음|예정임)$")
# The level of a numbered title by the kind of its number: '1.' over '1)' and over the squares under it ('□', level 3)
_NUMBERED_LEVELS = {".": 2, ")": 3}


def numbered_title(plain: str) -> SectionNumber | None:
    """The section number of a paragraph that reads as the numbered title of a section in Korean, None for any other:
    '1. 사업개요', '2) 신청 방법', '2.1 실험 방법'. Such a title is set at the size of the text, in the body style, so
    neither a style nor a size says what it is; whether it is a heading is then decided by the numbers around it
    (`titles_among`) and by what stands next to it (`SizeHeadings._numbered`, `_pdf_paragraphs._numbered_lines`).

    Deliberate, as for a head by its mark (`section_mark_title`): no item with its value ('1. 운영기간 : …'), no
    sentence ('1. 귀 기관의 무궁한 발전을 기원합니다.', '2. 외교부는 과정을 운영하고 있음'), no line that ends in a
    count ('2. 사전점검표 1부'), a day, a
    contact or a blank to fill in, no number over `_SECTION_NUMBER_MAX` ('27. 기초연구 생태계 조성'), and nothing that
    does not begin with a Korean word. Pinned by: test_hwp_numbered_titles.py::TestNumberedTitles."""
    if any(char in plain.strip() for char in "\n\t"):
        return None
    text = " ".join(plain.split())
    match = _NUMBERED_TITLE.fullmatch(text)
    if match is None:
        return None
    title = match.group("title") or match.group("under")
    if len(title) > _NUMBERED_TITLE_MAX_CHARS or not "가" <= title[0] <= "힣" or title[-1] in ".,;?는은":
        return None
    if any(char in title for char in ":：" + _BOX_MARKS):
        return None
    if _DAY.search(title) or _ENDS_IN_A_COUNT.search(title) or _FORM_FIELD.search(title) or _ENDS_AS_A_NOTE.search(title):
        return None
    if _CONTACT.search(title) or _SIGNATURE.search(title) or _ADDRESSEE.search(title):
        return None
    if match.group("decimal"):
        return "decimal", tuple(int(part) for part in match.group("decimal").split("."))
    number = int(match.group("n"))
    return (match.group("kind"), (number,)) if number <= _SECTION_NUMBER_MAX else None


def numbers_in_order(found: Sequence[SectionNumber | None]) -> dict[int, int]:
    """The places in `found` (the section numbers of the paragraphs of a document that read as numbered titles, in
    order) whose number goes on from the one before it, each with the count it belongs to (a number that tells one run
    '1. 2. 3.' from the next): '2.' after '1.', and '1.' where '2.' comes after it. Each kind counts for itself, the
    brackets again under each section, and a decimal number among those of its section ('2.1', '2.2': the last part
    counts, so '5.18 민주화운동 기념식' under '5.' is no part of anything).

    The second entry of the attachments of a release ('붙임 1. … / 2. 우수사례', where only the second line reads as a
    title) follows no first and is none. A number ahead of its turn is passed over (the '5.' of the column beside,
    read between '3.' and '4.'); one that goes back ends the count
    (Pinned by: test_hwp_numbered_titles.py::TestNumbersInOrder)."""
    following: dict[int, int] = {}  # the number of the next entry counted with this one
    later: dict[tuple, int] = {}
    for index in range(len(found) - 1, -1, -1):
        if (number := found[index]) is not None:
            key = (number[0], number[1][:-1])
            following[index] = later.get(key, 0)
            later[key] = number[1][-1]
    counts: dict[int, int] = {}
    last: dict[tuple, tuple[int, int]] = {}  # of each kind and section: the last number counted and its count
    for index, number in enumerate(found):
        if number is None:
            continue
        key = (number[0], number[1][:-1])
        before, count = last.get(key, (0, 0))
        if before and number[1][-1] == before + 1:
            counts[index] = count
        elif number[1][-1] == 1 and following[index] == 2:
            counts[index] = count = len(counts) + 1
        else:
            if number[1][-1] < before:
                del last[key]
            continue
        last[key] = (number[1][-1], count)
        if number[0] == ".":
            last.pop((")", ()), None)
    return counts


def follow_each_other(first: SectionNumber | None, second: SectionNumber | None) -> bool:
    """Whether two paragraphs, one right under the other, are numbered as two items of a list are: the same kind of
    number, the second one more than the first ('1. 신청서' / '2. 통장 사본'; '2.1' / '2.2')."""
    if first is None or second is None or first[0] != second[0]:
        return False
    return first[1][:-1] == second[1][:-1] and second[1][-1] == first[1][-1] + 1


# A paragraph that begins with a typed number, whatever comes after it: an item of a list as much as a title
_TYPED_NUMBER = re.compile(r"[*_]*(?:(?P<n>\d{1,2})(?P<kind>[.)])|(?P<decimal>\d{1,2}(?:\.\d{1,2}){1,2})\.?)\s")


def typed_number(text: str) -> SectionNumber | None:
    """The number a paragraph or a line begins with ('3. 신분증 사본 1부' → ('.', (3,))), None without one."""
    match = _TYPED_NUMBER.match(text)
    if match is None:
        return None
    if match.group("decimal"):
        return "decimal", tuple(int(part) for part in match.group("decimal").split("."))
    return match.group("kind"), (int(match.group("n")),)


def titles_among(numbers: Sequence[SectionNumber | None], typed: Sequence[SectionNumber | None], texts: Sequence[str],
                 joined: Sequence[bool] | None = None) -> list[int]:
    """The places that are numbered titles among the paragraphs of a document in order: `numbers` the section number
    of each that reads as one (`numbered_title`), `typed` the number each begins with whatever it says
    (`typed_number`), `texts` what each says, `joined` whether each stands right under the one before it (all of
    them without it). A title is in order (`numbers_in_order`), in a count of two or more.

    Deliberate, each built by a reviewer as a document that came out with false headings:
    - The items of a list are taken out before the numbers are counted: two paragraphs, one right under the other,
      the second numbered one more than the first, whatever they say ('1. 사업자등록증 사본 1부' / '2. 통장 사본').
      A list inside a section then leaves the numbers of the sections as they are ('2. 제출 서류' / the list /
      '3. 심사 절차').
    - The number that goes on from a list is an item of it: the item after a note ('※ 본인 명의에 한함' /
      '3. 신분증 사본'). The section after a list of two is taken for one too, and stays text: the numbers do not
      say which it is.
    - A title met twice is none: the running header of a chapter ('1. 사업개요' on each of its pages) is counted in
      place of the title, on the wrong page.
    Pinned by: test_hwp_numbered_titles.py::TestTitlesAmong."""
    items = set()
    for place in range(1, len(typed)):
        if (joined is None or joined[place]) and follow_each_other(typed[place - 1], typed[place]):
            items.add(place - 1)  # and the second of the two as the number that goes on from it, below
    open_lists: dict[tuple, int] = {}  # of each kind and section: the number of the last item of a list
    for place, number in enumerate(typed):
        if number is None:
            continue
        key = (number[0], number[1][:-1])
        if place in items or open_lists.get(key) == number[1][-1] - 1:
            items.add(place)
            open_lists[key] = number[1][-1]
        else:
            open_lists.pop(key, None)
    kept = [None if place in items else number for place, number in enumerate(numbers)]
    met = Counter(text for text, number in zip(texts, kept, strict=True) if number is not None)
    counts = numbers_in_order([number if number is not None and met[text] == 1 else None
                               for text, number in zip(texts, kept, strict=True)])
    sizes = Counter(counts.values())
    return [place for place, count in counts.items() if sizes[count] > 1]


def numbered_title_level(number: SectionNumber) -> int:
    """'1.' is level 2, '1)' level 3, '2.1' level 3 and '2.1.1' level 4."""
    kind, parts = number
    return _NUMBERED_LEVELS[kind] if kind != "decimal" else 1 + len(parts)


def starts_with_a_box(text: str) -> bool:
    """Whether a written block begins with a square or a check box, behind the marks of bold or italic."""
    return text.lstrip("*_ \t")[:1] in tuple(_BOX_MARKS)


# The mark of an item one level under the head of a section ('ㅇ …', '○ …'), behind the marks of bold. No '*' and no '-':
# a note under the last entry of a check list begins with one ('* 제출된 서류는 반환하지 않습니다'), and '**' opens bold
_ITEM_UNDER_A_HEAD = re.compile(r"[*_ \t]*(?:[ㅇo❍](?=\s)|[○◦●·•∙▸▶◆◇▪])")


def heads_its_items(under: str) -> bool:
    """Whether what stands under a marked line is an item one level under it: the test of a head that follows another
    line with a box, where a note, a date or a signature under it says it is the last item of that list
    (`SizeHeadings._marked`, `_pdf_paragraphs._marked_headings`)."""
    return bool(_ITEM_UNDER_A_HEAD.match(under))


# The start of the placeholder a table nested in a cell leaves in its text (`markdown.TableGrid.embed`)
_EMBEDDED_TABLE = "\ue020"


# The label in the first cell of the bar an attachment of a Korean official document opens with (`SizeHeadings.row`)
_ATTACHMENT_LABEL = re.compile(r"^(?:붙\s*임|참\s*고|별\s*첨|별\s*지|별\s*표)\s*\d{0,2}$")


class _Box(str):
    """A one-column table of the top-level body, a layout box, that holds a paragraph that may be a heading by its size. Its
    value is the box as it is written when none of them is one (the table unfolded into paragraphs, `render_table`); `cells`
    are the paragraphs of each cell as they were read, candidates among them, for when one is (`SizeHeadings.resolve`)."""

    cells: list[list[str]]
    grid: TableGrid


# The most cells a table may have to be looked at as a frame (`is_frame`), and the most rows one of its cells may span. The
# frames of 2,180 documents have 30 cells at most (five rows of six); past this a table is a table, and a table of 65,535
# rows that each claim to span 65,535 costs nothing to tell so.
FRAME_MAX_CELLS = 100


def is_frame(cells: Iterable[tuple[int, int, bool, Cell] | None], boxed: Callable[[Cell], bool | None]) -> bool:
    """Whether a table of two rows and columns or more only sets text in a frame: no row of it holds content in more than
    one cell, and no cell of it is drawn as a box. Such a table is one column of text, and the extractor reads it as a table
    of one column.

    Hangul authors draw the box around a summary this way: a table of three rows and columns whose label (`< 요 약 >`) sits
    across the top line of the box, between two cells that hold nothing but a piece of that line, above one cell with the
    text. Drawn as the table it is, the box came out as an HTML table with empty cells around its label, where Hancom's own
    PDF of the same document reads a label and paragraphs.

    `cells` are the cells in document order: (row, rows spanned, whether it holds content, the cell), or None for a cell
    that settles the answer by itself (one without an address, one that holds a table); `boxed` says of a cell whether it
    has a visible border on all four sides, None when its borders are not known. The cells are read only as far as the
    answer needs, so a table whose first row holds two texts, as the header of nearly every table does, costs two cells,
    and the borders are asked for only once the rows have passed. A table is no frame when

    - two cells with content share a row: it sets things beside each other, which a column of paragraphs cannot say;
    - it holds no content, or more cells than a frame has (`FRAME_MAX_CELLS`);
    - a cell of it is boxed on all four sides, or has borders that are not known. An empty cell so drawn is the blank field
      of a form (`성명 | ____` is a label and its field, not a line of text), and one with content is a cell on paper: the
      label of a box set in a box of its own is read as a ruled cell from the PDF of the same document, and the two readers
      no longer agreed where the HWPX reader unfolded it;
    - a cell of it holds a table: left as it is, the table inside the cell.

    Only the cell's own borders are looked at: in every one of 399 tables with one text to a row they say the same as the
    borders it shares with its neighbours (Pinned by: test_hwp_frames.py)."""
    taken: set[int] = set()   # the rows a cell with content covers
    seen: list[Cell] = []
    for count, cell in enumerate(cells):
        if cell is None or count >= FRAME_MAX_CELLS:
            return False
        row, row_span, content, token = cell
        seen.append(token)
        if not content:
            continue
        if not 1 <= row_span <= FRAME_MAX_CELLS:
            return False
        for covered in range(row, row + row_span):
            if covered in taken:
                return False
            taken.add(covered)
    return bool(taken) and all(boxed(token) is False for token in seen)


# Characters not counted for the body size (`SizeHeadings.count`): controls and whitespace
_UNCOUNTED = dict.fromkeys([*range(32), *(code for code in range(32, 0x3001) if chr(code).isspace())])
# The most characters the largest size of a document's top level may hold to be taken for its titles when it is also the size
# most top-level characters have (`SizeHeadings.resolve`)
_TITLE_ONLY_CHARACTERS = 40
# The most paragraphs that size may have for them to be titles (a form's title, two forms' titles)
_LONE_TITLES = 2
# Ratio of a paragraph's character size to the body size → heading level (`SizeHeadings`)
_SIZE_HEADING_LEVELS = ((1.5, 1), (1.3, 2), (1.15, 3))
# A paragraph longer than this is not taken for a heading by its size (a sentence written large, a cover-page blurb)
_SIZE_HEADING_MAX_CHARS = 80
# The lines a title set in a layout box may be broken into by hand (`_size_heading_text`)
_TITLE_LINES = 3
# The lowest heading level a paragraph of a layout box takes by its size (`SizeHeadings.box`): 1.3 times the body size and
# more. A box holds the text of an attachment as often as a title, and its items set a little larger are items.
_BOX_HEADING_MAX_LEVEL = 2
# The level of a section head told by its mark (`section_mark_title`): the lowest a title by size has
_SECTION_MARK_LEVEL = 3
# ... and the least of the body size it is set in: a line a little smaller than the text is a head still, a note is not
_SECTION_MARK_SIZE = 0.9
# A word in any script: a paragraph without one (a date `2025.12.12`, a blank form date `202 . .`, a page number) is no heading.
_LETTER = re.compile(r"[^\W\d_]")
_EQUATION = re.compile(r"\$[^$\n]*\$")
# A sentence: the Korean sentence endings `…다` (`…합니다`, `…한다`) and `…세요`, or a closing full stop, question or exclamation
# mark. Not `…요` alone: 개요, 필요 and 주요 end many titles ('1. 사업 개요').
_SENTENCE_END = re.compile(r"(?:다|세요)[.!?]?\Z|(?<!\d)[.!?]\Z")
# The end of a headline: the plain style `…다` with nothing after it ('K-스마트농업, 중국 시장 공략한다', '국제교류 경험·성과
# 나눈다', '깃발 올렸다'). A Korean press release is titled so, in the box its title stands in, and its sentences end in a
# full stop; a sentence printed large in a form ends in one too, or in the polite style ('…진행됩니다', '…적어 주세요'),
# which no headline is written in.
_HEADLINE_END = re.compile(r"(?<!니)다\Z")
# The sentence of a numbered clause (`1. 갑은 을에게 … 지급한다.`, `가. 다만, … 아니하다`, `… 따른다`, `… 본다`): an outline head
# on such a paragraph makes no heading; an outline head is the author's title otherwise, whatever it says (`1. 캐나다`,
# `Ⅰ. 총칙(개정 2024. 1. 1.)`, `2024년 12월`, `왜 바다인가?`), so only this guard of the size headings applies to it
# (`_outline_title`; Pinned by: test_hwp_size_headings.py::TestOutlineHeads::test_titles_with_outline_heads_stay_headings,
# test_numbered_clause_sentences_stay_numbered_paragraphs). A Korean sentence ends in `다` after a syllable closed by ㄴ
# (`…한다`, `…따른다`, `…본다`, `…진다`, the ㄴ다 of the plain style), after one of the stems and endings below (`…하다`,
# `…같다`, `…있다`, `…이다`, `…니다`), after one closed by ㅆ (`…했다`, `…됐다`), or in a word and a full stop; `캐나다`, `바다`,
# `플로리다` end in `다` after an open syllable and are names, and a ㄴ다 or a full stop counts only in three words or more
# (`우간다`, `Appendix A.`). A question mark ends a title as often as a sentence (FAQ headings), so it is no clause end; a colon,
# semicolon or dash after the end is looked past (`…포함한다:`).
_CLAUSE_STEMS = frozenset("하같있없이니았었였겠않")
# The final consonants (종성 index) of a syllable before `다` that end a sentence: ㄴ (`…한다`, `…따른다`) and ㅆ (`…했다`,
# `…됐다`, `…지났다`, the contracted past)
_FINAL_N, _FINAL_SS = 4, 20
_CLAUSE_CLOSING = "\"'”’):;—–"
# The addressee line of a Korean form or letter (`…사업단장 귀하`, `… 귀중`), printed large at the bottom: not a heading.
_ADDRESSEE = re.compile(r"(?:귀하|귀중)\Z")
# What follows the last tab of a table-of-contents line: a page label (`7`, `3-12`, `ii`, `n+1`, `2 3`)
_PAGE_LABEL = re.compile(r"[\divxlcIVXLCn+\-–—~., ]{1,12}")
# Closing quotes and brackets after the end of a sentence (`“오늘은 좋은 하루였다.”`, `…한다)`)
_CLOSING = "\"'”’)）"
# A Korean polite sentence ending `…요` (`함께 해요`, `좋아요`, `그렇죠`); not the `요` of 개요, 필요, 주요 or 중요
_POLITE_END = re.compile(r"(?:[어아여해에예네군데게까나래봐와워줘져려]요|죠)\Z")
# A Korean date or time, filled in or blank (`2024년 12월 31일`, `2024년    월    일`, `3월 5일(화)`, `14시 30분`)
_WEEKDAY = re.compile(r"\(?[월화수목금토일](?:요일)?\)")
_KOREAN_DATE = re.compile(r"[\d\s.,:~\-()]*(?:[년월일시분초][\d\s.,:~\-()]*){2,}")
# The signature or stamp line of a form (`신청인 : (서명 또는 인)`, `대표이사 홍 길 동 (인)`)
_SIGNATURE = re.compile(r"\(\s*(?:서명|인|날인|직인)(?:\s*(?:또는|및|/)\s*(?:서명|인|날인|직인))?\s*\)\Z")
# A line that starts with a typed bullet or note mark (`ㅇ 예산 확보 필요`, `※ 문의`, `- 세부 내용`, `▶ 일정`): an item of a
# 개조식 list, not a title. Not `□`/`■`: the section mark of 개조식 reports, where a `□ 추진 배경` set large is the heading
_BULLET_LEAD = re.compile(r"(?:[ㅇo](?=\s)|[-–·•※○●◦◎▶▷►▸◆◇◈▪▫*→⇒➢✓√❍])")
# The caption of a figure or table (`<그림 1> 추진 체계도`, `[표 2] 예산 현황`, `그림 3. 조직도`, `Table 1 Budget`): written
# large under its picture it is no heading of the text around it, and as one it split the section it belongs to
# (Pinned by: test_hwp_size_headings.py::TestSizeHeadings::test_dates_signatures_quotes_and_contacts_are_no_headings)
_CAPTION_LEAD = re.compile(r"[<〈《\[［(（【〔]?\s*(?:(?:그림|표|사진|도표|도식|차트)\s*[-–]?\s*(?:\d|[Ⅰ-ↈ])"
                           r"|(?i:figure|fig\.?|table)\s*[-–]?\s*(?:\d|[Ⅰ-ↈ]|[IVX]+(?![A-Za-z-])))")
# A web address, e-mail address or phone number (`www.example.go.kr`, `02-123-4567`): contact lines, not titles
_CONTACT = re.compile(r"(?i:https?://|www\.)|[\w.+-]+@[\w-]+\.\w|(?<![\d-])(?:0\d{1,2}-\d{3,4}|1[5-9]\d{2})-\d{4}(?![\d-])"
                      r"|(?<![\w.-])[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?:kr|com|net|org)\b")


def _outline_title(plain: str) -> bool:
    """Whether a paragraph with an outline head is the title it numbers, not the sentence of a numbered clause."""
    text = plain.strip().rstrip(_CLAUSE_CLOSING).rstrip()
    if not text:
        return False
    if text.endswith("다.") and len(text) > 2 and "가" <= text[-3] <= "힣":
        return False   # a Korean sentence with its full stop, of any length (`제3조를 준용한다.`)
    if (text[-1] == "." and len(text) > 1 and not text[-2].isdigit() and not text[-2].isspace() and text[-2] not in ".…"
            and len(text.split()) >= 3):
        return False   # a sentence and its full stop (not a number's or an ellipsis's, not `Appendix A.`)
    text = text.rstrip(".!").rstrip()
    if len(text) < 2 or text[-1] != "다" or not "가" <= text[-2] <= "힣":
        return True
    stem, final = text[-2], (ord(text[-2]) - 0xAC00) % 28
    if stem in _CLAUSE_STEMS or final == _FINAL_SS:
        return False
    # The ㄴ다 of the plain style is a clause end only in a sentence of three words or more: a name ends in it as often
    # (`우간다`, `르완다`, `동아프리카 우간다`, `미래가 온다`)
    return not (final == _FINAL_N and len(text.split()) >= 3)


def korean_sentence_end(plain: str) -> bool:
    """Whether a paragraph ends like a Korean sentence, without or with its full stop: a clause end (`_outline_title`:
    `…한다`, `…합니다`, `…할 수 없다`, `…했다`; not the names `캐나다`, `바다`) or the polite `…요` (`_POLITE_END`; not
    개요, 필요). The PDF reader holds its bold headings at the body size to it as well: in a PDF, too, a bold `신청서는 반드시
    기한 내에 제출하여야 합니다` is a sentence set in bold, not a heading (Pinned by:
    test_pdf_headings.py::TestBoldSentenceEnds::test_a_korean_sentence_without_a_full_stop_is_no_heading)."""
    text = plain.strip()
    return bool(text) and (not _outline_title(text) or bool(_POLITE_END.search(text.rstrip(_CLOSING).rstrip())))


def _size_heading_text(plain: str, *, boxed: bool = False) -> bool:
    """Whether a paragraph can be a heading by its size, from its text: short, one line, with a word, not a sentence (also inside
    closing quotes or brackets, or in the polite `…요` form), not a line in quotes, not a date, not the addressee, signature or
    stamp line of a form, not an item of a typed bullet list or a note (`※`), not a figure or table caption, not a contact
    line (web or e-mail address, phone number), and not a table-of-contents line (text, tab, page label) (Pinned by:
    test_hwp_size_headings.py::TestSizeHeadings::test_lines_that_only_look_large_are_no_headings,
    test_dates_signatures_quotes_and_contacts_are_no_headings).

    An outline head (개요 번호) is held to `_outline_title` alone (`decorated_text`)."""
    text = plain.strip()
    if boxed and "\n" in text:
        # The headline of a press release is often one paragraph broken by hand in two ('… 수출 1조 달러 넘어' over
        # '‘질적 성장’ 도약 다짐'): in the box its title stands in, a paragraph of up to `_TITLE_LINES` lines none of
        # which is a list item is that title, read as one line. Outside a box a line break still makes no heading.
        lines = [line.strip() for line in text.split("\n")]
        if len(lines) > _TITLE_LINES or not all(lines) or any(_BULLET_LEAD.match(line) or line[0] in "-–—·" for line in lines):
            return False
        text = " ".join(lines)
    if not text or len(text) > _SIZE_HEADING_MAX_CHARS or "\n" in text:
        return False
    unquoted = text.rstrip(_CLOSING).rstrip()
    if not _LETTER.search(_EQUATION.sub("", text)) or _POLITE_END.search(unquoted):
        return False
    # ... but for the headline of a layout box, which ends as a sentence does and has no full stop (`_HEADLINE_END`)
    if _SENTENCE_END.search(unquoted) and not (boxed and _HEADLINE_END.search(unquoted)):
        return False
    if (_ADDRESSEE.search(text) or _SIGNATURE.search(text) or _BULLET_LEAD.match(text) or _CAPTION_LEAD.match(text)
            or _CONTACT.search(text)):
        return False
    if text[0] in "\"“'‘" and text[-1] in "\"”'’":
        return False
    if _KOREAN_DATE.fullmatch(_WEEKDAY.sub("", text)):
        return False
    return "\t" not in text or not _PAGE_LABEL.fullmatch(text.rsplit("\t", 1)[1].strip())


# A header that is only a page number (`header_by_default`, `_is_page_number`): beside digits and the dashes and brackets around
# them, only page words (`Page`, `p.`, `쪽`, `면`, `페이지`, and the `of`, `제`, `총`, `중` written with them: `1 of 9`,
# `제 3 쪽`, `총 9쪽 중 3쪽`; the number of a page number field is not written, so `Page` or `of` alone is left) and Roman
# numerals in lower case, or in upper case between dashes or brackets (`- iv -`, `ii`, `- IV -`). A word that only spells a
# Roman numeral in upper case (`MIX`, `CV`, `I`) or a lone `No` is a header's word (Pinned by:
# test_hwp_headers.py::TestHeadersByDefault::test_page_number_with_a_page_word_is_left_out,
# test_header_of_words_that_look_like_page_words_is_written)
_PAGE_TOKEN = re.compile(r"[^\s\d\-–—/|.,:()\[\]<>~]+")
_PAGE_WORDS = frozenset(("page", "pages", "pg", "p", "pp", "of", "쪽", "면", "페이지"))
_PAGE_FILLERS = frozenset(("제", "총", "중"))
# The Roman numerals of front-matter pages, 1 to 39 (`i` … `xxxix`): not the l, c, d, m of `cm`, `mm`, `xl`, `mix`, `(c)`
_ROMAN_NUMERAL = re.compile(r"x{0,3}(?:ix|iv|v?i{0,3})")


def _is_page_number(words: str) -> bool:
    """Whether a header's words are a page number only (`_PAGE_TOKEN`)."""
    found = False
    for token in _PAGE_TOKEN.finditer(words):
        word = token.group()
        if word.lower() in _PAGE_WORDS:
            found = True
        elif word in _PAGE_FILLERS:
            continue
        elif (_ROMAN_NUMERAL.fullmatch(word.lower()) and not _touches_a_digit(words, token.start(), token.end())
              and (word.islower() or _between_page_marks(words, token.start(), token.end()))):
            found = True
        else:
            return False
    return found


def _between_page_marks(words: str, start: int, end: int) -> bool:
    """Whether `words[start:end]` stands between a dash or an opening bracket and a dash or a closing bracket (`- IV -`). The
    neighbours are found by index, without copying the text around: one header of `(I) ` repeated took quadratic time."""
    before, after = start - 1, end
    while before >= 0 and words[before].isspace():
        before -= 1
    while after < len(words) and words[after].isspace():
        after += 1
    return before >= 0 and words[before] in "-–—([<" and after < len(words) and words[after] in "-–—)]>"


def _touches_a_digit(words: str, start: int, end: int) -> bool:
    """Whether `words[start:end]` is written against a digit (`v1.0`): part of a version or a code, not a Roman numeral."""
    return (start > 0 and words[start - 1].isdigit()) or (end < len(words) and words[end].isdigit())


def header_by_default(text: str) -> str:
    """The text of a Hangul header written when `include_headers_footers` is off: its words without pictures and other objects
    (a logo in the header was never written by default and would cost a description each time), or '' when it holds no word.

    Hangul forms and reports put the form number and the title of the document in the header (`[별지 제3호 서식] 표준 현장실습학기제
    평가표 및 출석부`, `시험합의서` and its document number): in 9 of 34 real HWP / HWPX files that text was in no other place, and
    leaving headers out dropped it without a warning. A header with no word (`- 1 -`, a page number field) is still left out, and
    so is a page number with a page word or in Roman numerals (`Page 1`, `- 3 쪽 -`, `- iv -`, `p. 2 of 9`; the number of a page
    number field is not written, so `Page` alone is left), and footers. Each distinct header is written once, before the body, as
    with the option on (Pinned by: test_hwp_headers.py).

    The pictures, notes, comments and OLE objects of a header are taken back by the extractor when the header is not written, or
    only its words are."""
    words = "\n".join(" ".join(line.split()) for line in _OBJECT_PLACEHOLDERS.sub(" ", text).split("\n")).strip()
    return words if _LETTER.search(words) and not _is_page_number(words) else ""


class SizeHeadings:
    """Headings told by character size, for Hangul documents that set their titles by size alone.

    Most Hangul documents write every paragraph in the 바탕글 (Normal) style and make a title by setting a larger (usually bold)
    character size on it, not by the 개요 (outline) styles or paragraph heads. In 26 real HWP files and 8 HWPX files, none had an
    outline style or head on a title, so no heading came out at all. A top-level paragraph whose smallest character size is at least
    1.15 / 1.3 / 1.5 times the body size becomes a level 3 / 2 / 1 heading; the body size is the size most text characters of
    the top-level body paragraphs have (counted while they are read, `count`). The paragraph must also look like a title
    (`_size_heading_text`): the same files otherwise gave a heading for a cover-page date, every table-of-contents line, the
    addressee line of a form and a sentence written large. A document with outline headings (style or paragraph head) has its
    titles by size beside them: one outline head on a note left a request for proposals of 89,000 characters with that note as
    its only heading, its 48 chapter and section titles as text, and a press release whose attachment is outlined lost its
    headline. Of ten documents with outline headings (the Korean pairs and the samples of the Hangul libraries) the size
    headings taken away were titles in every one that had any, and no other line
    (Pinned by: test_hwp_size_headings.py::TestSizeHeadings::test_titles_by_size_stand_beside_outline_headings).

    The paragraphs are rendered as they are read, before the body size is known, so a candidate is kept as a `_SizeCandidate` in the
    blocks and settled by `resolve` at the end (Pinned by: test_hwp_size_headings.py).
    """

    def __init__(self) -> None:
        self._sizes: dict[int, int] = {}   # character size → number of characters written in it, top-level body paragraphs
        self._all_sizes: dict[int, int] = {}   # the same over every paragraph but notes (cells, text boxes, headers)

    def count(self, size: int, text: str, *, body: bool = True) -> None:
        """Count the characters of `text`, written in `size`, of a top-level body paragraph (the paragraphs a candidate comes
        from). Only text characters count (`_UNCOUNTED`: not whitespace, not controls), the same in HWP and HWPX: the text of
        tables and notes, written smaller, pulled the body size down and made headings of body lines, and HWP counted the 8 WCHARs
        of each control and the paragraph end, so the same document had other headings as HWP than as HWPX (Pinned by:
        test_hwp_size_headings.py::TestSizeHeadings::test_body_size_is_counted_on_body_paragraphs_only,
        test_hwp_and_hwpx_count_the_same_characters)."""
        characters = len(text.translate(_UNCOUNTED)) if size > 0 else 0
        if characters:
            self._all_sizes[size] = self._all_sizes.get(size, 0) + characters
            if body:
                self._sizes[size] = self._sizes.get(size, 0) + characters

    def body_size(self, candidates: Counter[int] | None = None) -> int:
        """The size most top-level text characters have, the smaller one on a tie. A form or a memo has little top-level
        text but its title, whose size was then the body size and never larger than it: when the largest top-level size is
        also the most frequent one and holds few characters (`_TITLE_ONLY_CHARACTERS`), it is taken for the titles, and the
        body size is the most frequent of the smaller top-level sizes (`수신 각 부서` beside `회의 결과 보고`, `(앞쪽)` beside a
        form title), or, with none, that of every paragraph but notes (the cells of a form) (Pinned by:
        test_hwp_size_headings.py::TestSizeHeadings::test_form_whose_body_is_in_tables_keeps_its_title,
        test_short_body_lines_over_a_table_stay_body_text, test_title_beside_a_shorter_line_keeps_its_heading)."""
        body = _most_frequent(self._sizes)
        # ... and only for a title or two: lines of a memo all in one size, or a notice in large print, are its body
        # (Pinned by: test_hwp_size_headings.py::TestSizeHeadings::test_short_lines_all_in_one_size_stay_body_text)
        lone_title = candidates is None or candidates.get(body, 0) <= _LONE_TITLES
        if body and body == max(self._sizes) and self._sizes[body] <= _TITLE_ONLY_CHARACTERS and lone_title:
            smaller = {size: count for size, count in self._sizes.items() if size < body}
            body = _most_frequent(smaller) if smaller else _most_frequent(self._all_sizes)
        return body

    def candidate(self, body: str, heading: str, size: int, marked: bool = False, numbered: SectionNumber | None = None,
                  raised: str | None = None) -> str:
        candidate = _SizeCandidate(body)
        candidate.heading, candidate.size, candidate.marked, candidate.numbered = heading, size, marked, numbered
        candidate.raised = raised
        return candidate

    def box(self, written: str, cells: list[list[str]], grid: TableGrid) -> str:
        """`written`, a one-column table of the top-level body unfolded into paragraphs, remembering the paragraphs of its
        `cells` when one of them is a candidate: the title of a Korean press release stands in such a box, above the lines
        that sum the release up, and the text of a cell is one string by the time a table is drawn."""
        if not any(type(block) is _SizeCandidate for cell in cells for block in cell):
            return written
        box = _Box(written)
        box.cells, box.grid = cells, grid
        return box

    def row(self, written: str, cells: list[list[str]], grid: TableGrid) -> str:
        """A one-row table of the top-level body as one line of text, its cells joined by a space, when no cell holds more
        than one paragraph — and `written`, the table as it was drawn, when one does.

        A table of one row has a header and nothing under it. In Hangul documents it is a way to set things beside each
        other: the label and the title of an attachment ('붙임 1' beside the title, the bar every attachment of a Korean
        government document opens with), the time of release beside the date, the captions of two charts. In 59 press
        releases 126 of the 219 tables were of this kind and none of them held data; each came out as a table header over
        no rows. The line is a heading by its size when every cell is a candidate, held to the rules of a box (`box`), at
        the smallest of their sizes. Under the label of an attachment (`_ATTACHMENT_LABEL`: '붙임', '참고 2', '별첨') it is
        a heading of level 2 whatever its size: the bar is set a point larger than the body at most, and what follows it is
        a part of the document under that title.

        Deliberate: a row with a cell of several paragraphs, a line break or a table stays a table — two texts set side by
        side are not one line.
        Pinned by: test_hwp_one_row_tables.py.
        """
        filled = [cell for cell in cells if any(block.strip() for block in cell)]
        if not filled or any(len(cell) != 1 or "\n" in cell[0] or _EMBEDDED_TABLE in cell[0] for cell in filled):
            return written
        parts = [cell[0] for cell in filled]
        line = render_table([[" ".join(parts)]])
        # the text of a cell as a heading writes it, where it was read as one that may be a heading (a number without its
        # list bullet), and as it stands where it was not (a cell of one figure)
        titles = [part.heading if type(part) is _SizeCandidate else part for part in parts]
        title = " ".join(titles)
        if len(parts) > 1 and _ATTACHMENT_LABEL.match(titles[0].strip()):
            return f"## {title}"
        if not all(type(part) is _SizeCandidate for part in parts):
            return line
        return self.box(line, [[self.candidate(line, title, min(part.size for part in parts))]], grid)

    def resolve(self, blocks: list[str]) -> list[str]:
        """The blocks with each candidate settled into a heading or left as body text (a plain `str`)."""
        if not any(type(block) in (_SizeCandidate, _Box) for block in blocks):
            return blocks
        titles = Counter(candidate.size for block in blocks
                         for candidate in ((block,) if type(block) is _SizeCandidate else
                                           (inner for cell in block.cells for inner in cell) if type(block) is _Box else ())
                         if type(candidate) is _SizeCandidate)
        body = self.body_size(titles)

        def level_of(block: str | None, body: int = body) -> int:
            if type(block) is not _SizeCandidate or body <= 0:
                return 0
            return next((level for ratio, level in _SIZE_HEADING_LEVELS if block.size >= body * ratio), 0)

        # A paragraph of a box is measured against the size most characters of the whole document have as well: where the
        # text of a document stands in boxes, the little outside them is not its body.
        boxed_body = max(body, _most_frequent(self._all_sizes))

        sequence = [pair for block in blocks
                    for pair in (((paragraph, boxed_body) for cell in block.cells for paragraph in cell)
                                 if type(block) is _Box else ((block, body),))]
        # a numbered title keeps the level of its number when it is set a little larger too; a head by its square has its own
        heads = {**dict.fromkeys(self._raised(sequence), _SECTION_MARK_LEVEL), **self._numbered(sequence),
                 **dict.fromkeys(self._marked(sequence), _SECTION_MARK_LEVEL)}
        settled = []
        for block in blocks:
            if type(block) is _Box:
                settled.extend(self._unfolded(block, lambda inner: level_of(inner, boxed_body), heads))
            elif level := level_of(block) or heads.get(id(block), 0):
                settled.append(f"{'#' * level} {block.heading}")
            else:
                settled.append(str(block) if type(block) is _SizeCandidate else block)
        return settled

    @staticmethod
    def _numbered(sequence: list[tuple[str, int]]) -> dict[int, int]:
        """The ids of the paragraphs that are the numbered title of a section at the size of the text
        (`numbered_title`: '1. 사업개요'), each with its level (`numbered_title_level`), among the blocks of the body and
        the paragraphs of its layout boxes read as one sequence, each with the size its own is measured against.

        Such a paragraph is a title when its number goes on from the one before it (`numbers_in_order`), it is not set
        clearly smaller than the text, and it is no item of a list: a paragraph that begins with a number, whatever
        it says, right over the next number ('1. 신청서' / '2. 통장 사본'; `titles_among`). The last block of the
        document heads nothing. A
        paragraph numbered by Hangul itself (a paragraph head) is not asked: that is how its lists are numbered, and
        a list with its lower levels between the items would be cut into headings
        (Pinned by: test_hwp_numbered_titles.py)."""
        numbers = [block.numbered if type(block) is _SizeCandidate and block.size >= size * _SECTION_MARK_SIZE else None
                   for block, size in sequence]
        if not any(numbers):
            return {}
        texts = [str(block) for block, _ in sequence]
        return {id(sequence[index][0]): numbered_title_level(numbers[index])
                for index in titles_among(numbers, [typed_number(text) for text in texts], texts) if index + 1 < len(numbers)}

    @staticmethod
    def _marked(sequence: list[tuple[str, int]]) -> frozenset[int]:
        """The ids of the paragraphs that are the head of a section by their mark (`section_mark_title`), among the
        blocks of the body and the paragraphs of its layout boxes read as one sequence (each with the size its own is
        measured against): the text of an attachment often
        stands in a box under its bar, and a list goes on from a box into the next cell or the paragraph after it.

        Such a paragraph is a head when it is not set clearly smaller than the text (`_SECTION_MARK_SIZE`: the text of an
        attachment is often a point smaller than the release's) and stands over something: not the last block of the
        document, not over another line that begins with a box nor right under one like itself (a row of them is a list
        or the choices of a form), and, right under another line that begins with a box, only over an item of its own, a
        table or a picture — the last short entry of a check list has a note, a date or a signature under it.

        Deliberate: a picture that is not written (`extract_images` off) leaves no block, so a head is then judged by
        the text around it, and two heads, each over its picture, are a row
        (Pinned by: test_hwp_section_marks.py::TestRowsOfMarkedLines, ::TestMarkedHeadsInBoxes)."""
        found = set()
        for index, (block, size) in enumerate(sequence):
            if type(block) is not _SizeCandidate or not block.marked or block.size < size * _SECTION_MARK_SIZE:
                continue
            if index + 1 == len(sequence):
                continue
            under = str(sequence[index + 1][0])
            over = sequence[index - 1][0] if index else ""
            if starts_with_a_box(under) or (type(over) is _SizeCandidate and over.marked):
                continue
            if not starts_with_a_box(str(over)) or heads_its_items(under) or _is_object(under):
                found.add(id(block))
        return frozenset(found)

    @staticmethod
    def _raised(sequence: list[tuple[str, int]]) -> frozenset[int]:
        """The ids of the paragraphs that are the head of a section by their mark and set a little larger than the text
        (`raised_mark_kind`: between `_RAISED_SIZE_RATIO` and the least heading size, 1.15 times), each with the size its
        own is measured against; not the last block of the document, which heads nothing, and none of a run of them
        (`raised_alone`). The PDF reader writes the same
        line of the printed document as the same heading (`_pdf_paragraphs._raised_heads`)
        (Pinned by: test_hwp_section_marks.py::TestRaisedMarks)."""
        raised = [block.raised if type(block) is _SizeCandidate
                  and size * _RAISED_SIZE_RATIO <= block.size < size * _SIZE_HEADING_LEVELS[-1][0] else None for block, size in sequence]
        return frozenset(id(sequence[index][0]) for index in raised_alone(raised) if index + 1 < len(sequence))

    @staticmethod
    def _unfolded(box: _Box, level_of: Callable[[str | None], int], heads: dict[int, int]) -> list[str]:
        """The blocks of a box: as it was written when it holds no heading, and otherwise as the table unfolds it around its
        headings (`TableGrid.unfold`), so that everything but the heading mark reads as before. Headings of one size
        following each other in a cell are one title set on several lines ('과기정통부-기후부,' / 'AI 데이터센터 신속 구축을
        위한' / '전력계통영향평가 제도 개선 추진') and are written as one. The head of a section by its mark or its number
        (`heads`: `_marked`, `_numbered`, each with its level) is one in a box as outside it, and never a line of such a title."""
        def heading_of(block: str) -> tuple[int, str] | None:
            level = level_of(block)
            if 0 < level <= _BOX_HEADING_MAX_LEVEL:
                return level, block.heading
            return (heads[id(block)], block.heading) if id(block) in heads else None

        if not any(heading_of(block) for cell in box.cells for block in cell):
            return [str(box)]
        return box.grid.unfold(box.cells, heading_of, lambda block, following: (
            following.size == block.size and id(block) not in heads and id(following) not in heads))


def _is_object(block: str) -> bool:
    """Whether a written block is a table or a picture: what a head by its mark stands over as often as over items."""
    text = block.lstrip()
    return text.startswith(("|", "<table", _EMBEDDED_TABLE)) or bool(_OBJECT_PLACEHOLDERS.match(text))


def _most_frequent(sizes: dict[int, int]) -> int:
    """The size most characters have, the smaller one when two are as frequent; 0 without any."""
    return max(sizes.items(), key=lambda item: (item[1], -item[0]))[0] if sizes else 0


# Style name → the level of its outline style (0: none). A document names a handful of styles and gives one to every
# paragraph, so the name was stripped and matched once for each paragraph. Names of documents are kept up to a bound.
_OUTLINE_STYLE_LEVELS: dict[str, int] = {}
_OUTLINE_STYLE_LEVELS_MAX = 1024
_OUTLINE_STYLE_NAME_MAX = 64


def _outline_style_level(style_name: str) -> int:
    level = _OUTLINE_STYLE_LEVELS.get(style_name)
    if level is None:
        match = OUTLINE_STYLE.match(style_name.strip())
        level = int(match.group(1)) if match is not None else 0
        if len(_OUTLINE_STYLE_LEVELS) < _OUTLINE_STYLE_LEVELS_MAX and len(style_name) <= _OUTLINE_STYLE_NAME_MAX:
            _OUTLINE_STYLE_LEVELS[style_name] = level
    return level


def decorated_text(text: str, mark: str, level: int, style_name: str, margin: int, nesting: BulletNesting, *, in_cell: bool,
                   check: str = "", plain: str | None = None, outline: bool = False, size: int = 0,
                   size_headings: SizeHeadings | None = None, heading_text: Callable[[], str] | None = None,
                   top: bool = False, in_note: bool = False, no_heading: bool = False, boxed: bool = False) -> str:
    """The first text piece of a paragraph with its head (`_lists.paragraph_head`) and, for an outline style or outline head, the
    heading mark.

    `mark` and `level` are the paragraph head the format read, `outline` whether that head is an outline head (개요 번호),
    `style_name` the name of the paragraph style, `margin` the left margin of the paragraph shape, `check` the check state of a
    check bullet (HWPX). `plain` is the text without link marks and addresses: whether the paragraph is a heading is decided on it,
    so a link does not change that (as in DOCX). `size` is the smallest character size of the paragraph's text when it is a
    top-level body paragraph (0 otherwise); with `size_headings` such a paragraph can become a heading by its size (`SizeHeadings`).
    `heading_text` gives the text written without bold and italic, used when the paragraph is a heading (a heading is bold by
    its style, as in DOCX). `boxed` is a paragraph of a one-column table of the top-level body, a layout box: it is a
    paragraph of a cell in everything but this, that it can become a heading by its size (`SizeHeadings.box`).

    A paragraph with an outline head is a heading of its outline level + 1, as one in a 개요 style is: Hangul builds the outline
    (and the table of contents) from the head, and a real document put it on 바탕글 paragraphs, which came out as a numbered list
    (Pinned by: test_hwp_size_headings.py::TestOutlineHeads). The style decides the level when both are there, as before.
    An outline head makes a heading only in a top-level body paragraph (`top`); in a text box, a caption or a header it stays a
    number. No paragraph of a footnote or endnote (`in_note`) is a heading: `[^1]: # 1. 항목` is no Markdown heading and broke
    the note (Pinned by: test_hwp_size_headings.py::TestOutlineHeads::test_no_heading_in_a_note_or_text_box).
    No paragraph is a heading with `no_heading`, set for a header written without `include_headers_footers`
    (`header_by_default`): a header in a 개요 style made `# 시험합의서` the first heading of each such document (Pinned by:
    test_hwp_headers.py::TestHeadersByDefault::test_header_written_by_default_is_no_heading).
    An outline head on a paragraph that is a sentence (`_outline_title`) leaves it a numbered paragraph:
    contracts and regulations number their clauses with outline heads (`1. 갑은 을에게 …
    지급한다.`, `가. 다만, … 아니하다.`) (Pinned by:
    test_hwp_size_headings.py::TestOutlineHeads::test_numbered_clause_sentences_stay_numbered_paragraphs).
    """
    plain = text if plain is None else plain
    if in_cell or in_note or no_heading:
        styled = 0
    else:
        styled = _OUTLINE_STYLE_LEVELS.get(style_name)
        if styled is None:
            styled = _outline_style_level(style_name)
    heading_level = styled or (level + 1 if outline and top and _outline_title(plain) else 0)
    # Whether it fits a heading is asked only of a paragraph that could be one: most are not
    heading = bool(heading_level) and len(f"{mark} {plain}" if mark else plain) <= HEADING_MAX_CHARS and "\n" not in plain

    # The level of a bullet paragraph is set from its left margin compared with the preceding items (`BulletNesting`). Other
    # paragraphs close the more deeply indented items
    if mark == "-" and not heading:
        level = nesting.bullet(level, margin)
    else:
        nesting.other(margin)

    head = paragraph_head(mark, level, in_cell=in_cell, heading=heading) + check
    if heading:
        return f"{'#' * min(heading_level, 6)} {head}{text if heading_text is None else heading_text()}"
    # What the document holds at the start of a line of a paragraph is text: a `#` or a `>` typed there is escaped, as in a
    # PDF (`markdown.escape_block_marks`). A manual that shows what is typed at a prompt (`# arch -k`) came out with 273
    # headings, and the `>>` in front of the summary lines of a press release as a quote in a quote. Not in a cell: a row
    # of a table is one line that starts with `|`, or HTML, where a backslash is a backslash. Known accepted gap: a cell
    # written as paragraphs (a layout box, a frame) and the text after a table inside its paragraph are as they were
    # (Pinned by: test_hwp_typed_marks.py).
    written = text if in_cell or ("#" not in text and ">" not in text) else escape_block_marks(text)
    if size and size_headings is not None and (not in_cell or boxed) and mark != "-" and _size_heading_text(plain, boxed=boxed):
        heading_head = paragraph_head(mark, level, in_cell=False, heading=True) + check
        title = text if heading_text is None else heading_text()
        # a title broken by hand is one heading line (a line break inside a heading would end it)
        return size_headings.candidate(head + written, heading_head + " ".join(title.split("\n")) if "\n" in title else heading_head + title, size,
                                       marked=(top or boxed) and not mark and section_mark_title(plain),
                                       numbered=numbered_title(plain) if (top or boxed) and not mark else None,
                                       raised=raised_mark_kind(plain) if (top or boxed) and not mark else None)
    return head + written


def bottom_of_the_lines(lines: Iterable[tuple[int, int]]) -> int | None:
    """How far under the top of its first line a paragraph's last line ends, from the (vertical position, height) of each line
    as Hangul stored them; None without a line, or when a line stands higher than the one before it (the paragraph goes on in
    another column or on another page, where the positions start again).

    A table that takes the whole width (text above and below it only), is placed from the top of its paragraph and starts at
    or under this bottom is drawn under the text of the paragraph, wherever its control stands among the characters. Hangul
    puts the control of such a table at the start, so the table was written first and the line that introduces it after it -
    at the far end of a table of two pages (Pinned by: test_hwp_floating_tables.py::TestTableSetUnderTheLinesOfItsParagraph).
    Known accepted gap: a table that starts between two lines of its paragraph stays where its control is; no document seen
    has one."""
    top = previous = bottom = None
    for position, height in lines:
        if top is None:
            top = previous = position
        if position < previous or height < 0:
            return None
        bottom = position - top + height
        previous = position
    return bottom


class ParagraphPieces:
    """The blocks of one paragraph: its text pieces, and the tables and text boxes that stand between them.

    The paragraph head (number or bullet) and the outline heading mark are attached only to the first text piece of the paragraph.
    Text that continues after a table or text box is the rest of the same paragraph — it got the heading mark too and became
    '# 은 아래와 같다' ('# is as follows') (Pinned by: test_hwp_heads_and_shapes.py::TestOutlineParagraphSplitByATable).

    The extractor appends text to `buffer`, calls `flush` before it appends a table or text box to `blocks`, and takes the blocks
    from `finish`. `decorate` gives a text piece its head (`decorated_text`), from the piece and its text without link marks.

    A hyperlink is a `link_start` and a `link_end` piece around its text, written by the shared rules (`_inline.resolve_inline`);
    a link that does not end in the same piece of text (across a table, a text box or a paragraph end) stays text.
    """

    def __init__(self, decorate: Callable[[str, str, Callable[[], str]], str]) -> None:
        self.blocks: list[str] = []
        self.buffer: list[str] = []
        self._decorate = decorate
        self._headed = False
        # first piece emitted without a head, only placeholders. If the paragraph ends up with no text the number goes here
        self._bare: int | None = None

    def flush(self) -> None:
        buffer = self.buffer
        linked = any(type(piece) is _LinkMark for piece in buffer)
        text = "".join(piece if type(piece) is _LinkMark else piece.translate(_WITHOUT_INLINE_MARKS) for piece in buffer) if linked \
            else "".join(buffer)
        # Marks of neighbouring runs with the same emphasis are joined first, then strikethrough (`resolve_strikes`), scripts, and
        # links and emphasis last, as in DOCX. A heading is written without emphasis (`heading`)
        text = resolve_scripts(resolve_strikes(merge_emphasis_marks(text) if linked else text))
        plain = None
        marked = text
        if linked:
            plain = plain_inline(text).strip()
            text = resolve_inline(text)
        text = text.strip()
        buffer.clear()
        if not text:
            return
        text = self._unspaced(text)
        plain = None if plain is None else self._unspaced(plain)
        if self._headed:
            self.blocks.append(text)
        elif is_placeholder_only(text):
            self._bare = len(self.blocks) if self._bare is None else self._bare
            self.blocks.append(text)
        else:
            # The paragraph written without emphasis, for a heading: resolved only when it is one (most paragraphs are not)
            heading = (lambda: self._unspaced(resolve_inline(marked, emphasis=False).strip())) if linked else (lambda: text)
            self.blocks.append(self._decorate(text, text if plain is None else plain, heading))
            self._headed = True

    def _unspaced(self, text: str) -> str:
        """The written text with its letter-spaced labels joined (`unspaced_label`). On the written text: a cell bold throughout
        has lost its marks by now, and a line with marks or a link left in it is not a label (its words are not all syllables)."""
        if len(text) > _SPACED_LABEL_MAX_CHARS or "  " not in text:
            return text
        return "\n".join(unspaced_label(line) for line in text.split("\n"))

    def finish(self, head: Callable[[], tuple[str, int]], *, in_cell: bool) -> list[str]:
        """The blocks of the paragraph. `head` reads the paragraph head (mark, level); it is called only when no text piece took
        the head, because reading a numbered head counts the number."""
        self.flush()

        # A numbered paragraph holding only a picture also counts its number — otherwise the later numbers shift up. The heading mark and
        # bullet are not attached (they would be left alone).
        # A paragraph holding only a table or text box has no piece to attach to, so just the number goes on the line before it. Without
        # counting it, '3. 추진 일정' after '2. [table]' on the Hangul screen shifted up to '2.'
        # (Pinned by: test_hwp_object_only_numbers.py).
        if not self._headed and not any(self.blocks):
            # An empty numbered paragraph takes its number too, as Hangul draws it, and writes nothing — the rule of DOCX, ODT
            # and RTF. Not counted, the items after it came one number too low ('1. 하나', '2. 셋' where Hangul shows 3.)
            # (Pinned by: test_hwp_heads_and_shapes.py::TestEmptyNumberedParagraph).
            head()
        elif not self._headed:
            mark, level = head()
            number = paragraph_head(mark, level, in_cell=in_cell, heading=False) if mark != "-" else ""
            if self._bare is not None:
                self.blocks[self._bare] = number + self.blocks[self._bare]
            elif number:
                self.blocks.insert(0, number.rstrip())
        return self.blocks
