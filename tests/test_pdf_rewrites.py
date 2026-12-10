"""The three functions of pdfminer and pdfplumber written again (`_pdf_rewrites`) give what the library's give."""

import io
import logging
import random

from pdfminer import psparser, settings
from pdfminer.pdfdevice import PDFDevice
from pdfminer.pdfinterp import PDFContentParser, PDFInterpreterError, PDFPageInterpreter, PDFResourceManager
from pdfminer.pdftypes import PDFStream
from pdfminer.psparser import PSEOF, PSBaseParser
import pdfplumber
from pdfplumber import page as plumber_page
import pytest

from opendockit import convert
from opendockit.extractors import _pdf_pdfminer, _pdf_rewrites
from tests.builder import pdf_bytes, pdf_with_images


_REWRITES = ("process_object", "_parse_main", "execute")


def _with_the_library_functions(monkeypatch):
    monkeypatch.setattr(plumber_page.Page, "process_object", _pdf_rewrites._library_process_object)
    monkeypatch.setattr(PDFContentParser, "_parse_main", _pdf_rewrites._library_parse_main)
    monkeypatch.setattr(PDFPageInterpreter, "execute", _pdf_rewrites._library_execute)


class TestInstalledOnlyWhereCompared:
    def test_all_three_are_in_use_with_the_libraries_of_this_environment(self):
        """Fails when the lock moves to a release the rewrites were not compared with: compare them (the functions named
        in `_pdf_rewrites`), then add the hash of the file. Until then the library's functions run, which are slower."""
        assert _pdf_rewrites.INSTALLED == _REWRITES
        assert _pdf_pdfminer._pdf_rewrites is _pdf_rewrites   # the PDF reader is what installs them
        assert plumber_page.Page.process_object is _pdf_rewrites._process_object
        assert PDFContentParser._parse_main is _pdf_rewrites._parse_main
        assert PDFPageInterpreter.execute is _pdf_rewrites._execute

    def test_tokenizer_of_the_file_itself_is_the_librarys(self):
        """The parser of the file reads lines and stream bodies from where the tokenizer stands: it must not read ahead."""
        assert PSBaseParser._parse_main is _pdf_rewrites._library_parse_main
        assert "_parse_main" not in psparser.PSStackParser.__dict__

    @pytest.mark.parametrize("helper", _pdf_rewrites._HELPERS)
    def test_tokenizer_whose_helpers_are_replaced_keeps_the_librarys(self, helper, monkeypatch):
        """The copy does the work of these itself: a hook put on one would stop running."""
        _with_the_library_functions(monkeypatch)
        monkeypatch.delattr(PDFContentParser, "_parse_main")
        monkeypatch.setattr(PDFContentParser, helper, lambda self, *args: None, raising=False)
        try:
            installed = _pdf_rewrites.install()

            assert "_parse_main" not in installed and "_parse_main" not in PDFContentParser.__dict__
        finally:
            PDFContentParser.__dict__.get("_parse_main") and delattr(PDFContentParser, "_parse_main")

    def test_bounded_strings_stand_beside_the_copy(self, monkeypatch):
        """The copy reads a string only up to `_LONGEST_STRING` bytes, far below the bound on the length of a string
        (`_MAX_STRING_BYTES`); a longer one is read by the bounded helper."""
        assert PDFContentParser._parse_string is _pdf_pdfminer._parse_bounded_string
        assert PDFContentParser._parse_hexstring is _pdf_pdfminer._parse_bounded_hex_string
        assert _pdf_rewrites._LONGEST_STRING * 1000 < _pdf_pdfminer._MAX_STRING_BYTES
        monkeypatch.delattr(PDFContentParser, "_parse_main")
        try:
            assert "_parse_main" in _pdf_rewrites.install()
        finally:
            monkeypatch.undo()

    def test_string_longer_than_the_copy_reads_goes_to_the_helper(self):
        longest = _pdf_rewrites._LONGEST_STRING
        for data, to_the_helper in ((b"(" + b"a" * longest + b")", False), (b"(" + b"a" * (longest + 1) + b")", True),
                                    (b"<" + b"41" * longest + b">", False), (b"<" + b"41" * longest + b"4>", True)):
            seen = []
            parser_class = type("Parser", (PDFContentParser,), {
                "_parse_main": _pdf_rewrites._parse_main,
                "_parse_string": lambda self, s, i: seen.append(i) or PDFContentParser._parse_string(self, s, i),
                "_parse_hexstring": lambda self, s, i: seen.append(i) or PDFContentParser._parse_hexstring(self, s, i)})
            parser = parser_class([PDFStream({}, b"1 " + data + b" Tj")])
            assert parser.nextobject() == (0, 1)
            assert parser.nextobject()[1] == _objects([b"1 " + data + b" Tj"], _pdf_rewrites._library_parse_main, 4096)[1][1][1]
            assert bool(seen) == to_the_helper

    @pytest.mark.parametrize(("file", "left_out"), [("page", {"process_object"}), ("pdfinternals", {"process_object"}),
                                                    ("psparser", {"_parse_main", "execute"}),
                                                    ("pdfinterp", {"_parse_main", "execute"})])
    def test_file_that_was_not_compared_keeps_the_librarys_function(self, file, left_out, monkeypatch):
        _with_the_library_functions(monkeypatch)
        monkeypatch.delattr(PDFContentParser, "_parse_main")
        monkeypatch.setitem(_pdf_rewrites._KNOWN, file, frozenset({"0" * 20}))
        try:
            installed = _pdf_rewrites.install()

            assert set(installed) == set(_REWRITES) - left_out
            assert (plumber_page.Page.process_object is _pdf_rewrites._library_process_object) == ("process_object" in left_out)
            assert (PDFContentParser._parse_main is _pdf_rewrites._library_parse_main) == ("_parse_main" in left_out)
            assert (PDFPageInterpreter.execute is _pdf_rewrites._library_execute) == ("execute" in left_out)
        finally:
            PDFContentParser.__dict__.get("_parse_main") and delattr(PDFContentParser, "_parse_main")
            monkeypatch.undo()
        assert PDFContentParser._parse_main is _pdf_rewrites._parse_main

    def test_module_without_a_source_file_is_not_known(self):
        assert not _pdf_rewrites._is_known(object(), "page")
        assert _pdf_rewrites._is_known(plumber_page, "page")

    def test_function_another_package_replaced_is_left_alone(self, monkeypatch):
        def theirs(self, obj):
            return {}

        monkeypatch.setattr(plumber_page.Page, "process_object", theirs)

        assert "process_object" not in _pdf_rewrites.install()
        assert plumber_page.Page.process_object is theirs

    @pytest.mark.parametrize("name", ["END_KEYWORD", "END_LITERAL", "END_STRING", "END_HEX_STRING", "HEX_PAIR", "SPC"])
    def test_tokenizer_pattern_that_changed_keeps_the_librarys_function(self, name, monkeypatch):
        import re

        monkeypatch.delattr(PDFContentParser, "_parse_main")
        monkeypatch.setattr(psparser, name, re.compile(getattr(psparser, name).pattern + rb"|!"))
        try:
            assert "_parse_main" not in _pdf_rewrites.install()
            assert "_parse_main" not in PDFContentParser.__dict__
        finally:
            monkeypatch.undo()


    @pytest.mark.parametrize("name", ["KWD", "LIT", "KEYWORD_ARRAY_BEGIN", "KEYWORD_DICT_END"])
    def test_tokenizer_whose_tokens_are_made_otherwise_keeps_the_librarys_function(self, name, monkeypatch):
        """A name or a mark the copy made with the objects it imported would not be the one the library compares with."""
        monkeypatch.delattr(PDFContentParser, "_parse_main")
        monkeypatch.setattr(psparser, name, object())
        try:
            assert "_parse_main" not in _pdf_rewrites.install()
            assert "_parse_main" not in PDFContentParser.__dict__
        finally:
            monkeypatch.undo()


