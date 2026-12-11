"""The text drawn in a WMF or EMF picture, for a picture that cannot be decoded here ([MS-WMF], [MS-EMF]).

Office and Hangul documents keep charts, diagrams and the previews of embedded objects as Windows metafiles, which are
drawing commands, not pixels: this process does not draw them (`image._OPEN_FORMATS`), so such a picture stays a
placeholder. Its words are in the commands, though — the labels of a chart, the boxes of a diagram, the caption of an
object shown as an icon — and they are what a reader of the document needs from it. They are read here in the order they
are drawn and given as the picture's text when its author gave it no alt text (`converter._prepare_images`).

- EMF: EMR_EXTTEXTOUTW (UTF-16) and EMR_EXTTEXTOUTA (the code page of the font's character set), the font chosen by
  EMR_EXTCREATEFONTINDIRECTW and EMR_SELECTOBJECT.
- WMF: META_TEXTOUT and META_EXTTEXTOUT, decoded in the code page of the font's character set (META_CREATEFONTINDIRECT;
  objects take the lowest free slot of the object table, as GDI gives them).
- Text in the Symbol font is mapped through its encoding (`_symbol_font`); text in a font of pictures (Wingdings,
  Webdings …) is no text and is left out, as are glyph indices (ETO_GLYPH_INDEX), which are not characters.
- Pieces drawn on one line that touch (the end of one, from its advances, is where the next begins) are one word: some
  writers draw a word letter by letter.

Records, pieces and characters are bounded; a picture that is no metafile, or one that ends early, gives what was read.
"""

import codecs
import heapq
import struct

from opendockit._compat import sum
from opendockit.extractors._encoding import decode_text
from opendockit.extractors._symbol_font import SYMBOL


_RECORDS_MAX = 200_000
_PIECES_MAX = 5_000
_CHARS_MAX = 2_000
# Fonts whose characters are pictures, not letters
_PICTURE_FONTS = ("wingdings", "webdings", "marlett", "zapf dingbats", "zapfdingbats", "mt extra", "monotype sorts")
# Character set of a font (lfCharSet) → code page
_CODE_PAGES = {0: "cp1252", 128: "cp932", 129: "cp949", 130: "johab", 134: "gbk", 136: "big5", 161: "cp1253", 162: "cp1254",
               163: "cp1258", 177: "cp1255", 178: "cp1256", 186: "cp1257", 204: "cp1251", 222: "cp874", 238: "cp1250",
               77: "mac_roman", 255: "cp437"}
_SYMBOL_CHARSET = 2
_DEFAULT_CHARSET = 1  # "the code page of the system": told by the face when it names one, else guessed from the bytes
# Faces that name the code page of a font of the default character set
_FACE_CODE_PAGES = (("yahei", "gbk"), ("simsun", "gbk"), ("simhei", "gbk"), ("nsimsun", "gbk"), ("kaiti", "gbk"),
                    ("fangsong", "gbk"), ("dengxian", "gbk"), ("mingliu", "big5"), ("jhenghei", "big5"),
                    ("gulim", "cp949"), ("dotum", "cp949"), ("batang", "cp949"), ("gungsuh", "cp949"),
                    ("malgun", "cp949"), ("ms gothic", "cp932"), ("ms mincho", "cp932"), ("ms pgothic", "cp932"),
                    ("ms pmincho", "cp932"), ("meiryo", "cp932"), ("yu gothic", "cp932"), ("yu mincho", "cp932"))
# The same fonts by their own names (a WMF keeps the name in the font's code page, an EMF in UTF-16)
_NATIVE_FACES = (("宋体", "gbk"), ("新宋体", "gbk"), ("黑体", "gbk"), ("微软雅黑", "gbk"), ("楷体", "gbk"), ("仿宋", "gbk"),
                 ("新細明體", "big5"), ("細明體", "big5"), ("微軟正黑體", "big5"), ("굴림", "cp949"), ("돋움", "cp949"),
                 ("바탕", "cp949"), ("궁서", "cp949"), ("맑은 고딕", "cp949"), ("ＭＳ ゴシック", "cp932"),
                 ("ＭＳ 明朝", "cp932"), ("ＭＳ Ｐゴシック", "cp932"), ("メイリオ", "cp932"))
