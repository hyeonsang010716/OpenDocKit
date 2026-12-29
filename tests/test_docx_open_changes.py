"""The warning about tracked changes of a DOCX that nobody accepted or rejected yet."""

import pytest

from opendockit import convert
from tests.test_office import _docx_with_body, _paragraph


_BY = 'w:id="1" w:author="A" w:date="2026-01-01T00:00:00Z"'
_MC = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'


def _run(text: str, tag: str = "t") -> str:
    return f'<w:r><w:{tag} xml:space="preserve">{text}</w:{tag}></w:r>'


def _changes(body: str) -> tuple[str, list[str]]:
    result = convert(_docx_with_body(body), "a.docx")
    assert set(result.warning_codes) <= {"changes_accepted"}
    return result.text, result.warnings


def _warning(inserted: int, deleted: int) -> list[str]:
    return [f"The document has tracked changes that were neither accepted nor rejected ({inserted} insertion(s), {deleted} "
            "deletion(s)): the text is that with every change accepted."]


def test_open_changes_are_counted_and_the_text_is_the_final_version():
    text, warnings = _changes(f"<w:p>{_run('Pay within ')}<w:del {_BY}>{_run('30', 'delText')}</w:del><w:ins {_BY}>{_run('90')}</w:ins>"
                              f"{_run(' days.')}</w:p>")
    assert text == "Pay within 90 days." and warnings == _warning(1, 1)


def test_a_moved_text_is_an_insertion_and_a_deletion():
    text, warnings = _changes(f"<w:p><w:moveFrom {_BY}>{_run('Moved.')}</w:moveFrom>{_run('Stays.')}</w:p>"
                              f"<w:p><w:moveTo {_BY}>{_run('Moved.')}</w:moveTo></w:p>")
    assert text == "Stays.\n\nMoved." and warnings == _warning(1, 1)


def test_a_deleted_row_of_a_table_is_a_deletion():
    rows = "".join(f"<w:tr>{change}<w:tc>{_paragraph(text)}</w:tc><w:tc>{_paragraph('1')}</w:tc></w:tr>"
                   for text, change in (("Kept", ""), ("Gone", f"<w:trPr><w:del {_BY}/></w:trPr>")))
    text, warnings = _changes(f"<w:tbl>{rows}</w:tbl>")
    assert "Gone" not in text and warnings == _warning(0, 1)


@pytest.mark.parametrize("body", [
    _paragraph("Nothing was changed."),
    f"<w:p><w:pPr><w:rPr><w:ins {_BY}/></w:rPr></w:pPr>{_run('The end of the paragraph.')}</w:p>",
    f"<w:p><w:r><w:rPr><w:b/><w:rPrChange {_BY}><w:rPr/></w:rPrChange></w:rPr><w:t>The format.</w:t></w:r></w:p>",
    f"<w:p>{_run('Nothing in it.')}<w:ins {_BY}/><w:ins {_BY}>{_run('')}</w:ins></w:p>",
])
def test_no_warning_where_no_text_was_changed(body: str):
    assert _changes(body)[1] == []


def test_a_change_repeated_in_a_compatibility_copy_counts_once():
    change = f"<w:ins {_BY}>{_run('New.')}</w:ins>"
    body = f'<w:p>{change}<mc:AlternateContent {_MC}><mc:Choice Requires="wps"/><mc:Fallback>{change}</mc:Fallback></mc:AlternateContent></w:p>'
    assert _changes(body)[1] == _warning(1, 0)
