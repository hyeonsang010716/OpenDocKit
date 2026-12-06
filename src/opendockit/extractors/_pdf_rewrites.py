"""Three functions of pdfminer and pdfplumber written again to give the same result in less time.

A fifth of the time a PDF takes was spent in three places that do the same small thing for every character and every
operator of a page: pdfplumber turns each object of the layout into a dict through a function that resolves every value
(7.2 million calls on 205 pages, nearly all of them for a number or a string that needs none), pdfminer's tokenizer
reads a number or an operator in two calls with a regular expression each, and its interpreter builds the name of the
method of an operator and looks it up for every operator. The three here give what the library's give, value for value
and in the same order (the 320 PDFs of round 1: 128.7 s to 111.6 s; see docs/decisions/pdf-limits.md).

They are copies of the library's logic, which is the risk: a release that changes one of the originals would leave a
copy that silently differs. So a rewrite is installed only where the file it was written from is one it was compared
with (`_KNOWN`, by the hash of the file), and the library's own function stays everywhere else: slower, never different
(Pinned by: test_pdf_rewrites.py).
"""

import hashlib
import logging
import re
from unicodedata import normalize as normalize_unicode

from pdfminer import pdfinterp, psparser, settings
from pdfminer.layout import LTChar, LTCurve, LTTextContainer
from pdfminer.pdfinterp import PDFContentParser, PDFInterpreterError, PDFPageInterpreter
from pdfminer.pdftypes import stream_value
from pdfminer.psparser import KWD, PSEOF, PSBaseParser, PSKeyword, keyword_name
from pdfplumber import page as plumber_page
from pdfplumber.utils import pdfinternals


# The files the rewrites follow, by SHA-256: pdfminer.six 20251230 and 20260107 (the tokenizer and the interpreter are
# the same in both but for the wording of log calls), pdfplumber 0.11.9 to 0.11.11 (the same files in all three).
_KNOWN = {
    "psparser": frozenset({
        "18cf1690e4c7e2266de8",
        "169247c80a69cee45f7d",
    }),
    "pdfinterp": frozenset({
        "1329b8bebeeb73457033",
        "d416f1d90fd9e4521176",
    }),
    "page": frozenset({"ef423b47ed5a2a467275"}),
    "pdfinternals": frozenset({"1a0074734817d08f5c83"}),
}


def _is_known(module: object, name: str) -> bool:
    """Whether the source file of the module is one the rewrite was compared with. A module without a readable source
    file is not."""
    try:
        with open(module.__file__, "rb") as source:
            digest = hashlib.sha256(source.read()).hexdigest()
    except (AttributeError, OSError, TypeError):
        return False
    return digest[:20] in _KNOWN[name]


# --- pdfplumber: an object of the layout as a dict ---------------------------------------------------------------------

_library_process_object = plumber_page.Page.process_object
_resolve_all = pdfinternals.resolve_all
_resolve_and_decode = pdfinternals.resolve_and_decode
_ALL_ATTRS = plumber_page.ALL_ATTRS
# The values `resolve_all` gives back as they are: it follows references and walks lists, tuples and dicts
_PLAIN = frozenset((int, float, str, bool, type(None)))
_kinds: dict[type, str] = {}
# The decoded name of a colour space: one name for all the characters of a page. Bounded: a name comes from the document
_decoded_names: dict[str, object] = {}
_DECODED_NAMES_KEPT = 256


