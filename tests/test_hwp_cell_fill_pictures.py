"""A photograph set as the background of a table cell (the picture of its border fill) is no picture object. It was lost
without a trace: 57 photographs in 6 of 200 press releases saved as HWPX, and in the HWP saves the emblem that carries the
name of the office that wrote the release."""

import struct

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors import hwp
from opendockit.extractors.hwp import TAG_BORDER_FILL
from tests import builder
from tests.test_hwp import TAG_BIN_DATA, TAG_CTRL_HEADER, TAG_LIST_HEADER, TAG_PARA_HEADER, TAG_PARA_TEXT, TAG_TABLE, _fake_hwp


_HC = 'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core"'


def _hwpx_fill(fill_id: int, mode: str = "TOTAL", reference: str = "image1") -> str:
    return (f'<hh:borderFills><hh:borderFill id="{fill_id}"><hh:leftBorder type="SOLID" color="#000000"/><hc:fillBrush {_HC}>'
            f'<hc:imgBrush mode="{mode}"><hc:img binaryItemIDRef="{reference}"/></hc:imgBrush></hc:fillBrush>'
            "</hh:borderFill></hh:borderFills>")


def _hwpx_cell(row: int, col: int, text: str, fill: int | None = None) -> str:
    cell = builder._hwpx_cell(row, col, text)
    return cell.replace("<hp:tc>", f'<hp:tc borderFillIDRef="{fill}">') if fill is not None else cell


def _hwpx_table(cells: list[str], rows: int, cols: int) -> str:
    per_row = [cells[at:at + cols] for at in range(0, len(cells), cols)]
    return (f'<hp:p><hp:run><hp:tbl rowCnt="{rows}" colCnt="{cols}">'
            + "".join("<hp:tr>" + "".join(row) + "</hp:tr>" for row in per_row) + "</hp:tbl></hp:run></hp:p>")


def _hwpx(cells: list[str], rows: int = 2, cols: int = 2, **fill) -> bytes:
    return builder.hwpx_with_picture(_hwpx_table(cells, rows, cols), header_extra=_hwpx_fill(7, **fill))


