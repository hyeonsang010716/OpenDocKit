"""HTML → Markdown.

Walks the tree itself instead of using a general-purpose converter such as markdownify: HTML tables exported by Korean
systems (including ones disguised as ".xls") are full of rowspan/colspan, so merged cells must be unfolded onto a grid
(`TableGrid`). Links and emphasis are kept the quiet way (`ConvertOptions.keep_links`, `keep_emphasis`): only `http`, `https`
and `mailto` addresses, only `<b>` / `<strong>` / `<i>` / `<em>`, and nothing for bold that covers a whole block
(docs/decisions/inline-formatting.md).
"""

from collections.abc import Callable
from email.message import Message
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from bs4.element import PreformattedString

from opendockit._compat import sum
from opendockit.extractors._encoding import decode_text, decoding_warning, decoding_warnings
from opendockit.extractors._html_base import (
    READS_LIKE_A_BROWSER,
    TREE_BUILDER,
    _Inline,
    _inline,
    _omitted_rows,
    _Places,
    _replace,
    _table_room,
    _unrendered,
    builder_for,
    builder_for_document,
    parse_html,
)
from opendockit.extractors._html_css import hide_by_style_rules
from opendockit.extractors._html_dom import (
    _closed_after,
    _closed_at_the_end,
    _decompose_all,
    _document_nodes,
    _drop_hidden,
    _drop_permalinks,
    _drop_sidebars,
    _drop_skip_links,
    _drop_unsettled_cut_table,
    _flatten_nested_headings,
    _folded_answers,
    _foster_parent_table_content,
    _image_placeholder,
    _is_page_of_a_site,
    _keep_expander_buttons,
    _keep_preserved_line_breaks,
    _keep_svg_labels,
    _mark_note_references,
    _mark_scripts,
    _mark_struck_text,
    _nest_google_docs_lists,
    _nest_word_lists,
    _open_at_the_end,
    _open_menus_holding_the_page,
    _put_form_values,
    _put_quotes,
    _put_ruby,
    _put_symbol_fonts,
    _reopen_raw_text_elements,
    _unwrap_line_numbered_code,
    _with_table_around_bare_rows,
    _with_title_heading,
)
from opendockit.extractors._html_flex import STYLED_IN_PLACE, part_what_a_row_sets_apart, rows_and_blocks
from opendockit.extractors._html_mail import (
    _calendar_html,
    _declared_charset,
    _first_picture,
    _head_html,
    _html_part,
    _mail_body_html,
    _mhtml_message,
    _mhtml_pictures,
    _unread_frame_warning,
    is_mhtml,
    mail_reads_as_html,
)
from opendockit.extractors._html_math import _put_math, _put_tex_scripts, _put_typed_formulas, typed_formulas_written, typesets_formulas
from opendockit.extractors._html_render import _render_nodes, _settle_fences
from opendockit.extractors._mail import (
    FORWARDED_MAIL_TITLE,
    is_sent_mail,
    mail_attachment_warning,
    mail_box,
    mail_box_title,
    mail_box_warning,
    mail_head_text,
    mail_messages,
)
from opendockit.extractors._notation import omitted_rows_warning
from opendockit.extractors._symbols import SYMBOL_GLYPHS
from opendockit.extractors._xml import markup_left, restore_markup
from opendockit.markdown import restore_spans, solid_length, spans_left
from opendockit.models import ConvertOptions, Extraction, RawImage, Section, SectionKind


# Elements whose `<title>` is not the document title: SVG (a tooltip) and MathML.
_FOREIGN_CONTENT = ("svg", "math")


# How far the documents that are not read once the character limit is exceeded are still looked at for the title of the
# mail (`_unread_title`): this many characters in all, and only up to a closed `<title>` element.
_UNREAD_TITLE_CHARS = 100_000
_TITLE_OPENING = re.compile(r"<title\b", re.IGNORECASE)
_TITLE_CLOSING = re.compile(r"</title\s*>", re.IGNORECASE)