def _process_object(self, obj):
    """pdfplumber's `Page.process_object`: the same keys in the same order with equal values of the same types. A value
    that is a number, a string, None or a tuple of those is taken as it is (`resolve_all` makes an equal tuple of such a
    tuple); the kind of a class and the decoded name of a colour space are worked out once."""
    cls = obj.__class__
    kind = _kinds.get(cls)
    if kind is None:
        kind = _kinds[cls] = re.sub(plumber_page.lt_pat, "", cls.__name__).lower()
    attr = {}
    for key, value in obj.__dict__.items():
        if key in _ALL_ATTRS:
            kind_of_value = type(value)
            if kind_of_value in _PLAIN:
                attr[key] = value
            elif kind_of_value is tuple and all(type(item) in _PLAIN for item in value):
                attr[key] = value
            else:
                attr[key] = _resolve_all(value)
    attr["object_type"] = kind
    attr["page_number"] = self.page_number
    for space in ("ncs", "scs"):
        if hasattr(obj, space):
            name = getattr(obj, space).name
            if type(name) is str:
                decoded = _decoded_names.get(name)
                if decoded is None:
                    if len(_decoded_names) >= _DECODED_NAMES_KEPT:
                        _decoded_names.clear()
                    decoded = _decoded_names[name] = _resolve_and_decode(name)
                attr[space] = decoded
            else:
                attr[space] = _resolve_and_decode(name)
    is_char = isinstance(obj, LTChar)
    if is_char or isinstance(obj, LTTextContainer):
        text = obj.get_text()
        norm = self.pdf.unicode_norm
        attr["text"] = normalize_unicode(norm, text) if norm is not None else text
    if is_char:
        state = obj.graphicstate
        attr["stroking_color"] = state.scolor if isinstance(state.scolor, tuple) else (state.scolor,)
        attr["non_stroking_color"] = state.ncolor if isinstance(state.ncolor, tuple) else (state.ncolor,)
        if isinstance(attr["fontname"], bytes):
            attr["fontname"] = plumber_page.fix_fontname_bytes(attr["fontname"])
    elif isinstance(obj, LTCurve):
        point2coord = self.point2coord
        attr["pts"] = list(map(point2coord, attr["pts"]))
        attr["path"] = [(command, *map(point2coord, points)) for command, *points in obj.original_path]
        attr["dash"] = obj.dashing_style
    mb_x0, mb_top = self.mediabox[:2]
    if "y0" in attr:
        attr["top"] = (self.height - attr["y1"]) + mb_top
        attr["bottom"] = (self.height - attr["y0"]) + mb_top
        attr["doctop"] = self.initial_doctop + attr["top"]
    if "x0" in attr and mb_x0 != 0:
        attr["x0"] = attr["x0"] + mb_x0
        attr["x1"] = attr["x1"] + mb_x0
    return attr


# --- pdfminer: the numbers and operators of a content stream -------------------------------------------------------------

_library_parse_main = PSBaseParser._parse_main
# What `_parse_main`, `_parse_number`, `_parse_float` and `_parse_keyword` take, in the order they test it:
#   a number: `-`, `+` or a digit, then digits, then perhaps `.` and digits (`int()` or `float()` of it; no token
#             where that fails: a sign alone)
#   a float : `.` and digits
#   a word  : an ASCII letter, then everything up to a delimiter or white space
# after white space as `\S` ends it (NUL is not white space: the library steps over it by itself).
_SIMPLE = re.compile(rb"\s*(?:([-+0-9][0-9]*)(\.[0-9]*)?|(\.[0-9]*)|([A-Za-z][^#/%\[\]()<>{}\s]*))")
_PATTERNS = {"NONSPC": rb"\S", "END_NUMBER": rb"[^0-9]", "END_KEYWORD": rb"[#/%\[\]()<>{}\s]"}
_ID = b"ID"
# The library's `_parse_main` hands what it reads to these; the copy does their work itself, so a replacement of one of
# them (a hook added to count or bound what they see) would no longer run. Where one is not the library's own, the
# library's `_parse_main` stays.
_HELPERS = ("_parse_number", "_parse_float", "_parse_keyword", "_add_token")
_LIBRARY_HELPERS = {name: PSBaseParser.__dict__.get(name) for name in _HELPERS}


def _parse_main(self, s, i):
    """pdfminer's `PSBaseParser._parse_main` for the parser of a content stream: the numbers and words that lie whole
    in the buffer, with the character that ends them, are read here, as many as follow each other; everything else (a
    name, a string, an array, a token the buffer ends in) is left to the library's function from where it starts.

    Not for the parser of the file itself, which reads lines and stream bodies from where the tokenizer stands and so
    must not have read ahead. In a content stream only the data of an inline image is read from a position, after `ID`:
    nothing is read past that word here (`seek` would drop what was, but the bytes of a picture read as words would
    stay in pdfminer's table of keywords for the life of the process)."""
    match = _SIMPLE.match
    tokens = self._tokens
    size = len(s)
    base = self.bufpos
    start = -1
    while True:
        found = match(s, i)
        if found is None:
            break
        end = found.end()
        if end >= size:   # it may go on in the next buffer
            break
        whole, fraction, dotted, word = found.groups()
        if word is not None:
            start = found.start(4)
            self._curtoken = word
            tokens.append((base + start, True if word == b"true" else False if word == b"false" else KWD(word)))
            i = end
            if word == _ID:
                break
            continue
        if dotted is not None:
            start = found.start(3)
            self._curtoken = dotted
            convert = float
        elif fraction is not None:
            start = found.start(1)
            self._curtoken = whole + fraction
            convert = float
        else:
            start = found.start(1)
            self._curtoken = whole
            convert = int
        try:
            tokens.append((base + start, convert(self._curtoken)))
        except ValueError:
            pass
        i = end
    if start < 0:
        return _library_parse_main(self, s, i)
    self._curtokenpos = base + start
    return i


