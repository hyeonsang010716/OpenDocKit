"""`SUPPORTED_EXTENSIONS` and `IMAGE_EXTENSIONS`: a host that admits uploads by their name reads what this library reads
from these sets. Every extension of them is converted here from a sample built in memory and named with it, and the samples
are exactly the extensions: one added to a set without a sample, or a sample left behind, fails (Pinned by: this module;
detect.py)."""

from collections.abc import Callable
import importlib.util
from io import BytesIO
import json
import zipfile

from PIL import features
import pytest

from opendockit import IMAGE_EXTENSIONS, SUPPORTED_EXTENSIONS, DocumentFormat, convert, detect_format
from opendockit.detect import _CODE_EXTENSIONS
from opendockit.extractors import legacy
from opendockit.extractors.hwp import TAG_PARA_HEADER, TAG_PARA_TEXT
from tests import builder
from tests.test_hwp import _fake_hwp


@pytest.fixture(autouse=True)
def _no_libreoffice(monkeypatch):
    """The sets promise what a host reads without LibreOffice: `.doc` and `.ppt` by the built-in readers."""
    monkeypatch.setattr(legacy, "find_soffice", lambda: None)



_WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
_SLIDES = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
_SHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"


def _retyped(data: bytes, old: str, new: str) -> bytes:
    """An Office package with the content type of its main part changed: a macro-enabled document, a template, a show."""
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            part = source.read(item.filename)
            if item.filename == "[Content_Types].xml":
                assert old.encode() in part
                part = part.replace(old.encode(), new.encode())
            target.writestr(item, part)
    return out.getvalue()


def _odf(kind: str, *, template: bool = False) -> bytes:
    body = {"text": "<office:text><text:p>Sample words</text:p></office:text>",
            "spreadsheet": '<office:spreadsheet><table:table table:name="S"><table:table-row><table:table-cell office:value-type="string">'
                           "<text:p>Sample words</text:p></table:table-cell></table:table-row></table:table></office:spreadsheet>",
            "presentation": '<office:presentation><draw:page draw:name="p1"><draw:frame><draw:text-box><text:p>Sample words</text:p>'
                            "</draw:text-box></draw:frame></draw:page></office:presentation>"}[kind]
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("mimetype", f"application/vnd.oasis.opendocument.{kind}{'-template' if template else ''}",
                         compress_type=zipfile.ZIP_STORED)
        archive.writestr("content.xml", '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                         'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
                         'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
                         'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0">'
                         f"<office:body>{body}</office:body></office:document-content>")
        archive.writestr("META-INF/manifest.xml", "<manifest/>")
    return out.getvalue()