# An unclosed select, which the front-part check (`_extract_front`) cannot trust.
_SELECT_OPENING = re.compile(r"<select\b", re.IGNORECASE)
_SELECT_CLOSING = re.compile(r"</select\s*>", re.IGNORECASE)


# Length of the front part read first in a large document = character limit × this multiple (`_extract_front`). A text-dense
# document exceeds the limit with the first front part; if it does not, the front part grows by the text density. If by the
# density the whole document may also be within the limit, it looks as far as the last front part
# (× `_LAST_FRONT_CHARS_PER_LIMIT`), which holds the usual markup ratio of HTML (3–10 times the text).
_FIRST_FRONT_CHARS_PER_LIMIT = 2
_LAST_FRONT_CHARS_PER_LIMIT = 8
# The end of the `<head>` of a document, looked for in this much of its start: the front part is measured from there.
# A `</head>` further in is a stray one in the body and all the text before it would be read to find a limit exceeded
# (Pinned by: test_core_mail_parts_and_icons.py::TestMailsAreRenderedApart::test_end_of_head_far_into_a_part_does_not_size_its_front_part).
_HEAD_END = re.compile(r"</head\s*>", re.IGNORECASE)
_HEAD_SEARCH_CHARS = 1_000_000


# Markdown decoration characters left out when counting the characters of the front part (`_extract_front`). An element cut at
# the end of the front part (an unclosed pre, math, heading …) is interpreted differently in the whole document, so its fence,
# `$` or `#` may be absent from the whole conversion — leaving them out never counts more than there really is.
_MARKDOWN_DECORATION = re.compile(r"[#`$>*~^_{}\\]")
# With links kept, the address part of `[text](address)` and the brackets are left out of that count as well. A link inside an
# element cut at the end of the front part can be plain text in the whole conversion (a heading that turns out to hold a table
# is read as text only), so the front part must not count what the link added. The emphasis marks are already left out (`*`).
# Addresses are percent-encoded (`_inline.link_target`), so they hold no whitespace or parentheses
# (Pinned by: test_inline_formatting.py::TestCharacterLimit::test_front_of_a_large_page_does_not_count_link_addresses).
_LINK_ADDRESS = re.compile(r"\]\((?:https?://|mailto:)[^()\s]*\)", re.IGNORECASE)
_LINK_BRACKETS = re.compile(r"[\[\]]")


# Reading malformed pages "like a browser" below (content after `</html>`, a second concatenated document, raw-text elements
# such as <textarea>/<xmp>, the later parts of a mail) needs an HTML5 parser. Which one builds the tree is decided in
# `_html_base`: libxml2's own tokenizer from 2.14, or html5lib where lxml bundles an older libxml2 (its Windows wheels).
# The warning is for the one case where neither is there — html5lib not installed on such a platform — because the content
# is then lost and cannot be repaired here
# (Pinned by: test_core_html.py::TestOlderHtmlParser).
_OLD_PARSER_WARNING = ("The installed lxml bundles an HTML parser older than libxml2 2.14 (as its Windows builds do) and html5lib "
                       "is not installed, so content of malformed or multi-part HTML and mail (text after the end of the page, "
                       "further mail parts) may be missing.")
# The same loss, for the pages handed to the older parser because the HTML5 one reads their shape too slowly — very large
# or very deeply nested (`_html_base._HTML5LIB_MAX_CHARS`, `_HTML5LIB_MAX_DEPTH`). Its own sentence, so that it is clear
# which of the two happened.
_LARGE_PAGE_WARNING = ("This page is too large or too deeply nested to read with the HTML5 parser, and the one bundled with "
                       "lxml on this platform was used instead, so content of malformed or multi-part HTML and mail (text "
                       "after the end of the page, further mail parts) may be missing.")


def extract_html(data: bytes, options: ConvertOptions) -> Extraction:
    extraction = _extract_html(data, options)
    if not READS_LIKE_A_BROWSER and _OLD_PARSER_WARNING not in extraction.warnings:
        extraction.warnings.append(_OLD_PARSER_WARNING)
    return extraction


