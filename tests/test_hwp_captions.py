"""The caption of a table, a picture or another object of a Hangul document stands where the document sets it — above for a
top or left caption, under for a bottom or right one — and is written the same from HWP and from HWPX.

Hangul's own default is a caption under the object: of the table captions of 2,033 HWPX files 1,547 are set under their
table and 282 above it. Both readers wrote the caption of a table above it whatever its side, the HWP reader wrote the
caption of a picture under it whatever its side, and the HWPX reader set the caption of a picture inside the paragraph the
picture hangs on, where it ran into the sentence before it ('… 순서였음. 그림 32. EU 국가의 …').
"""

import struct

import pytest

from opendockit import convert
from opendockit.extractors.hwp import (
    TAG_CTRL_HEADER,
    TAG_LIST_HEADER,
    TAG_PARA_HEADER,
    TAG_PARA_TEXT,
    TAG_SHAPE_PICTURE,
    TAG_TABLE,
)
from tests import builder
from tests.test_hwp import TAG_BIN_DATA, _fake_hwp
from tests.test_hwp_heads_and_shapes import _HWP_PICTURE, _hwpx_picture
from tests.timing import fastest


_SIDES = {"TOP": 2, "BOTTOM": 3, "LEFT": 0, "RIGHT": 1}   # the side of an HWPX caption and the direction of an HWP one
_TABLE = "| 항목 | 금액 |\n| --- | --- |\n| 인건비 | 100 |"


def _hwpx_caption(text: str, side: str | None) -> str:
    paragraphs = "".join(f"<hp:p><hp:run><hp:t>{line}</hp:t></hp:run></hp:p>" for line in text.split("\n"))
    placed = '' if side is None else f' side="{side}"'
    return f"<hp:caption{placed}><hp:subList>{paragraphs}</hp:subList></hp:caption>"


def _hwpx_table(caption: str, side: str | None) -> bytes:
    cells = "".join(f"<hp:tr>{builder._hwpx_cell(row, 0, left)}{builder._hwpx_cell(row, 1, right)}</hp:tr>"
                    for row, (left, right) in enumerate((("항목", "금액"), ("인건비", "100"))))
    body = ("<hp:p><hp:run><hp:t>앞 문단.</hp:t></hp:run></hp:p>"
            f'<hp:p><hp:run><hp:tbl rowCnt="2" colCnt="2">{_hwpx_caption(caption, side)}{cells}</hp:tbl></hp:run></hp:p>'
            "<hp:p><hp:run><hp:t>뒤 문단.</hp:t></hp:run></hp:p>")
    return builder.hwpx_bytes(body)


def _hwp_paragraph(level: int, text) -> bytes:
    return (builder.hwp_record(TAG_PARA_HEADER, level, builder.hwp_para_header())
            + builder.hwp_record(TAG_PARA_TEXT, level + 1, builder.hwp_text(text)))


def _hwp_caption(text: str, direction: int | None) -> bytes:
    """The LIST_HEADER of a caption (its direction in bits 0-1 of the attribute 8 bytes in) and its paragraphs."""
    header = b"\x01\x00" + b"\x00" * 6 + (b"" if direction is None else struct.pack("<I", direction))
    return builder.hwp_record(TAG_LIST_HEADER, 2, header) + b"".join(_hwp_paragraph(2, line) for line in text.split("\n"))