class TestHwpxCellFilledWithAPicture:
    def test_empty_cell_filled_with_a_picture_holds_the_picture(self):
        result = convert(_hwpx([_hwpx_cell(0, 0, "Name"), _hwpx_cell(0, 1, "Face"), _hwpx_cell(1, 0, "Kim"),
                                _hwpx_cell(1, 1, "", 7)]), "a.hwpx")

        assert result.text == "| Name | Face |\n| --- | --- |\n| Kim | [Image] |"
        assert len(result.images) == 1

    def test_cell_with_text_keeps_its_text_alone(self):
        result = convert(_hwpx([_hwpx_cell(0, 0, "Name"), _hwpx_cell(0, 1, "Face"), _hwpx_cell(1, 0, "Kim"),
                                _hwpx_cell(1, 1, "over the picture", 7)]), "a.hwpx")

        assert result.text == "| Name | Face |\n| --- | --- |\n| Kim | over the picture |"
        assert result.images == []

    def test_tiled_fill_is_a_pattern(self):
        cells = [_hwpx_cell(0, 0, "Name"), _hwpx_cell(0, 1, "Face"), _hwpx_cell(1, 0, "Kim"), _hwpx_cell(1, 1, "", 7)]
        result = convert(_hwpx(cells, mode="TILE_HORZ_TOP"), "a.hwpx")

        assert "[Image]" not in result.text
        assert result.images == []

    def test_picture_that_is_missing_leaves_the_cell_empty(self):
        cells = [_hwpx_cell(0, 0, "Name"), _hwpx_cell(0, 1, "Face"), _hwpx_cell(1, 0, "Kim"), _hwpx_cell(1, 1, "", 7)]
        result = convert(_hwpx(cells, reference="image9"), "a.hwpx")

        assert result.text == "| Name | Face |\n| --- | --- |\n| Kim | |"

    def test_without_pictures_nothing_is_written(self):
        cells = [_hwpx_cell(0, 0, "Name"), _hwpx_cell(0, 1, "Face"), _hwpx_cell(1, 0, "Kim"), _hwpx_cell(1, 1, "", 7)]
        result = convert(_hwpx(cells), "a.hwpx", ConvertOptions(extract_images=False))

        assert result.text == "| Name | Face |\n| --- | --- |\n| Kim | |"

    def test_cell_of_a_one_column_table_and_of_a_one_row_table(self):
        column = convert(_hwpx([_hwpx_cell(0, 0, "", 7), _hwpx_cell(1, 0, "A caption")], 2, 1), "a.hwpx")
        row = convert(_hwpx([_hwpx_cell(0, 0, "", 7), _hwpx_cell(0, 1, "beside")], 1, 2), "a.hwpx")

        assert column.text.count("[Image]") == 1 and "A caption" in column.text
        assert row.text.count("[Image]") == 1 and "beside" in row.text

    def test_table_that_frames_text_stays_a_column_of_text_with_its_pictures_in_order(self):
        # one cell with text to a row is a frame, read as one column of text (`_hangul.is_frame`); a picture cell does not
        # make it a table, and stands in the column where the document has it
        plain = '<hh:borderFills><hh:borderFill id="8"><hh:leftBorder type="NONE"/></hh:borderFill></hh:borderFills>'
        cells = [_hwpx_cell(0, 0, "One", 8), _hwpx_cell(0, 1, "", 7), _hwpx_cell(1, 0, "Two", 8), _hwpx_cell(1, 1, "", 7)]
        frame = builder.hwpx_with_picture(_hwpx_table(cells, 2, 2), header_extra=_hwpx_fill(7) + plain)

        assert convert(frame, "a.hwpx").text == "One\n\n[Image]\n\nTwo\n\n[Image]"
        assert convert(frame, "a.hwpx", ConvertOptions(extract_images=False)).text == "One\n\nTwo"

    def test_two_pictures_beside_each_other_stay_beside_each_other(self):
        cells = [_hwpx_cell(0, 0, "", 7), _hwpx_cell(0, 1, "", 7), builder._hwpx_cell(1, 0, "Left and right", col_span=2)]
        result = convert(_hwpx(cells), "a.hwpx")

        assert result.text == ('<table>\n<tr><th>[Image]</th><th>[Image]</th></tr>\n'
                               '<tr><td colspan="2">Left and right</td></tr>\n</table>')
        assert len(result.images) == 1   # the same picture twice is one picture, as everywhere


def _border_fill(*, kinds: int = 2, mode: int = 5, item: int = 1, colours: int = 2, cut: int | None = None) -> bytes:
    """A BORDER_FILL record: the attribute, five borders, then the fill, a pattern (bit 0), a gradient of `colours` (bit 2)
    and a picture set as `mode` from BinItem `item` (bit 1); `cut` keeps only that many bytes."""
    payload = struct.pack("<H", 0) + (b"\x01\x00" + b"\x00" * 4) * 5 + struct.pack("<I", kinds)
    if kinds & 1:
        payload += struct.pack("<IIi", 0xFFFFFF, 0, -1)
    if kinds & 4:
        payload += struct.pack("<bIIIII", 1, 0, 0, 0, 50, colours)
        payload += b"".join(struct.pack("<i", place) for place in range(colours)) if colours > 2 else b""
        payload += struct.pack("<I", 0xFF) * colours
    if kinds & 2:
        payload += struct.pack("<BbbBH", mode, 0, 0, 0, item)
    return builder.hwp_record(TAG_BORDER_FILL, 0, payload[:cut] if cut is not None else payload)


def _hwp_cell(row: int, col: int, text: str, fill: int = 0) -> bytes:
    record = builder.hwp_record
    return b"".join([
        record(TAG_LIST_HEADER, 2, builder.hwp_cell(row, col)[:32] + struct.pack("<H", fill)),
        record(TAG_PARA_HEADER, 2, builder.hwp_para_header()),
        record(TAG_PARA_TEXT, 3, builder.hwp_text(text)) if text else b"",
    ])


