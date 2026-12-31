"""Build test documents in memory, so that no binary fixtures have to live in the repository."""

from collections.abc import Callable
from datetime import datetime
from io import BytesIO
import struct
import zipfile
import zlib

from docx import Document
from docx.oxml import parse_xml
from docx.shared import Inches as DocxInches
import openpyxl
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches


def docx_bytes() -> bytes:
    document = Document()
    document.core_properties.title = "분기 보고서"
    document.add_heading("1장 개요", level=1)
    document.add_paragraph("본문   첫 문단입니다.")
    document.add_heading("1.1 세부", level=2)
    document.add_paragraph("사과", style="List Bullet")
    document.add_paragraph("배", style="List Bullet")
    document.add_paragraph("첫째", style="List Number")
    document.add_paragraph("둘째", style="List Number")

    table = document.add_table(rows=3, cols=3)
    for row_index, values in enumerate([["분류", "항목", "값"], ["과일", "사과", "10"], ["", "배", "20"]]):
        for col_index, value in enumerate(values):
            table.cell(row_index, col_index).text = value
    table.cell(1, 0).merge(table.cell(2, 0))
    table.cell(1, 0).text = "과일"

    equation = document.add_paragraph("공식: ")
    equation._p.append(parse_xml(
        '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        "<m:f><m:num><m:r><m:t>a</m:t></m:r></m:num><m:den><m:r><m:t>b</m:t></m:r></m:den></m:f>"
        "<m:sSup><m:e><m:r><m:t>x</m:t></m:r></m:e><m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup>"
        "</m:oMath>"
    ))
    document.add_paragraph("끝 | 파이프")

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def pptx_bytes() -> bytes:
    presentation = Presentation()
    title_slide = presentation.slides.add_slide(presentation.slide_layouts[0])
    title_slide.shapes.title.text = "사업 계획"
    title_slide.placeholders[1].text = "2026년 상반기"

    bullet_slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    bullet_slide.shapes.title.text = "핵심 목표"
    body = bullet_slide.placeholders[1].text_frame
    body.text = "매출 성장"
    sub = body.add_paragraph()
    sub.text = "신규 고객 확보"
    sub.level = 1
    bullet_slide.notes_slide.notes_text_frame.text = "여기서 수치를 강조"

    table_slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    table_slide.shapes.title.text = "실적"
    table = table_slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    for (row, col), value in {(0, 0): "지역", (0, 1): "매출", (1, 0): "서울", (1, 1): "100"}.items():
        table.cell(row, col).text = value
    chart_data = CategoryChartData()
    chart_data.categories = ["1분기", "2분기"]
    chart_data.add_series("매출", (10.5, 20))
    table_slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(4), Inches(4), Inches(2), chart_data)

    buffer = BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def xlsx_bytes() -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "매출"
    sheet.append(["2026년 매출 현황", None, None, None])
    sheet.merge_cells("A1:D1")
    sheet.append(["지역", "지점", "금액", "마감일"])
    sheet.append(["서울", "강남", 1200.0, datetime(2026, 1, 31)])
    sheet.append([None, "종로", 0.1 + 0.2, datetime(2026, 2, 1, 9, 30)])
    sheet.merge_cells("A3:A4")
    sheet.append([None, None, None, None])
    sheet.append(["부산", "서면", True, None])

    hidden = workbook.create_sheet("비밀")
    hidden.append(["숨김"])
    hidden.sheet_state = "hidden"

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def pdf_bytes(pages: int = 3, two_columns: bool = False) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(UnicodeCIDFont("HYSMyeongJo-Medium"))
    font = "HYSMyeongJo-Medium"
    width, height = A4
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setTitle("테스트 문서")

    for number in range(1, pages + 1):
        pdf.setFont(font, 9)
        pdf.drawString(72, height - 30, "사내 보고서 머리글")
        pdf.drawString(width / 2, 30, f"- {number} -")

        pdf.setFont(font, 20)
        pdf.drawString(72, height - 100, f"제{number}장 개요")
        pdf.setFont(font, 11)
        y = height - 140
        for line in ("첫 문단의 첫 줄입니다", "첫 문단의 둘째 줄입니다"):
            pdf.drawString(72, y, line)
            y -= 14
        y -= 30
        pdf.drawString(72, y, "둘째 문단입니다")

        if number == 1:
            _draw_grid_table(pdf, font, top=height - 300)
        if two_columns and number == 2:
            for index in range(5):
                pdf.drawString(72, 400 - index * 14, f"왼쪽 단 {index + 1}번째 줄 내용이 여기에 있습니다")
                pdf.drawString(320, 400 - index * 14, f"오른쪽 단 {index + 1}번째 줄 내용이 여기에 있습니다")
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _draw_grid_table(pdf: object, font: str, top: float) -> None:
    rows = [["품목", "수량", "단가"], ["연필", "3", "500"], ["공책", "2", "1200"]]
    left, col_width, row_height = 72, 100, 20
    for index in range(len(rows) + 1):
        pdf.line(left, top - index * row_height, left + col_width * 3, top - index * row_height)
    for index in range(4):
        pdf.line(left + index * col_width, top, left + index * col_width, top - row_height * len(rows))
    pdf.setFont(font, 10)
    for row_index, row in enumerate(rows):
        for col_index, value in enumerate(row):
            pdf.drawString(left + col_index * col_width + 5, top - (row_index + 1) * row_height + 6, value)


_HWPX_NS = (
    'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
    'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
    'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"'
)