def _hwp_table(monkeypatch, caption: str, direction: int | None) -> bytes:
    record = builder.hwp_record
    cells = b"".join(record(TAG_LIST_HEADER, 2, builder.hwp_cell(index // 2, index % 2)) + _hwp_paragraph(2, text)
                     for index, text in enumerate(("항목", "금액", "인건비", "100")))
    section = (_hwp_paragraph(0, "앞 문단.") + _hwp_paragraph(0, (11, "tbl ")) + record(TAG_CTRL_HEADER, 1, builder.hwp_ctrl("tbl "))
               + _hwp_caption(caption, direction) + record(TAG_TABLE, 2, struct.pack("<IHH", 0, 2, 2) + b"\x00" * 10) + cells
               + _hwp_paragraph(0, "뒤 문단."))
    return _fake_hwp(monkeypatch, sections=[section])


def _hwpx_pictured(caption: str, side: str | None, text: str = "조직은 다음과 같다.") -> bytes:
    picture = _hwpx_picture().replace("</hp:pic>", _hwpx_caption(caption, side) + "</hp:pic>")
    body = (f"<hp:p><hp:run><hp:t>{text}</hp:t>{picture}</hp:run></hp:p>"
            "<hp:p><hp:run><hp:t>뒤 문단.</hp:t></hp:run></hp:p>")
    return builder.hwpx_with_picture(body)


def _hwp_pictured(monkeypatch, caption: str, direction: int | None, text: str = "조직은 다음과 같다.") -> bytes:
    """A paragraph with a picture (a drawing object, gso): the caption's LIST_HEADER and paragraphs stand right under the
    control, before the shape."""
    record = builder.hwp_record
    picture = b"\x00" * 71 + struct.pack("<H", 1) + b"\x00" * 18
    section = (record(TAG_PARA_HEADER, 0, builder.hwp_para_header()) + record(TAG_PARA_TEXT, 1, builder.hwp_text(text, (11, "gso ")))
               + record(TAG_CTRL_HEADER, 1, builder.hwp_ctrl("gso ")) + _hwp_caption(caption, direction)
               + record(TAG_SHAPE_PICTURE, 2, picture) + _hwp_paragraph(0, "뒤 문단."))
    return _fake_hwp(monkeypatch, sections=[section], docinfo_extra=record(TAG_BIN_DATA, 0, _HWP_PICTURE),
                     extra={"BinData/BIN0001.png": builder.png_bytes(seed=11)})


class TestTableCaptions:
    @pytest.mark.parametrize("side", ["BOTTOM", "RIGHT"])
    def test_hwpx_caption_set_under_the_table_is_written_under_it(self, side):
        text = convert(_hwpx_table("자료: 통계청", side), "a.hwpx").text

        assert text == f"앞 문단.\n\n{_TABLE}\n\n자료: 통계청\n\n뒤 문단."

    @pytest.mark.parametrize("side", ["TOP", "LEFT", None])
    def test_hwpx_caption_set_above_the_table_or_nowhere_is_written_above_it(self, side):
        text = convert(_hwpx_table("표 1. 예산", side), "a.hwpx").text

        assert text == f"앞 문단.\n\n표 1. 예산\n\n{_TABLE}\n\n뒤 문단."

    @pytest.mark.parametrize("side", ["BOTTOM", "RIGHT"])
    def test_hwp_caption_set_under_the_table_is_written_under_it(self, monkeypatch, side):
        text = convert(_hwp_table(monkeypatch, "자료: 통계청", _SIDES[side]), "a.hwp").text

        assert text == f"앞 문단.\n\n{_TABLE}\n\n자료: 통계청\n\n뒤 문단."

    @pytest.mark.parametrize("direction", [_SIDES["TOP"], _SIDES["LEFT"], None])
    def test_hwp_caption_set_above_the_table_or_nowhere_is_written_above_it(self, monkeypatch, direction):
        text = convert(_hwp_table(monkeypatch, "표 1. 예산", direction), "a.hwp").text

        assert text == f"앞 문단.\n\n표 1. 예산\n\n{_TABLE}\n\n뒤 문단."

    def test_a_note_in_a_caption_under_the_table_is_numbered_after_the_notes_of_the_cells(self):
        note = ("<hp:ctrl><hp:footNote><hp:subList><hp:p><hp:run><hp:t>{}</hp:t></hp:run></hp:p></hp:subList></hp:footNote></hp:ctrl>")
        data = builder.zip_with(_hwpx_table("자료: 통계청", "BOTTOM"), edit={"Contents/section0.xml": lambda xml: xml.replace(
            "<hp:t>자료: 통계청</hp:t>", "<hp:t>자료: 통계청</hp:t>" + note.format("캡션의 주")).replace(
            "<hp:t>인건비</hp:t>", "<hp:t>인건비</hp:t>" + note.format("칸의 주"))})

        text = convert(data, "a.hwpx").text

        assert "| 인건비[^1] | 100 |" in text and "자료: 통계청[^2]" in text
        assert text.index("[^1]: 칸의 주") < text.index("[^2]: 캡션의 주")


class TestPictureCaptions:
    def test_hwpx_caption_under_a_picture_is_a_block_of_its_own_under_it(self):
        text = convert(_hwpx_pictured("그림 1. 조직도", "BOTTOM"), "a.hwpx").text

        assert text == "조직은 다음과 같다.\n\n[Image]\n\n그림 1. 조직도\n\n뒤 문단."

    def test_hwpx_caption_above_a_picture_is_a_block_of_its_own_above_it(self):
        text = convert(_hwpx_pictured("그림 1. 조직도", "TOP"), "a.hwpx").text

        assert text == "조직은 다음과 같다.\n\n그림 1. 조직도\n\n[Image]\n\n뒤 문단."

    def test_hwp_caption_under_a_picture(self, monkeypatch):
        text = convert(_hwp_pictured(monkeypatch, "그림 1. 조직도", _SIDES["BOTTOM"]), "a.hwp").text

        assert text == "조직은 다음과 같다.\n\n[Image]\n\n그림 1. 조직도\n\n뒤 문단."

    def test_hwp_caption_above_a_picture(self, monkeypatch):
        text = convert(_hwp_pictured(monkeypatch, "그림 1. 조직도", _SIDES["TOP"]), "a.hwp").text

        assert text == "조직은 다음과 같다.\n\n그림 1. 조직도\n\n[Image]\n\n뒤 문단."

    @pytest.mark.parametrize("side", ["TOP", "BOTTOM", "LEFT", "RIGHT"])
    def test_hwp_and_hwpx_write_a_captioned_picture_alike(self, monkeypatch, side):
        caption = "그림 1. 조직도\n출처: 인사혁신처"

        assert convert(_hwp_pictured(monkeypatch, caption, _SIDES[side]), "a.hwp").text \
            == convert(_hwpx_pictured(caption, side), "a.hwpx").text

    def test_picture_without_a_caption_stays_in_its_paragraph(self):
        body = f"<hp:p><hp:run><hp:t>조직은 다음과 같다.</hp:t>{_hwpx_picture()}<hp:t>이상이다.</hp:t></hp:run></hp:p>"

        assert convert(builder.hwpx_with_picture(body), "a.hwpx").text == "조직은 다음과 같다. 이상이다.\n\n[Image]"


def _hwpx_between_words(objects: str, before: str = "농촌진흥청은 사과, 배 ", after: str = "과수원에서 가지를 모았다.") -> bytes:
    body = (f"<hp:p><hp:run><hp:t>{before}</hp:t>{objects}<hp:t>{after}</hp:t></hp:run></hp:p>"
            "<hp:p><hp:run><hp:t>뒤 문단.</hp:t></hp:run></hp:p>")
    return builder.hwpx_with_picture(body)


def _hwpx_floating_picture(caption: str, side: str = "BOTTOM", as_character: bool = False) -> str:
    position = f'<hp:pos treatAsChar="{int(as_character)}"/>'
    return _hwpx_picture().replace("<hp:pic>", f"<hp:pic>{position}").replace("</hp:pic>", _hwpx_caption(caption, side) + "</hp:pic>")


def _hwp_between_words(monkeypatch, caption: str, direction: int, *, as_character: bool = False,
                       before: str = "농촌진흥청은 사과, 배 ", after: str = "과수원에서 가지를 모았다.") -> bytes:
    """A paragraph whose picture (a drawing object, gso) stands between its words: floating unless `as_character` (bit 0 of the
    attribute after the control id)."""
    record = builder.hwp_record
    picture = b"\x00" * 71 + struct.pack("<H", 1) + b"\x00" * 18
    control = "gso "[::-1].encode("latin-1") + struct.pack("<I", int(as_character))
    section = (record(TAG_PARA_HEADER, 0, builder.hwp_para_header())
               + record(TAG_PARA_TEXT, 1, builder.hwp_text(before, (11, "gso "), after))
               + record(TAG_CTRL_HEADER, 1, control) + _hwp_caption(caption, direction)
               + record(TAG_SHAPE_PICTURE, 2, picture) + _hwp_paragraph(0, "뒤 문단."))
    return _fake_hwp(monkeypatch, sections=[section], docinfo_extra=record(TAG_BIN_DATA, 0, _HWP_PICTURE),
                     extra={"BinData/BIN0001.png": builder.png_bytes(seed=11)})


class TestFloatingObjectsAmongTheWords:
    """An object the text flows around (not treated as a character) whose control stands between words of its paragraph is
    written after the text of the paragraph: its caption cut the sentence in two ('… 사과, 배' / picture / caption /
    '과수원에서 …', a press release of the Rural Development Administration)."""

    WHOLE = "농촌진흥청은 사과, 배 과수원에서 가지를 모았다."

    def test_hwpx_caption_under_a_floating_picture_goes_after_the_sentence(self):
        text = convert(_hwpx_between_words(_hwpx_floating_picture("사진 1. 전정가지")), "a.hwpx").text

        assert text == f"{self.WHOLE}\n\n[Image]\n\n사진 1. 전정가지\n\n뒤 문단."

    def test_hwpx_caption_above_a_floating_picture_stays_above_it(self):
        text = convert(_hwpx_between_words(_hwpx_floating_picture("사진 1. 전정가지", "TOP")), "a.hwpx").text

        assert text == f"{self.WHOLE}\n\n사진 1. 전정가지\n\n[Image]\n\n뒤 문단."

    def test_hwp_caption_under_a_floating_picture_goes_after_the_sentence(self, monkeypatch):
        text = convert(_hwp_between_words(monkeypatch, "사진 1. 전정가지", _SIDES["BOTTOM"]), "a.hwp").text

        assert text == f"{self.WHOLE}\n\n[Image]\n\n사진 1. 전정가지\n\n뒤 문단."

    @pytest.mark.parametrize("side", ["TOP", "BOTTOM", "LEFT", "RIGHT"])
    def test_hwp_and_hwpx_write_it_alike(self, monkeypatch, side):
        hwp = convert(_hwp_between_words(monkeypatch, "사진 1. 전정가지\n출처: 농촌진흥청", _SIDES[side]), "a.hwp").text

        assert hwp == convert(_hwpx_between_words(_hwpx_floating_picture("사진 1. 전정가지\n출처: 농촌진흥청", side)), "a.hwpx").text
        assert hwp.startswith(self.WHOLE)

    def test_hwpx_picture_treated_as_a_character_stays_where_it_stands(self):
        text = convert(_hwpx_between_words(_hwpx_floating_picture("사진 1. 전정가지", as_character=True)), "a.hwpx").text

        assert text == "농촌진흥청은 사과, 배\n\n[Image]\n\n사진 1. 전정가지\n\n과수원에서 가지를 모았다.\n\n뒤 문단."

    def test_hwp_picture_treated_as_a_character_stays_where_it_stands(self, monkeypatch):
        text = convert(_hwp_between_words(monkeypatch, "사진 1. 전정가지", _SIDES["BOTTOM"], as_character=True), "a.hwp").text

        assert text == "농촌진흥청은 사과, 배\n\n[Image]\n\n사진 1. 전정가지\n\n과수원에서 가지를 모았다.\n\n뒤 문단."

    def test_floating_picture_before_the_first_word_stays_where_it_stands(self, monkeypatch):
        hwpx = convert(_hwpx_between_words(_hwpx_floating_picture("사진 1. 전정가지"), before=""), "a.hwpx").text
        hwp = convert(_hwp_between_words(monkeypatch, "사진 1. 전정가지", _SIDES["BOTTOM"], before=""), "a.hwp").text

        assert hwpx == hwp == "[Image]\n\n사진 1. 전정가지\n\n과수원에서 가지를 모았다.\n\n뒤 문단."

    def test_floating_picture_after_the_last_word_stays_where_it_stands(self, monkeypatch):
        hwpx = convert(_hwpx_between_words(_hwpx_floating_picture("사진 1. 전정가지"), after=" "), "a.hwpx").text
        hwp = convert(_hwp_between_words(monkeypatch, "사진 1. 전정가지", _SIDES["BOTTOM"], after=" "), "a.hwp").text

        assert hwpx == hwp == "농촌진흥청은 사과, 배\n\n[Image]\n\n사진 1. 전정가지\n\n뒤 문단."

    def test_hwpx_floating_text_box_between_words_goes_after_the_sentence(self):
        box = ('<hp:rect><hp:pos treatAsChar="0"/><hp:drawText><hp:subList>'
               "<hp:p><hp:run><hp:t>상자 안의 글.</hp:t></hp:run></hp:p></hp:subList></hp:drawText></hp:rect>")

        assert convert(_hwpx_between_words(box), "a.hwpx").text == f"{self.WHOLE}\n\n상자 안의 글.\n\n뒤 문단."

    def test_two_floating_pictures_keep_their_order(self):
        objects = _hwpx_floating_picture("사진 1. 전정가지") + "<hp:t>그리고 </hp:t>" + _hwpx_floating_picture("사진 2. 팽이버섯")
        text = convert(_hwpx_between_words(objects), "a.hwpx").text

        assert text == ("농촌진흥청은 사과, 배 그리고 과수원에서 가지를 모았다.\n\n[Image]\n\n사진 1. 전정가지\n\n[Image]\n\n사진 2. 팽이버섯"
                               "\n\n뒤 문단.")

    def test_floating_picture_without_a_caption_is_written_as_before(self):
        picture = _hwpx_picture().replace("<hp:pic>", '<hp:pic><hp:pos treatAsChar="0"/>')

        assert convert(_hwpx_between_words(picture), "a.hwpx").text == f"{self.WHOLE}\n\n[Image]\n\n뒤 문단."

    def test_a_table_later_in_the_paragraph_does_not_come_between_the_picture_and_its_sentence(self):
        cells = f"<hp:tr>{builder._hwpx_cell(0, 0, '셀')}{builder._hwpx_cell(0, 1, '값')}</hp:tr>"  # one row: written as a line
        objects = _hwpx_floating_picture("사진 1. 전정가지") + f'<hp:t>가운데 글 </hp:t><hp:tbl rowCnt="1" colCnt="2">{cells}</hp:tbl>'

        assert convert(_hwpx_between_words(objects, before="앞 글 ", after="뒤 글."), "a.hwpx").text == (
            "앞 글 가운데 글\n\n[Image]\n\n사진 1. 전정가지\n\n셀 값\n\n뒤 글.\n\n뒤 문단.")


class TestFloatingObjectsAmongTheWordsTakeLinearTime:
    """Whether a word stood before a floating object was read over the whole paragraph at every object: a paragraph of
    20,000 floating shapes after blanks took 35 s in HWPX and 18 s in HWP (an independent review)."""

    @staticmethod
    def _hwpx(count: int) -> bytes:
        shapes = '<hp:t> </hp:t><hp:rect><hp:pos treatAsChar="0"/></hp:rect>' * count
        return builder.hwpx_bytes(f"<hp:p><hp:run>{shapes}<hp:t>끝</hp:t></hp:run></hp:p>")

    @staticmethod
    def _hwp(monkeypatch, count: int) -> bytes:
        record = builder.hwp_record
        control = "gso "[::-1].encode("latin-1") + struct.pack("<I", 0)
        text = builder.hwp_text(*[part for _ in range(count) for part in (" ", (11, "gso "))], "끝")
        section = (record(TAG_PARA_HEADER, 0, builder.hwp_para_header()) + record(TAG_PARA_TEXT, 1, text)
                   + record(TAG_CTRL_HEADER, 1, control) * count)
        return _fake_hwp(monkeypatch, sections=[section])

    @pytest.mark.timing
    def test_hwpx(self):
        small, large = self._hwpx(5_000), self._hwpx(20_000)

        assert convert(large, "a.hwpx").text == "끝"
        assert fastest(lambda: convert(large, "a.hwpx")) < 8 * fastest(lambda: convert(small, "a.hwpx")) + 0.05

    @pytest.mark.timing
    def test_hwp(self, monkeypatch):
        small, large = self._hwp(monkeypatch, 5_000), self._hwp(monkeypatch, 20_000)

        assert convert(large, "a.hwp").text == "끝"
        assert fastest(lambda: convert(large, "a.hwp")) < 8 * fastest(lambda: convert(small, "a.hwp")) + 0.05

    @pytest.mark.timing
    def test_hwpx_click_here_guides_that_are_dropped(self):
        """The word found before an object was the guide of an unfilled click-here field, dropped at the field's end: the
        paragraph was read for a word again from its start at the next object (50 s for 20,000 fields)."""
        def document(count: int) -> bytes:
            field = ('<hp:ctrl><hp:fieldBegin id="{0}" type="CLICK_HERE"><hp:parameters><hp:stringParam name="Command">'
                     "Clickhere:set:1:Direction:wstring:1:G </hp:stringParam></hp:parameters></hp:fieldBegin></hp:ctrl>"
                     '<hp:t>G</hp:t><hp:rect><hp:pos treatAsChar="0"/></hp:rect><hp:ctrl><hp:fieldEnd beginIDRef="{0}"/></hp:ctrl>')
            units = "".join("<hp:t> </hp:t>" + field.format(index) for index in range(count))
            return builder.hwpx_bytes(f"<hp:p><hp:run>{units}<hp:t>끝</hp:t></hp:run></hp:p>")

        small, large = document(5_000), document(20_000)

        assert convert(large, "a.hwpx").text == "끝"
        assert fastest(lambda: convert(large, "a.hwpx")) < 8 * fastest(lambda: convert(small, "a.hwpx")) + 0.05