# Bytes of default-character-set text below which a guess of their code page is not trusted: the text is left out
_GUESS_MIN = 32
_GLYPH_INDEX = 0x0010


def metafile_text(data: bytes) -> str:
    """The text drawn in a WMF or EMF picture, one line, or "" when it is no metafile or draws no text."""
    if data[:4] == b"\x01\x00\x00\x00" and data[40:44] == b" EMF":
        pieces = _emf_pieces(data)
    elif data[:4] == b"\xd7\xcd\xc6\x9a" or data[:6] in (b"\x01\x00\x09\x00\x00\x03", b"\x02\x00\x09\x00\x00\x03"):
        pieces = _wmf_pieces(data)
    else:
        return ""
    # bytes in a font of the default character set whose face names no code page: one guess from all of them together
    unknown = [text for *_, font, text in pieces if isinstance(text, bytes) and font.code_page is None]
    guessed = _guessed_code_page(b"\n".join(unknown)) if unknown else "cp1252"
    # a guess from a few bytes is no guess: `Итого` came out `ﾈ懟胛` as the picture's text; such text is left out
    trusted = guessed if sum(len(text) for text in unknown) >= _GUESS_MIN else None
    readable = []
    for x, y, end, font, text in pieces:
        if isinstance(text, bytes):
            page = font.code_page or trusted
            if page is None:
                continue
            text = text.decode(page, "replace")
        readable.append((x, y, end, font, text))
    return _joined(readable)


class _Font:
    __slots__ = ("code_page", "height", "rotated", "symbol", "skipped")

    def __init__(self, face: str | bytes, charset: int, height: int, escapement: int = 0) -> None:
        native = next((page for own, page in _NATIVE_FACES
                       if face == own or (isinstance(face, bytes) and face == own.encode(page, "ignore"))), None)
        name = (face.decode("latin-1") if isinstance(face, bytes) else face).strip().lower()
        self.symbol = name == "symbol"
        self.skipped = name.startswith(_PICTURE_FONTS) or (charset == _SYMBOL_CHARSET and not self.symbol)
        self.code_page: str | None = _CODE_PAGES.get(charset, "cp1252")
        if charset == _DEFAULT_CHARSET:
            self.code_page = native or next((page for part, page in _FACE_CODE_PAGES if part in name), None)
        self.height = abs(height) or 1
        self.rotated = escapement % 3600 != 0  # text drawn along a slanted or upright baseline (an axis title)

    def decode(self, raw: bytes) -> str | bytes:
        """The text of 8-bit characters, or the bytes themselves when the code page is to be guessed (`metafile_text`)."""
        if self.symbol:
            return "".join(SYMBOL.get(byte, "") for byte in raw)
        if raw.isascii():
            return raw.decode("ascii")
        return raw.decode(self.code_page, "replace") if self.code_page else raw

    def mapped(self, text: str) -> str:
        """UTF-16 text of a Symbol font: its characters are the font's codes, often moved to U+F020-U+F0FF."""
        if not self.symbol:
            return text
        return "".join(SYMBOL.get(ord(char) & 0xFF, "") if ord(char) < 0x100 or 0xF000 <= ord(char) <= 0xF0FF else char
                       for char in text)


_PLAIN = _Font("", 0, 1)