def hwpx_bytes(section_body: str | None = None, *, encrypted: bool = False) -> bytes:
    body = section_body if section_body is not None else (
        '<hp:p styleIDRef="2"><hp:run><hp:t>1. 사업 개요</hp:t></hp:run></hp:p>'
        '<hp:p styleIDRef="0"><hp:run><hp:t>본문<hp:tab/>탭과 각주</hp:t>'
        '<hp:ctrl><hp:footNote><hp:subList><hp:p><hp:run><hp:t>각주 내용</hp:t></hp:run></hp:p></hp:subList>'
        "</hp:footNote></hp:ctrl><hp:t>입니다.</hp:t></hp:run></hp:p>"
        '<hp:p><hp:run><hp:tbl rowCnt="3" colCnt="2">'
        "<hp:tr>" + _hwpx_cell(0, 0, "구분") + _hwpx_cell(0, 1, "내용") + "</hp:tr>"
        "<hp:tr>" + _hwpx_cell(1, 0, "일정", row_span=2) + _hwpx_cell(1, 1, "3월") + "</hp:tr>"
        "<hp:tr>" + _hwpx_cell(2, 1, "4월") + "</hp:tr>"
        "</hp:tbl><hp:t/></hp:run></hp:p>"
        "<hp:p><hp:run><hp:rect><hp:drawText><hp:subList><hp:p><hp:run><hp:t>글상자 안 글</hp:t></hp:run></hp:p>"
        "</hp:subList></hp:drawText></hp:rect></hp:run></hp:p>"
        "<hp:p><hp:run><hp:pic><hp:shapeComment>그림입니다. 원본 그림의 이름: a.png</hp:shapeComment></hp:pic>"
        "</hp:run></hp:p>"
    )
    header = (
        f'<?xml version="1.0" encoding="UTF-8"?><hh:head {_HWPX_NS}><hh:refList><hh:styles>'
        '<hh:style id="0" name="바탕글"/><hh:style id="2" name="개요 1"/>'
        "</hh:styles></hh:refList></hh:head>"
    )
    content = (
        '<?xml version="1.0" encoding="UTF-8"?><opf:package xmlns:opf="http://www.idpf.org/2007/opf/">'
        '<opf:metadata><opf:title>한글 문서</opf:title></opf:metadata>'
        '<opf:manifest><opf:item id="section0" href="Contents/section0.xml"/></opf:manifest>'
        '<opf:spine><opf:itemref idref="section0"/></opf:spine></opf:package>'
    )
    manifest = "<manifest><file-entry><encryption-data/></file-entry></manifest>" if encrypted else "<manifest/>"

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("mimetype", "application/hwp+zip")
        archive.writestr("META-INF/manifest.xml", manifest)
        archive.writestr("Contents/header.xml", header)
        archive.writestr("Contents/content.hpf", content)
        archive.writestr("Contents/section0.xml",
                         f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {_HWPX_NS}>{body}</hs:sec>')
    return buffer.getvalue()


def _hwpx_cell(row: int, col: int, text: str, *, row_span: int = 1, col_span: int = 1) -> str:
    return (
        f"<hp:tc><hp:subList><hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p></hp:subList>"
        f'<hp:cellAddr colAddr="{col}" rowAddr="{row}"/><hp:cellSpan colSpan="{col_span}" rowSpan="{row_span}"/></hp:tc>'
    )


def zip_with(data: bytes, edit: dict[str, Callable[[str], str]] | None = None,
             add: dict[str, str] | None = None) -> bytes:
    """Return a copy of a ZIP-based document with part XML edited (`edit`: name → transform function) or new parts added (`add`).

    Used to insert structures that python-docx / python-pptx cannot create (table rows wrapped in a content control, endnotes,
    macro-enabled document types).
    """
    edit, add = edit or {}, add or {}
    buffer = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for name in source.namelist():
            content = source.read(name)
            if name in edit:
                changed = edit[name](content.decode("utf-8"))
                assert changed != content.decode("utf-8"), f"{name}: nothing changed"
                content = changed.encode("utf-8")
            target.writestr(name, content)
        for name, content in add.items():
            target.writestr(name, content)
    return buffer.getvalue()


def zip_password(data: bytes, names: set[str] | None = None) -> bytes:
    """Return a copy of a ZIP archive whose members (all of them, as `zip -e` does, or only `names`) carry the encryption bit in
    both the local and the central header. The bytes stay plaintext: zipfile refuses such a member without looking at them."""
    patched = bytearray(data)
    with zipfile.ZipFile(BytesIO(data)) as archive:
        members = archive.infolist()
    for info in members:
        if names is None or info.filename in names:
            patched[info.header_offset + 6] |= 0x01
    position = patched.find(b"PK\x01\x02")
    while position != -1:
        length = struct.unpack_from("<H", patched, position + 28)[0]
        if names is None or bytes(patched[position + 46:position + 46 + length]).decode("utf-8") in names:
            patched[position + 8] |= 0x01
        position = patched.find(b"PK\x01\x02", position + 46)
    return bytes(patched)


# ---- HWP 5.x record streams ------------------------------------------------------------------------------------

def hwp_record(tag: int, level: int, payload: bytes) -> bytes:
    size = len(payload)
    if size >= 0xFFF:
        return struct.pack("<II", tag | (level << 10) | (0xFFF << 20), size) + payload
    return struct.pack("<I", tag | (level << 10) | (size << 20)) + payload


def hwp_text(*parts: str | tuple[int, str]) -> bytes:
    """PARA_TEXT payload. A string is characters; a (code, control ID) tuple is an 8-WCHAR extended control."""
    payload = b""
    for part in parts:
        if isinstance(part, tuple):
            code, control = part
            payload += struct.pack("<H", code) + control[::-1].encode("latin-1") + b"\x00" * 8 + struct.pack("<H", code)
        else:
            payload += part.encode("utf-16-le")
    return payload + struct.pack("<H", 13)


def hwp_para_header(style_id: int = 0) -> bytes:
    return struct.pack("<IIHB", 0, 0, 0, style_id) + b"\x00" * 11


def hwp_ctrl(control: str) -> bytes:
    return control[::-1].encode("latin-1") + b"\x00" * 4


def hwp_cell(row: int, col: int, *, row_span: int = 1, col_span: int = 1) -> bytes:
    return struct.pack("<hHI", 1, 0, 0) + struct.pack("<HHHH", col, row, col_span, row_span) + b"\x00" * 18


def hwp_style(name: str) -> bytes:
    return struct.pack("<H", len(name)) + name.encode("utf-16-le") + struct.pack("<H", 0) + b"\x00" * 8


def hwp_file_header(flags: int = 0) -> bytes:
    return b"HWP Document File".ljust(32, b"\x00") + struct.pack("<II", 0x05000300, flags) + b"\x00" * 216


# ---- XLS (BIFF8) record streams ---------------------------------------------------------------------------------

def xls_record(record_id: int, payload: bytes = b"") -> bytes:
    return struct.pack("<HH", record_id, len(payload)) + payload


def xls_bytes(sheets: list[tuple[str, list[list[str]], bytes]], globals_extra: bytes = b"") -> bytes:
    """BIFF8 workbook stream. `sheets` is (sheet name, rows of text cells, records to append after the cells).

    The stream is not wrapped in an OLE container — xlrd reads that too. Format detection (`convert`) treats only OLE as XLS,
    so tests either call `extract_xls` directly or wrap the stream with `ole_container`.
    """
    def begin(kind: int) -> bytes:
        return xls_record(0x0809, struct.pack("<HHHHII", 0x0600, kind, 0x0DBB, 0x07CC, 0, 6))

    def text(value: str, length_format: str = "<H") -> bytes:
        return struct.pack(length_format, len(value)) + b"\x01" + value.encode("utf-16-le")

    bodies = []
    for _, rows, extra in sheets:
        cells = b"".join(xls_record(0x0204, struct.pack("<HHH", row_index, col_index, 0) + text(value))
                         for row_index, row in enumerate(rows) for col_index, value in enumerate(row))
        dimensions = xls_record(0x0200, struct.pack("<IIHHH", 0, len(rows), 0, max(map(len, rows)), 0))
        bodies.append(begin(0x0010) + dimensions + cells + extra + xls_record(0x000A))

    head = begin(0x0005) + xls_record(0x0042, struct.pack("<H", 1200))
    position = len(head) + sum(4 + 8 + 2 * len(name) for name, _, _ in sheets) + len(globals_extra) + 4
    bound_sheets = b""
    for (name, _, _), body in zip(sheets, bodies, strict=True):
        bound_sheets += xls_record(0x0085, struct.pack("<IBB", position, 0, 0) + text(name, "<B"))
        position += len(body)
    return head + bound_sheets + globals_extra + xls_record(0x000A) + b"".join(bodies)


_OLE_END_OF_CHAIN, _OLE_FAT_SECTOR, _OLE_FREE, _OLE_NO_STREAM = 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFF, 0xFFFFFFFF


def ole_container(streams: dict[str, bytes]) -> bytes:
    """Minimal OLE2 (CFB v3, 512-byte sectors) container holding the streams. `convert` detects XLS from a `Workbook` / `Book` stream.

    As the spec requires, streams under 4,096 bytes go into the mini stream (64-byte mini sectors, mini FAT chain) and larger
    ones into regular sectors. Sector layout is [FAT][directory][mini FAT][mini stream][large streams]. Directory entries link
    the first stream as the child of Root Entry and the rest as right siblings.
    """
    sector = 512

    def pad(body: bytes, unit: int) -> bytes:
        return body + b"\x00" * (-len(body) % unit)

    # Mini stream and mini FAT chain
    mini_chunks: list[bytes] = []
    mini_fat: list[int] = []
    mini_starts: dict[str, int] = {}
    for name, body in streams.items():
        if len(body) < 4096:
            start = sum(len(chunk) for chunk in mini_chunks) // 64
            padded = pad(body, 64)
            mini_starts[name] = start
            mini_fat += [*range(start + 1, start + len(padded) // 64), _OLE_END_OF_CHAIN]
            mini_chunks.append(padded)
    mini_stream = b"".join(mini_chunks)

    # Regular sector layout and FAT chain
    big = {name: pad(body, sector) for name, body in streams.items() if len(body) >= 4096}
    directory_sectors = -(-(1 + len(streams)) * 128 // sector)
    mini_fat_sectors = -(-len(mini_fat) * 4 // sector)
    mini_stream_sectors = len(pad(mini_stream, sector)) // sector
    fat: list[int] = [_OLE_FAT_SECTOR]

    def chain(count: int) -> int:
        start = len(fat)
        fat.extend([*range(start + 1, start + count), _OLE_END_OF_CHAIN] if count else [])
        return start if count else _OLE_END_OF_CHAIN

    directory_start = chain(directory_sectors)
    mini_fat_start = chain(mini_fat_sectors)
    mini_stream_start = chain(mini_stream_sectors)
    big_starts = {name: chain(len(body) // sector) for name, body in big.items()}
    assert len(fat) <= sector // 4, "only sizes that fit in a single FAT sector are supported"
    fat_bytes = b"".join(struct.pack("<I", entry) for entry in fat)
    fat_bytes += struct.pack("<I", _OLE_FREE) * ((sector - len(fat_bytes)) // 4)

    # Directory
    def entry(name: str, kind: int, child: int, right: int, start: int, size: int) -> bytes:
        raw = name.encode("utf-16-le") + b"\x00\x00"
        return (raw.ljust(64, b"\x00") + struct.pack("<HBBIII", len(raw), kind, 1, _OLE_NO_STREAM, right, child)
                + bytes(36) + struct.pack("<II", start, size) + bytes(4))

    names = list(streams)
    entries = [entry("Root Entry", 5, 1 if names else _OLE_NO_STREAM, _OLE_NO_STREAM, mini_stream_start, len(mini_stream))]
    for index, name in enumerate(names):
        right = index + 2 if index + 1 < len(names) else _OLE_NO_STREAM
        start = big_starts[name] if name in big_starts else mini_starts[name]
        entries.append(entry(name, 2, _OLE_NO_STREAM, right, start, len(streams[name])))
    directory = pad(b"".join(entries), sector)

    # Header (512 bytes): signature, CLSID, minor version 0x3E, major version 3, byte order, sector size 2^9, mini sector 2^6,
    # FAT sector count, directory start, mini stream cutoff 4096, mini FAT start/count, DIFAT start/count, 109 DIFAT entries
    header = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(16)
              + struct.pack("<HHHHH6xIIIIIIIII", 0x3E, 3, 0xFFFE, 9, 6, 0, 1, directory_start, 0, 4096,
                            mini_fat_start, mini_fat_sectors, _OLE_END_OF_CHAIN, 0)
              + struct.pack("<I", 0) + struct.pack("<I", _OLE_FREE) * 108)
    mini_fat_bytes = pad(b"".join(struct.pack("<I", entry) for entry in mini_fat), sector)
    return header + fat_bytes + directory + mini_fat_bytes + pad(mini_stream, sector) + b"".join(big.values())


def ole_file(streams: dict[str, bytes], *, storages: tuple[str, ...] = (), shared: dict[str, str] | None = None,
             sizes: dict[str, int] | None = None, loops: tuple[str, ...] = ()) -> bytes:
    """OLE2 (CFB v4, 4,096-byte sectors) container holding `streams`, whose names may have storages (`BodyText/Section0`), as
    HWP files do (`storages` adds empty top-level storages). Unlike `ole_container` it holds streams of any size up to about 450 MB and any number of entries (siblings are
    a balanced tree, so olefile's recursive walk stays shallow).

    Streams under 4,096 bytes go into the mini stream, larger ones into regular sectors. For crafted containers: `shared` maps
    the name of an extra entry to the stream whose sector chain it points at (with that stream's size); `sizes` sets the size
    an entry declares (`Root Entry` the size of the mini stream); `loops` names regular streams (or `Root Entry`, the mini
    stream) whose first sector is chained to itself.
    """
    sector, per_sector = 4096, 1024
    shared, sizes = shared or {}, sizes or {}

    def pad(body: bytes, unit: int) -> bytes:
        return body + b"\x00" * (-len(body) % unit)

    # Directory tree: storage path → its children (names in order); every stream and shared entry is a leaf.
    children: dict[tuple[str, ...], list[str]] = {(): [*storages]} | {(name,): [] for name in storages}
    for path in [*streams, *shared]:
        parts = tuple(path.split("/"))
        for depth in range(1, len(parts) + 1):
            parent, key = parts[:depth - 1], parts[:depth]
            if key not in children and depth < len(parts):
                children[key] = []
                children[parent].append(parts[depth - 1])
            elif depth == len(parts):
                children[parent].append(parts[-1])

    mini_chunks: list[bytes] = []
    mini_fat: list[int] = []
    mini_starts: dict[str, int] = {}
    for name, body in streams.items():
        if len(body) < 4096:
            start = sum(len(chunk) for chunk in mini_chunks) // 64
            padded = pad(body, 64)
            if padded:
                mini_starts[name] = start
                mini_fat += [*range(start + 1, start + len(padded) // 64), _OLE_END_OF_CHAIN]
                mini_chunks.append(padded)
            else:
                mini_starts[name] = _OLE_END_OF_CHAIN
    mini_stream = b"".join(mini_chunks)
    big = {name: pad(body, sector) for name, body in streams.items() if len(body) >= 4096}

    entry_count = 1 + sum(len(names) for names in children.values())
    directory_sectors = -(-entry_count * 128 // sector)
    mini_fat_sectors = -(-len(mini_fat) * 4 // sector)
    mini_stream_sectors = len(pad(mini_stream, sector)) // sector
    data_sectors = directory_sectors + mini_fat_sectors + mini_stream_sectors + sum(len(body) // sector for body in big.values())
    fat_sectors = 1
    while fat_sectors * per_sector < data_sectors + fat_sectors:
        fat_sectors += 1
    assert fat_sectors <= 109, "only sizes whose FAT fits in the header's 109 entries are supported"
    fat: list[int] = [_OLE_FAT_SECTOR] * fat_sectors

    def chain(count: int) -> int:
        start = len(fat)
        fat.extend([*range(start + 1, start + count), _OLE_END_OF_CHAIN] if count else [])
        return start if count else _OLE_END_OF_CHAIN

    directory_start = chain(directory_sectors)
    mini_fat_start = chain(mini_fat_sectors)
    mini_stream_start = chain(mini_stream_sectors)
    starts = {name: chain(len(body) // sector) for name, body in big.items()} | mini_starts
    for name in loops:
        first = mini_stream_start if name == "Root Entry" else starts[name]
        fat[first] = first
    fat += [_OLE_FREE] * (fat_sectors * per_sector - len(fat))

    # Directory entries: the root, then each storage's children as a balanced tree of left / right siblings.
    entries: list[list] = [["Root Entry", 5, _OLE_NO_STREAM, _OLE_NO_STREAM, _OLE_NO_STREAM, mini_stream_start,
                            sizes.get("Root Entry", len(mini_stream))]]

    def add_children(path: tuple[str, ...], owner: int) -> None:
        ids = []
        for name in children[path]:
            full = "/".join((*path, name))
            ids.append(len(entries))
            if (*path, name) in children:
                entries.append([name, 1, _OLE_NO_STREAM, _OLE_NO_STREAM, _OLE_NO_STREAM, _OLE_END_OF_CHAIN, 0])
            else:
                source = shared.get(full, full)
                entries.append([name, 2, _OLE_NO_STREAM, _OLE_NO_STREAM, _OLE_NO_STREAM, starts[source],
                                sizes.get(full, len(streams[source]))])

        def link(low: int, high: int) -> int:
            if low >= high:
                return _OLE_NO_STREAM
            middle = (low + high) // 2
            entries[ids[middle]][2], entries[ids[middle]][3] = link(low, middle), link(middle + 1, high)
            return ids[middle]

        entries[owner][4] = link(0, len(ids))
        for sid, name in zip(ids, children[path], strict=True):
            if (*path, name) in children:
                add_children((*path, name), sid)

    add_children((), 0)
    directory = b"".join(
        (name.encode("utf-16-le") + b"\x00\x00").ljust(64, b"\x00")
        + struct.pack("<HBBIII", 2 * len(name) + 2, kind, 1, left, right, child) + bytes(36) + struct.pack("<IQ", start, size)
        for name, kind, left, right, child, start, size in entries)

    header = (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(16)
              + struct.pack("<HHHHH6xIIIIIIIII", 0x3E, 4, 0xFFFE, 12, 6, directory_sectors, fat_sectors, directory_start, 0, 4096,
                            mini_fat_start, mini_fat_sectors, _OLE_END_OF_CHAIN, 0)
              + struct.pack(f"<{fat_sectors}I", *range(fat_sectors)) + struct.pack("<I", _OLE_FREE) * (109 - fat_sectors))
    return b"".join([pad(header, sector), struct.pack(f"<{len(fat)}I", *fat), pad(directory, sector),
                     pad(struct.pack(f"<{len(mini_fat)}I", *mini_fat), sector), pad(mini_stream, sector), *big.values()])


def escher_record(record_type: int, payload: bytes = b"", *, version: int = 0, instance: int = 0) -> bytes:
    """One Office drawing (Escher) record. Container records have version 0xF."""
    return struct.pack("<HHI", version | (instance << 4), record_type, len(payload)) + payload


def escher_shape(spid: int, properties: tuple[tuple[int, int], ...] = (), *, flags: int = 0) -> bytes:
    """A shape of an Office drawing (OfficeArtSpContainer): its number, flags and (property, value) pairs."""
    options = escher_record(0xF00B, b"".join(struct.pack("<HI", *each) for each in properties), version=3, instance=len(properties))
    return escher_record(0xF004, escher_record(0xF00A, struct.pack("<II", spid, flags), version=2) + options, version=0xF)


def doc_picture(*blips: bytes, number: int = 7, kept_as: int = 0x64) -> bytes:
    """A picture in the line of a .doc as the Data stream keeps it: the PICF header, the shape that shows picture `number` of the
    document's store, and an entry of the store for each of `blips`. Kept as 8 it is the WMF `blips[0]` itself."""
    body = blips[0] if kept_as == 8 else (b"\x03a.b" if kept_as == 0x66 else b"") + escher_shape(1, ((0x4104, number),)) + b"".join(
        escher_record(0xF007, struct.pack("<BB16sHIIIBBBB", 6, 6, bytes(16), 0xFF, len(blip), 1, 0, 0, 0, 0, 0) + blip) for blip in blips)
    return struct.pack("<IHH", 68 + len(body), 68, kept_as) + bytes(60) + body


def doc_picture_at(cp: int, place: int, more: bytes = b"") -> tuple[int, int, bytes]:
    """The run of `doc_bytes(looks=...)` that makes the character at `cp` the picture at `place` of the Data stream."""
    return cp, cp + 1, struct.pack("<HBHI", 0x0855, 1, 0x6A03, place) + more


def xls_text_box(text: str, *, object_type: int = 6, unicode: bool = True) -> bytes:
    """Record group for one text box: MSODRAWING, OBJ, MSODRAWING, TXO, CONTINUE (text), CONTINUE (formatting).
    object_type 0x19 is a comment."""
    encoded = b"\x01" + text.encode("utf-16-le") if unicode else b"\x00" + text.encode("latin-1")
    return (xls_record(0x00EC, escher_record(0xF004, version=0xF)) + xls_object(object_type)
            + xls_record(0x00EC, escher_record(0xF00D))
            + xls_record(0x01B6, struct.pack("<HH6xHHI", 0x0212, 0, (len(encoded) - 1) // (2 if unicode else 1), 16, 0))
            + xls_record(0x003C, encoded) + xls_record(0x003C, bytes(16)))


def xls_object(object_type: int) -> bytes:
    """OBJ record (common object data ftCmo only). 6 text box, 8 picture, 0x19 comment."""
    return xls_record(0x005D, struct.pack("<HHHHH12x", 0x15, 0x12, object_type, 1, 0x6011) + bytes(4))


def xls_picture(blip_index: int) -> bytes:
    """One picture object: MSODRAWING carrying the picture index (pib) + OBJ."""
    options = escher_record(0xF00B, struct.pack("<HI", 0x4104, blip_index), version=3, instance=1)
    shape = escher_record(0xF00A, bytes(8), version=2)
    return xls_record(0x00EC, escher_record(0xF004, shape + options, version=0xF)) + xls_object(8)


def xls_png_blip(picture: bytes) -> bytes:
    """PNG picture record to put in the picture store."""
    return escher_record(0xF01E, bytes(16) + b"\xff" + picture, instance=0x6E0)


def xls_emf_blip(metafile: bytes) -> bytes:
    """EMF picture record to put in the picture store (deflate-compressed)."""
    packed = zlib.compress(metafile)
    return escher_record(0xF01A, bytes(16) + struct.pack("<I24xIBB", len(metafile), len(packed), 0, 0xFE) + packed, instance=0x3D4)


def xls_picture_store(*blips: bytes) -> bytes:
    """Workbook-global picture store (MSODRAWINGGROUP). `blips` are picture records made by `xls_png_blip` / `xls_emf_blip`."""
    entries = b""
    for blip in blips:
        header = struct.pack("<BB16sHIIIBBBB", 6, 6, bytes(16), 0xFF, len(blip), 1, 0, 0, 0, 0, 0)
        entries += escher_record(0xF007, header + blip, version=2, instance=6)
    store = escher_record(0xF001, entries, version=0xF, instance=len(blips))
    return xls_record(0x00EB, escher_record(0xF000, store, version=0xF))


# ---- Images ----------------------------------------------------------------------------------------------------

def png_bytes(width: int = 200, height: int = 120, *, seed: int = 0, image_format: str = "PNG",
              mode: str = "RGB") -> bytes:
    """Image whose pixels differ per seed (so that duplicate detection tells the images apart)."""
    image = Image.new(mode, (width, height), "white" if mode != "RGBA" else (255, 255, 255, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((5 + seed % 20, 5, width // 2 + seed, height - 5), fill=(30 + seed * 7 % 200, 90, 160))
    buffer = BytesIO()
    image.save(buffer, format=image_format)
    return buffer.getvalue()


def docx_with_images(*, logo_count: int = 0) -> bytes:
    document = Document()
    document.add_paragraph("차트 앞 문단입니다.")
    document.add_picture(BytesIO(png_bytes(seed=1)), width=DocxInches(2))
    docpr = document.inline_shapes[0]._inline.docPr
    docpr.set("descr", "분기별 매출 차트")
    paragraph = document.add_paragraph("아이콘 ")
    paragraph.add_run().add_picture(BytesIO(png_bytes(16, 16, seed=2)))
    for _ in range(logo_count):
        document.add_paragraph("페이지").add_run().add_picture(BytesIO(png_bytes(seed=9)), width=DocxInches(1))

    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "사진"
    table.cell(0, 1).paragraphs[0].add_run().add_picture(BytesIO(png_bytes(seed=3)), width=DocxInches(1))
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def docx_with_pictures_before_long_text(words: int, *, logo_count: int = 0) -> bytes:
    """A paragraph, a picture with alt text, a picture without, `logo_count` copies of one logo, then `words` words."""
    document = Document()
    document.add_paragraph("Intro paragraph.")
    document.add_picture(BytesIO(png_bytes(300, 200, seed=1)), width=DocxInches(2))
    document.inline_shapes[0]._inline.docPr.set("descr", "Quarterly revenue chart")
    document.add_picture(BytesIO(png_bytes(300, 200, seed=2)), width=DocxInches(2))
    for _ in range(logo_count):
        document.add_paragraph("Page").add_run().add_picture(BytesIO(png_bytes(seed=9)), width=DocxInches(1))
    document.add_paragraph("x " * words)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def pptx_with_image() -> bytes:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "구성도"
    slide.shapes.add_picture(BytesIO(png_bytes(seed=4)), Inches(1), Inches(2))
    buffer = BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def xlsx_with_image() -> bytes:
    from openpyxl.drawing.image import Image as SheetImage

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["항목", "값"])
    sheet.append(["a", 1])
    sheet.add_image(SheetImage(BytesIO(png_bytes(seed=5))), "D2")
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def hwpx_with_images() -> bytes:
    body = (
        '<hp:p><hp:run><hp:t>그림 앞 문단</hp:t></hp:run></hp:p>'
        '<hp:p><hp:run><hp:pic><hp:shapeComment>그림입니다. 원본 그림의 이름: a.png</hp:shapeComment>'
        '<hc:img xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" binaryItemIDRef="image1"/></hp:pic></hp:run></hp:p>'
        '<hp:p><hp:run><hp:tbl rowCnt="2" colCnt="2"><hp:tr>'
        + _hwpx_cell(0, 0, "도면")
        + '<hp:tc><hp:subList><hp:p><hp:run><hp:pic>'
        '<hc:img xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" binaryItemIDRef="image2"/></hp:pic>'
        '</hp:run></hp:p></hp:subList><hp:cellAddr colAddr="1" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc>'
        "</hp:tr><hp:tr>" + _hwpx_cell(1, 0, "축척") + _hwpx_cell(1, 1, "1:100") + "</hp:tr></hp:tbl></hp:run></hp:p>"
    )
    data = hwpx_bytes(body)
    source = zipfile.ZipFile(BytesIO(data))
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in source.namelist():
            content = source.read(name)
            if name == "Contents/content.hpf":
                content = content.replace(
                    b"</opf:manifest>",
                    b'<opf:item id="image1" href="BinData/image1.png"/><opf:item id="image2" href="BinData/image2.bmp"/>'
                    b"</opf:manifest>",
                )
            archive.writestr(name, content)
        archive.writestr("BinData/image1.png", png_bytes(seed=6))
        archive.writestr("BinData/image2.bmp", png_bytes(seed=7, image_format="BMP"))
    return buffer.getvalue()


def pdf_with_images() -> bytes:
    """Page 1: text + picture + small icon; page 2: a scanned image page with no text."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(UnicodeCIDFont("HYSMyeongJo-Medium"))
    width, height = A4
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setFont("HYSMyeongJo-Medium", 11)
    pdf.drawString(72, height - 100, "그림 위 문단입니다")
    pdf.drawImage(ImageReader(BytesIO(png_bytes(400, 240, seed=8))), 72, height - 380, width=200, height=120)
    pdf.drawImage(ImageReader(BytesIO(png_bytes(40, 40, seed=10))), 400, height - 110, width=12, height=12)
    pdf.drawString(72, height - 450, "그림 아래 문단입니다")
    pdf.showPage()
    pdf.drawImage(ImageReader(BytesIO(png_bytes(600, 800, seed=11))), 0, 0, width=width, height=height)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def pdf_of_glyphs(runs: list[tuple], *, producer: str | None = None, no_width: str = "",
                  around: tuple[bytes, bytes] = (b"", b""), clips: dict[int, tuple[float, float, float, float]] | None = None,
                  rotate: int = 0, vertical: bool = False) -> bytes:
    """A page of text in any script, drawn as the runs (x, y from the bottom of the page, size, glyphs, bold) in the order
    given. The glyphs of a run are drawn from left to right, each 0.58 of the size wide; a run is a text, one glyph for
    each character, or a list with the text of each glyph (a ligature is one glyph of several characters). The fonts
    are Identity-H fonts named 'Any' and 'Any-Bold' without a font program, whose ToUnicode says what each glyph is.

    A run with a sixth item is drawn inside a marked-content sequence that says its glyphs stand for that text
    (`/Span << /ActualText … >> BDC … EMC`). The glyphs in `no_width` move nothing (a mark set on a letter), `around` is
    written before and after the whole content (a marked-content sequence around it), and `producer` is the program the
    document says it was written by. The run whose number is in `clips` is drawn under a clipping path that is that
    box (x0, y0, x1, y1 from the bottom of the page: `q … re W n … Q`, as Hangul's PDF export draws a table cell); a run
    without glyphs draws the clip alone, an empty cell. `rotate` is the /Rotate of the page.

    With `vertical` the bold font is one that writes from top to bottom (Identity-V): x is the middle of the column and y
    about the top of its first character, each character is as wide and as high as the size."""
    import zlib

    def stream(body: bytes) -> bytes:
        packed = zlib.compress(body)
        return b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(packed) + packed + b"\nendstream"

    codes: dict[str, int] = {}
    content = b""
    for number, (x, y, size, glyphs, bold, *actual) in enumerate(runs):
        drawn = b"".join(b"%04X" % codes.setdefault(glyph, len(codes) + 1) for glyph in glyphs)
        show = b"BT /F%d %g Tf %g %g Td <%s> Tj ET\n" % (2 if bold else 1, size, x, y, drawn) if glyphs else b""
        if actual:
            show = b"/Span << /ActualText <FEFF%s> >> BDC\n%sEMC\n" % (actual[0].encode("utf-16-be").hex().upper().encode(), show)
        if clips and number in clips:
            x0, y0, x1, y1 = clips[number]
            show = b"q %g %g %g %g re W n\n%sQ\n" % (x0, y0, x1 - x0, y1 - y0, show)
        content += show
    content = around[0] + content + around[1]
    named = b" ".join(b"<%04X> <%s>" % (code, glyph.encode("utf-16-be").hex().upper().encode()) for glyph, code in codes.items())
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /T def "
            b"1 begincodespacerange <0000> <FFFF> endcodespacerange %d beginbfchar %s endbfchar "
            b"endcmap CMapName currentdict /CMap defineresource pop end end" % (len(codes), named))
    widths = b" ".join(b"%d [0]" % codes[glyph] for glyph in no_width if glyph in codes)

    def font(name: bytes, down: bool = False) -> bytes:
        return (b"<< /Type /Font /Subtype /Type0 /BaseFont /%s /Encoding /Identity-%s /ToUnicode 5 0 R "
                b"/DescendantFonts [<< /Type /Font /Subtype /CIDFontType2 /BaseFont /%s "
                b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /DW %d /W [%s] "
                b"/FontDescriptor << /Type /FontDescriptor /FontName /%s /Flags 4 /FontBBox [0 -200 1000 800] "
                b"/ItalicAngle 0 /Ascent 800 /Descent -200 /CapHeight 700 /StemV 80 >> >>] >>" % (
                    name, b"V" if down else b"H", name, 1000 if down else 580, widths, name))

    objects = {1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Rotate %d /Contents 4 0 R "
                  b"/Resources << /Font << /F1 6 0 R /F2 7 0 R >> >> >>" % rotate,
               4: stream(content), 5: stream(cmap), 6: font(b"Any"), 7: font(b"Any-Upright", down=True) if vertical else font(b"Any-Bold")}
    if producer is not None:
        objects[8] = b"<< /Producer (%s) >>" % producer.encode("ascii")
    data, offsets = b"%PDF-1.7\n", {}
    for number, body in objects.items():
        offsets[number] = len(data)
        data += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref, size = len(data), len(objects) + 1
    data += b"xref\n0 %d\n0000000000 65535 f \n" % size + b"".join(b"%010d 00000 n \n" % offsets[number] for number in range(1, size))
    trailer = b"/Size %d /Root 1 0 R" % size + (b" /Info 8 0 R" if producer is not None else b"")
    return data + b"trailer\n<< %s >>\nstartxref\n%d\n%%%%EOF\n" % (trailer, xref)


def pdf_with_font_runs(lines: list[str]) -> bytes:
    """PDF that draws the text of one baseline as separate runs per font (mimicking Cairo-style generators): for each line all
    Hangul/symbol runs are drawn first in the Korean font, and the digit runs afterwards in another font. Each run's x is
    computed to match its visible position."""
    import re

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(UnicodeCIDFont("HYSMyeongJo-Medium"))
    korean, latin, size = "HYSMyeongJo-Medium", "Helvetica", 11
    _, height = A4
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for number, line in enumerate(lines):
        x, runs = 72.0, []
        for run in re.findall(r"\d+|\D+", line):
            font = latin if run[0].isdigit() else korean
            runs.append((x, run, font))
            x += pdfmetrics.stringWidth(run, font, size)
        for font in (korean, latin):
            pdf.setFont(font, size)
            for x, run, run_font in runs:
                if run_font == font:
                    pdf.drawString(x, height - 100 - number * 16, run)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def pdf_scanned_in_strips(pages: list[list[str]], *, strips: int = 20, gap: float = 0.0, across: int = 1) -> bytes:
    """PDF whose scanner stored each page as horizontal strips: on every page `strips` distinct image strips cover the page from
    top to bottom (`gap` pt between strips), each cut into `across` pieces, with text-layer lines laid on top."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(UnicodeCIDFont("HYSMyeongJo-Medium"))
    width, height = A4
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for index, lines in enumerate(pages):
        strip_height = height / strips
        for strip in range(strips):
            for piece in range(across):
                picture = ImageReader(BytesIO(png_bytes(1240 // across, 88, seed=100 + (index * strips + strip) * across + piece)))
                pdf.drawImage(picture, piece * width / across, height - (strip + 1) * strip_height + gap / 2, width=width / across,
                              height=strip_height - gap)
        pdf.setFont("HYSMyeongJo-Medium", 10)
        for row, line in enumerate(lines):
            pdf.drawString(72, height - 100 - row * 18, line)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def pdf_two_column_story(make_story: Callable[[str], list], *, header: Callable[[str], list] | None = None) -> bytes:
    """Two-column A4 PDF flowed with reportlab platypus. `make_story(font name)` builds the list of flowables for the columns
    (the Korean CID font HYSMyeongJo-Medium is registered beforehand). With `header`, a page-wide single-column frame is placed
    at the top of the first page and its flowables are flowed first."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import BaseDocTemplate, Frame, FrameBreak, NextPageTemplate, PageTemplate

    font = "HYSMyeongJo-Medium"
    pdfmetrics.registerFont(UnicodeCIDFont(font))
    width, height = A4
    column = (width - 120) / 2
    two = PageTemplate("two", [Frame(50, 50, column, height - 100), Frame(70 + column, 50, column, height - 100)])
    buffer = BytesIO()
    document = BaseDocTemplate(buffer, pagesize=A4)
    story = make_story(font)
    if header is None:
        document.addPageTemplates([two])
    else:
        top = PageTemplate("top", [Frame(50, height - 170, width - 100, 120), Frame(50, 50, column, height - 220),
                                   Frame(70 + column, 50, column, height - 220)])
        document.addPageTemplates([top, two])
        story = [*header(font), FrameBreak(), NextPageTemplate("two"), *story]
    document.build(story)
    return buffer.getvalue()


def raw_biff_xls(rows: list[list[str | float]], *, encoding: str = "cp949", codepage: int | None = None,
                 bof: tuple[int, int, int] = (0x0809, 0x0000, 0x0010)) -> bytes:
    """BIFF worksheet stream not wrapped in OLE (PHP xlsBOF-style "Excel download"). `bof` is (BOF record type, version,
    substream type).

    Text cells are 8-bit LABEL (0x0204, bytes in `encoding`), numeric cells are NUMBER (0x0203). Passing `codepage` writes a
    CODEPAGE record (such files usually do not have one).
    """
    record_id, version, kind = bof
    size = {0x0009: 4, 0x0209: 6, 0x0409: 6}.get(record_id, 8)  # BOF length for BIFF2, BIFF3, BIFF4, BIFF5 and later
    stream = xls_record(record_id, struct.pack("<HH", version, kind).ljust(size, b"\x00"))
    if codepage is not None:
        stream += xls_record(0x0042, struct.pack("<H", codepage))
    for row_index, row in enumerate(rows):
        for col_index, value in enumerate(row):
            if isinstance(value, str):
                raw = value.encode(encoding)
                stream += xls_record(0x0204, struct.pack("<HHHH", row_index, col_index, 0, len(raw)) + raw)
            else:
                stream += xls_record(0x0203, struct.pack("<HHHd", row_index, col_index, 0, value))
    return stream + xls_record(0x000A)


def hwpx_with_picture(section_body: str, *, header_extra: str = "") -> bytes:
    """HWPX with one picture (manifest id `image1`) in BinData. The hc:img in `section_body` refers to that id.
    `header_extra` is inserted at the end of hh:refList in header.xml (paragraph numbering / paragraph shape definitions)."""
    edit = {"Contents/content.hpf": lambda xml: xml.replace(
        "</opf:manifest>", '<opf:item id="image1" href="BinData/image1.png"/></opf:manifest>')}
    if header_extra:
        edit["Contents/header.xml"] = lambda xml: xml.replace("</hh:refList>", header_extra + "</hh:refList>")
    return zip_with(hwpx_bytes(section_body), edit=edit, add={"BinData/image1.png": png_bytes(seed=11)})


def _doc_item_sprms(item: tuple[int | None, int | None] | None) -> bytes:
    """sprmPIlvl and sprmPIlfo of a paragraph or a paragraph style that is an item of a list (`doc_bytes`)."""
    import struct

    if item is None:
        return b""
    ilfo, ilvl = item
    return (struct.pack("<HB", 0x260A, ilvl) if ilvl is not None else b"") + (struct.pack("<Hh", 0x460B, ilfo) if ilfo is not None else b"")


def doc_bytes(paragraphs: list[tuple[str, int, str]], *, styles: tuple[int, ...] = (0, 1, 2),  # noqa: C901
              footnotes: tuple[str, ...] = (), word6: bool = False, utf16: bool = False, huge_rows: bool = False,
              lid: int = 0x0409, encoding: str = "cp1252", looks: tuple[tuple[int, int, bytes], ...] = (),
              style_looks: dict[int, tuple[int, int, bytes, int]] | None = None, footnote_istd: int | None = None,
              boxes: tuple[tuple[str, int], ...] = (), items: dict[int, tuple[int | None, int | None]] | None = None,
              list_definitions: tuple[tuple[tuple, ...], ...] = (), lists: tuple[tuple, ...] | None = None,
              style_items: dict[int, tuple[int | None, int | None]] | None = None,
              row_cells: dict[int, tuple] | None = None, fonts: tuple[str, ...] = (),
              note_marks: dict[int, str] | None = None, data_stream: bytes = b"",
              anchored: tuple[tuple[int, bytes], ...] = (), blips: tuple[bytes, ...] = (),
              box_shapes: tuple[int, ...] = ()) -> bytes:
    """A Word 97-2003 document ([MS-DOC]) built in memory: each (text, istd, kind) is one paragraph of the main text in
    the style `istd` (the style of built-in identifier `styles[istd]`: 1 to 9 are the headings), ended by a paragraph
    mark, or for `kind` "cell" by a cell mark, or for "row" by the mark of a row (an empty paragraph with the TTP sprm).
    For "section" the paragraph is the last of its section: it ends with a section mark (0x0C), which the table of
    sections (PlcfSed) names; a 0x0C typed into a text is a page break, which that table does not name.
    A kind that ends in a digit is of a table inside a cell, as deep as the digit says ("in2", "cell2", "row2"): its
    marks are paragraph marks with the sprms that say what they are.
    `\\x02` in a text is the reference of the next of `footnotes`. With `word6` a Word 6.0 / 95 file of the text only (in
    `encoding`, with the language `lid`); with `utf16` the text is one UTF-16 piece; with `huge_rows` the TTP sprm of each
    row mark is in the Data stream, where sprmPHugePapx points, as Word writes the marks of wide tables.
    Each of `looks` is (first character, the one after the last, character sprms) of a run of the text, the notes after
    the main text; `style_looks` gives the style `istd` its (kind: 1 paragraph, 2 character; the style it is based on,
    0x0FFF for none; character sprms; built-in identifier); with `footnote_istd` the paragraphs of the notes have that
    style; each of `boxes` is the (text, istd) of a text box of one paragraph, after the notes.
    Lists: each of `list_definitions` is the levels of a definition (one level or nine), a level (number format nfc,
    number text with %1 to %9, start[, flags of the LVLF[, the level it restarts after[, the sprms of its paragraph[, of its number]]]]); its lsid is its place from
    1. Each of `lists` is an LFO, (lsid, ((level, start or None[, a level that replaces it]), ...)) — one for each
    definition when None. `items` gives the paragraph at an index its (ilfo from 1, ilvl), None for a sprm not written,
    and `style_items` the same to the paragraph style `istd`.
    `row_cells` gives the row mark at a paragraph index its sprmTDefTable: (the edges of its cells, one more than the
    cells[, how each cell is merged — the first two bytes of its TC80, fewer than the cells for a row that holds fewer
    [, sprms written after it[, sprms of the page when the row is written in the Data stream (`huge_rows`)]]]).
    `fonts` are the names of the font table (SttbfFfn), which a sprmCSymbol of `looks` names by its place.
    `note_marks` gives the footnote at an index a mark of its own (`*`), typed in the text and before the note in
    place of the automatic number.
    `data_stream` opens the Data stream (pictures in the line: `doc_picture`, named by a sprmCPicLocation of `looks`).
    Each of `anchored` is (the number of a shape, the records of its drawing: `escher_shape`) of the next `\\x08` of the main
    text; `blips` are the pictures of the document's store, whose records stand at the end of the WordDocument stream.
    `box_shapes` are the numbers of the shapes the `boxes` are in (PlcftxbxTxt)."""
    import struct

    main = ""
    section_starts = [0]
    for text, _, kind in paragraphs:
        main += text + ("\x07" if kind in ("cell", "row") else "\x0c" if kind == "section" else "\r")
        if kind == "section":
            section_starts.append(len(main))
    note_marks = note_marks or {}
    if note_marks:
        first, *rest = main.split("\x02")
        main, mark_at = first, []
        for index, piece in enumerate(rest):
            mark_at.append(len(main))
            main += note_marks.get(index, "\x02") + piece
    else:
        mark_at = [index for index, char in enumerate(main) if char == "\x02"]
    notes = "".join(note_marks.get(index, "\x02") + " " + note + "\r" for index, note in enumerate(footnotes))
    boxed = "".join(box + "\r" for box, _ in boxes)
    text = main + notes + boxed
    raw = text.encode("utf-16-le" if utf16 else encoding)
    text_at = 0x400
    if word6:
        fib = bytearray(0x400)
        struct.pack_into("<HHHH", fib, 0, 0xA5DC, 0x65, 0, lid)
        struct.pack_into("<II", fib, 0x18, text_at, text_at + len(raw))
        struct.pack_into("<i", fib, 0x34, len(main.encode(encoding)))  # a CP of Word 6 is a byte (fcMin + CP)
        return ole_container({"WordDocument": bytes(fib) + raw})
    word = bytearray(text_at) + raw
    # FKP pages of the paragraph runs, after the text, on 512-byte boundaries
    word += bytes(-len(word) % 512)
    runs, at = [], text_at
    data = bytearray(data_stream)
    for paragraph_text, istd, kind in paragraphs:
        size = (len(paragraph_text.encode("utf-16-le")) + 2) if utf16 else len(paragraph_text) + 1
        grpprl = _doc_item_sprms((items or {}).get(len(runs)))
        deep = int(kind[-1]) if kind[-1].isdigit() else 0  # ("cell2": the end of a cell of a table inside a cell)
        kind = kind.rstrip("0123456789")
        if kind in ("cell", "row", "in"):
            grpprl += struct.pack("<HB", 0x2416, 1)
        if deep:
            grpprl += struct.pack("<Hi", 0x6649, deep)
            grpprl += struct.pack("<HB", 0x244B, 1) if kind in ("cell", "row") else b""
        defined = on_page = b""
        if kind == "row" and deep:
            grpprl += struct.pack("<HB", 0x244C, 1)
            if row_cells and len(runs) in row_cells:
                edges, *more = row_cells[len(runs)]
                content = bytes([len(edges) - 1]) + struct.pack(f"<{len(edges)}h", *edges)
                content += b"".join(struct.pack("<H", merge) + bytes(18) for merge in (more[0] if more else ()))
                grpprl += struct.pack("<HH", 0xD608, len(content) + 1) + content
            if huge_rows:  # (what the mark says of itself in the Data stream, as the mark of a row of the outer table)
                grpprl, huge = struct.pack("<HI", 0x6646, len(data)), grpprl
                data += struct.pack("<H", len(huge)) + huge
            kind = "inner row"
        if kind == "row" and row_cells and len(runs) in row_cells:
            edges, *more = row_cells[len(runs)]
            content = bytes([len(edges) - 1]) + struct.pack(f"<{len(edges)}h", *edges)
            content += b"".join(struct.pack("<H", merge) + bytes(18) for merge in (more[0] if more else (0,) * (len(edges) - 1)))
            defined = struct.pack("<HH", 0xD608, len(content) + 1) + content + (more[1] if len(more) > 1 else b"")
            on_page = more[2] if len(more) > 2 else b""
        if kind == "row" and huge_rows:
            huge = struct.pack("<HB", 0x2416, 1) + struct.pack("<HB", 0x2417, 1) + defined
            grpprl = on_page + struct.pack("<HI", 0x6646, len(data))
            data += struct.pack("<H", len(huge)) + huge
        elif kind == "row":
            grpprl += struct.pack("<HB", 0x2417, 1) + defined
        runs.append((at, at + size, struct.pack("<H", istd) + grpprl))
        at += size
    if footnote_istd is not None:
        for index, note in enumerate(footnotes):
            size = (len(note) + 2 + len(note_marks.get(index, "\x02"))) * (2 if utf16 else 1)
            runs.append((at, at + size, struct.pack("<H", footnote_istd)))
            at += size
    elif boxes:
        at += len(notes) * (2 if utf16 else 1)
    for box, istd in boxes:
        size = (len(box) + 1) * (2 if utf16 else 1)
        runs.append((at, at + size, struct.pack("<H", istd)))
        at += size
    pages, plc_fcs = [], []
    chunks: list[list] = []
    room = 0
    for run in runs:
        # a page holds twenty runs at most, and fewer when their properties are long (the rows that define their cells)
        record = 2 + len(run[2]) + len(run[2]) % 2 + 1
        if not chunks or len(chunks[-1]) == 20 or room < record + 17:
            chunks.append([])
            room = 511 - 4
        chunks[-1].append(run)
        room -= record + 17
    for chunk in chunks:
        page = bytearray(512)
        crun = len(chunk)
        struct.pack_into(f"<{crun + 1}I", page, 0, *[run[0] for run in chunk], chunk[-1][1])
        end = 511
        for index, (_, _, papx) in enumerate(chunk):
            body = papx + bytes(len(papx) % 2)
            record = bytes([0, len(body) // 2]) + body
            end -= len(record)
            end -= end % 2
            page[end:end + len(record)] = record
            page[(crun + 1) * 4 + index * 13] = end // 2
        page[511] = crun
        plc_fcs.append((chunk[0][0], chunk[-1][1], len(word) // 512 + len(pages)))
        pages.append(bytes(page))
    word += b"".join(pages)
    # one FKP page of the character runs: the stretches between the runs given hold no properties
    character_page = None
    if looks:
        width = 2 if utf16 else 1
        edges = sorted({text_at, *(text_at + cp * width for first, last, _ in looks for cp in (first, last))})
        sprms_at = {text_at + first * width: grpprl for first, _, grpprl in looks}
        page = bytearray(512)
        crun = len(edges) - 1
        struct.pack_into(f"<{crun + 1}I", page, 0, *edges)
        end = 511
        for index, edge in enumerate(edges[:-1]):
            grpprl = sprms_at.get(edge)
            if grpprl is None:
                continue
            record = bytes([len(grpprl)]) + grpprl
            end -= len(record)
            end -= end % 2
            assert end > (crun + 1) * 4 + crun
            page[end:end + len(record)] = record
            page[(crun + 1) * 4 + index] = end // 2
        page[511] = crun
        character_page = (edges[0], edges[-1], len(word) // 512)
        word += bytes(page)
    # the table stream: the piece table, the styles, the bin table of the paragraph runs, the footnote PLCs
    table = bytearray()
    places: dict[int, tuple[int, int]] = {}

    def add(index: int, blob: bytes) -> None:
        places[index] = (len(table), len(blob))
        table.extend(blob)

    add(33, b"\x02" + struct.pack("<I", 12 + 4) + struct.pack("<II", 0, len(raw) // 2 if utf16 else len(text))
        + struct.pack("<HIH", 0, text_at if utf16 else (text_at * 2) | 0x40000000, 0))
    if box_shapes:
        edges = [sum(len(box) + 1 for box, _ in boxes[:index]) for index in range(len(boxes) + 1)]
        add(56, struct.pack(f"<{len(edges)}I", *edges) + b"".join(bytes(14) + struct.pack("<II", shape, 0) for shape in box_shapes))
    if anchored:
        at_cps = [index for index, char in enumerate(main) if char == "\x08"]
        add(40, struct.pack(f"<{len(at_cps) + 1}I", *at_cps, len(main))
            + b"".join(struct.pack("<I", number) + bytes(22) for number, _ in anchored))
        entries = b""
        for blip in blips:
            entries += escher_record(0xF007, struct.pack("<BB16sHIIIBBBB", 6, 6, bytes(16), 0xFF, len(blip), 1, len(word), 0, 0, 0, 0))
            word += blip
        drawing = escher_record(0xF003, escher_shape(0x400, flags=5) + b"".join(shape for _, shape in anchored), version=0xF)
        add(50, escher_record(0xF000, escher_record(0xF001, entries, version=0xF), version=0xF)
            + b"\x00" + escher_record(0xF002, drawing, version=0xF))
    stsh = struct.pack("<H", 18) + struct.pack("<HH", len(styles), 10) + bytes(14)
    for istd, sti in enumerate(styles):
        std = struct.pack("<H", sti) + bytes(8) + struct.pack("<H", 0) + b"\x00\x00"
        if (style_looks and istd in style_looks) or (style_items and istd in style_items):
            kind, based_on, grpprl, sti = (style_looks or {}).get(istd, (1, 0x0FFF, b"", sti))
            upxs = [struct.pack("<H", istd) + _doc_item_sprms((style_items or {}).get(istd)), grpprl] if kind == 1 else [grpprl]
            std = struct.pack("<HHHHH", sti, kind | based_on << 4, len(upxs), 0, 0) + struct.pack("<H", 0) + b"\x00\x00"
            for upx in upxs:
                std += bytes(len(std) % 2) + struct.pack("<H", len(upx)) + upx
        stsh += struct.pack("<H", len(std)) + std
    add(1, stsh)
    if len(section_starts) > 1:  # PlcfSed: where each section starts, the end of the text, and a Sed (12 bytes) for each
        add(6, struct.pack(f"<{len(section_starts) + 1}I", *section_starts, len(main)) + bytes(12 * len(section_starts)))
    if character_page is not None:
        add(12, struct.pack("<III", character_page[0], character_page[1], character_page[2]))
    if fonts:
        named = [bytes(39) + (name + "\x00").encode("utf-16-le") for name in fonts]
        add(15, struct.pack("<HH", len(fonts), 0) + b"".join(bytes([len(ffn)]) + ffn for ffn in named))
    if list_definitions:
        def level(nfc: int, written: str, start: int = 1, flags: int = 0, restart: int = 0, papx: bytes = b"",
                  chpx: bytes = b"") -> bytes:
            for place in range(9, 0, -1):
                written = written.replace(f"%{place}", chr(place - 1))
            return (struct.pack("<iBB", start, nfc, flags) + bytes(18) + bytes([len(chpx), len(papx), restart, 0])
                    + papx + chpx + struct.pack("<H", len(written)) + written.encode("utf-16-le"))

        plf = struct.pack("<H", len(list_definitions))
        for lsid, levels in enumerate(list_definitions, 1):
            plf += struct.pack("<ii", lsid, 0) + bytes(18) + bytes([len(levels) == 1, 0])
        plf_size = len(plf)
        plf += b"".join(level(*one) for levels in list_definitions for one in levels)
        add(73, plf)
        places[73] = (places[73][0], plf_size)  # the levels stand after what the length of the table counts
        if lists is None:
            lists = tuple((lsid, ()) for lsid in range(1, len(list_definitions) + 1))
        lfo = struct.pack("<I", len(lists))
        for lsid, replaced in lists:
            lfo += struct.pack("<iII", lsid, 0, 0) + bytes([len(replaced), 0, 0, 0])
        lfo_size = len(lfo)
        for _, replaced in lists:
            lfo += struct.pack("<I", 0xFFFFFFFF)
            for ilvl, start, *whole in replaced:
                lfo += struct.pack("<iI", start or 0, ilvl | (0x10 if start is not None else 0) | (0x20 if whole else 0))
                lfo += level(*whole[0]) if whole else b""
        add(74, lfo)
        places[74] = (places[74][0], lfo_size)
    add(13, struct.pack(f"<{len(plc_fcs) + 1}I", *[fc for fc, _, _ in plc_fcs], plc_fcs[-1][1])
        + struct.pack(f"<{len(plc_fcs)}I", *[pn for _, _, pn in plc_fcs]))
    def units(value: str) -> int:
        return len(value.encode("utf-16-le")) // 2 if utf16 else len(value)

    if footnotes:
        refs = [units(main[:index]) for index in mark_at]
        add(2, struct.pack(f"<{len(refs) + 1}I", *refs, units(main))
            + struct.pack(f"<{len(refs)}H", *(0 if index in note_marks else index + 1 for index in range(len(refs)))))
        starts, at = [], 0
        for index, note in enumerate(footnotes):
            starts.append(at)
            at += len(note) + 2 + len(note_marks.get(index, "\x02"))
        add(3, struct.pack(f"<{len(starts) + 2}I", *starts, at, at + 1))
    fib = bytearray(text_at)
    struct.pack_into("<HHHHHH", fib, 0, 0xA5EC, 0xC1, 0, 0x0409, 0, 0x0200)
    at = 32
    struct.pack_into("<H", fib, at, 14)
    at += 2 + 28
    struct.pack_into("<H", fib, at, 22)
    lw = at + 2
    main_units = len(main.encode("utf-16-le")) // 2 if utf16 else len(main)
    struct.pack_into("<ii", fib, lw + 12, main_units, len(notes))
    struct.pack_into("<i", fib, lw + 36, len(boxed))
    at = lw + 88
    struct.pack_into("<H", fib, at, 93)
    blob = at + 2
    for index, (offset, length) in places.items():
        struct.pack_into("<II", fib, blob + index * 8, offset, length)
    word[:text_at] = fib
    streams = {"WordDocument": bytes(word), "1Table": bytes(table)}
    if data:
        streams["Data"] = bytes(data)
    return (ole_container if sum(map(len, streams.values())) < 50_000 else ole_file)(streams)


def ppt_bytes(slides: list[tuple[str | None, list[tuple[int, str]], str | None]], *, outline: bool = False,  # noqa: C901
              listed: list[int] | None = None, edit_loop: bool = False, streams: bool = False, numbered: bool = False,
              hidden: frozenset[int] = frozenset(), edits: int = 1, references: int = 1,
              objects: dict[int, tuple[bytes, str, bool]] | None = None,
              tables: dict[int, list[tuple]] | None = None, table_flag: int = 1,
              table_properties: bytes | None = None, table_first_text: str | None = None, notes_table: list[tuple] | None = None,
              fonts: list[str] | None = None, styles: dict[str, list[tuple[int, int | None, int | None]] | bytes] | None = None,
              store: list[bytes | None] | None = None, pictures: dict[int, list[tuple]] | None = None,
              object_picture: int = 0, pictures_first: bool = False, notes_picture: int = 0):
    """A PowerPoint 97-2003 presentation ([MS-PPT]) built in memory: each (title, [(text type, text)], notes) is a slide
    whose text boxes hold its title (text type 0) and its texts, with a notes page holding `notes`. With `outline` the
    slide texts are kept in the document's list of slides and the text boxes refer to them (OutlineTextRefAtom). `listed`
    gives the slides of the list by their index (a damaged list that names one slide again and again); with `edit_loop`
    the last edit names itself as the edit before it. With `streams` the two streams are returned as they are, for a
    presentation too large for `ole_container`. A text None is an empty placeholder (a TextHeaderAtom with no text after
    it). `numbered` adds to each slide and notes page a slide-number box (`*` beside a SlideNumberMCAtom); `hidden` names
    the slides (by index) hidden in the show; `edits` chains that many edits that all name the one persist directory;
    `references` gives each text box that many OutlineTextRefAtoms to its entry. `objects` puts on a slide (by index) an
    embedded OLE object: (its compound file, its ProgID, whether its storage is compressed). `tables` puts on a slide (by
    index) a table as PowerPoint keeps one: a group of shapes whose first says it is a table (`table_flag`, bit 0 of
    property 0x039F), then a shape for each (left, top, right, bottom, text) from the last cell to the first, with its
    place in the group and its text box; a text None is a shape without a text box (a border line), a place None a shape
    without one, an int text a reference to that entry of the list of slides, and a bytes entry is put in the group as
    it is (a group inside it). `table_properties` replaces the record of the properties of the first shape (a damaged
    one), `table_first_text` gives that shape a text box, and `notes_table` puts a table on each notes page. `fonts` are
    the names of the document's fonts, by index; `styles` gives a text (by what it reads) the record of how it is written
    (StyleTextPropAtom): one paragraph, then a run of characters for each (count, index of the font, index of the font
    of its symbols[, look: 1 bold, 2 italic, 4 raised, 8 lowered]), the mark of the end of the text counted in the last;
    bytes are the record as it is. `store` holds the records of the document's pictures (`xls_png_blip`, `xls_emf_blip`; None is an
    entry without one), kept in the stream "Pictures"; `pictures` puts on a slide (by index) a shape for each (number in the
    store from 1, flags of the shape[, its properties instead of the number]) after its texts ( after its properties the
    shape may hold more of them, in their second record), and `object_picture` is the number the shape of an object shows;
    with `pictures_first` the shapes of the pictures come first, and `notes_picture` is one on every notes page."""
    import struct

    def shape_options(number: int, flags: int = 0, properties: tuple[tuple[int, int], ...] = (),
                      more: tuple[tuple[int, int], ...] = ()) -> bytes:
        properties = properties or ((0x007F, 0), (0x4104, number))
        return (record(0xF00A, struct.pack("<II", 1024, flags))
                + record(0xF00B, b"".join(struct.pack("<HI", *each) for each in properties), instance=len(properties))
                + (record(0xF122, b"".join(struct.pack("<HI", *each) for each in more), instance=len(more)) if more else b""))

    def style(text: str) -> bytes:
        runs = (styles or {}).get(text)
        if runs is None:
            return b""
        if isinstance(runs, bytes):
            return record(0x0FA1, runs)
        body = struct.pack("<IHI", len(text) + 1, 0, 0)
        for count, font, symbol, *look in runs:
            look = look[0] if look else 0  # 1 bold, 2 italic, 4 raised, 8 lowered
            body += struct.pack("<II", count, 0x10000 * (font is not None) | 0x800000 * (symbol is not None) | 0x20003
                                | 0x80000 * bool(look & 12))
            body += struct.pack("<H", look & 3) + b"".join(struct.pack("<H", ref) for ref in (font, symbol) if ref is not None)
            body += struct.pack("<H", 18)  # the size
            body += struct.pack("<h", 30 if look & 4 else -25) if look & 12 else b""
        return record(0x0FA1, body)

    def record(record_type: int, body: bytes, *, instance: int = 0, container: bool = False) -> bytes:
        return struct.pack("<HHI", (0xF if container else 0) | instance << 4, record_type, len(body)) + body

    def text_box(kind: int, text: str | None, reference: int | None = None) -> bytes:
        inner = record(0x0F9F, struct.pack("<I", kind))
        if reference is not None:
            inner += record(0x0F9E, struct.pack("<I", reference)) * references
        elif text is not None:
            inner += record(0x0FA0, text.encode("utf-16-le")) + style(text)
        return record(0xF00D, inner, container=True)

    number_box = record(0xF00D, record(0x0F9F, struct.pack("<I", 4)) + record(0x0FA0, "*".encode("utf-16-le"))
                        + record(0x0FD8, struct.pack("<I", 0)), container=True) if numbered else b""

    stream = bytearray()
    offsets: dict[int, int] = {}
    persist = 2  # 1 is the document
    slide_ids, notes_ids = [], []
    for index, (title, texts, notes) in enumerate(slides):
        all_texts = ([(0, title)] if title is not None else []) + texts
        notes_slide_id = 0x100 + index if notes else 0
        boxes = b"".join(text_box(kind, text, number if outline else None) for number, (kind, text) in enumerate(all_texts))
        atom = record(0x03EF, struct.pack("<IIIIIHH", 0, 0, 0, 0x80000000, notes_slide_id, 0, 0))
        info = record(0x03F9, struct.pack("<IIBBHI", 0, 0, 0, 0, 0x04, 0)) if index in hidden else b""
        shape = b""
        if objects and index in objects:  # a shape whose client data names the object (ExObjRefAtom)
            shape = record(0xF004, (shape_options(object_picture) if object_picture else b"") + record(0xF011, record(0x0BC1, struct.pack("<I", 100 + index)), container=True),
                           container=True)
        def table_group(cells: list[tuple]) -> bytes:
            properties = (record(0xF122, struct.pack("<HI", 0x039F, table_flag), instance=1)
                          if table_properties is None else table_properties)
            group = record(0xF004, record(0xF009, struct.pack("<iiii", 0, 0, 5000, 3000)) + properties
                           + (text_box(4, table_first_text) if table_first_text is not None else b""), container=True)
            for cell in reversed(cells):
                if isinstance(cell, bytes):
                    group += cell
                    continue
                *place, text = cell
                box = b"" if text is None else text_box(4, None, text) if isinstance(text, int) else text_box(4, text)
                anchor = record(0xF00F, struct.pack("<iiii", *place)) if place[0] is not None else b""
                group += record(0xF004, anchor + box, container=True)
            return record(0xF003, group, container=True)

        if tables and index in tables:
            shape += table_group(tables[index])
        for number, flags, *properties in (pictures or {}).get(index, []):
            one = record(0xF004, shape_options(number, flags, *properties), container=True)
            shape = one + shape if pictures_first else shape + one
        offsets[persist] = len(stream)
        stream += record(0x03EE, atom + info + boxes + shape + number_box, container=True)
        slide_ids.append((persist, all_texts))
        persist += 1
        if notes:
            offsets[persist] = len(stream)
            stream += record(0x03F0, text_box(2, notes) + (table_group(notes_table) if notes_table else b"") + number_box
                             + (record(0xF004, shape_options(notes_picture), container=True) if notes_picture else b""),
                             container=True)
            notes_ids.append((persist, notes_slide_id))
            persist += 1
    slide_list = b""
    for number in (range(len(slide_ids)) if listed is None else listed):
        persist_id, all_texts = slide_ids[number]
        slide_list += record(0x03F3, struct.pack("<IIIII", persist_id, 0, len(all_texts), 0x100 + number, 0))
        if outline:
            for kind, text in all_texts:
                slide_list += record(0x0F9F, struct.pack("<I", kind))
                slide_list += record(0x0FA0, text.encode("utf-16-le")) + style(text) if text is not None else b""
    notes_list = b"".join(record(0x03F3, struct.pack("<IIIII", persist_id, 0, 0, slide_id, 0)) for persist_id, slide_id in notes_ids)
    document = record(0x0FF0, slide_list, instance=0, container=True)
    if fonts:  # the environment of the document holds the collection of its fonts
        entities = b"".join(record(0x0FB7, name.encode("utf-16-le").ljust(64, b"\x00") + bytes(4), instance=index)
                            for index, name in enumerate(fonts))
        document = record(0x03F2, record(0x07D5, entities, container=True), container=True) + document
    held = b""
    if store is not None:
        entries = b""
        for picture in store:
            place = len(held) if picture is not None else 0xFFFFFFFF
            entries += record(0xF007, struct.pack("<BB16sHIIIBBBB", 6, 6, bytes(16), 0xFF, len(picture or b""), 1, place, 0, 0, 0, 0))
            held += picture or b""
        document += record(0x040B, record(0xF000, record(0xF001, entries, container=True), container=True), container=True)
    embeds = b""
    stored: dict[bytes, int] = {}  # objects of the same bytes share one storage
    for index, (container_bytes, prog_id, compressed) in sorted((objects or {}).items()):
        import zlib

        if container_bytes not in stored:
            body = struct.pack("<I", len(container_bytes)) + zlib.compress(container_bytes) if compressed else container_bytes
            offsets[persist] = len(stream)
            stream += record(0x1011, body, instance=1 if compressed else 0)
            stored[container_bytes] = persist
            persist += 1
        atom = record(0x0FC3, struct.pack("<IIIIII", 0, 0, 100 + index, 0, stored[container_bytes], 0))
        embeds += record(0x0FCC, atom + record(0x0FBA, prog_id.encode("utf-16-le"), instance=2), container=True)
    if embeds:
        document += record(0x0409, embeds, container=True)
    if notes_list:
        document += record(0x0FF0, notes_list, instance=2, container=True)
    offsets[1] = len(stream)
    stream += record(0x03E8, document, container=True)
    directory = b""
    for persist_id in sorted(offsets):
        directory += struct.pack("<II", persist_id | 1 << 20, offsets[persist_id])
    directory_at = len(stream)
    stream += record(0x1772, directory)
    previous = 0
    for _ in range(edits):
        edit_at = len(stream)
        stream += record(0x0FF5, struct.pack("<IHBBIIII", 0, 0, 0, 3, edit_at if edit_loop else previous, directory_at, 1,
                                             persist))
        previous = edit_at
    current = record(0x0FF6, struct.pack("<III", 0x14, 0xE391C05F, edit_at) + bytes(8))
    if streams:
        return bytes(stream), current
    return ole_container({"PowerPoint Document": bytes(stream), "Current User": current, **({"Pictures": held} if held else {})})


# MTEF ("Equation Native" of Equation Editor 3.0 and MathType), built record by record. Versions 2 and 3 put the record
# type and its options in one byte; version 5 gives each a byte.
def mtef_char(char: str, typeface: int = 3, *, embellishments: tuple[int, ...] = (), version: int = 3) -> bytes:
    """A CHAR record: `typeface` as MTEF numbers it (3 variable, 6 symbol, 1 text, 2 function …)."""
    import struct

    if version == 5:
        body = bytes((2, 0x01 if embellishments else 0, typeface + 128)) + struct.pack("<H", ord(char))
        return body + b"".join(bytes((6, 0, kind)) for kind in embellishments) + (b"\x00" if embellishments else b"")
    head = bytes((0x22 if embellishments else 0x02, typeface + 128))
    if version == 2:
        value = char.encode("latin-1")
    else:
        value = struct.pack("<H", ord(char))
    # Equation Editor 3.0 ends each embellishment with an END of its own, then the list with another; MTEF 2 only the list
    each_end = b"\x00" if version == 3 else b""
    return head + value + b"".join(bytes((6, kind)) + each_end for kind in embellishments) + (b"\x00" if embellishments else b"")


def mtef_text(text: str, typeface: int = 3, *, version: int = 3) -> bytes:
    return b"".join(mtef_char(char, typeface, version=version) for char in text)


def mtef_line(*items: bytes, version: int = 3) -> bytes:
    """A LINE record holding `items`; with none, a null line (a slot left empty)."""
    if not items:
        return b"\x01\x01" if version == 5 else b"\x11"
    return (b"\x01\x00" if version == 5 else b"\x01") + b"".join(items) + b"\x00"


def mtef_template(selector: int, variation: int, *parts: bytes, version: int = 3) -> bytes:
    return (b"\x03\x00" if version == 5 else b"\x03") + bytes((selector, variation, 0)) + b"".join(parts) + b"\x00"


def mtef_matrix(rows: int, columns: int, *cells: bytes, version: int = 3) -> bytes:
    parts = bytes((2 * (rows + 1) + 7) // 8) + bytes((2 * (columns + 1) + 7) // 8)
    return (b"\x05\x00" if version == 5 else b"\x05") + bytes((0, 1, 1, rows, columns)) + parts + b"".join(cells) + b"\x00"


def mtef_equation(*items: bytes, version: int = 3, before: bytes = b"") -> bytes:
    """An equation: its header, the records `before` (definitions, sizes), a full-size record and one line of `items`."""
    if version == 5:
        header = b"\x05\x01\x00\x04\x00DSMT4\x00\x00"
    else:
        header = bytes((version, 1, 1, 3, 0))
    return header + before + b"\x0a" + mtef_line(*items, version=version) + b"\x00"


def equation_object(mtef: bytes) -> bytes:
    """The compound file of an OLE equation object: an "Equation Native" stream of a 28-byte header and the MTEF."""
    import struct

    header = struct.pack("<HIHIIII", 28, 0x00020000, 0xC1C6, len(mtef), 0, 0, 0)[:28].ljust(28, b"\x00")
    return ole_container({"Equation Native": header + mtef})


def emf_bytes(texts: list[tuple], *, unicode: bool = True) -> bytes:
    """An EMF that draws `texts`, each (text, x, y) or (text, x, y, face, charset, advances, glyph_indices, escapement,
    options): a font
    (EMR_EXTCREATEFONTINDIRECTW) is created and selected before each text, which is drawn with EMR_EXTTEXTOUTW (or A when
    not `unicode`). `advances` gives the dx array (one advance per character)."""
    import struct

    records = []
    for number, item in enumerate(texts, start=1):
        text, x, y, *given = item
        face, charset, advances, glyphs, escapement, options = (*given, *("Arial", 0, None, False, 0, 0)[len(given):])
        logfont = struct.pack("<iiiiiBBBBBBBB", -20, 0, escapement, 0, 400, 0, 0, 0, charset, 0, 0, 0, 0)
        logfont += face.encode("utf-16-le")[:62].ljust(64, b"\x00")
        body = struct.pack("<I", number) + logfont
        records.append(struct.pack("<II", 82, 8 + len(body)) + body)
        records.append(struct.pack("<III", 37, 12, number))
        raw = text.encode("utf-16-le", "surrogatepass") if unicode else text.encode("cp1252" if charset == 0 else "latin-1")
        count = len(raw) // (2 if unicode else 1)
        options |= 0x10 if glyphs else 0
        string_at = 76
        padded = raw + b"\x00" * (-len(raw) % 4)
        dx = struct.pack(f"<{len(advances)}i", *advances) if advances else b""
        dx_at = string_at + len(padded) if advances else 0
        body = (bytes(16) + struct.pack("<Iff", 1, 1.0, 1.0) + struct.pack("<iiIII", x, y, count, string_at, options)
                + bytes(16) + struct.pack("<I", dx_at) + padded + dx)
        records.append(struct.pack("<II", 84 if unicode else 83, 8 + len(body)) + body)
    records.append(struct.pack("<IIIII", 14, 20, 0, 0, 20))
    header_body = bytes(32) + b" EMF" + struct.pack("<IIIHH", 0x10000, 0, len(records) + 1, 0, 0) + bytes(36)
    header = struct.pack("<II", 1, 8 + len(header_body)) + header_body
    return header + b"".join(records)


def dib_bytes(picture) -> tuple[bytes, bytes]:
    """A Pillow picture as a device-independent bitmap: the header with its colour table, and the pixels."""
    import io
    import struct

    buffer = io.BytesIO()
    picture.save(buffer, "BMP")
    data = buffer.getvalue()
    pixels_at, = struct.unpack_from("<I", data, 10)
    return data[14:pixels_at], data[pixels_at:]


def wmf_of_records(*records: tuple[int, bytes]) -> bytes:
    """A WMF with the Aldus header of the given records, each (function, body)."""
    import struct

    written = [struct.pack("<IH", (6 + len(body)) // 2, function) + body for function, body in (*records, (0, b""))]
    body = b"".join(written)
    header = struct.pack("<HHHIHIH", 1, 9, 0x0300, (18 + len(body)) // 2, 0, max(map(len, written)) // 2, 0)
    return struct.pack("<IHhhhhHI", 0x9AC6CDD7, 0, 0, 0, 1000, 1000, 1440, 0) + b"\x00\x00" + header + body


def wmf_stretch_dib(picture, *, top: int = 0, left: int = 0, operation: int = 0x00CC0020, source: tuple | None = None,
                    usage: int = 0, flipped: bool = False) -> tuple[int, bytes]:
    """The META_STRETCHDIB record that draws a Pillow picture at its own size, for `wmf_of_records`. `source` is the part
    drawn: (x, y, width, height)."""
    import struct

    header, pixels = dib_bytes(picture)
    x, y, width, height = source or (0, 0, *picture.size)
    body = struct.pack("<IH8h", operation, usage, height, width, y, x, -height if flipped else height, width, top, left)
    return 0x0F43, body + header + pixels + b"\x00" * (len(pixels) % 2)


def emf_of_records(*records: tuple[int, bytes]) -> bytes:
    """An EMF of the given records, each (type, body)."""
    import struct

    written = [struct.pack("<II", kind, 8 + len(body)) + body for kind, body in (*records, (14, struct.pack("<III", 0, 0, 20)))]
    body = bytes(32) + b" EMF" + struct.pack("<IIIHH", 0x10000, 0, len(written) + 1, 0, 0) + bytes(36)
    return struct.pack("<II", 1, 8 + len(body)) + body + b"".join(written)


def emf_stretch_di_bits(picture, *, dib: tuple[bytes, bytes] | None = None, usage: int = 0) -> tuple[int, bytes]:
    """The EMR_STRETCHDIBITS record that draws a Pillow picture at its own size, for `emf_of_records`; `dib` is its bitmap
    (header, pixels) when it is not the one of `dib_bytes`."""
    import struct

    header, pixels = dib or dib_bytes(picture)
    width, height = picture.size
    fields = struct.pack("<4i6i4IIIii", 0, 0, width, height, 0, 0, 0, 0, width, height, 80, len(header), 80 + len(header),
                         len(pixels), usage, 0x00CC0020, width, height)
    return 81, fields + header + pixels


def emf_blt(picture, *, stretch: bool, operation: int = 0x00CC0020, box: tuple[int, int, int, int] | None = None) -> tuple[int, bytes]:
    """The EMR_STRETCHBLT or EMR_BITBLT record that draws a Pillow picture at its own size, or fills `box` (left, top, width,
    height) without one."""
    import struct

    header, pixels = dib_bytes(picture) if picture else (b"", b"")
    left, top, width, height = box or (0, 0, *picture.size)
    at = 108 if stretch else 100
    places = (at, len(header), at + len(header), len(pixels)) if picture else (0, 0, 0, 0)
    fields = struct.pack("<4i4iI2i6fI", 0, 0, width, height, left, top, width, height, operation, 0, 0, 1, 0, 0, 1, 0, 0, 0)
    fields += struct.pack("<5I", 0, *places) + (struct.pack("<2i", width, height) if stretch else b"")
    return 77 if stretch else 76, fields + header + pixels


def wmf_bytes(texts: list[tuple], *, placeable: bool = True, extended: bool = True) -> bytes:
    """A WMF that draws `texts`, each (text bytes, x, y, face, charset): a font (META_CREATEFONTINDIRECT) is created and
    selected before each, which is drawn with META_EXTTEXTOUT (or META_TEXTOUT when not `extended`)."""
    import struct

    def record(function: int, body: bytes) -> bytes:
        body += b"\x00" * (len(body) % 2)
        return struct.pack("<IH", (6 + len(body)) // 2, function) + body

    records = []
    for raw, x, y, face, charset in texts:
        logfont = struct.pack("<hhhhhBBBBBBBB", -20, 0, 0, 0, 400, 0, 0, 0, charset, 0, 0, 0, 0)
        records.append(record(0x02FB, logfont + face.encode("latin-1") + b"\x00"))
        records.append(record(0x012D, struct.pack("<H", 0)))
        if extended:
            records.append(record(0x0A32, struct.pack("<hhhH", y, x, len(raw), 0) + raw))
        else:
            records.append(record(0x0521, struct.pack("<h", len(raw)) + raw + b"\x00" * (len(raw) % 2)
                                  + struct.pack("<hh", y, x)))
        records.append(record(0x01F0, struct.pack("<H", 0)))
    records.append(struct.pack("<IH", 3, 0))
    body = b"".join(records)
    header = struct.pack("<HHHIHIH", 1, 9, 0x0300, (18 + len(body)) // 2, 1, 64, 0)
    prefix = struct.pack("<IHhhhhHI", 0x9AC6CDD7, 0, 0, 0, 1000, 1000, 1440, 0) + b"\x00\x00" if placeable else b""
    return prefix + header + body