def _read_one_document(text: str, read: Callable[[], Extraction]) -> Extraction:
    """`read()` — the front-part check and the whole parse of one HTML document — with one tree builder for all of it.

    The builder is decided from the document itself: the decoded page, or one body of a mail. Decided from the file, a mail
    with an ordinary attachment was over html5lib's size limit on its base64 alone, so its HTML body — a few hundred bytes —
    went to the older parser and lost the later parts html5lib is there to keep, with a warning that blamed the size of a
    page that was tiny (Pinned by: test_core_html.py::TestLargePagesKeepTheOlderParser::
    test_a_mail_with_a_large_attachment_reads_its_body_with_the_html5_parser). Counted in characters of the decoded text,
    which is what html5lib's time grows with, so a Korean page is not sent to the older parser at a third of the size of an
    English one. One document is still read by one builder from the front check to the end
    (Pinned by: test_core_html_raw_text_and_removal.py::TestUnclosedRawTextElementInALargePage).
    """
    builder = builder_for(text)
    token = builder_for_document.set(builder)
    try:
        extraction = read()
    finally:
        builder_for_document.reset(token)
    if builder != TREE_BUILDER and _LARGE_PAGE_WARNING not in extraction.warnings:
        extraction.warnings.append(_LARGE_PAGE_WARNING)
    return extraction


def _extract_html(data: bytes, options: ConvertOptions) -> Extraction:
    # A declared charset is used only when strict decoding succeeds (decode_text holds the order of decisions). When the
    # declaration was ignored, documents declaring `shift_jis`/`windows-1252` were garbled as CP949
    # (Pinned by: test_text_html.py::TestHtmlDeclaredCharset).
    # Mail (.eml, `_mail.mime_mail`) has its HTML body part read like MHTML, with the header (subject, sender …) placed before
    # the body (Pinned by: test_text_html.py::TestEncodedMail, test_core_mail_and_detect.py::TestMailWithoutTransferEncoding).
    # Mail shaped like MHTML (a single text/html part, or multipart/related with embedded photos) is read as mail when it was
    # sent (`_mail.is_sent_mail`).
    # An mbox mailbox (two or more mails) is a mailbox even when its first mail is MHTML-shaped (same order as `detect`).
    mails, total = mail_box(data)
    if len(mails) < 2 and is_mhtml(data):
        message = _mhtml_message(data)
        if is_sent_mail(message):
            # A sent mail shaped like MHTML (a single text/html part; multipart/related at the top, as Outlook and Apple Mail send
            # a mail with pictures in its body) is read as the mail it is. Read as a saved page, only its first HTML body part was
            # read: a meeting invitation, a forwarded mail, the plain-text body of a picture-only HTML and the HTML parts after
            # the first were lost without a warning
            # (Pinned by: test_core_mail_parts_and_icons.py::TestMailWithRelatedPartsAtTheTop).
            return _extract_mail([message], 1, options)
        part = _html_part(message)
    else:
        if any(mail_reads_as_html(mail) for mail in mails):
            return _extract_mail(mails, total, options)
        message = part = None
    saved_picture = None
    if part is None:
        declared = _declared_charset(data)
    else:
        data, declared = part[0], part[1] or _declared_charset(part[0])
        saved_picture = _mhtml_pictures(message) if options.extract_images else None

    text, encoding = decode_text(data, declared, markup=True)
    text = _with_table_around_bare_rows(text)
    extraction = _read_one_document(text, lambda: _extract_front(text, encoding, options, saved_picture)
                                    or _extract(text, encoding, options, saved_picture))

    section = extraction.sections[0]
    section.text = _with_title_heading(section.text, extraction.metadata.get("title"))
    warning = _unread_frame_warning(message, text) if part is not None else None
    if warning:
        extraction.warnings.append(warning)
    return extraction