def _emf_pieces(data: bytes) -> list[tuple[int, int, int | None, int, str]]:
    """(x, y, end x or None, font height, text) of each text drawn by an EMF."""
    pieces = []
    fonts: dict[int, _Font] = {}
    font = _PLAIN
    at = 0
    for _ in range(_RECORDS_MAX):
        if at + 8 > len(data) or len(pieces) >= _PIECES_MAX:
            break
        kind, size = struct.unpack_from("<II", data, at)
        if size < 8 or size % 4 or at + size > len(data):
            break
        if kind == 82 and size >= 12 + 92:  # EMR_EXTCREATEFONTINDIRECTW: ihFont, LOGFONTW
            handle = struct.unpack_from("<I", data, at + 8)[0]
            height = struct.unpack_from("<i", data, at + 12)[0]
            charset = data[at + 12 + 23]
            escapement = struct.unpack_from("<i", data, at + 12 + 8)[0]
            face = data[at + 12 + 28:at + 12 + 92].decode("utf-16-le", "replace").split("\x00")[0]
            fonts[handle] = _Font(face, charset, height, escapement)
        elif kind == 37 and size >= 12:  # EMR_SELECTOBJECT
            handle = struct.unpack_from("<I", data, at + 8)[0]
            if handle in fonts:
                font = fonts[handle]
            elif handle & 0x80000000 and handle & 0xFF in (10, 11, 12, 13, 14, 16, 17):  # a stock font
                font = _PLAIN
        elif kind == 40 and size >= 12:  # EMR_DELETEOBJECT
            handle = struct.unpack_from("<I", data, at + 8)[0]
            if fonts.get(handle) is font:
                font = _PLAIN
            fonts.pop(handle, None)
        elif kind in (83, 84) and size >= 76:  # EMR_EXTTEXTOUTA / W
            x, y, count, offset, options = struct.unpack_from("<iiIII", data, at + 36)
            dx_offset = struct.unpack_from("<I", data, at + 72)[0]
            width = 2 if kind == 84 else 1
            if not options & _GLYPH_INDEX and not font.skipped and 0 < count and offset + count * width <= size:
                whole = count
                count = min(count, _CHARS_MAX * 2)  # no more is kept: a 20 MB string cost 15 s and 411 MB to guess
                raw = data[at + offset:at + offset + count * width]
                # lone halves of a pair are kept: a character drawn in two pieces is whole again once they are joined
                text = font.mapped(raw.decode("utf-16-le", "surrogatepass")) if kind == 84 else font.decode(raw)
                end = None
                pairs = 2 if options & 0x2000 else 1  # ETO_PDY: an advance and a rise per character
                if 0 < dx_offset and dx_offset + 4 * pairs * whole <= size:
                    end = x + sum(struct.unpack_from(f"<{pairs * count}i", data, at + dx_offset)[::pairs])
                pieces.append((x, y, end, font, text))
        elif kind == 14:  # EMR_EOF
            break
        at += size
    return pieces


def _wmf_pieces(data: bytes) -> list[tuple[int, int, int | None, int, str]]:
    """(x, y, end x or None, font height, text) of each text drawn by a WMF."""
    at = 22 if data[:4] == b"\xd7\xcd\xc6\x9a" else 0
    if at + 18 > len(data):
        return []
    header_words = struct.unpack_from("<H", data, at + 2)[0]
    objects = struct.unpack_from("<H", data, at + 10)[0]
    at += header_words * 2
    table: list[object | None] = [None] * min(objects, 65535)
    free = list(range(len(table)))  # the free slots, lowest first: searching the table for one was quadratic (126 s)
    font = _PLAIN
    pieces = []
    for _ in range(_RECORDS_MAX):
        if at + 6 > len(data) or len(pieces) >= _PIECES_MAX:
            break
        words, function = struct.unpack_from("<IH", data, at)
        size = words * 2
        if words < 3 or at + size > len(data):
            break
        body = at + 6
        if function == 0x0000:  # META_EOF
            break
        if function in (0x02FA, 0x02FB, 0x02FC, 0x00F7, 0x01F9, 0x0142, 0x06FF):  # an object is created
            created: object = object()
            if function == 0x02FB and size >= 6 + 18:
                height = struct.unpack_from("<h", data, body)[0]
                charset = data[body + 13]
                escapement = struct.unpack_from("<h", data, body + 4)[0]
                face = data[body + 18:at + size].split(b"\x00")[0]
                created = _Font(face, charset, height, escapement)
            if free:
                table[heapq.heappop(free)] = created
        elif function == 0x012D and size >= 8:  # META_SELECTOBJECT
            index = struct.unpack_from("<H", data, body)[0]
            if index < len(table) and isinstance(table[index], _Font):
                font = table[index]
        elif function == 0x01F0 and size >= 8:  # META_DELETEOBJECT
            index = struct.unpack_from("<H", data, body)[0]
            if index < len(table) and table[index] is not None:
                if table[index] is font:
                    font = _PLAIN
                table[index] = None
                heapq.heappush(free, index)
        elif function == 0x0521 and size >= 8:  # META_TEXTOUT: length, string (even), y, x
            length = struct.unpack_from("<h", data, body)[0]
            start = body + 2
            padded = length + length % 2
            if 0 < length and start + padded + 4 <= at + size and not font.skipped:
                y, x = struct.unpack_from("<hh", data, start + padded)
                pieces.append((x, y, None, font, font.decode(data[start:start + min(length, _CHARS_MAX * 2)])))
        elif function == 0x0A32 and size >= 14:  # META_EXTTEXTOUT: y, x, length, options, [rectangle], string, [dx]
            y, x, length, options = struct.unpack_from("<hhhH", data, body)
            start = body + 8 + (8 if options & 0x0006 else 0)
            if 0 < length and start + length <= at + size and not font.skipped and not options & _GLYPH_INDEX:
                end = None
                dx_at = start + length + length % 2
                if dx_at + 2 * length <= at + size:
                    end = x + sum(struct.unpack_from(f"<{length}h", data, dx_at))
                pieces.append((x, y, end, font, font.decode(data[start:start + min(length, _CHARS_MAX * 2)])))
        at += size
    return pieces


