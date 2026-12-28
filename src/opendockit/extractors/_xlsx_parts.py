"""The parts of an XLSX package the converter reads itself, beside the cells openpyxl reads: the drawings of a sheet
(pictures, charts, SmartArt, text boxes), comments and their authors, form controls, pictures placed in cells, and the
relationships that lead to them.
"""

from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
import html
import posixpath
import re
from typing import TypeVar
import zipfile

from lxml import etree
from openpyxl.utils.cell import coordinate_to_tuple

from opendockit._compat import sum
from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors._alternate_content import UNDERSTOOD_BY_EXCEL, branches_read, settle_alternate_content
from opendockit.extractors._charts import package_text_boxes, render_chart, render_chartex, render_smartart
from opendockit.extractors._notation import chars_left
from opendockit.extractors._openpyxl_reading import _READING, _CellPicture
from opendockit.extractors._package import decimal_int, named_part, parse_part, parse_tree
from opendockit.extractors._sheet_layout import (
    _CHECKED,
    _UNCHECKED,
    _CellComment,
    _SheetRows,
)
from opendockit.extractors._xml import (
    HEAD_BYTES,
    TOO_MUCH_MARKUP,
    charge_markup,
    chart_fits,
    is_plain,
    looked_at_fits,
    markup_left,
    refuse_long_namespaces,
    spend_markup,
    thread_parser,
)
from opendockit.markdown import solid_length
from opendockit.models import ConvertOptions, Extraction


T = TypeVar("T")


_RELATIONSHIPS = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
_BLIP = "{http://schemas.openxmlformats.org/drawingml/2006/main}blip"
_EMBED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"


_DETACHED_PARTS_WARNING = "Pictures and charts of a sheet that have no relationship information were left out."


_SPREADSHEET_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_PHONETIC_RUN = f"{{{_SPREADSHEET_MAIN}}}rPh"
_STRICT_SPREADSHEET_MAIN = "http://purl.oclc.org/ooxml/spreadsheetml/main"
_RELATIONSHIP_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


_OFFICE_DOCUMENT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"


def _workbook_path(archive: zipfile.ZipFile, names: set[str]) -> str:
    """The workbook part the package relationships point to (usually `xl/workbook.xml`). Even under another name
    (`xl/workbook2.xml`) openpyxl follows this relationship to read it, so the resource checks must look at the same part
    (Pinned by: test_detect.py::TestRenamedMainPart)."""
    if "_rels/.rels" in names:
        try:
            root = parse_tree(archive.read("_rels/.rels"))
        except etree.XMLSyntaxError:
            return "xl/workbook.xml"
        for relationship in root.iter(_RELATIONSHIPS):
            if relationship.get("Type") == _OFFICE_DOCUMENT:
                return named_part(relationship.get("Target", "").lstrip("/"), names.__contains__)
    return "xl/workbook.xml"


_DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
_DRAWING_MAIN = "http://schemas.openxmlformats.org/drawingml/2006/main"
_ANCHORS = frozenset(f"{{{_DRAWING}}}{name}" for name in ("twoCellAnchor", "oneCellAnchor", "absoluteAnchor"))
_TEXT_BODY = f"{{{_DRAWING}}}txBody"
_PARAGRAPH, _TEXT, _LINE_BREAK = (f"{{{_DRAWING_MAIN}}}{name}" for name in ("p", "t", "br"))
_PARAGRAPH_PROPERTIES = frozenset(f"{{{_DRAWING_MAIN}}}{name}" for name in ("pPr", "endParaRPr"))
_ALTERNATE_CONTENT = "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent"
_CHART_RENDERERS = {"{http://schemas.openxmlformats.org/drawingml/2006/chart}chart": render_chart,
                    "{http://schemas.microsoft.com/office/drawing/2014/chartex}chart": render_chartex}
# Prefix `_drawing_items` adds when it puts a chart kind and relationship id in the place of a picture relationship id
_CHART_REFERENCE = "\0chart:"
# SmartArt frame of a drawing part (dgm:relIds inside a graphicFrame). The data model part is the r:dm relationship. Passed on in the
# same slot as charts (`_chart_text`).
_DIAGRAM_RELATIONS = "{http://schemas.openxmlformats.org/drawingml/2006/diagram}relIds"
_DIAGRAM_DATA = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}dm"