def _extract_mail(mails: list[Message], total: int, options: ConvertOptions) -> Extraction:
    """Mails read as HTML (`_mail.mail_box` — an mbox mailbox holds several): for each mail, the bodies of that mail and of its
    forwarded mails (`_mail.mail_messages`) in order.

    Each body uses its HTML parts or, if there are none, its plain-text part turned into paragraphs. A forwarded mail is
    preceded by the 'Forwarded message' heading and that mail's header (the same shape as the text extractor's
    `_mail.forwarded_mail_head`). When the mailbox holds several mails, each is preceded by `## Message N` and its header
    (`_mail.mail_box_title`, the same shape as the text extractor). The HTML body of a forwarded mail used to push out the
    outer plain-text body (Pinned by: test_core_text_and_mail.py::TestForwardedMail,
    test_core_mail_parts_and_icons.py::TestMailboxWithSeveralMails).

    Each body part, each header block and each meeting invitation is decoded and rendered as a document of its own, as a mail
    program shows each mail apart, and the Markdown is joined (`_extract_documents`). Joined into one HTML and parsed once,
    an unclosed `<!--`, `<style>`, `<title>`, attribute quote or `display:none` element in one mail swallowed every later
    mail and forwarded mail without a warning, and an unclosed blockquote or pre took them into the quote
    (Pinned by: test_core_mail_parts_and_icons.py::TestMailsAreRenderedApart).
    """
    documents: list[str] = []
    encodings: list[str] = []

    for number, mail in enumerate(mails, start=1):
        messages, _ = mail_messages(mail)
        for index, message in enumerate(messages):
            if index:
                documents.append(f"<h2>{FORWARDED_MAIL_TITLE}</h2><p>{_head_html(message)}</p>")
            elif number > 1:
                documents.append(f"<h2>{mail_box_title(number)}</h2><p>{_head_html(message)}</p>")
            bodies, found = _mail_body_html(message)
            documents.extend(bodies)
            documents.append(_calendar_html(message))
            encodings.extend(found)

    encoding = encodings[0] if encodings else "utf-8"
    saved_picture = _first_picture([_mhtml_pictures(mail) for mail in mails]) if options.extract_images else None
    extraction = _extract_documents([document for document in documents if document], encoding, options, saved_picture)

    section = extraction.sections[0]
    title = f"## {mail_box_title(1)}\n\n" if len(mails) > 1 else ""
    section.text = f"{title}{mail_head_text(mails[0])}\n\n{section.text}".lstrip()

    extraction.warnings.extend(warning for warning in decoding_warnings(encodings) if warning not in extraction.warnings)
    extraction.warnings.extend(warning for warning in (mail_attachment_warning(*mails), mail_box_warning(len(mails), total))
                               if warning)
    return extraction


def _extract_documents(documents: list[str], encoding: str, options: ConvertOptions,
                       saved_picture: Callable[[str], bytes | None] | None) -> Extraction:
    """Several HTML documents rendered one by one and joined as one section, in order: what one document leaves open (a
    comment, a raw-text element, a quote, a hidden element) ends with it. Pictures are numbered on across the documents, a
    warning is given once and the rows left out of tables are added up. Once the documents read so far exceed the character
    limit, the rest is not read; each document has what is left of the limit for its own front-part check
    (`_extract_front`). The title is the first one of the documents; when the limit stops the reading before a title is met,
    what is not read is still looked at for it (`_unread_title`): the rest of the document that crossed the limit as a
    front part, then the documents after it
    (Pinned by: test_core_mail_parts_and_icons.py::TestMailsAreRenderedApart)."""
    combined = Extraction(metadata={"encoding": encoding})
    texts: list[str] = []
    omitted: list[int] = []
    read = 0
    front: list[int] = []

    for document in documents:
        read += 1
        piece = _read_one_document(document, lambda: (
            _extract_front(document, encoding, options, saved_picture, combined.images, omitted, combined.chars, front)
            or _extract(document, encoding, options, saved_picture, images=combined.images, omitted=omitted)))
        combined.images = piece.images
        if "title" in piece.metadata and "title" not in combined.metadata:
            combined.metadata["title"] = piece.metadata["title"]
        combined.warnings.extend(warning for warning in piece.warnings if warning not in combined.warnings)
        text = piece.sections[0].text
        if text.strip():
            texts.append(text)
        # A front part that exceeds what is left of the limit holds more than that, so it is counted like any other text
        # (Pinned by: test_core_mail_parts_and_icons.py::TestMailsAreRenderedApart::test_documents_after_the_limit_are_not_read).
        if options.max_chars is not None and combined.count(_counted(text, options), options):
            break

    if "title" not in combined.metadata:
        title = _unread_title(documents[read - 1:], front[0]) if front else _unread_title(documents[read:])
        if title:
            combined.metadata["title"] = title
    if sum(omitted):
        combined.warnings.append(omitted_rows_warning(sum(omitted)))
    combined.sections.append(Section(SectionKind.DOCUMENT, 1, "\n\n".join(texts)))
    return combined