# --- the tokenizer ---------------------------------------------------------------------------------------------------

_PIECES = [b"0", b"1", b"-1", b"+2", b"12", b"00012", b"3.25", b"-3.25", b"+.5", b".5", b"-.5", b"4.", b"-", b"+", b".",
           b"+-3", b"--4", b"1.2.3", b"1..2", b"-.", b"9" * 40, b"9" * 5000, b"1e5", b"0x1F", b"12abc", b"true", b"false",
           b"truex", b"null", b"BT", b"ET", b"Tj", b"TJ", b"T*", b"Td", b"Tf", b"q", b"Q", b"cm", b"re", b"f", b"f*", b"B*",
           b"W", b"n", b"d0", b"d1", b"'", b'"', b"Do", b"gs", b"a-b", b"a.b", b"a+1", b"x\x80y", b"A\xffB", b"/Name",
           b"/A#20B", b"/", b"/F1", b"(text)", b"(a(b)c)", b"(a\\)b)", b"(line\\\nnext)", b"()", b"<41 42>", b"<4>", b"<>",
           b"<<", b">>", b"<</K 1>>", b"[", b"]", b"[1 2]", b"[(a)-20(b)]", b"{", b"}", b"%comment\n", b"%c\r", b"\x00",
           b"\x80", b"\xfe", b"!", b"@", b"&", b"*", b"=", b"\\", b"|", b"~", b"^", b"_", b"`", b",", b";", b":", b"?",
           b"BI /W 1 /H 1 /BPC 8 /CS /G ID \x00\xff12 ab EI", b"BI /W 2 /H 1 ID zq1 9.5 zq2 -3\nEI",
           b"BI /F /A85 ID 87cURD]i,\"Ebo80~>", b"BI /W 1 ID", b"ID", b"EI", b"BI", b"BMC", b"EMC", b"/Span <</MCID 3>> BDC",
           b"/A/B", b"/A[", b"[/A]", b"/A#", b"/A#4", b"/#41", b"/A\xffB", b"/\xc3\xa9t\xc3\xa9", b"/A%c\n", b"/A(s)", b"/A<41>",
           b"(a)(b)", b"(a\r\nb)", b"(\x00\xff)", b"(a", b"a)", b")", b"(a\\", b"(%)", b"(/A)", b"(<41>)",
           b"<0012003A>", b"<41 4 2\n43>", b"<abc>", b"<ABCDEF>", b"<12 zz>", b"<0012>>", b"<00>>>", b"<>>", b"<<>>", b"<<<",
           b">>>", b">", b"<", b"<4", b"< >", b"<\x00>", b"<</A<41>>>", b"<</A[1(x)]>>", b"[<41>(b)/C]", b"[[]]", b"]["]