def _drawing_blocks(archive: zipfile.ZipFile, names: set[str], sheet_path: str, pictures: dict[str, bytes],
                    extraction: Extraction, options: ConvertOptions, row_at: _SheetRows | None = None) -> list[str]:
    """Turn the pictures (chart images, screenshots), text boxes, shape text, charts and SmartArt of the sheet's drawing part, and
    the form controls of the VML drawing (`_form_controls`), into blocks ordered by where they are placed (top→bottom, left→right).
    They are not put inside the cell grid but after the table.

    Deliberate: even on a full load the openpyxl picture list (`sheet._images`) is not used; as when streaming, they are read
    directly from the ZIP (sheet → drawing → picture file relationships). openpyxl does not read text boxes and discards EMF/WMF
    pictures, so notes in a text box next to a table were dropped without a warning and vector pictures disappeared, on a full load
    only, with neither a placeholder nor a warning (Pinned by: test_spreadsheet.py::TestSheetDrawings,
    test_image.py::test_xlsx_pictures_are_extracted_even_when_streamed). The same picture file is kept in `pictures` and
    decompressed only once.
    Text box text counts toward the character limit, and processing stops there when it is exceeded. Cell comments
    (`_xlsx_comments`) are handled separately, and hyperlink addresses are not read.

    In a sheet with two or more pictures, each picture is preceded by the cell it is placed on and the text of that row
    (`(cell C2: 제품A)`) — the pictures of a list with a photo per row followed the table as nothing but `[Image]`, so it was
    impossible to tell which row a picture belonged to. A single picture (logo, stamp) gets none because its position carries no
    meaning, and when the same picture file is placed as many times as the repeated-image threshold
    (`repeated_image_threshold`) it gets none because it is removed as a repeated image (only the cell address remains). Known
    accepted gap: the cell mark in front of a picture removed for being small or decorative remains
    (Pinned by: test_spreadsheet_notes_pictures_and_times.py::TestFloatingPictureCells).
    """
    # (position, text, picture/chart relationship id, its relationships)
    items: list[tuple[tuple[int, int] | None, str, str, dict[str, str]]] = []
    for drawing in _parts_named(archive, names, sheet_path, "/drawing"):
        # One drawing named by many sheets is read once: 300 sheets naming one of a million elements, a 180 KB file,
        # took 97 s (Pinned by: test_audit_spreadsheet.py::TestPartsReferencedManyTimes)
        drawn = _shared(("drawing", drawing), lambda drawing=drawing: _items_of_drawing(archive, names, drawing, options),
                        lambda drawn: _weight(len(drawn), (text for _, text, _, _ in drawn)))
        if drawn is None:
            raise DocumentTooLargeError(TOO_MUCH_MARKUP)
        items.extend(drawn)
    items.extend((position, text, "", {}) for position, text in _form_controls(archive, names, sheet_path, extraction.warnings))

    # Picture path → number of times placed on the sheet. Recounting the list for every picture took time quadratic in the number
    # of anchors (200,000 anchors: 40 seconds; Pinned by:
    # test_spreadsheet_notes_pictures_and_times.py::TestFloatingPictureCells::test_many_anchors_take_linear_time)
    placed = Counter(media[embed] for position, text, embed, media in items
                     if not text and not embed.startswith(_CHART_REFERENCE) and media.get(embed) in names)
    blocks: list[str] = []
    detached = False  # whether the warning below is given: looked up in the warnings once, not for every such picture
    for position, text, embed, media in sorted(items, key=lambda item: item[0] or (0, 0)):
        target = embed
        if embed.startswith(_CHART_REFERENCE):
            kind, _, target = embed.removeprefix(_CHART_REFERENCE).partition("\0")
            path = media.get(target, "")
            text = _shared(("chart", kind, path),
                           lambda kind=kind, path=path: _chart_text(archive, names, kind, path, chars_left(extraction, options),
                                                                     extraction.warnings),
                           lambda text: _weight(1, (text,)))
            if text is None:
                if _CHART_TOO_LARGE not in extraction.warnings:
                    extraction.warnings.append(_CHART_TOO_LARGE)
                continue

        # Pictures and charts whose target part is missing are left out and reported. openpyxl does not follow drawing
        # relationships while reading (`_RELATIONS_LEFT_UNREAD`, Pinned by: test_spreadsheet.py::TestMissingPartRelationships)
        if target and not text and not detached and media.get(target) not in names:
            if _DETACHED_PARTS_WARNING not in extraction.warnings:
                extraction.warnings.append(_DETACHED_PARTS_WARNING)
            detached = True

        if text:
            blocks.append(text)
            if extraction.count(solid_length(text), options):
                return blocks
        elif options.extract_images and media.get(embed) in names:
            path = media[embed]
            if path not in pictures:
                pictures[path] = archive.read(path)
            marker = extraction.add_image(pictures[path])
            labeled = (row_at is not None and position is not None and placed.total() > 1
                       and placed[path] < options.repeated_image_threshold)
            blocks.append(f"({row_at.place(position[0] + 1, position[1] + 1)}) {marker}" if labeled else marker)
    return blocks


_THREADED_COMMENTS = "http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments"


def _xlsx_people(archive: zipfile.ZipFile, names: set[str]) -> dict[str, str]:
    """Threaded comment author id → name. Found in the workbook's person list (persons). Read once per workbook — reading it per
    sheet re-parsed the workbook relationships file, which has as many entries as there are sheets, and was quadratic in the number
    of sheets (3,200 sheets: 8.9 seconds; Pinned by:
    test_office_round43.py::TestManySheets::test_workbook_relationships_are_not_read_again_for_every_sheet)."""
    people = {}
    for path in _parts_named(archive, names, _workbook_path(archive, names), "/person"):
        root = parse_part(archive.read(path))
        for person in root.iter(f"{{{_THREADED_COMMENTS}}}person") if root is not None else ():
            people[person.get("id", "")] = person.get("displayName", "")
    return people


def _xlsx_comments(archive: zipfile.ZipFile, names: set[str], sheet_path: str,
                   people: dict[str, str]) -> tuple[list[_CellComment], bool, bool]:
    """Cell comments of a sheet. Excel 365 threaded comments (threadedComments + the workbook's persons, `_xlsx_people`) are read
    together with their replies, and the legacy-format copy on the same cell (author `tc={id}`, body a '[Threaded comment] …'
    notice) is left out. Legacy comments (comments.xml) are an author list + cell addresses.
    A corrupted part only has its own comments skipped and is reported through the second value (whether there was a corrupted
    part) — comments used to be dropped without a warning (Pinned by: test_office_round44.py::TestBrokenCommentPart). A part
    with more markup than the conversion has left to look at (`_xml.looked_at_fits`) is left out too, and reported through
    the third value."""
    # Each part is read once for all sheets that name it (Pinned by: test_audit_spreadsheet.py::TestPartsReferencedManyTimes)
    unread = _CommentPart(left_out=True)
    threaded = [_shared(("threads", path), lambda path=path: _threads_of(archive, path, people), _CommentPart.weight) or unread
                for path in _parts_named(archive, names, sheet_path, "/threadedComment")]
    legacy = [_shared(("comments", path), lambda path=path: _notes_of(archive, path), _CommentPart.weight) or unread
              for path in _parts_named(archive, names, sheet_path, "/comments")]

    found = [comment for part in threaded for comment in part.comments]
    threaded_cells = {cell for part in threaded for cell in part.cells}
    # Copies on cells that have a threaded comment are left out
    found.extend(comment for part in legacy for comment in part.comments if comment[:2] not in threaded_cells)
    parts = threaded + legacy
    return found, any(part.damaged for part in parts), any(part.left_out for part in parts)