def _unread_title(documents: list[str], read: int = 0) -> str:
    """The first title in what was not read because the character limit was exceeded, or "": `documents` without the first
    `read` characters of the first one (the front part of the document that crossed the limit, which held no title).

    When the parts of a mail were one document the title of a later part was still found (`metadata["title"]`), and a mail
    over the limit lost it once each part was read on its own. Only the start of what was not read is looked at
    (`_UNREAD_TITLE_CHARS` in all) — a title is in the head, and the documents are not read so that a large mail over the
    limit stays cheap. A document that fits is parsed as it would have been read; of one that is cut off only what ends
    with a closed `<title>` element, so that a title is never half of one
    (Pinned by: test_core_mail_parts_and_icons.py::TestMailsAreRenderedApart::test_title_of_a_part_after_the_limit_is_still_found,
    test_title_cut_off_where_the_look_for_a_title_ends_is_not_a_title).

    The title found is the one the conversion without a limit gives, or none. The rest of the document that crossed the
    limit comes first: with only the documents after it looked at, a part whose own `<title>` lay behind its front part
    gave the mail the title of the next part, where the whole conversion has its own. That document is parsed again from
    its start (a title is only told from an SVG tooltip, a comment or a script by what is open before it). A document
    that holds no `<title` at all has no title and costs nothing of the bound — it is only searched, not parsed. One
    whose `<title` could not be looked at to the end of the document ends the look: a title after it may not be the
    first one
    (Pinned by: test_core_mail_parts_and_icons.py::TestMailsAreRenderedApart::
    test_title_behind_the_front_part_of_the_part_over_the_limit_is_the_title,
    test_title_of_a_later_part_is_not_taken_when_the_part_over_the_limit_was_not_looked_at_to_its_end,
    test_title_after_a_long_part_without_one_is_still_found).
    """
    left = _UNREAD_TITLE_CHARS
    for document in documents:
        start, read = read, 0
        # from the last tag the part read ended in: its `<title>` may be that tag, with the title text still unread
        opening = _TITLE_OPENING.search(document, max(document.rfind("<", 0, start), 0))
        if opening is None:
            continue
        end = min(len(document), start + left)
        if opening.end() > end:
            break
        left -= end - start
        looked = document[:end]
        if end < len(document):
            closings = list(_TITLE_CLOSING.finditer(looked, opening.end()))
            if not closings:
                break
            looked = looked[:closings[-1].end()]
        title = _document_title(parse_html(looked))
        if title:
            return title
        if end < len(document):
            break
    return ""


_BASE_ADDRESS_MAX = 2_000


def _base_address(soup: BeautifulSoup) -> str | None:
    """The web address the first `<base href>` of the page gives its relative addresses, or None: for one that names no host
    ('http://', 'http://[domain]/') or is longer than `_BASE_ADDRESS_MAX`, which every link of the page would repeat."""
    base = soup.find("base", href=True)
    address = str(base["href"]).strip() if base is not None else ""
    if len(address) > _BASE_ADDRESS_MAX or not address.lower().startswith(("http://", "https://")):
        return None
    try:
        return address if urlsplit(address).hostname else None
    except ValueError:
        return None


def _counted(text: str, options: ConvertOptions) -> int:
    """The characters of rendered text counted against the limit, never more than the final text holds: without Markdown
    decoration (`_MARKDOWN_DECORATION`) and, with links kept, without link addresses and brackets."""
    if options.keep_links:
        text = _LINK_BRACKETS.sub("", _LINK_ADDRESS.sub("", text))
    return solid_length(_MARKDOWN_DECORATION.sub("", text))