_SEPARATORS = [b" ", b" ", b" ", b"\n", b"\r\n", b"\r", b"\t", b"\f", b"\x0b", b"  ", b" \n ", b""]


def _generated_stream(seed: int) -> bytes:
    choose = random.Random(seed)
    parts = []
    for _ in range(choose.randrange(1, 120)):
        parts.append(choose.choice(_PIECES))
        parts.append(choose.choice(_SEPARATORS))
    return b"".join(parts)


def _cut(data: bytes, seed: int) -> list[bytes]:
    """The stream as one to four streams of a page, cut anywhere: in the middle of a token too."""
    choose = random.Random(seed)
    cuts = sorted(choose.randrange(len(data) + 1) for _ in range(choose.randrange(4)))
    return [data[start:end] for start, end in zip([0, *cuts], [*cuts, len(data)], strict=True)]


def _objects(streams: list[bytes], parse_main, buffer_size: int) -> list:
    """Every object the parser of a content stream gives, with its position, and how it ended."""
    parser_class = type("Parser", (PDFContentParser,), {"_parse_main": parse_main, "BUFSIZ": buffer_size})
    try:
        parser = parser_class([PDFStream({}, data) for data in streams])
    except PSEOF:
        return ["nothing"]
    got = []
    for _ in range(100_000):
        try:
            position, obj = parser.nextobject()
        except PSEOF:
            got.append("end")
            break
        except Exception as error:  # noqa: BLE001 - whatever the library raises, the rewrite has to raise too
            got.append(("raised", type(error).__name__, str(error)))
            break
        got.append((position, _comparable(obj)))
    return got


def _comparable(obj: object) -> object:
    if isinstance(obj, PDFStream):
        return ("stream", _comparable(obj.attrs), obj.rawdata)
    if isinstance(obj, dict):
        return ("dict", [(key, _comparable(value)) for key, value in obj.items()])
    if isinstance(obj, list):
        return ("list", [_comparable(item) for item in obj])
    if isinstance(obj, tuple):
        return ("tuple", [_comparable(item) for item in obj])
    return (type(obj).__name__, obj)   # a keyword or a name is one object for each name: compared by identity