@dataclass
class _CommentPart:
    """What a part of cell comments gave: nothing where it cannot be read or holds too much markup."""

    comments: list[_CellComment] = field(default_factory=list)
    cells: set[tuple[int, int]] = field(default_factory=set)   # that have a threaded comment
    damaged: bool = False
    left_out: bool = False

    def weight(self) -> int:
        replies = [reply for comment in self.comments for reply in comment[4]]
        return _weight(len(self.comments) + len(self.cells) + len(replies),
                       (text for author, text in [comment[2:4] for comment in self.comments] + replies for text in (author, text)))


def _comment_tree(archive: zipfile.ZipFile, path: str, part: _CommentPart) -> etree._Element | None:
    data = archive.read(path)
    if not looked_at_fits(data):
        part.left_out = True
        return None
    root = parse_part(data)
    part.damaged = root is None
    return root


def _threads_of(archive: zipfile.ZipFile, path: str, people: dict[str, str]) -> _CommentPart:
    """The threaded comments of a part. One with a parent is a reply to that comment."""
    part = _CommentPart()
    root = _comment_tree(archive, path, part)
    threads: dict[str, _CellComment] = {}   # by id, to find what a reply answers; two may state one id, or none
    found: list[_CellComment] = []
    for comment in root.iter(f"{{{_THREADED_COMMENTS}}}threadedComment") if root is not None else ():
        cell = _cell_address(comment.get("ref", ""))
        text = comment.findtext(f"{{{_THREADED_COMMENTS}}}text") or ""
        author = people.get(comment.get("personId", ""), "")
        parent = threads.get(comment.get("parentId") or "")
        if parent is not None:
            parent[4].append((author, text))
        elif cell is not None:
            found.append((*cell, author, text, []))
            part.cells.add(cell)
            if comment.get("id"):
                threads[comment.get("id")] = found[-1]
    part.comments = [comment for comment in found if comment[3].strip()]   # one without text is not written
    return part


def _notes_of(archive: zipfile.ZipFile, path: str) -> _CommentPart:
    """The legacy comments of a part, but for the copies of threaded ones that name themselves so (author `tc={id}`)."""
    part = _CommentPart()
    root = _comment_tree(archive, path, part)
    if root is None:
        return part
    authors = [" ".join("".join(author.itertext()).split()) for author in root.iter(f"{{{_SPREADSHEET_MAIN}}}author")]
    for comment in root.iter(f"{{{_SPREADSHEET_MAIN}}}comment"):
        cell = _cell_address(comment.get("ref", ""))
        author_id = decimal_int(comment.get("authorId", ""), -1)
        author = authors[author_id] if 0 <= author_id < len(authors) else ""
        if cell is None or author.startswith("tc="):
            continue
        body = comment.find(f"{{{_SPREADSHEET_MAIN}}}text")
        # The reading of a run (rPh: the kana of Japanese text) is not text of the comment, as in a cell; it was written after
        # the word (`東京トウキョウ`) (Pinned by:
        # test_spreadsheet_notes_pictures_and_times.py::TestXlsxCellComments::test_phonetic_reading_of_a_comment_is_left_out).
        text = "".join(node.text or "" for node in body.iter(f"{{{_SPREADSHEET_MAIN}}}t")
                       if node.getparent().tag != _PHONETIC_RUN) if body is not None else ""
        if text.strip():
            part.comments.append((*cell, author, text, []))
    return part


def _cell_address(reference: str) -> tuple[int, int] | None:
    """`E5` → (5, 5). A range (`E5:F6`) gives its top-left cell. None if it is not an address."""
    cell = reference.split(":")[0].replace("$", "").strip().upper()
    if not cell:
        # openpyxl's coordinate_to_tuple raises UnboundLocalError on an empty reference: one comment with `ref=""` rejected the
        # whole workbook (Pinned by: test_audit_spreadsheet_fixes.py::TestCommentsWithoutAReference)
        return None
    try:
        row, column = coordinate_to_tuple(cell)
    except (ValueError, TypeError, IndexError):
        return None
    return row, column


# Form controls placed in the sheet's VML drawing (legacyDrawing) that have a selected state (check boxes, option buttons). Cell
# comments (Note) are handled separately through comments.xml (`_xlsx_comments`); buttons and lists are not read.
_VML = "urn:schemas-microsoft-com:vml"
_VML_OFFICE = "urn:schemas-microsoft-com:office:office"
_VML_EXCEL = "urn:schemas-microsoft-com:office:excel"
_FORM_CONTROL_TYPES = frozenset(("checkbox", "radio"))


# Excel's VML sometimes uses unclosed tags (<br>) as HTML does. Broken parts are skipped while reading.
_vml_parser = thread_parser(resolve_entities=False, no_network=True, recover=True)
# Unclosed void HTML tags. For every unmatched closing tag the parser pushed elements one level, so x:ClientData ended up inside
# v:textbox and the check box was lost.
# `<` is not allowed in the attribute part — each `<br` continuing without a `>` was scanned to the end, and a 6KB document took a
# minute
_VML_VOID_TAG = re.compile(rb"<((?:[\w.-]+:)?(?:br|hr|img|wbr))\b([^<>]*?)(?<!/)>", re.IGNORECASE)
# The inside of a label text box (v:textbox) is an HTML fragment (`<br></br>`, unclosed `<p>`, `&nbsp;`), so reading it as XML shifts
# the shape structure. The tags are stripped and only the text is kept
_VML_TEXT_BOX_OPEN = re.compile(rb"<(?:[\w.-]+:)?textbox\b[^<>]*>", re.IGNORECASE)
_VML_TEXT_BOX_CLOSE = re.compile(rb"</(?:[\w.-]+:)?textbox\s*>", re.IGNORECASE)
_HTML_TAG = re.compile(rb"<[^<>]*>")
_HTML_NAMED_ENTITY = re.compile(rb"&([A-Za-z][A-Za-z0-9]{0,31});")
_XML_ENTITY_NAMES = frozenset((b"amp", b"lt", b"gt", b"quot", b"apos"))
_VML_SHAPE_NUMBER = re.compile(r"_s(\d+)$")
_CONTROL_ELEMENT = re.compile(rb"<(?:[\w.-]+:)?control\b[^<>]*>")
_CONTROL_SHAPE_ID = re.compile(rb"\sshapeId\s*=\s*[\"']\s*(\d+)")
_CONTROL_RELATIONSHIP = re.compile(rb"\s[\w.-]+:id\s*=\s*[\"']([^\"']*)")