def _hwp(cells: list[bytes], fills: list[bytes], *, rows: int = 2, cols: int = 2, picture: bool = True) -> bytes:
    record = builder.hwp_record
    section = b"".join([
        record(TAG_PARA_HEADER, 0, builder.hwp_para_header()),
        record(TAG_PARA_TEXT, 1, builder.hwp_text((11, "tbl "))),
        record(TAG_CTRL_HEADER, 1, builder.hwp_ctrl("tbl ")),
        record(TAG_TABLE, 2, struct.pack("<IHH", 0, rows, cols) + b"\x00" * 10),
        *cells,
    ])
    bin_data = record(TAG_BIN_DATA, 0, struct.pack("<HHH", 0x1, 1, 3) + "png".encode("utf-16-le"))
    return _fake_hwp(None, sections=[section], docinfo_extra=bin_data + b"".join(fills),
                     extra={"BinData/BIN0001.png": builder.png_bytes()} if picture else None)


_CELLS = [(0, 0, "Name", 0), (0, 1, "Face", 0), (1, 0, "Kim", 0)]


class TestHwpCellFilledWithAPicture:
    @staticmethod
    def _text(fill: bytes, last: tuple = (1, 1, "", 2), options: ConvertOptions | None = None, **more):
        cells = [_hwp_cell(*cell) for cell in [*_CELLS, last]]
        return convert(_hwp(cells, [_border_fill(kinds=0), fill], **more), "a.hwp", options or ConvertOptions())

    def test_empty_cell_filled_with_a_picture_holds_the_picture(self):
        result = self._text(_border_fill())

        assert result.text == "| Name | Face |\n| --- | --- |\n| Kim | [Image] |"
        assert len(result.images) == 1

    @pytest.mark.parametrize("kinds, colours", [(3, 2), (6, 2), (6, 5), (7, 3)])
    def test_picture_after_a_pattern_or_a_gradient(self, kinds, colours):
        assert "| Kim | [Image] |" in self._text(_border_fill(kinds=kinds, colours=colours)).text

    def test_cell_with_text_keeps_its_text_alone(self):
        result = self._text(_border_fill(), (1, 1, "over the picture", 2))

        assert result.text == "| Name | Face |\n| --- | --- |\n| Kim | over the picture |"
        assert result.images == []

    @pytest.mark.parametrize("fill", [
        _border_fill(mode=0), _border_fill(mode=4),           # tiled: a pattern
        _border_fill(kinds=1), _border_fill(kinds=5),         # a colour, a gradient: no picture
        _border_fill(item=0), _border_fill(item=9),           # no such picture
        _border_fill(cut=40), _border_fill(kinds=6, cut=50),  # the record ends before the picture
        _border_fill(kinds=6, colours=70_000),                # a count of colours the record cannot hold
    ])
    def test_fill_that_gives_no_picture_leaves_the_cell_empty(self, fill):
        result = self._text(fill)

        assert result.text == "| Name | Face |\n| --- | --- |\n| Kim | |"
        assert result.images == []

    def test_without_pictures_nothing_is_written(self):
        assert self._text(_border_fill(), options=ConvertOptions(extract_images=False)).text == (
            "| Name | Face |\n| --- | --- |\n| Kim | |")

    def test_cell_that_names_no_fill_or_another(self):
        assert "[Image]" not in self._text(_border_fill(), (1, 1, "", 0)).text
        assert "[Image]" not in self._text(_border_fill(), (1, 1, "", 1)).text
        assert "[Image]" not in self._text(_border_fill(), (1, 1, "", 3)).text

    def test_two_pictures_beside_each_other_stay_beside_each_other(self):
        cells = [_hwp_cell(0, 0, "", 2), _hwp_cell(0, 1, "", 2), _hwp_cell(1, 0, "Left"), _hwp_cell(1, 1, "Right")]
        result = convert(_hwp(cells, [_border_fill(kinds=0), _border_fill()]), "a.hwp")

        assert result.text == "| [Image] | [Image] |\n| --- | --- |\n| Left | Right |"

    def test_fills_are_numbered_from_one_in_the_order_of_the_records(self):
        records = hwp.parse_records(_border_fill(kinds=0) + _border_fill(item=4) + _border_fill(mode=1) + _border_fill(kinds=7, item=6))

        assert hwp.parse_picture_fills(records) == {2: 4, 4: 6}