class TestTokensOfAContentStream:
    @pytest.mark.parametrize("buffer_size", [1, 2, 3, 5, 8, 13, 64, 4096])
    def test_generated_streams_give_the_same_objects_at_every_buffer_size(self, buffer_size):
        for seed in range(250):
            streams = _cut(_generated_stream(seed), seed)

            assert (_objects(streams, _pdf_rewrites._parse_main, buffer_size)
                    == _objects(streams, _pdf_rewrites._library_parse_main, buffer_size)), (seed, streams)

    def test_every_token_ending_at_every_place_of_the_buffer(self):
        """Each kind of token set so that it ends before, at and after the end of a buffer of 64 bytes."""
        for piece in _PIECES:
            if len(piece) > 60:
                continue
            for lead in range(64 - len(piece) - 2, 66):
                data = b" " * lead + piece + b" 7 Tj /N (s) 1.5"
                for streams in ([data], [data[:lead + 1], data[lead + 1:]]):
                    assert (_objects(streams, _pdf_rewrites._parse_main, 64)
                            == _objects(streams, _pdf_rewrites._library_parse_main, 64)), (piece, lead)

    @pytest.mark.parametrize("data", [b"", b" ", b"\n\n", b"1", b"-", b"BT", b"1 ", b"BT\n", b"1.", b".", b"\x00", b"\x00 1 \x00 BT",
                                       b"1\x002", b"true", b"true ", b"false\n"])
    def test_shortest_streams(self, data):
        for streams in ([data], [data, data], [data, b""], [b"", data]):
            assert (_objects(streams, _pdf_rewrites._parse_main, 4096)
                    == _objects(streams, _pdf_rewrites._library_parse_main, 4096))

    def test_numbers_and_words_are_read_several_a_call(self):
        """What the rewrite is for: the library reads one token for two calls."""
        calls = []

        def counting(self, s, i):
            calls.append(i)
            return _pdf_rewrites._parse_main(self, s, i)

        got = _objects([b"1 0 0 1 72.5 720 cm BT 12 Tf 0 -14 Td ET " * 20], counting, 4096)

        assert len(got) == 281 and got[-1] == "end"
        assert len(calls) < 30

    def test_names_strings_and_marks_are_read_several_a_call(self):
        calls = []

        def counting(self, s, i):
            calls.append(i)
            return _pdf_rewrites._parse_main(self, s, i)

        got = _objects([b"/F1 12 Tf [(Te) -20 <0012003A> (xt)] TJ /Span <</MCID 3>> BDC EMC " * 20], counting, 4096)

        assert got == _objects([b"/F1 12 Tf [(Te) -20 <0012003A> (xt)] TJ /Span <</MCID 3>> BDC EMC " * 20],
                               _pdf_rewrites._library_parse_main, 4096)
        assert len(got) == 181 and got[-1] == "end"
        assert len(calls) < 30

    def test_kinds_of_token_and_where_they_start(self):
        got = _objects([b" /F1 (ab) <4142> [ ] << /K 1 >> <41 4> /A#42 (a\\)b) Tf"], _pdf_rewrites._parse_main, 4096)

        assert got == [(1, ("PSLiteral", psparser.LIT("F1"))), (5, ("bytes", b"ab")), (10, ("bytes", b"AB")),
                       (17, ("list", [])), (21, ("dict", [("K", ("int", 1))])), (32, ("bytes", b"A\x04")),
                       (39, ("PSLiteral", psparser.LIT("AB"))), (45, ("bytes", b"a)b")),
                       (52, ("PSKeyword", psparser.KWD(b"Tf"))), "end"]
        assert got == _objects([b" /F1 (ab) <4142> [ ] << /K 1 >> <41 4> /A#42 (a\\)b) Tf"],
                               _pdf_rewrites._library_parse_main, 4096)

    def test_bytes_of_an_inline_image_are_not_kept_as_keywords(self):
        """Read ahead as words they stayed in pdfminer's table of keywords for the life of the process."""
        table = psparser.PSKeywordTable.dict
        data = b"q BI /W 2 /H 1 /BPC 8 /CS /G ID zqxj1 zqxj2 zqxj3\nEI Q zqxj4 "

        got = _objects([data], _pdf_rewrites._parse_main, 4096)

        assert got == _objects([data], _pdf_rewrites._library_parse_main, 4096)
        assert b"zqxj4" in table   # a word of the stream itself, as with the library
        assert not {b"zqxj1", b"zqxj2", b"zqxj3"} & set(table)

    def test_position_of_a_token_is_where_it_starts(self):
        got = _objects([b"  12 \n -3.5  BT"], _pdf_rewrites._parse_main, 4096)

        assert got[:3] == [(2, ("int", 12)), (7, ("float", -3.5)), (13, ("PSKeyword", psparser.KWD(b"BT")))]