def _form_controls(archive: zipfile.ZipFile, names: set[str], sheet_path: str,
                   warnings: list[str] | None = None) -> list[tuple[tuple[int, int], str]]:
    """Form control check boxes and option buttons → (row/column where placed, '☒ label' / '☐ label').

    The label and the state are in the sheet's VML drawing (x:ClientData ObjectType="Checkbox"/"Radio", state x:Checked). Excel 2010
    and later also write the same state in the control properties part (checked="Checked" in ctrlProps/ctrlProp*.xml) and link it
    to the VML shape through the sheet's `<control shapeId=…>`. If either of the two says selected, it is ☒. Both the label and the
    state were dropped, so it was impossible to tell which of '동의함' (agree) / '동의하지 않음' (do not agree) had been chosen on a
    consent form (Pinned by: test_spreadsheet_cell_values_and_controls.py::TestFormControlCheckBoxes).

    A drawing whose bytes cannot name a control (`_FORM_CONTROL_NAMED`; in UTF-16, or another encoding where the bytes
    are not the letters, it is read) is not parsed: the drawing of the comments of a sheet holds a shape for each and no
    control, 29 MB for 40,000. One with more markup than the conversion has left to look at (`_xml.looked_at_fits`) is
    left out with a warning, as a damaged one is without
    (Pinned by: test_xlsx_markup_budget.py::TestPartsLeftOutWhenTheyDoNotFit).
    """
    checked_shapes = _checked_control_shapes(archive, names, sheet_path)
    controls: list[tuple[tuple[int, int], str]] = []
    for vml in _parts_named(archive, names, sheet_path, "/vmlDrawing"):
        # Read once for all sheets that name it (Pinned by: test_audit_spreadsheet.py::TestPartsReferencedManyTimes)
        found = _shared(("controls", vml), lambda vml=vml: _controls_of(archive, vml),
                        lambda found: _weight(len(found or ()), (label for _, label, _, _ in found or ())))
        if found is None:
            if warnings is not None and _FORM_CONTROLS_TOO_LARGE not in warnings:
                warnings.append(_FORM_CONTROLS_TOO_LARGE)
            continue
        controls.extend((position, f"{_CHECKED if checked or number in checked_shapes else _UNCHECKED} {label}".strip())
                        for position, label, number, checked in found)
    return controls


def _controls_of(archive: zipfile.ZipFile, vml: str) -> list[tuple[tuple[int, int], str, str | None, bool]] | None:
    """The check boxes and option buttons of a VML drawing: (where placed, label, shape number, whether it says checked).
    None when it holds more markup than is left to look at."""
    xml = archive.read(vml)
    head = xml[:HEAD_BYTES]
    if is_plain(head) and b"\x00" not in head and not _FORM_CONTROL_NAMED.search(xml):
        # It cannot name a control, so there is nothing to read: the drawing of the comments, three times their markup,
        # took the allowance they would have fitted (50,000 comments written by openpyxl were left out)
        return []
    if not looked_at_fits(xml):
        return None
    root = _vml_root(xml)
    controls = []
    for shape in root.iter(f"{{{_VML}}}shape") if root is not None else ():
        data = shape.find(f"{{{_VML_EXCEL}}}ClientData")
        if data is None or (data.get("ObjectType") or "").lower() not in _FORM_CONTROL_TYPES:
            continue
        box = shape.find(f"{{{_VML}}}textbox")
        label = " ".join("".join(box.itertext()).split()) if box is not None else ""
        number = next((match.group(1) for name in (f"{{{_VML_OFFICE}}}spid", "id")
                       if (match := _VML_SHAPE_NUMBER.search(shape.get(name) or ""))), None)
        checked = (data.findtext(f"{{{_VML_EXCEL}}}Checked") or "").strip() == "1"
        anchor = [part.strip() for part in (data.findtext(f"{{{_VML_EXCEL}}}Anchor") or "").split(",")]
        position = (decimal_int(anchor[2], 0), decimal_int(anchor[0], 0)) if len(anchor) > 2 else (0, 0)
        controls.append((position, label, number, checked))
    return controls


_CHART_TOO_LARGE = "A chart was left out because it holds too much markup to read."
_FORM_CONTROLS_TOO_LARGE = "The form controls of a sheet were left out because their drawing holds too much markup to read."
# The types of `_FORM_CONTROL_TYPES` as the bytes of a drawing may write them: as letters of any case, or through a
# character reference or a declared entity, which the parser expands in an attribute
_FORM_CONTROL_NAMED = re.compile(rb"checkbox|radio|&#|<!ENTITY", re.IGNORECASE)


def _vml_root(xml: bytes) -> etree._Element | None:
    """Root of the VML drawing part. Unclosed `<br>` and the like are closed before reading. None if it cannot be read (empty part,
    garbage bytes) — check boxes are an extra, so the document is not rejected because of them
    (Pinned by: test_spreadsheet_damaged_parts.py::TestDamagedFormControlDrawing)."""
    charge_markup(xml)
    written = _VML_VOID_TAG.sub(rb"<\1\2/>", _plain_text_boxes(xml))
    refuse_long_namespaces(written)  # a value that held tags until they were taken out
    try:
        return etree.fromstring(written, parser=_vml_parser())
    except etree.XMLSyntaxError:
        return None