def _guessed_code_page(raw: bytes) -> str:
    """The code page `decode_text` reads `raw` in, when it is one Python knows, else Windows-1252."""
    name = decode_text(raw)[1].split(" ")[0]
    try:
        return codecs.lookup(name).name
    except LookupError:
        return "cp1252"


def _joined(pieces: list[tuple[int, int, int | None, "_Font", str]]) -> str:
    """The pieces as one line, in drawing order: a piece that begins where the one before it on the same line ends is
    joined to it (unless one of them has a space at that end), any other is set apart by a space.

    A piece drawn again a little off its place with the same text (a shadow) is written once. Text in a rotated font
    (an axis title) drawn letter by letter is joined while each step along its baseline stays under an em per letter of
    the piece before: its advances are often all zero, and read along x its letters came apart (`M a tu ra tio n`).
    Known accepted gap: such text loses the spaces between its words where a space is narrower than the step allows."""
    out: list[str] = []
    previous = None
    total = 0
    for x, y, end, font, text in pieces:
        height = font.height
        text = "".join(char for char in text if (char.isprintable() or 0xD800 <= ord(char) <= 0xDFFF)
                       and not 0xE000 <= ord(char) <= 0xF8FF)
        if not text.strip():
            previous = None
            continue
        words = " ".join(text.split())
        if previous is not None and words == previous[5] and abs(x - previous[0]) <= 2 * height \
                and abs(y - previous[1]) <= 2 * height:
            continue  # a shadow of the piece before
        touching = (previous is not None and previous[2] is not None and abs(y - previous[1]) <= height / 2
                    and abs(x - previous[2]) <= max(height / 4, 1) and not previous[3] and not text[0].isspace())
        same_rotated_font = previous is not None and font.rotated and previous[4].rotated and previous[4].height == height
        if same_rotated_font and not previous[3] and not text[0].isspace():
            step = max(abs(x - previous[0]), abs(y - previous[1]))
            touching = touching or 0 < step <= height * len(previous[5])
        # the second half of a character drawn in two pieces goes with the first, wherever it is drawn
        halves = bool(out) and 0xD800 <= ord(out[-1][-1]) <= 0xDBFF and 0xDC00 <= ord(words[0]) <= 0xDFFF
        out.append(words if touching or halves or not out else " " + words)
        total += len(out[-1])
        previous = (x, y, end, text[-1].isspace(), font, words)
        if total >= _CHARS_MAX:
            break
    line = "".join(out)[:_CHARS_MAX].strip()
    # the halves of a pair drawn apart are joined; one left alone becomes U+FFFD
    return line.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