# --- the interpreter -------------------------------------------------------------------------------------------------

def _recording_interpreter() -> PDFPageInterpreter:
    """An interpreter whose operators only write down that they were called, each with as many arguments as its own."""
    calls = []
    members = {"calls": calls}
    for name in dir(PDFPageInterpreter):
        if name.startswith("do_"):
            count = getattr(PDFPageInterpreter, name).__code__.co_argcount - 1
            names = ", ".join(f"a{number}" for number in range(count))
            members[name] = eval(f"lambda self, {names}: self.calls.append(({name!r}, [{names}]))")
    interpreter = type("Recording", (PDFPageInterpreter,), members)(PDFResourceManager(), PDFDevice(PDFResourceManager()))
    interpreter.init_resources({})
    interpreter.init_state((1, 0, 0, 1, 0, 0))
    return interpreter


def _stream(data: bytes, objid: int | None = 7) -> PDFStream:
    stream = PDFStream({}, data)
    stream.objid = objid
    return stream


def _executed(execute, streams: list[PDFStream], *, parents: frozenset = frozenset()) -> tuple:
    interpreter = _recording_interpreter()
    interpreter.parent_stream_ids = set(parents)
    try:
        ended = execute(interpreter, streams)
    except Exception as error:  # noqa: BLE001 - whatever the library raises
        ended = ("raised", type(error).__name__, str(error))
    calls = [(name, [_comparable(argument) for argument in arguments]) for name, arguments in interpreter.calls]
    return ended, calls, [_comparable(left) for left in interpreter.argstack], sorted(interpreter.stream_ids)


_CONTENTS = [
    b"q 1 0 0 1 72 720 cm BT /F1 12 Tf 0 -14 Td (text) Tj [(a) -20 (b)] TJ T* (x) ' 1 2 (y) \" ET Q",
    b"0 0 m 10 10 l 20 0 30 10 40 0 c h S 0 0 5 5 re f f* B B* b b* W n W* n 0.5 g 1 0 0 RG /Cs1 cs 0.1 0.2 0.3 sc",
    b"/Span <</MCID 3>> BDC EMC /P BMC EMC /GS1 gs /Im1 Do 2 w [3 1] 0 d 1 J 1 j 4 M /Perceptual ri 1 i",
    b"BI /W 1 /H 1 /BPC 8 /CS /G ID \x00 EI q Q",
    b"Tj 1 Td 1 2 3 4 5 cm",                      # too few arguments: the operator is not carried out
    b"1 2 3 4 5 6 7 8 9 q Q 1 2 Td",              # more than it takes: the rest stays where it was
    b"zz 1 2 unknown q Q xyz* \"\"",              # operators the interpreter does not have
    b"q q q Q Q Q " * 50,
    b"",
    b"1 2 3",
    b"BT ET",
]