def _plain_text_boxes(xml: bytes) -> bytes:
    """Strip the HTML tags inside VML label text boxes and turn HTML named character references (`&nbsp;`) into numeric references.
    If a closing text box tag is missing, everything after that point is left as is
    (Pinned by: test_spreadsheet_damaged_parts.py::TestDamagedFormControlDrawing::test_html_shaped_label_keeps_both_check_boxes)."""
    parts, position = [], 0

    for opening in _VML_TEXT_BOX_OPEN.finditer(xml):
        if opening.start() < position:
            continue
        closing = _VML_TEXT_BOX_CLOSE.search(xml, opening.end())
        if closing is None:
            break
        inner = _HTML_TAG.sub(b"", xml[opening.end():closing.start()])
        parts += [xml[position:opening.end()], _HTML_NAMED_ENTITY.sub(_numeric_entity, inner)]
        position = closing.start()
    parts.append(xml[position:])
    return b"".join(parts)


def _numeric_entity(match: re.Match[bytes]) -> bytes:
    name = match.group(1)
    if name in _XML_ENTITY_NAMES:
        return match.group()
    text = html.unescape(match.group().decode("ascii"))
    return match.group() if text.startswith("&") else "".join(f"&#{ord(character)};" for character in text).encode()


def _checked_control_shapes(archive: zipfile.ZipFile, names: set[str], sheet_path: str) -> set[str]:
    """VML shape numbers (shapeId) of the controls whose control properties part says selected (checked="Checked"). The sheet XML
    is scanned only for sheets that have control properties relationships (`<control>` sits near the end of the sheet, but the
    sheet is not parsed as XML again; only the elements are searched for)."""
    properties = _part_relations(archive, names, sheet_path, kind="/ctrlProp")
    if not properties or sheet_path not in names:
        return set()

    def says_checked(path: str) -> bool:
        root = parse_part(archive.read(path))
        return root is not None and root.get("checked") == "Checked"

    checked = set()
    for element in _CONTROL_ELEMENT.finditer(archive.read(sheet_path)):
        shape, relationship = _CONTROL_SHAPE_ID.search(element.group()), _CONTROL_RELATIONSHIP.search(element.group())
        path = properties.get(relationship.group(1).decode("utf-8", errors="replace")) if relationship else None
        if shape and path in names and _once_per_part(("checked", path), lambda path=path: says_checked(path)):
            checked.add(shape.group(1).decode())
    return checked


def _items_of_drawing(archive: zipfile.ZipFile, names: set[str], drawing: str,
                      options: ConvertOptions) -> tuple[tuple[tuple[int, int] | None, str, str, dict[str, str]], ...]:
    """What `_drawing_items` gives for a drawing part, each with the part's relationships. Nothing for a part that does
    not parse: openpyxl cannot read it either."""
    try:
        root = parse_tree(archive.read(drawing))
    except etree.XMLSyntaxError:
        return ()
    media = _part_relations(archive, names, drawing)
    # Of alternate content the branch Excel shows is left to read. A drawing that holds none, as nearly all, has its text
    # read as it always was (Pinned by: test_office_alternate_content.py::TestXlsxDrawingAlternateContent)
    text_of = _text_body if settle_alternate_content(root, UNDERSTOOD_BY_EXCEL) else _plain_text_body
    items = []
    detached = False
    for position, text, embed in _drawing_items(root, None, text_of):
        if not text and not embed.startswith(_CHART_REFERENCE) and media.get(embed) not in names:
            # A picture whose part is missing shows nothing, and one is enough to say so
            if detached or not embed:
                continue
            detached = True
        elif not text and not options.extract_images and not embed.startswith(_CHART_REFERENCE):
            continue
        items.append((position, text, embed, media))
    return tuple(items)


def _once_per_part(key: tuple[str, ...], read: Callable[[], T]) -> T:
    """What `read` works out from a part, worked out once per workbook (`key`: what is read, and the part path). A part was read
    and parsed again for every reference to it: 1,000 `<control>` elements pointing at one 2 MB control properties part (a 7 KB
    file) took 2.2 s, and so did a chart placed many times. The results live in the reading state of this conversion
    (`_CellReading`); outside one, nothing is kept (Pinned by: test_audit_spreadsheet.py::TestPartsReferencedManyTimes)."""
    reading = _READING.get()
    if reading is None:
        return read()
    if key not in reading.part_results:
        reading.part_results[key] = read()
    return reading.part_results[key]


def _shared(key: tuple[str, ...], read: Callable[[], T], weight: Callable[[T], int]) -> T | None:
    """`_once_per_part` for what is gone through or written once more wherever the part is named: from the second time on,
    its `weight` (entries, and characters by the 16: `_weight`) is taken from the budget of markup. None when that does
    not hold it any more. 400 sheets that name one drawing of 200,000 pictures, a workbook of 300 KB, place 80 million,
    and a text box of a million characters that show nothing, which the limit on characters does not count, took 24 MB for
    each sheet (Pinned by: test_audit_spreadsheet.py::TestPartsReferencedManyTimes)."""
    reading = _READING.get()
    if reading is not None and key in reading.part_results:
        tags = _once_per_part(("weight", *key), lambda: weight(reading.part_results[key]))
        left = markup_left()
        if left is not None and tags > left[0]:
            return None
        spend_markup(tags, 0)
    return _once_per_part(key, read)


def _weight(entries: int, texts: Iterable[str]) -> int:
    return entries + (sum(len(text) for text in texts) >> 4)