# --- pdfminer: the operators of a content stream carried out --------------------------------------------------------------

_library_execute = PDFPageInterpreter.execute
_library_push = PDFPageInterpreter.push
_library_pop = PDFPageInterpreter.pop
_interpreter_log = pdfinterp.log


def _execute(self, streams):
    """pdfminer's `PDFPageInterpreter.execute` with the method of an operator found once for each operator of the
    streams, not built from its name and looked up at every one. With debug logging on, or an interpreter that has a
    `push` or `pop` of its own, the library's function runs: it logs every operator, and it calls `push`."""
    cls = type(self)
    if cls.push is not _library_push or cls.pop is not _library_pop or _interpreter_log.isEnabledFor(logging.DEBUG):
        return _library_execute(self, streams)
    valid_streams = []
    self.stream_ids.clear()
    for obj in streams:
        stream = stream_value(obj)
        if stream.objid is None:
            _interpreter_log.warning("Execute called on non-indirect object (inline image?) %r", stream)
            continue
        if stream.objid in self.parent_stream_ids:
            _interpreter_log.warning("Refusing to execute circular reference to content stream %d", stream.objid)
        else:
            valid_streams.append(stream)
            self.stream_ids.add(stream.objid)
    try:
        parser = PDFContentParser(valid_streams)
    except PSEOF:
        return None
    found = {}   # by the keyword itself: pdfminer keeps one object for each name
    nextobject = parser.nextobject
    while True:
        try:
            (_, obj) = nextobject()
        except PSEOF:
            break
        if isinstance(obj, PSKeyword):
            entry = found.get(obj)
            if entry is None:
                name = keyword_name(obj)
                method = "do_{}".format(name.replace("*", "_a").replace('"', "_w").replace("'", "_q"))
                if hasattr(self, method):
                    func = getattr(self, method)
                    entry = (func, func.__code__.co_argcount - 1, name)
                else:
                    entry = (None, 0, name)
                found[obj] = entry
            func, nargs, name = entry
            if func is not None:
                if nargs:
                    args = self.pop(nargs)
                    if len(args) == nargs:
                        func(*args)
                else:
                    func()
            elif settings.STRICT:
                raise PDFInterpreterError(f"Unknown operator: {name!r}")
        else:
            self.argstack.append(obj)
    return None


def install() -> tuple[str, ...]:
    """Puts each rewrite in the place of the library's function where the library is one it was compared with and the
    function there is still the library's own; gives the names of the ones installed."""
    installed = []
    if (_is_known(plumber_page, "page") and _is_known(pdfinternals, "pdfinternals")
            and plumber_page.Page.__dict__.get("process_object") is _library_process_object):
        plumber_page.Page.process_object = _process_object
        installed.append("process_object")
    if _is_known(psparser, "psparser") and _is_known(pdfinterp, "pdfinterp"):
        if ("_parse_main" not in PDFContentParser.__dict__ and PSBaseParser.__dict__.get("_parse_main") is _library_parse_main
                and all(getattr(PDFContentParser, name) is _LIBRARY_HELPERS[name] is not None for name in _HELPERS)
                and all(getattr(psparser, name).pattern == pattern for name, pattern in _PATTERNS.items())):
            PDFContentParser._parse_main = _parse_main
            installed.append("_parse_main")
        if PDFPageInterpreter.__dict__.get("execute") is _library_execute:
            PDFPageInterpreter.execute = _execute
            installed.append("execute")
    return tuple(installed)


INSTALLED = install()