class TestOperatorsCarriedOut:
    @pytest.mark.parametrize("content", _CONTENTS)
    def test_same_operators_with_the_same_arguments(self, content):
        got = _executed(_pdf_rewrites._execute, [_stream(content)])

        assert got == _executed(_pdf_rewrites._library_execute, [_stream(content)])

    def test_operators_are_carried_out(self):
        _, calls, left, _ = _executed(_pdf_rewrites._execute, [_stream(b"1 0 0 1 5 6 cm q 9 9 Td T* Q 4")])

        assert [name for name, _ in calls] == ["do_cm", "do_q", "do_Td", "do_T_a", "do_Q"]
        assert calls[0][1] == [("int", 1), ("int", 0), ("int", 0), ("int", 1), ("int", 5), ("int", 6)]
        assert left == [("int", 4)]

    def test_streams_of_a_page_are_read_as_one(self):
        streams = [_stream(b"1 0 0 1 7", 3), _stream(b"2 9 cm q", 4), _stream(b" Q", 5)]

        got = _executed(_pdf_rewrites._execute, streams)

        assert got == _executed(_pdf_rewrites._library_execute, streams)
        assert [name for name, _ in got[1]] == ["do_cm", "do_q", "do_Q"] and got[3] == [3, 4, 5]

    def test_stream_already_being_read_and_stream_without_a_number_are_left_out(self, caplog):
        streams = [_stream(b"q", 3), _stream(b"BT", None), _stream(b"Q", 4)]
        with caplog.at_level(logging.WARNING, logger="pdfminer.pdfinterp"):
            got = _executed(_pdf_rewrites._execute, streams, parents=frozenset({4}))
            ours = [record.getMessage() for record in caplog.records]
            caplog.clear()
            theirs = _executed(_pdf_rewrites._library_execute, streams, parents=frozenset({4}))

        assert got == theirs and [name for name, _ in got[1]] == ["do_q"]
        assert ours == [record.getMessage() for record in caplog.records] and len(ours) == 2

    def test_unknown_operator_raises_where_pdfminer_is_strict(self, monkeypatch):
        monkeypatch.setattr(settings, "STRICT", True)

        got = _executed(_pdf_rewrites._execute, [_stream(b"q 1 2 unknown Q")])

        assert got == _executed(_pdf_rewrites._library_execute, [_stream(b"q 1 2 unknown Q")])
        assert got[0] == ("raised", PDFInterpreterError.__name__, "Unknown operator: 'unknown'")

    def test_librarys_function_runs_where_every_operator_is_logged(self, caplog):
        with caplog.at_level(logging.DEBUG, logger="pdfminer.pdfinterp"):
            _executed(_pdf_rewrites._execute, [_stream(b"q 1 2 Td Q")])

        assert [record.getMessage() for record in caplog.records if record.getMessage().startswith("exec:")] == [
            "exec: q", "exec: Td [1, 2]", "exec: Q"]

    def test_librarys_function_runs_for_an_interpreter_with_a_push_of_its_own(self):
        pushed = []
        interpreter = _recording_interpreter()
        own = type("Own", (type(interpreter),), {"push": lambda self, obj: (pushed.append(obj), self.argstack.append(obj))})
        interpreter.__class__ = own

        _pdf_rewrites._execute(interpreter, [_stream(b"1 2 Td")])

        assert pushed == [1, 2] and [name for name, _ in interpreter.calls] == ["do_Td"]


# --- the objects of a page ---------------------------------------------------------------------------------------------

def _pdf_of_every_kind_of_object() -> bytes:
    from reportlab.lib.colors import CMYKColor, Color
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(400, 500), pageCompression=0)
    pdf.setFont("Helvetica", 12)
    pdf.drawString(40, 450, "Plain text and \u00bd")
    pdf.setFillColor(Color(0.2, 0.4, 0.6))
    pdf.setStrokeColor(CMYKColor(0.1, 0.2, 0.3, 0.4))
    pdf.drawString(40, 430, "Coloured text")
    pdf.saveState()
    pdf.translate(200, 300)
    pdf.rotate(30)
    pdf.drawString(0, 0, "Turned")
    pdf.restoreState()
    text = pdf.beginText(40, 400)
    text.setTextRenderMode(2)
    text.textLine("Outlined")
    pdf.drawText(text)
    pdf.setDash([3, 1], 2)
    pdf.setLineWidth(1.5)
    pdf.line(40, 380, 300, 380)
    pdf.setDash()
    pdf.rect(40, 300, 80, 40, stroke=1, fill=1)
    pdf.bezier(40, 250, 80, 290, 120, 210, 160, 250)
    pdf.circle(300, 250, 20, stroke=1, fill=0)
    path = pdf.beginPath()
    path.moveTo(40, 200)
    path.lineTo(90, 220)
    path.lineTo(60, 180)
    path.close()
    pdf.drawPath(path, stroke=1, fill=1)
    pdf.beginForm("mark")
    pdf.rect(0, 0, 10, 10, fill=1)
    pdf.drawString(2, 2, "F")
    pdf.endForm()
    pdf.doForm("mark")
    pdf.showPage()
    pdf.setFont("Times-Roman", 9)
    for line in range(8):
        pdf.drawString(30, 450 - 12 * line, f"Line {line} of the second page, with words enough to be a line of text.")
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _types(value: object) -> object:
    if isinstance(value, dict):
        return (dict, [(key, _types(item)) for key, item in value.items()])
    if isinstance(value, (list, tuple)):
        return (type(value), [_types(item) for item in value])
    return type(value)