def _drawing_items(element: etree._Element, position: tuple[int, int] | None,
                   text_of: Callable[[etree._Element], str]) -> Iterator[tuple[tuple[int, int] | None, str, str]]:
    """Turn the text box/shape text and picture references of drawing XML into (row/column where placed, text, picture relationship
    id). Group shapes are descended into as well. `text_of` reads the text body of a shape.

    For `mc:AlternateContent`, mc:Choice is read first and mc:Fallback only when that yields nothing (they are alternative
    representations of the same shape, so reading both would emit it twice — same rule as PPTX).
    """
    for child in element:
        if child.tag in _ANCHORS:
            yield from _drawing_items(child, _anchor_position(child), text_of)
        elif child.tag == _ALTERNATE_CONTENT:
            for branch in branches_read(child):
                items = list(_drawing_items(branch, position, text_of))
                if items:
                    yield from items
                    break
        elif child.tag == _TEXT_BODY:
            text = text_of(child)
            if text:
                yield position, text, ""
        elif child.tag == _BLIP:
            yield position, "", child.get(_EMBED, "")
        elif child.tag in _CHART_RENDERERS:
            yield position, "", f"{_CHART_REFERENCE}{child.tag}\0{child.get(_RELATIONSHIP_ID, '')}"
        elif child.tag == _DIAGRAM_RELATIONS:
            yield position, "", f"{_CHART_REFERENCE}{child.tag}\0{child.get(_DIAGRAM_DATA, '')}"
        elif len(child):  # an element that holds nothing gives nothing: half of the elements of a drawing
            yield from _drawing_items(child, position, text_of)


def _chart_text(archive: zipfile.ZipFile, names: set[str], kind: str, path: str, room: int | None = None,
                warnings: list[str] | None = None) -> str:
    """A chart placed on a sheet → "[Chart] title" + a table of the stored values (the same `_charts.render_chart` as PPTX/DOCX).
    For a chart that stores no values (one made by openpyxl), the header-only table is dropped and only the title is kept.

    Charts disappeared without a trace, so a dashboard sheet consisting only of charts was left with just the sheet title. The
    source table of a chart is often on a hidden sheet, so the values stored in the chart are carried over
    (Pinned by: test_spreadsheet.py::TestSheetCharts). Text boxes inside a chart (c:userShapes — '(단위: 억원)') are found through
    the chart part's relationships (same as DOCX/PPTX/HWPX. Pinned by: test_core_spreadsheet.py::TestSheetChartUserShapes).
    The value rows stop once their text passes `room`, the characters the output can still take (`_charts._value_rows`, as in
    DOCX and PPTX; Pinned by: test_office_table_char_limit.py::TestChartValuesPastTheLimit::test_xlsx_chart_stops_at_the_limit).
    Rows left out because the value table holds too many empty cells are reported in `warnings` (Pinned by:
    test_office_table_char_limit.py::TestChartSeriesOnTheirOwnPoints).
    """
    data = archive.read(path) if path in names else None
    if data is not None and not chart_fits(data):
        # A chart is left out rather than the workbook refused: the chart of a long column is a part with more tags than
        # any text document has (200,000 scatter points are 1.6 million), and what it draws is nearly always in the cells of a sheet
        # (Pinned by: test_xlsx_markup_budget.py::TestChartTooLargeToRead)
        if warnings is not None and _CHART_TOO_LARGE not in warnings:
            warnings.append(_CHART_TOO_LARGE)
        return ""
    root = parse_part(data) if data is not None else None  # taken from the charts' allowance above, not charged again
    if root is None:
        return ""
    if kind == _DIAGRAM_RELATIONS:
        # SmartArt placed on a sheet (organisation chart, process diagram) becomes the same nested list as in PPTX/DOCX (Pinned by:
        # test_spreadsheet_cell_values_and_controls.py::TestSmartArtOnASheet)
        return render_smartart(root)
    if _CHART_RENDERERS[kind] is render_chart:
        text_boxes = package_text_boxes(lambda name: archive.read(name) if name in names else None, path,
                                        lambda target, read: _once_per_part(("text boxes", target), read))
        rendered = render_chart(root, text_boxes=text_boxes, room=room, warnings=warnings)
    else:
        rendered = _CHART_RENDERERS[kind](root, room=room, warnings=warnings)
    parts = rendered.split("\n\n")
    return "\n\n".join(part for part in parts if not (part.startswith("|") and part.count("\n") < 2))


def _anchor_position(anchor: etree._Element) -> tuple[int, int] | None:
    """Top-left cell of a drawing object (row, column, 0-based). An object not tied to a cell (absoluteAnchor) gives None — it is
    treated as being at the very top."""
    try:
        return int(anchor.findtext(f"{{{_DRAWING}}}from/{{{_DRAWING}}}row")), int(anchor.findtext(f"{{{_DRAWING}}}from/{{{_DRAWING}}}col"))
    except (TypeError, ValueError):
        return None


def _plain_text_body(body: etree._Element) -> str:
    """Text of a text box or shape. One line per paragraph; a line break inside a paragraph (a:br) is a line break too."""
    lines = []
    for paragraph in body.iter(_PARAGRAPH):
        nodes = paragraph.iter(_TEXT, _LINE_BREAK)
        lines.append("".join((node.text or "") if node.tag == _TEXT else "\n" for node in nodes).strip())
    return "\n".join(line for line in lines if line)


def _text_body(body: etree._Element) -> str:
    """Text of a text box or shape of a drawing that holds alternate content (settled: `_items_of_drawing`).

    Inside alternate content the fallback beside the choice that is shown is not read when the choice gives text or a
    line break, or a paragraph that holds one: Excel shows the choice alone, and both were read, one after the other. The
    fallback of a choice that gives none, an equation, is read as before
    (Pinned by: test_office_alternate_content.py::TestXlsxDrawingAlternateContent)."""
    # Nearly always the body itself holds none, and its elements are found by lxml: walked one by one, the paragraphs of
    # a text box as Excel writes them took twice as long
    if next(body.iter(_ALTERNATE_CONTENT), None) is None:
        return _plain_text_body(body)
    return "\n".join(line for line in _texts_read(body, (_PARAGRAPH,), _line) if line)


def _line(paragraph: etree._Element) -> str | None:
    """The line of a paragraph; None when it holds neither text nor a line break but something else that is shown (an
    equation and nothing else), which the fallback beside it then says in text. A paragraph that holds nothing is an
    empty line, as Excel shows it."""
    pieces = list(_texts_read(paragraph, (_TEXT, _LINE_BREAK), _piece))
    if pieces or all(child.tag in _PARAGRAPH_PROPERTIES for child in paragraph):
        return "".join(pieces).strip()
    return None