def _epub() -> bytes:
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
                         '<rootfiles><rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        archive.writestr("c.opf", '<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><manifest>'
                         '<item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/></spine>'
                         "</package>")
        archive.writestr("a.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Sample words</p></body></html>')
    return out.getvalue()


def _hwp() -> bytes:
    records = builder.hwp_record(TAG_PARA_HEADER, 0, builder.hwp_para_header()) + builder.hwp_record(
        TAG_PARA_TEXT, 1, builder.hwp_text("Sample words"))
    return _fake_hwp(None, sections=[records])


_MAIL = ("From: a@example.com\r\nTo: b@example.com\r\nSubject: Sample words\r\nMIME-Version: 1.0\r\n"
         "Content-Type: text/plain; charset=utf-8\r\n\r\nThe body of the mail.\r\n")
_MHTML = ('MIME-Version: 1.0\r\nContent-Type: multipart/related; boundary="b"\r\n\r\n--b\r\nContent-Type: text/html; charset=utf-8\r\n'
          "Content-Location: http://site.example/a.html\r\n\r\n<html><body><p>Sample words</p></body></html>\r\n--b--\r\n")
_XML_SPREADSHEET = ('<?xml version="1.0"?><?mso-application progid="Excel.Sheet"?>'
                    '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
                    'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet ss:Name="S"><Table><Row>'
                    '<Cell><Data ss:Type="String">Sample words</Data></Cell></Row></Table></Worksheet></Workbook>')
_NOTEBOOK = json.dumps({"cells": [{"cell_type": "markdown", "metadata": {}, "source": ["Sample words"]}], "metadata": {},
                        "nbformat": 4, "nbformat_minor": 5})

_SAMPLES: dict[str, Callable[[], bytes]] = {
    ".docx": builder.docx_bytes,
    ".docm": lambda: _retyped(builder.docx_bytes(), _WORD, "application/vnd.ms-word.document.macroEnabled.main+xml"),
    ".dotx": lambda: _retyped(builder.docx_bytes(), _WORD,
                              "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml"),
    ".dotm": lambda: _retyped(builder.docx_bytes(), _WORD, "application/vnd.ms-word.template.macroEnabledTemplate.main+xml"),
    ".pptx": builder.pptx_bytes,
    ".pptm": lambda: _retyped(builder.pptx_bytes(), _SLIDES, "application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml"),
    ".potx": lambda: _retyped(builder.pptx_bytes(), _SLIDES,
                              "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml"),
    ".ppsx": lambda: _retyped(builder.pptx_bytes(), _SLIDES,
                              "application/vnd.openxmlformats-officedocument.presentationml.slideshow.main+xml"),
    ".xlsx": builder.xlsx_bytes,
    ".xlsm": lambda: _retyped(builder.xlsx_bytes(), _SHEET, "application/vnd.ms-excel.sheet.macroEnabled.main+xml"),
    ".xltx": lambda: _retyped(builder.xlsx_bytes(), _SHEET,
                              "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml"),
    ".xls": lambda: builder.xls_bytes([("Sheet1", [["Sample", "words"]], b"")]),
    ".doc": lambda: builder.doc_bytes([("Sample words", 0, "para")]),
    ".ppt": lambda: builder.ppt_bytes([("Sample words", [], None)]),
    ".rtf": lambda: b"{\\rtf1\\ansi Sample words\\par}",
    ".odt": lambda: _odf("text"), ".ods": lambda: _odf("spreadsheet"), ".odp": lambda: _odf("presentation"),
    ".ott": lambda: _odf("text", template=True), ".ots": lambda: _odf("spreadsheet", template=True),
    ".otp": lambda: _odf("presentation", template=True),
    ".hwp": _hwp,
    ".hwpx": lambda: builder.hwpx_bytes("<hp:p><hp:run><hp:t>Sample words</hp:t></hp:run></hp:p>"),
    ".pdf": builder.pdf_bytes,
    ".epub": _epub,
    ".html": lambda: b"<html><body><p>Sample words</p></body></html>",
    ".htm": lambda: b"<html><body><p>Sample words</p></body></html>",
    ".xhtml": lambda: b'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Sample words</p></body></html>',
    ".mht": _MHTML.encode, ".mhtml": _MHTML.encode,
    ".eml": _MAIL.encode,
    ".mbox": lambda: ("From a@example.com Mon Jan  1 00:00:00 2024\r\n" + _MAIL
                      + "\r\nFrom a@example.com Mon Jan  1 00:01:00 2024\r\n" + _MAIL).encode(),
    ".xml": _XML_SPREADSHEET.encode,
    ".ipynb": _NOTEBOOK.encode,
    ".csv": lambda: b"name,value\nSample words,1\n", ".tsv": lambda: b"name\tvalue\nSample words\t1\n",
    ".txt": lambda: b"Sample words\n", ".md": lambda: b"# Sample words\n", ".markdown": lambda: b"# Sample words\n",
    ".rst": lambda: b"Sample words\n============\n", ".tex": lambda: b"\\section{Sample words}\n",
    ".patch": lambda: b"--- a/x\n+++ b/x\n@@ -1 +1 @@\n-Sample\n+Sample words\n",
    ".diff": lambda: b"--- a/x\n+++ b/x\n@@ -1 +1 @@\n-Sample\n+Sample words\n",
    **{extension: (lambda: b"Sample words = 1\n") for extension in _CODE_EXTENSIONS},
}
_PICTURES = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".jpe": "JPEG", ".jfif": "JPEG", ".gif": "GIF", ".bmp": "BMP",
             ".tif": "TIFF", ".tiff": "TIFF", ".webp": "WEBP", ".heic": "HEIF", ".heif": "HEIF", ".avif": "AVIF"}


def test_every_supported_extension_has_a_sample_and_every_sample_an_extension():
    assert set(_SAMPLES) == SUPPORTED_EXTENSIONS
    assert set(_PICTURES) == IMAGE_EXTENSIONS
    assert not SUPPORTED_EXTENSIONS & IMAGE_EXTENSIONS
    assert all(extension == extension.lower() and extension.startswith(".") for extension in SUPPORTED_EXTENSIONS | IMAGE_EXTENSIONS)


# The word each sample holds: the samples of `tests.builder` are Korean documents, the others say 'Sample words'
_WORDS = {**dict.fromkeys((".docx", ".docm", ".dotx", ".dotm"), "본문"), **dict.fromkeys((".pptx", ".pptm", ".potx", ".ppsx"), "사업 계획"),
          **dict.fromkeys((".xlsx", ".xlsm", ".xltx"), "매출"), ".pdf": "보고서"}


@pytest.mark.parametrize("extension", sorted(_SAMPLES))
def test_a_file_of_a_supported_extension_is_read_into_text(extension):
    result = convert(_SAMPLES[extension](), f"sample{extension}")

    assert _WORDS.get(extension, "sample") in result.text.lower()
    assert result.format is not DocumentFormat.IMAGE


@pytest.mark.parametrize("extension", sorted(_PICTURES))
def test_a_file_of_a_picture_extension_is_a_picture(extension):
    if _PICTURES[extension] == "HEIF" and importlib.util.find_spec("pillow_heif") is None:
        pytest.skip("needs the heic extra")
    if _PICTURES[extension] == "AVIF" and not features.check("avif"):
        pytest.skip("this build of Pillow writes no AVIF")
    if _PICTURES[extension] == "HEIF":
        import pillow_heif

        pillow_heif.register_heif_opener()
    data = builder.png_bytes(image_format=_PICTURES[extension])

    assert detect_format(data, f"sample{extension}") is DocumentFormat.IMAGE
    assert convert(data, f"sample{extension}").text.startswith("[Image]")