def _extract_front(text: str, encoding: str, options: ConvertOptions,
                   saved_picture: Callable[[str], bytes | None] | None, images: list[RawImage] | None = None,
                   omitted: list[int] | None = None, used: int = 0, read: list[int] | None = None) -> Extraction | None:
    """For a large document, read only the front part first. If that alone exceeds the character limit, return that
    extraction and do not parse the rest. None when it cannot be told whether the limit will be exceeded (the whole document
    is read).

    Parsing a 40MB document whole, only for it to be rejected anyway, took 34 s and 2.5GB. The text of the front part is
    contained as is in the text of the whole, so exceeding the limit here means the whole exceeds it too
    (Pinned by: test_text_html.py::TestLargeHtmlStopsEarly). When the first front part (limit × 8 characters) is within the
    limit, the whole is estimated from its text density, and if the whole looks likely to exceed the limit the front part is
    grown enough to exceed it (1.5 times margin, at least double) and examined again — an 'Excel download' (47MB) with
    formatting attributes on every cell had its first front part within the limit, so the whole was parsed again, taking 22 s
    and 2.6GB (Pinned by: test_markup_heavy_document_over_the_limit_is_not_parsed_whole). The first front part starts small, at
    limit × 2 characters — starting at limit × 8, a text-dense 100,000-row 'Excel download' (9MB) took 7.6 s parsing and
    rendering four times what was needed to exceed the limit
    (Pinned by: test_text_html.py::TestLargeHtmlStopsEarly::test_dense_table_over_the_limit_parses_little_more_than_it_needs).
    The front part goes up to half of the document only — beyond that the whole is read.
    The front part does not keep an aria-hidden app root for being 'half of the document text' (`whole=False`) — in the front
    part it was half and stayed, while in the whole it was removed, so text absent from the whole conversion (916 characters)
    exceeded the limit of 966 characters (Pinned by: test_core_html_mail_hidden_and_frames.py::
    TestAriaHiddenAppRootUnderAModal::test_early_stop_on_a_large_page_does_not_count_text_the_whole_page_hides). For a raw
    text element (textarea etc.) reaching the end of the front part, whether to re-read it is decided by whether it is closed
    in the whole document (`_closed_after`) — the interpretation must match the whole conversion
    (Pinned by: test_core_html_raw_text_and_removal.py::TestUnclosedRawTextElementInALargePage). If the front part has an
    unclosed select, the whole is read — lxml discards elements inside a select differently depending on later markup (the
    next select etc.), so the front part exceeded the limit with text absent from the whole conversion
    (Pinned by: TestUnclosedSelectInALargePage). The characters of the front part are counted without Markdown decoration
    characters (`_MARKDOWN_DECORATION`) — in broken markup a `<pre>`/`<math>` caught at the end of the front part exceeded the
    limit with a fence or `$` absent from the whole conversion (Pinned by: test_core_round45.py::TestLimitOnBrokenHtml).

    `used` is what the documents before this one have used of the limit (the parts of a mail, `_extract_documents`): the front
    part exceeds once it holds more than what is left. Its size still comes from the whole limit — sized from what is left, the
    front part of a later mail part was a few hundred characters once the limit was nearly used up, an ordinary
    `<head><style>` filled it, no text was found in it and the whole part was parsed only to be cut off (a 21.6MB mail:
    12.9 s and 1.3GB, 1.5 s when the parts were one document). The sizes are measured from the end of `<head>`, which holds
    no text: with a small limit the head of a mail part alone is longer than the last front part, and while the parts were
    one document the text of the part before it had kept the front part growing; the front part grows by the text density
    of what follows the head
    (Pinned by: test_core_mail_parts_and_icons.py::TestMailsAreRenderedApart::test_large_part_over_what_is_left_of_the_limit_is_not_parsed_whole).
    When `read` is given, the length of a front part that is returned is added to it.
    """
    limit = options.max_chars
    if limit is None or len(text) <= limit * _FIRST_FRONT_CHARS_PER_LIMIT * 2:
        return None
    left = limit - used
    head = _HEAD_END.search(text, 0, _HEAD_SEARCH_CHARS)
    start = head.end() if head is not None else 0
    size = start + limit * _FIRST_FRONT_CHARS_PER_LIMIT
    last = start + limit * _LAST_FRONT_CHARS_PER_LIMIT
    # Each front part is drawn from the start of the document, so each starts from the span and grid budgets the whole document
    # would (`markdown.span_budget`): spent by the attempts before, the spans of the front part returned were not those of the full
    # conversion. A front part that is not returned leaves the budget as it found it
    # (Pinned by: test_core_html.py::TestSpanBudgetOfFrontParts).
    spans = spans_left()
    typeset = typesets_formulas(text)
    markup = markup_left()  # and from the budgets of markup (`_xml.markup_budget`), for the same reason

    while len(text) > size * 2:
        restore_spans(spans)
        restore_markup(markup)
        end = text.rfind(">", 0, size)
        if end <= 0:
            return None
        front = text[:end + 1]
        if len(_SELECT_OPENING.findall(front)) > len(_SELECT_CLOSING.findall(front)):
            return None  # an unclosed select is interpreted differently depending on later markup
        closed = _closed_at_the_end(front) | _closed_after(text, end + 1)
        rows: list[int] | None = None if omitted is None else []
        extraction = _extract(front, encoding, options, saved_picture, whole=False, closed=closed, images=images, omitted=rows,
                              typeset=typeset)
        counted = _counted(extraction.sections[0].text, options)
        extraction.chars += counted
        if counted > left:
            extraction.exceeded = True
            if omitted is not None and rows:
                omitted.extend(rows)
            if read is not None:
                read.append(len(front))
            return extraction
        if counted * len(text) <= left * len(front):
            if size >= last:
                restore_spans(spans)
                restore_markup(markup)
                return None  # at this density the whole may also be within the limit
            size = last
            continue
        # enough to exceed the limit + 1.25 times margin
        size = max(size * 3 // 2, start + (len(front) - start) * left * 5 // (counted * 4))
    restore_spans(spans)
    restore_markup(markup)
    return None


def _document_title(soup: BeautifulSoup) -> str:
    """The title of a parsed document, or "". Whitespace in a title collapses to single spaces, as browsers show it: a
    `<title>` written over several lines became a heading line followed by loose lines, one of them a list item
    (Pinned by: test_audit_web_fixes.py::TestTitleOverSeveralLines). The title is the first `<title>` outside SVG and MathML:
    an icon's `<svg><title>Close icon</title>` (its tooltip) became the heading of a page, or of an EPUB chapter, that has no
    title of its own (Pinned by: test_core_html.py::TestTitleInsideSvg, test_epub.py::TestTitleInsideSvg)."""
    element = soup.title
    if element is not None and element.find_parent(_FOREIGN_CONTENT) is not None:
        element = next((element for element in soup.find_all("title") if element.find_parent(_FOREIGN_CONTENT) is None), None)
    return " ".join(element.string.split()) if element is not None and element.string else ""


def _extract(text: str, encoding: str, options: ConvertOptions,
             saved_picture: Callable[[str], bytes | None] | None = None, whole: bool = True,
             closed: frozenset[str] | None = None, images: list[RawImage] | None = None,
             omitted: list[int] | None = None, typeset: bool | None = None) -> Extraction:
    """One HTML document as one section. `typeset` is whether the document `text` is the front part of has its formulas typeset
    (`typesets_formulas`), None when `text` is all of it. Pictures are numbered on after `images` (copied, not changed). When `omitted` is
    given, the rows left out of tables are added to it instead of being reported here."""
    # For an HTML fragment starting with an XML declaration (`<?xml …?><TABLE>`), bs4 emitted XMLParsedAsHTMLWarning to the
    # caller. This is a document already decided to be read with this parser — XML data goes to text at detection
    # (Pinned by: test_core_html.py::TestXmlDataWithHtmlElementNames).
    soup = parse_html(text)

    metadata = {"encoding": encoding}
    title = _document_title(soup)
    if title:
        metadata["title"] = title

    _reopen_raw_text_elements(soup, _closed_at_the_end(text) if closed is None else closed)
    hide_by_style_rules(soup)
    cut = frozenset() if whole else _open_at_the_end(soup)
    openers: set[int] = set()
    folded = _folded_answers(soup, cut, openers)
    _keep_expander_buttons(soup, openers)
    _keep_svg_labels(soup, cut)
    _put_tex_scripts(soup)
    if typesets_formulas(text) if typeset is None else typeset:
        _put_typed_formulas(soup)
        if title:
            metadata["title"] = typed_formulas_written(title)
    # A step for one kind of element walks the whole page for it: not where the source holds none
    lowered = text.lower()
    if "skip" in lowered:   # every link of a page is looked at
        _drop_skip_links(soup)
    base = _base_address(soup)
    _open_menus_holding_the_page(soup, whole)
    has_asides = "<aside" in lowered
    of_a_site = not has_asides or "<nav" in lowered or _is_page_of_a_site(soup)
    styled = rows_and_blocks(soup) if "<style" in lowered and "display" in lowered else {}
    _decompose_all(_unrendered(soup))
    if has_asides:
        _drop_sidebars(soup, of_a_site)
    # Not only comments: a DOCTYPE in the middle of the body is a node of its own too, and its name came out as the paragraph
    # `html` (Pinned by: test_audit_html_text.py::TestDoctypeInsideTheBody)
    _decompose_all([node for node in soup.descendants if isinstance(node, PreformattedString)])
    _drop_hidden(soup, kept=folded, whole=whole)
    if styled or STYLED_IN_PLACE.search(lowered):
        part_what_a_row_sets_apart(soup, styled)
    _drop_permalinks(soup)
    _keep_preserved_line_breaks(soup)
    _unwrap_line_numbered_code(soup)

    extraction = Extraction(metadata=metadata, images=list(images or ()))
    warning = decoding_warning(encoding)
    if warning:
        extraction.warnings.append(warning)
    places: _Places = {}

    for image in soup.find_all("img"):
        _replace(image, _image_placeholder(image, extraction, options, saved_picture), places)

    # Equations, form values, super/subscripts, ruby and strikethrough are turned into text before rendering, so they come out the
    # same on paths that only collect text, such as headings, table cells and folded lists.
    _put_math(soup)
    if any(font in lowered for font in SYMBOL_GLYPHS):
        _put_symbol_fonts(soup)
    _put_form_values(soup)
    if "<q" in lowered:
        _put_quotes(soup)  # before the scripts and rubies, which are turned into text with a `<q>` inside them
    _mark_note_references(soup)  # before the scripts: a raised reference is no exponent
    _mark_scripts(soup)
    if "<ruby" in lowered:
        _put_ruby(soup)
    _mark_struck_text(soup, links=options.keep_links, emphasis=options.keep_emphasis)

    _flatten_nested_headings(soup)
    _foster_parent_table_content(soup)
    _nest_google_docs_lists(soup)
    _nest_word_lists(soup)
    _drop_unsettled_cut_table(soup, cut)
    rows: list[int] = []
    token = _omitted_rows.set(rows)
    room_token = _table_room.set(options.max_chars)
    inline = (_Inline(options.keep_links, options.keep_emphasis, cut, base, options.keep_highlights)
              if options.keep_links or options.keep_emphasis or options.keep_highlights else None)
    inline_token = _inline.set(inline)
    try:
        rendered = _settle_fences(_render_nodes(_document_nodes(soup), list_depth=0))
        extraction.sections.append(Section(SectionKind.DOCUMENT, 1, rendered))
    finally:
        _inline.reset(inline_token)
        _table_room.reset(room_token)
        _omitted_rows.reset(token)
    if omitted is not None:
        omitted.append(sum(rows))
    elif sum(rows):
        extraction.warnings.append(omitted_rows_warning(sum(rows)))
    return extraction