def _piece(node: etree._Element) -> str:
    return (node.text or "") if node.tag == _TEXT else "\n"


def _texts_read(element: etree._Element, tags: tuple[str, ...],
                text_of: Callable[[etree._Element], str | None]) -> Iterator[str | None]:
    """What `text_of` gives for the elements of these tags under `element`, in order; of an `mc:AlternateContent`, for those
    of its first branch that gives anything but None."""
    for child in element:
        if child.tag in tags:
            yield text_of(child)
        elif child.tag == _ALTERNATE_CONTENT:
            for branch in branches_read(child):
                texts = list(_texts_read(branch, tags, text_of))
                if any(text is not None for text in texts):
                    yield from texts
                    break
        elif len(child):
            yield from _texts_read(child, tags, text_of)


_RICH_DATA = "http://schemas.microsoft.com/office/spreadsheetml/2017/richdata"
_RICH_VALUE_RELS = "http://schemas.microsoft.com/office/spreadsheetml/2022/richvaluerel"
_RICH_PICTURE_KEY = "_rvRel:LocalImageIdentifier"


def _rich_values(archive: zipfile.ZipFile, names: set[str]) -> dict[str, object]:
    """A cell's vm (value metadata index, 1-based) → the picture of a 'Place in Cell' picture cell (`_CellPicture`) or the displayed
    text of a data type cell (_DisplayString).

    Excel 365 writes these cells in the sheet XML as `t="e" vm="N"` + `#VALUE!` and keeps the actual value in parts linked through
    the workbook's relationships: value metadata (metadata.xml: vm → rvb index of XLRICHVALUE) → rich value (rv in
    rdrichvalue.xml, key order of the structure in rdrichvaluestructure.xml) → picture number → relationship in richValueRel.xml →
    picture file. If a part is missing or corrupted the result is an empty dict (the cell is blank + a warning,
    `_tolerant_parse_cell`).
    Known accepted gap: web pictures (_webimage) and other structures are not read
    (Pinned by: test_spreadsheet_cell_values_and_controls.py::TestPicturesAndDataTypesPlacedInCells).
    """
    workbook_path = _workbook_path(archive, names)
    parts = {}
    for kind in ("/sheetMetadata", "/rdRichValue", "/rdRichValueStructure", "/richValueRel"):
        targets = [path for path in _related(archive, names, workbook_path, kind=kind).values() if path in names]
        parts[kind] = targets[0] if targets else None
    if parts["/sheetMetadata"] is None or parts["/rdRichValue"] is None:
        return {}

    try:
        metadata = parse_tree(archive.read(parts["/sheetMetadata"]))
        values = parse_tree(archive.read(parts["/rdRichValue"]))
        structures = (parse_tree(archive.read(parts["/rdRichValueStructure"]))
                      if parts["/rdRichValueStructure"] else None)
        relations = (parse_tree(archive.read(parts["/richValueRel"]))
                     if parts["/richValueRel"] else None)
    except etree.XMLSyntaxError:
        return {}

    # For each rich value, a picture (picture number → relationship → file) or the displayed text. The structure (list of key names)
    # and the values (v) are paired by order
    keys = [[key.get("n", "") for key in structure.iterchildren(f"{{{_RICH_DATA}}}k")]
            for structure in (structures.iterchildren(f"{{{_RICH_DATA}}}s") if structures is not None else ())]
    # Relationships that cannot be read are treated as absent (`_part_relations`): the pictures are left blank with the warning
    # and the data types are kept. They rejected the whole workbook
    # (Pinned by: test_audit_spreadsheet.py::TestDamagedRichValueRelationships).
    targets = _part_relations(archive, names, parts["/richValueRel"]) if relations is not None else {}
    pictures = [targets.get(relation.get(_RELATIONSHIP_ID, ""), "")
                for relation in (relations.iterchildren(f"{{{_RICH_VALUE_RELS}}}rel") if relations is not None else ())]
    rich: list[object] = []
    for value in values.iterchildren(f"{{{_RICH_DATA}}}rv"):
        structure = _list_item(keys, value.get("s")) or []
        fields = dict(zip(structure, (item.text or "" for item in value.iterchildren(f"{{{_RICH_DATA}}}v")), strict=False))
        picture = _list_item(pictures, fields.get(_RICH_PICTURE_KEY))
        rich.append(_CellPicture(picture, fields.get("Text") or None) if picture else fields.get("_DisplayString"))

    # The cell's vm-th value metadata → metadata type (1-based) and the future metadata index of that type → rich value index of rvb
    main = f"{{{_SPREADSHEET_MAIN}}}"
    types = [None, *(kind.get("name") for kind in metadata.iterfind(f"{main}metadataTypes/{main}metadataType"))]
    blocks = {future.get("name"): [next((item.get("i") for item in block.iter(f"{{{_RICH_DATA}}}rvb")), None)
                                   for block in future.iterchildren(f"{main}bk")]
              for future in metadata.iterchildren(f"{main}futureMetadata")}
    found: dict[str, object] = {}
    for number, block in enumerate(metadata.iterfind(f"{main}valueMetadata/{main}bk"), start=1):
        record = block.find(f"{main}rc")
        if record is None:
            continue
        index = _list_item(blocks.get(_list_item(types, record.get("t")), []), record.get("v"))
        value = _list_item(rich, index)
        if value is not None:
            found[str(number)] = value
    return found


def _list_item(items: list[T], index: str | None) -> T | None:
    """`items[int(index)]`. None if the number is not decimal (including a very long number) or is out of range."""
    number = decimal_int(index.strip() if index is not None else None, None)
    return items[number] if number is not None and number < len(items) else None


def _cell_picture_text(picture: _CellPicture, archive: zipfile.ZipFile, names: set[str], pictures: dict[str, bytes],
                       extraction: Extraction, options: ConvertOptions) -> str:
    """A picture in a cell → the placeholder to put in that cell. Blank if pictures are not extracted by the options or the picture
    file is missing. The same picture file is decompressed only once."""
    if not options.extract_images or picture.path not in names:
        return ""
    if picture.path not in pictures:
        pictures[picture.path] = archive.read(picture.path)
    return extraction.add_image(pictures[picture.path], alt=picture.alt)