def _layout_objects(page: object, layout_objects: list) -> list:
    from pdfminer.layout import LTContainer

    found = []
    for obj in layout_objects:
        found.append(obj)
        if isinstance(obj, LTContainer):
            found.extend(_layout_objects(page, obj._objs))
    return found


def _compared(data: bytes, **how) -> dict[str, int]:
    """Every object of every page through both functions; the number compared of each kind."""
    kinds = {}
    with pdfplumber.open(io.BytesIO(data), **how) as pdf:
        for page in pdf.pages:
            for obj in _layout_objects(page, page.layout._objs):
                theirs = _pdf_rewrites._library_process_object(page, obj)
                ours = _pdf_rewrites._process_object(page, obj)
                assert list(ours.items()) == list(theirs.items()), type(obj).__name__
                assert _types(ours) == _types(theirs), type(obj).__name__
                kinds[theirs["object_type"]] = kinds.get(theirs["object_type"], 0) + 1
    return kinds


_SOME_LAYOUT = {"line_overlap": 0.5, "char_margin": 2.0, "line_margin": 0.5, "word_margin": 0.1}


class TestObjectsOfAPage:
    def test_every_kind_of_object_gives_the_same_dict(self):
        kinds = _compared(_pdf_of_every_kind_of_object())

        assert {"char", "line", "rect", "curve", "figure"} <= set(kinds) and kinds["char"] > 500

    def test_lines_and_boxes_of_text_give_the_same_dict(self):
        kinds = _compared(_pdf_of_every_kind_of_object(), laparams=_SOME_LAYOUT)

        assert {"textlinehorizontal", "textboxhorizontal", "anno"} <= set(kinds)

    def test_text_is_normalized_as_the_document_was_opened(self):
        _compared(_pdf_of_every_kind_of_object(), unicode_norm="NFKC", laparams=_SOME_LAYOUT)
        with pdfplumber.open(io.BytesIO(_pdf_of_every_kind_of_object()), unicode_norm="NFKC") as pdf:
            assert "1\u20442" in "".join(char["text"] for char in pdf.pages[0].chars)   # U+00BD as NFKC writes it

    def test_pictures_give_the_same_dict(self):
        assert "image" in _compared(pdf_with_images())

    def test_page_box_that_does_not_start_at_zero(self):
        data = _pdf_of_every_kind_of_object()
        assert data.count(b"/MediaBox [ 0 0 400 500 ]") == 2
        moved = data.replace(b"/MediaBox [ 0 0 400 500 ]", b"/MediaBox [ 9 7 400 500 ]")

        _compared(moved)
        with pdfplumber.open(io.BytesIO(moved)) as pdf:
            assert pdf.pages[0].mediabox[0] == 9   # so the left edges were moved back by the rewrite as well

    def test_korean_text_in_two_columns(self):
        assert _compared(pdf_bytes(2, two_columns=True), laparams=_SOME_LAYOUT)["char"] > 100

    def test_value_that_is_not_plain_goes_through_the_library(self, monkeypatch):
        """A reference, a list or a tuple with one inside is resolved as pdfplumber resolves it."""
        seen = []
        resolve_all = _pdf_rewrites._resolve_all
        monkeypatch.setattr(_pdf_rewrites, "_resolve_all", lambda value: seen.append(type(value)) or resolve_all(value))

        _compared(_pdf_of_every_kind_of_object())

        assert list in seen and int not in seen and float not in seen and str not in seen

    def test_decoded_names_of_colour_spaces_are_not_kept_without_end(self, monkeypatch):
        monkeypatch.setattr(_pdf_rewrites, "_DECODED_NAMES_KEPT", 2)
        _pdf_rewrites._decoded_names.clear()

        _compared(_pdf_of_every_kind_of_object())

        assert 1 <= len(_pdf_rewrites._decoded_names) <= 2


class TestWholeConversion:
    @pytest.mark.parametrize("make", [pdf_bytes, pdf_with_images, _pdf_of_every_kind_of_object,
                                      lambda: pdf_bytes(2, two_columns=True)])
    def test_same_document_with_the_librarys_functions(self, make, monkeypatch):
        data = make()
        ours = convert(data, "a.pdf")
        _with_the_library_functions(monkeypatch)
        theirs = convert(data, "a.pdf")

        assert (ours.text, ours.warnings) == (theirs.text, theirs.warnings) and ours.text