def _picture_reference_bytes(archive: zipfile.ZipFile) -> int:
    """The amount an openpyxl full load actually decompresses because of pictures: for every picture reference (`r:embed`) in the
    drawing XML the sheets point to through relationships, add the uncompressed size of that picture file.

    Counted the way openpyxl does it, by following the sheet relationships and parsing the XML. Counting with regular expressions
    or fixed paths could be evaded with single quotes, whitespace, character references or drawing files at other paths.
    """
    names = set(archive.namelist())
    sizes = {info.filename: info.file_size for info in archive.infolist()}
    sheets = {name for name in names if name.startswith("xl/worksheets/") and name.endswith(".xml")}
    sheets |= {path for path in _related(archive, names, _workbook_path(archive, names)).values() if path.endswith(".xml")}

    # A part is looked through once, however many relationships name it, and what it embeds is counted for each: 5,000
    # that name one drawing of 200,000 elements, a workbook of 21 KB, took 17 minutes
    # (Pinned by: test_audit_spreadsheet.py::TestPartsReferencedManyTimes)
    counted: dict[str, int] = {}
    total = 0
    for sheet in sheets & names:
        # Parts the workbook points to that are not sheets are looked at too, and openpyxl never reads their relationships: ones
        # that cannot be read count nothing (Pinned by: test_audit_spreadsheet.py::TestDamagedRichValueRelationships)
        for part in _part_relations(archive, names, sheet).values():
            if part == sheet or part not in names or not part.endswith(".xml"):
                continue
            if part not in counted:
                counted[part] = _embedded_bytes(archive, names, part, sizes)
            total += counted[part]
    return total


def _embedded_bytes(archive: zipfile.ZipFile, names: set[str], part: str, sizes: dict[str, int]) -> int:
    """The uncompressed sizes of the pictures a part embeds, each added as often as it is embedded."""
    media = _part_relations(archive, names, part)
    if not media:
        # nothing it embeds can be a picture: the records of a pivot cache, a million tags in a real workbook,
        # were parsed here to find none (Pinned by: test_xlsx_markup_budget.py::TestPartsNoTreeIsBuiltOf)
        return 0
    data = archive.read(part)
    if b"embed" not in data and b"\x00" not in data[:64] and is_plain(data[:HEAD_BYTES]):
        # It embeds nothing: a pivot table has relationships, to its cache, and 560,000 row items, and was
        # parsed here to find no picture. The name of the attribute is looked for in the bytes, which show it
        # unless the part is UTF-16 or UTF-32 (a zero byte at its start) or states an encoding that hides
        # letters (UTF-7); then it is parsed as before
        # (Pinned by: test_xlsx_markup_budget.py::TestPartsLookedAtAndDropped)
        return 0
    try:
        root = parse_tree(data)
    except etree.XMLSyntaxError:
        return 0  # openpyxl cannot read it either
    return sum(sizes.get(media.get(element.get(_EMBED), ""), 0) for element in root.iter()
               if element.get(_EMBED) is not None)


def _related(archive: zipfile.ZipFile, names: set[str], source: str, kind: str | None = None) -> dict[str, str]:
    """Relationship id of the source part → target part path. With `kind`, only relationships whose Type ends with it.

    The target of a relationship marked `TargetMode="External"` is an address, not a part name: it is taken as written and
    never percent-decoded. Decoded like the others, the linked picture of a drawing whose address `im%61ge1.png` only
    decodes to the name of a part was read as that part. A target that names a part as written is still read: a chart or a
    comments part whose relationship a producer marked External by mistake would otherwise be lost
    (Pinned by: test_office_robustness.py::TestExternalTargetsAreNotParts)."""
    folder, name = posixpath.split(source)
    rels_path = f"{folder}/_rels/{name}.rels"
    if rels_path not in names:
        return {}

    root = parse_tree(archive.read(rels_path))
    targets = {}
    for relationship in root.iter(_RELATIONSHIPS):
        if kind is not None and not relationship.get("Type", "").endswith(kind):
            continue
        target = relationship.get("Target", "")
        path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
        external = relationship.get("TargetMode") == "External"
        targets[relationship.get("Id", "")] = path if external else named_part(path, names.__contains__)
    return targets


def _part_relations(archive: zipfile.ZipFile, names: set[str], part: str, kind: str | None = None) -> dict[str, str]:
    """Relationships of a part only the converter reads, such as a drawing — if the relationships file is corrupted they are treated
    as absent. Only that part's pictures and charts are lost (`_drawing_blocks` warns; text boxes remain) and the whole workbook is
    not rejected. Pinned by: test_spreadsheet_damaged_parts.py::TestDamagedDrawingRelationships
    A sheet's own relationships are read the same way: openpyxl is kept from following them while reading
    (`_dependents_left_to_openpyxl`), and only the comments, drawings and form controls they lead to are lost, with the warning of
    `extract_xlsx` (`_relations_damaged`; Pinned by: test_spreadsheet_damaged_parts.py::TestDamagedSheetRelationships)."""
    try:
        return _related(archive, names, part, kind)
    except etree.XMLSyntaxError:
        return {}


def _parts_named(archive: zipfile.ZipFile, names: set[str], sheet_path: str, kind: str) -> list[str]:
    """The parts of a kind a sheet names that the workbook has, each once: a sheet has its drawing and its comments once
    however many relationships name them (Pinned by: test_audit_spreadsheet.py::TestPartsReferencedManyTimes)."""
    return [path for path in dict.fromkeys(_part_relations(archive, names, sheet_path, kind).values()) if path in names]


def _relations_damaged(archive: zipfile.ZipFile, names: set[str], part: str) -> bool:
    """Whether the part has a relationships file that cannot be read as XML."""
    try:
        _related(archive, names, part)
    except etree.XMLSyntaxError:
        return True
    return False
