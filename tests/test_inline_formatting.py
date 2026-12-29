"""Hyperlinks and bold / italic kept as Markdown in DOCX, PPTX and HTML (`ConvertOptions.keep_links`, `keep_emphasis`).

Both options are on by default. The decisions pinned here are recorded in docs/decisions/inline-formatting.md. Documents are built
in memory: DOCX and PPTX with python-docx / python-pptx plus the XML those libraries cannot write, HTML as text.
"""

from io import BytesIO

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE
from lxml import etree
from pptx import Presentation
from pptx.util import Inches
import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors import html as html_extractor
from opendockit.extractors._inline import (
    BLOCK_INSIDE,
    BOLD_OFF,
    BOLD_ON,
    LINK_ON,
    LINK_OPEN,
    SUBSCRIPT,
    SUPERSCRIPT,
    format_script,
    link_close,
    link_off,
    link_target,
    mark_emphasis,
    merge_emphasis_marks,
    plain_inline,
    resolve_inline,
)
from tests import builder
from tests.timing import fastest


_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_PLAIN = ConvertOptions(keep_links=False, keep_emphasis=False)


def _docx(body: str, *, links: dict[str, str] | None = None, styles: str = "") -> bytes:
    """A DOCX whose body is given as WordprocessingML. `links` maps a name to an address: an external hyperlink relationship is
    made for each and `{name}` in the body is replaced by its relationship id. `styles` is appended to the style definitions."""
    def fragment(xml: str) -> list:
        return list(etree.fromstring(f'<root xmlns:w="{_W}" xmlns:r="{_R}">{xml}</root>'))

    document = Document()
    for name, address in (links or {}).items():
        body = body.replace(f"{{{name}}}", document.part.relate_to(address, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
    section = document.element.body[-1]
    for element in fragment(body):
        section.addprevious(element)
    for element in fragment(styles):
        document.styles.element.append(element)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _run(text: str, properties: str = "") -> str:
    return f'<w:r><w:rPr>{properties}</w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>'


def _bold(text: str) -> str:
    return _run(text, "<w:b/>")


def _italic(text: str) -> str:
    return _run(text, "<w:i/>")


def _paragraph(*runs: str, style: str = "") -> str:
    properties = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{properties}{''.join(runs)}</w:p>"


def _link(name: str, *runs: str) -> str:
    return f'<w:hyperlink r:id="{{{name}}}">{"".join(runs)}</w:hyperlink>'


def _table(*rows: list[str]) -> str:
    """A table whose cells are given as paragraph XML."""
    return "<w:tbl>" + "".join("<w:tr>" + "".join(f"<w:tc>{cell}</w:tc>" for cell in row) + "</w:tr>" for row in rows) + "</w:tbl>"


def _docx_text(body: str, options: ConvertOptions | None = None, **parts: object) -> str:
    return convert(_docx(body, **parts), "a.docx", options).text


def _html_text(html: str, options: ConvertOptions | None = None) -> str:
    return convert(html.encode(), "a.html", options).text


def _deck(build) -> bytes:
    """A one-slide deck; `build(slide)` adds the shapes."""
    presentation = Presentation()
    build(presentation.slides.add_slide(presentation.slide_layouts[5]))
    buffer = BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def _text_box(slide: object, *runs: tuple[str, dict]) -> object:
    """A text box with one paragraph; each run is (text, {"bold": …, "italic": …, "link": address})."""
    paragraph = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(6), Inches(1)).text_frame.paragraphs[0]
    _add_runs(paragraph, runs)
    return paragraph


def _add_runs(paragraph: object, runs: tuple[tuple[str, dict], ...]) -> None:
    for text, look in runs:
        run = paragraph.add_run()
        run.text = text
        if "bold" in look:
            run.font.bold = look["bold"]
        if "italic" in look:
            run.font.italic = look["italic"]
        if "link" in look:
            run.hyperlink.address = look["link"]


class TestLinkTargets:
    """Which addresses become a link, and how an address is written so that it cannot end the link early."""

    @pytest.mark.parametrize("address", ["https://example.com/a", "http://example.com", "HTTPS://Example.com/Path",
                                          "mailto:team@example.com", "  https://example.com/a  "])
    def test_http_https_and_mailto_addresses_are_kept(self, address):
        assert link_target(address) == address.strip()

    @pytest.mark.parametrize("address", ["", None, "   ", "/docs/guide.html", "guide.html", "../up", "#section", "//example.com/x",
                                          "javascript:alert(1)", "JavaScript:void(0)", "file:///etc/passwd", "data:text/html,x",
                                          "ftp://example.com/f", "tel:+82-2-000-0000", "https://", "mailto:", "vbscript:x"])
    def test_other_addresses_are_not_links(self, address):
        """A relative address or a fragment points nowhere outside the original page, and a script, file or data address must not
        become something the reader of the Markdown can follow."""
        assert link_target(address) is None

    def test_characters_that_would_break_the_markdown_are_percent_encoded(self):
        """`)` ends the link, a space ends the address, `<` `>` open an autolink, `|` splits a table row and a backslash escapes
        the character after it. Whitespace of any kind (a line break, a non-breaking space) is encoded too — the cleanup step
        would turn it into a plain space."""
        assert (link_target("https://example.com/a (b)/<c>|d\\e\tf\ng\u00a0h")
                == "https://example.com/a%20%28b%29/%3Cc%3E%7Cd%5Ce%09f%0Ag%C2%A0h")

    def test_korean_address_is_kept_readable(self):
        assert link_target("https://ko.example.com/문서/보고서?연도=2024") == "https://ko.example.com/문서/보고서?연도=2024"

    def test_text_that_closes_the_link_cannot_point_it_somewhere_else(self):
        """Link text `여기](https://evil.example) [x` would end the link early and start a second one with an address the
        document's author chose as text. Brackets that are unbalanced or followed by `(` or `[` are escaped."""
        marked = f"{LINK_OPEN}여기](https://evil.example) [x{link_close('https://good.example/')}"

        assert resolve_inline(marked) == "[여기\\](https://evil.example) \\[x](https://good.example/)"

    def test_a_link_written_out_inside_link_text_is_escaped(self):
        marked = f"{LINK_OPEN}보기 [원문](https://evil.example) 참고{link_close('https://good.example/')}"

        assert resolve_inline(marked) == "[보기 \\[원문\\](https://evil.example) 참고](https://good.example/)"

    def test_balanced_brackets_in_link_text_stay(self):
        marked = f"{LINK_OPEN}보고서 [1] 보기{link_close('https://good.example/')}"

        assert resolve_inline(marked) == "[보고서 [1] 보기](https://good.example/)"

    def test_backslash_at_the_end_of_link_text_does_not_escape_the_bracket(self):
        marked = f"{LINK_OPEN}C:\\문서\\{link_close('https://good.example/')}"

        assert resolve_inline(marked) == "[C:\\문서\\\\](https://good.example/)"

    def test_marks_can_be_taken_out_again(self):
        """`plain_inline` gives the text the paragraph had before the options existed — the extractors decide what a paragraph is
        (empty, a heading) from it."""
        marked = merge_emphasis_marks(f"{mark_emphasis('굵게', True, False)} {LINK_OPEN}링크{link_close('https://a.example/')}")

        assert plain_inline(marked) == "굵게 링크"
        assert resolve_inline("표시 없는 문장") == "표시 없는 문장"


class TestDocxLinks:
    def test_hyperlink_with_an_external_relationship_is_a_link(self):
        body = _paragraph(_run("배포 전에 "), _link("guide", _run("배포 안내서")), _run("를 읽습니다."))

        text = _docx_text(body, links={"guide": "https://example.com/release-guide"})

        assert text == "배포 전에 [배포 안내서](https://example.com/release-guide)를 읽습니다."

    def test_link_split_into_several_runs_is_one_link(self):
        """Word splits link text into runs (spelling marks, a change of font). Each run must not become its own link."""
        body = _paragraph(_link("guide", _run("배포 "), _run("안내"), _run("서")), _run(" 참고"))

        assert _docx_text(body, links={"guide": "https://example.com/guide"}) == "[배포 안내서](https://example.com/guide) 참고"

    def test_bookmark_is_appended_as_the_fragment(self):
        body = _paragraph(f'<w:hyperlink r:id="{{guide}}" w:anchor="설치">{_run("설치 절")}</w:hyperlink>')

        assert _docx_text(body, links={"guide": "https://example.com/guide"}) == "[설치 절](https://example.com/guide#설치)"

    def test_jump_inside_the_document_and_a_broken_relationship_stay_text(self):
        """A w:hyperlink with only a bookmark (w:anchor) jumps inside the document; a relationship id that does not exist is a
        damaged file. Neither has an address to keep."""
        body = _paragraph(f'<w:hyperlink w:anchor="chapter2">{_run("2장")}</w:hyperlink>', _run(" / "),
                          f'<w:hyperlink r:id="rId999">{_run("끊긴 링크")}</w:hyperlink>')

        assert _docx_text(body) == "2장 / 끊긴 링크"

    @pytest.mark.parametrize("address", ["guide.docx", "file:///C:/docs/guide.docx", "javascript:alert(1)", "#top"])
    def test_external_relationship_to_something_other_than_a_web_address_stays_text(self, address):
        body = _paragraph(_link("target", _run("안내서")))

        assert _docx_text(body, links={"target": address}) == "안내서"

    def test_hyperlink_field_code_is_a_link(self):
        """Older documents and some generators write a link as a field: `HYPERLINK "address"` between fldChar begin and separate,
        the visible text up to fldChar end."""
        field = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> HYPERLINK '
                 '"https://example.com/notice" \\o "공지" </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>'
                 f'{_run("공지 ")}{_run("사항")}<w:r><w:fldChar w:fldCharType="end"/></w:r>')

        assert _docx_text(_paragraph(_run("자세한 내용은 "), field, _run(" 참고"))) == "자세한 내용은 [공지 사항](https://example.com/notice) 참고"

    def test_simple_hyperlink_field_is_a_link(self):
        body = _paragraph(f'<w:fldSimple w:instr=" HYPERLINK &quot;https://example.com/faq&quot; ">{_run("자주 묻는 질문")}</w:fldSimple>')

        assert _docx_text(body) == "[자주 묻는 질문](https://example.com/faq)"

    def test_hyperlink_field_to_a_bookmark_or_without_an_end_stays_text(self):
        """`HYPERLINK \\l "bookmark"` jumps inside the document. A field that never ends (a damaged file) must not swallow the
        rest of the paragraph or leave half a link."""
        jump = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> HYPERLINK \\l "chapter2" </w:instrText></w:r>'
                f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>{_run("2장")}<w:r><w:fldChar w:fldCharType="end"/></w:r>')
        open_field = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> HYPERLINK "https://example.com/x" '
                      f'</w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>{_run("끝나지 않는 필드")}')

        assert _docx_text(_paragraph(jump) + _paragraph(open_field)) == "2장\n\n끝나지 않는 필드"

    def test_link_whose_text_is_its_address_stays_the_bare_address(self):
        """`[https://a.example](https://a.example)` says the same thing twice. The same for a mail address linked to itself."""
        body = (_paragraph(_link("site", _run("https://example.com/docs")), _run(" 와 "), _link("mail", _run("team@example.com")))
                + _paragraph(_link("slash", _run("https://example.com"))))

        text = _docx_text(body, links={"site": "https://example.com/docs", "mail": "mailto:team@example.com",
                                       "slash": "https://example.com/"})

        assert text == "https://example.com/docs 와 team@example.com\n\nhttps://example.com"

    def test_link_around_a_picture_keeps_the_picture_and_writes_no_link(self):
        """A picture placeholder becomes a block below its line, so `[picture](url)` would be left as `[](url)`."""
        document = Document()
        document.add_picture(BytesIO(builder.png_bytes()))
        rel_id = document.part.relate_to("https://example.com/chart", RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
        run = document.paragraphs[0].runs[0]._r
        hyperlink = etree.SubElement(run.getparent(), f"{{{_W}}}hyperlink")
        hyperlink.set(f"{{{_R}}}id", rel_id)
        hyperlink.append(run)
        buffer = BytesIO()
        document.save(buffer)

        result = convert(buffer.getvalue(), "a.docx")

        assert result.text == "[Image]"
        assert len(result.images) == 1

    def test_picture_at_the_edge_of_a_link_stays_outside_the_brackets(self):
        marked = f"{LINK_OPEN} ⟦IMG:abc:1⟧ 차트 보기{link_close('https://example.com/chart')}"

        assert resolve_inline(marked) == " ⟦IMG:abc:1⟧ [차트 보기](https://example.com/chart)"

    def test_link_in_a_heading_a_list_item_and_a_table_cell(self):
        body = (_paragraph(_link("a", _run("개요")), style="Heading1")
                + _paragraph(_link("a", _run("목록 링크")), style="ListBullet")
                + _table([_paragraph(_run("항목")), _paragraph(_run("출처"))],
                         [_paragraph(_run("매출")), _paragraph(_link("b", _run("통계청")))]))

        text = _docx_text(body, links={"a": "https://example.com/a", "b": "https://example.com/q?a=1|2"})

        assert text == ("# [개요](https://example.com/a)\n\n- [목록 링크](https://example.com/a)\n\n"
                        "| 항목 | 출처 |\n| --- | --- |\n| 매출 | [통계청](https://example.com/q?a=1%7C2) |")

    def test_link_in_a_footnote_uses_the_relationships_of_the_footnote_part(self):
        """Sources are usually cited with a link in a footnote. The relationship id belongs to footnotes.xml, not to the body."""
        notes = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:footnotes xmlns:w="{_W}" xmlns:r="{_R}">'
                 f'<w:footnote w:id="2"><w:p>{_run("출처: ")}<w:hyperlink r:id="rId7">{_run("통계청")}</w:hyperlink></w:p></w:footnote>'
                 "</w:footnotes>")
        note_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                     '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                     f'<Relationship Id="rId7" Type="{RELATIONSHIP_TYPE.HYPERLINK}" Target="https://kostat.example/2024" '
                     'TargetMode="External"/></Relationships>')
        data = builder.zip_with(
            _docx(_paragraph(_run("매출이 늘었다"), '<w:r><w:footnoteReference w:id="2"/></w:r>')),
            edit={"word/_rels/document.xml.rels": lambda xml: xml.replace(
                      "</Relationships>", f'<Relationship Id="rId70" Type="{_R}/footnotes" Target="footnotes.xml"/></Relationships>'),
                  "[Content_Types].xml": lambda xml: xml.replace(
                      "</Types>", '<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-'
                                  'officedocument.wordprocessingml.footnotes+xml"/></Types>')},
            add={"word/footnotes.xml": notes, "word/_rels/footnotes.xml.rels": note_rels})

        assert convert(data, "a.docx").text == "매출이 늘었다[^1]\n\n[^1]: 출처: [통계청](https://kostat.example/2024)"

    def test_links_off_gives_the_text_only(self):
        body = _paragraph(_run("배포 전에 "), _link("guide", _bold("배포 안내서")), _run("를 읽습니다."))
        data = _docx(body, links={"guide": "https://example.com/release-guide"})

        assert convert(data, "a.docx", ConvertOptions(keep_links=False)).text == "배포 전에 **배포 안내서**를 읽습니다."
        assert convert(data, "a.docx", _PLAIN).text == "배포 전에 배포 안내서를 읽습니다."


class TestDocxEmphasis:
    def test_bold_italic_and_both(self):
        body = _paragraph(_run("변경 사항 중 "), _bold("호환성 파괴"), _run("는 "), _italic("이전 안내"), _run("가 필요하고 "),
                          _run("필수", "<w:b/><w:i/>"), _run("입니다."))

        assert _docx_text(body) == "변경 사항 중 **호환성 파괴**는 *이전 안내*가 필요하고 ***필수***입니다."

    @pytest.mark.parametrize(("properties", "piece", "expected"), [
        ("<w:b/>", "<w:noBreakHyphen/>", "**well-known**"),
        ("<w:b/>", '<w:sym w:font="Symbol" w:char="F061"/>', "**wellαknown**"),
        ("<w:strike/>", "<w:noBreakHyphen/>", "~~well-known~~"),
        ("<w:strike/>", '<w:sym w:font="Symbol" w:char="F061"/>', "~~wellαknown~~"),
    ])
    def test_hyphen_and_symbol_inside_a_marked_run_stay_inside_its_span(self, properties, piece, expected):
        """A non-breaking hyphen and a w:sym symbol are written without w:t, so they had no marks and split the run's span:
        `**well**-**known**`, `~~well~~α~~known~~`."""
        body = _paragraph(_run("plain "), f"<w:r><w:rPr>{properties}</w:rPr><w:t>well</w:t>{piece}<w:t>known</w:t></w:r>",
                          _run(" end"))

        assert _docx_text(body) == f"plain {expected} end"

    def test_value_zero_or_false_switches_the_emphasis_off(self):
        body = _paragraph(_run("보통 ", '<w:b w:val="0"/>'), _run("글자 ", '<w:i w:val="false"/>'), _run("굵게", '<w:b w:val="1"/>'),
                          _run(" 기울임", '<w:i w:val="true"/>'), _run(" 끝"))

        assert _docx_text(body) == "보통 글자 **굵게** *기울임* 끝"

    def test_strong_and_emphasis_character_styles_are_emphasis(self):
        """Word's 'Strong' and 'Emphasis' are character styles: the run only names the style. A direct `w:b w:val="0"` on the run
        still switches it off."""
        styles = ('<w:style w:type="character" w:styleId="a5"><w:name w:val="Strong"/><w:rPr><w:b/></w:rPr></w:style>'
                  '<w:style w:type="character" w:styleId="a6"><w:name w:val="Emphasis"/><w:rPr><w:i/></w:rPr></w:style>'
                  '<w:style w:type="character" w:styleId="a7"><w:name w:val="Book Title"/><w:rPr><w:b/></w:rPr></w:style>')
        body = _paragraph(_run("결과는 "), _run("중요", '<w:rStyle w:val="a5"/>'), _run("하고 "), _run("주의", '<w:rStyle w:val="a6"/>'),
                          _run("가 필요하며 "), _run("꺼짐", '<w:rStyle w:val="a5"/><w:b w:val="0"/>'), _run(" 과 "),
                          _run("다른 스타일", '<w:rStyle w:val="a7"/>'), _run(" 은 그대로."))

        assert _docx_text(body, styles=styles) == "결과는 **중요**하고 *주의*가 필요하며 꺼짐 과 다른 스타일 은 그대로."

    def test_boldness_of_a_paragraph_style_is_not_emphasis(self):
        """A paragraph style that is bold (a heading, a title, a custom label style) says what the paragraph is. Its runs carry
        no w:b of their own and must not be marked."""
        styles = ('<w:style w:type="paragraph" w:styleId="Label"><w:name w:val="Label"/><w:rPr><w:b/><w:i/></w:rPr></w:style>')
        body = _paragraph(_run("굵은 문단 스타일의 "), _run("문단"), style="Label") + _paragraph(_run("보통 문단"))

        assert _docx_text(body, styles=styles) == "굵은 문단 스타일의 문단\n\n보통 문단"

    def test_heading_is_not_emphasized(self):
        """Headings are bold by style, and a title typed in bold is still a heading. `# **제목**` is noise."""
        body = _paragraph(_bold("1장 "), _run("개요", "<w:b/><w:i/>"), style="Heading1") + _paragraph(_run("본문 "), _bold("강조"))

        assert _docx_text(body) == "# 1장 개요\n\n본문 **강조**"

    def test_runs_with_the_same_formatting_are_one_span(self):
        """Word splits a sentence into runs at every spelling mark and revision. `**매**\u200b**출**` for one bold word is noise, and
        the space run between two bold words is usually not bold itself."""
        body = _paragraph(_bold("매"), _bold("출 "), _run(" "), _bold("증가"), _run(" 그리고 "), _italic("주의"), _run(" "), _italic("필요"))

        assert _docx_text(body) == "**매출 증가** 그리고 *주의 필요*"

    def test_whitespace_stays_outside_the_marks(self):
        """`** 굵게 **` is not emphasis in Markdown."""
        body = _paragraph(_run("앞"), _bold("  굵게  "), _run("뒤 "), _bold("   "), _italic(" 기울임 "), _run("끝"))

        assert _docx_text(body) == "앞 **굵게** 뒤 *기울임* 끝"

    def test_bold_inside_italic_and_the_other_way_round_nest(self):
        body = _paragraph(_bold("굵게 "), _run("둘 다", "<w:b/><w:i/>"), _bold(" 다시 굵게"), _run(" / "), _italic("기울임 "),
                          _run("둘 다", "<w:b/><w:i/>"), _run(" 끝"))

        assert _docx_text(body) == "**굵게 *둘 다* 다시 굵게** / *기울임* ***둘 다*** 끝"

    def test_line_break_closes_and_reopens_the_span_and_a_bullet_stays_in_front(self):
        """A span must not run across a line break into the next line's bullet: `**- 항목**` is not a list item."""
        body = _paragraph(_run("요약 "), '<w:r><w:rPr><w:b/></w:rPr><w:t>첫 줄</w:t><w:br/><w:t>- 둘째 줄</w:t></w:r>', _run(" 끝"))

        assert _docx_text(body) == "요약 **첫 줄**\n- **둘째 줄** 끝"

    def test_strikethrough_superscript_footnote_and_picture_inside_bold_text(self):
        """Strikethrough nests inside the emphasis, a script stays part of the bold span (`**H_2O**`, not `**H**_2**O**`), and
        a footnote reference is not emphasized."""
        body = _paragraph(_run("값 "), _run("1,000", "<w:b/><w:strike/>"), _run(" "), _bold("H"),
                          _run("2", '<w:b/><w:vertAlign w:val="subscript"/>'), _bold("O 농도"),
                          '<w:r><w:rPr><w:b/></w:rPr><w:footnoteReference w:id="2"/></w:r>', _bold(" 기준"), _run(" 입니다."))

        notes = f'<w:footnotes xmlns:w="{_W}"><w:footnote w:id="2"><w:p><w:r><w:t>출처</w:t></w:r></w:p></w:footnote></w:footnotes>'
        data = builder.zip_with(_docx(body), edit={
            "word/_rels/document.xml.rels": lambda xml: xml.replace(
                "</Relationships>", f'<Relationship Id="rIdNotes" Type="{_R}/footnotes" Target="footnotes.xml"/></Relationships>'),
            "[Content_Types].xml": lambda xml: xml.replace(
                "</Types>", '<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                            'wordprocessingml.footnotes+xml"/></Types>'),
        }, add={"word/footnotes.xml": notes})

        text = convert(data, "a.docx", ConvertOptions(include_footnotes=True)).text

        assert text.split("\n")[0] == "값 **~~1,000~~ H_2O 농도**[^1] **기준** 입니다."

    def test_literal_asterisk_or_backslash_at_the_edge_of_a_span_is_escaped(self):
        """`**주의***` would be read as a longer mark, and `**C:\\dir\\**` as an escaped asterisk."""
        body = (_paragraph(_run("표시 "), _bold("주의*"), _run(" 와 "), _bold("*각주"), _run(" 및 "), _italic("*"), _run(" 끝"))
                + _paragraph(_run("경로 "), _bold("C:\\dir\\"), _run(" 확인")))

        assert _docx_text(body) == "표시 **주의\\*** 와 **\\*각주** 및 *\\** 끝\n\n경로 **C:\\dir\\\\** 확인"

    def test_emphasis_off_gives_the_text_only(self):
        body = _paragraph(_run("변경 사항 중 "), _bold("호환성 파괴"), _run("는 "), _link("a", _italic("이전 안내")), _run("가 필요"))
        data = _docx(body, links={"a": "https://example.com/a"})

        assert convert(data, "a.docx", ConvertOptions(keep_emphasis=False)).text == (
            "변경 사항 중 호환성 파괴는 [이전 안내](https://example.com/a)가 필요")
        assert convert(data, "a.docx", _PLAIN).text == "변경 사항 중 호환성 파괴는 이전 안내가 필요"


class TestWholeBlocks:
    """Bold (or italic) that covers a whole paragraph, list item or table-cell line is how that block is styled — a label, a header
    cell, a slide caption — not a stress inside it. Marked, a quarter of all lines of real slide decks came out as `**…**`."""

    def test_paragraph_that_is_bold_throughout_is_not_marked(self):
        body = (_paragraph(_bold("□ 추진 "), _bold("배경")) + _paragraph(_run("본문에서는 "), _bold("핵심"), _run("만 표시합니다."))
                + _paragraph(_italic("※ 전체가 기울임인 주석")) + _paragraph(_run("전체", "<w:b/><w:i/>"), _bold(" 굵고 일부만 기울임")))

        assert _docx_text(body) == "□ 추진 배경\n\n본문에서는 **핵심**만 표시합니다.\n\n※ 전체가 기울임인 주석\n\n*전체* 굵고 일부만 기울임"

    def test_header_cells_and_label_cells_are_not_marked_and_rows_stay_whole(self):
        """Header cells are bold by convention; marking every one is noise. A cell with some bold words keeps them, and a `|` in
        bold text does not split the row."""
        body = _table([_paragraph(_bold("구분")), _paragraph(_bold("내용"))],
                      [_paragraph(_bold("합계")), _paragraph(_run("매출 "), _bold("1,200|900"), _run(" 억원"))],
                      [_paragraph(_bold("비고")) + _paragraph(_run("둘째 줄은 "), _italic("참고")), _paragraph(_run("-"))])

        assert _docx_text(body) == ("| 구분 | 내용 |\n| --- | --- |\n| 합계 | 매출 **1,200\\|900** 억원 |\n"
                                    "| 비고<br>둘째 줄은 *참고* | - |")

    def test_list_item_and_numbered_line_keep_their_marker_in_front(self):
        body = (_paragraph(_bold("전체가 굵은 항목"), style="ListBullet") + _paragraph(_bold("용어"), _run(": 설명"), style="ListBullet")
                + _paragraph(_bold("1. 손으로 쓴 번호 "), _run("뒤의 설명")))

        assert _docx_text(body) == "- 전체가 굵은 항목\n- **용어**: 설명\n1. **손으로 쓴 번호** 뒤의 설명"


class TestPartOfAWord:
    """Bold on part of a word is styling (a digit in another weight, a decorated initial), and marks inside a word are noise that
    Markdown readers do not agree on. A stressed word followed by its particle is the normal shape of Korean emphasis and stays."""

    def test_part_of_a_word_across_a_link_edge(self):
        """Part of a word is read on the text around it, link brackets or not: `인사` then a link `발령` is one word to the
        reader, and the bold on `발령` is styling as without the link."""
        links = {"u": "https://a.example/x"}

        assert (_docx_text(_paragraph(_run("앞 인사"), _link("u", _bold("발령")), _run(" 뒤")), links=links)
                == "앞 인사[발령](https://a.example/x) 뒤")
        assert (_docx_text(_paragraph(_run("x "), _bold("S"), _link("u", _run("trength")), _run(" y")), links=links)
                == "x S[trength](https://a.example/x) y")

    def test_word_followed_by_its_particle_is_emphasized(self):
        body = _paragraph(_bold("매출"), _run("은 늘고 "), _bold("신규 요금제"), _run("를 도입했으며 "), _italic("배출"), _run("량도 줄었다."))

        assert _docx_text(body) == "**매출**은 늘고 **신규 요금제**를 도입했으며 *배출*량도 줄었다."

    def test_span_that_starts_inside_a_word_is_not_marked(self):
        body = _paragraph(_run("매출 1"), _bold("2"), _run(",345원, 인사"), _italic("발령"), _run(" 공지, 비"), _bold("공개"), _run(" 문서"))

        assert _docx_text(body) == "매출 12,345원, 인사발령 공지, 비공개 문서"
        assert _html_text("<p>매출 1<b>2</b>,345원, 인사<em>발령</em> 공지</p>") == "매출 12,345원, 인사발령 공지"

    def test_single_character_glued_to_the_rest_of_its_word_is_not_marked(self):
        body = _paragraph(_bold("부"), _run("분 강조와 "), _bold("S"), _run("trength, 그리고 "), _bold("값"), _run(" 하나"))

        assert _docx_text(body) == "부분 강조와 Strength, 그리고 **값** 하나"
        assert _html_text("<p><b>한</b>국어와 <b>한국</b>어</p>") == "한국어와 **한국**어"


class TestEmphasisAgainstPunctuation:
    """CommonMark closes `**` after a punctuation mark only before whitespace or punctuation, and opens it before one only after
    them: `**67%**으로` and `**「법」**제15조` showed their asterisks as text (checked with a CommonMark reader). Such a span is not
    marked; with whitespace or a punctuation mark on the other side of the edge it is."""

    def test_control_that_is_written_as_a_quote_counts_as_punctuation(self):
        """U+0094 is written as the quote of Windows-1252 it stands for, and `**67\u201d**으로` would not be closed."""
        assert _docx_text(_paragraph(_bold("67\x94"), _run("으로"))) == "67\u201d으로"

    def test_span_ending_on_punctuation_against_a_word_is_not_marked(self):
        body = _paragraph(_bold("전체의 67%"), _run("으로 늘었고 "), _bold("「개인정보보호법」"), _run("제15조에 따라"))

        assert _docx_text(body) == "전체의 67%으로 늘었고 「개인정보보호법」제15조에 따라"

    def test_span_starting_on_punctuation_after_a_word_is_not_marked(self):
        assert _html_text("<p>근거는 제<b>「법」 제2조</b> 이다</p>") == "근거는 제「법」 제2조 이다"

    def test_span_against_a_link_is_marked(self):
        """A link right after the span is written from `[`, which is punctuation."""
        assert _html_text('<p>전체의 <b>67%</b><a href="https://a.example/">으로</a> 늘었다</p>') == (
            "전체의 **67%**[으로](https://a.example/) 늘었다")

    def test_span_at_the_edge_of_a_link_is_marked(self):
        """Inside a link the span ends against `]` and starts against `[`: `[**67%**](url)으로` is emphasis to a CommonMark reader,
        and it used to be dropped as though `**` stood against `으`."""
        body = "".join((
            _paragraph(_run("근거는 "), _link("a", _bold("「개인정보보호법」")), _run("제15조")),
            _paragraph(_run("근거는 "), _link("a", _run("법 "), _bold("「시행령」")), _run("제2조")),
            _paragraph(_run("근거는 제"), _link("a", _bold("「법」")), _run(" 이다")),
        ))

        assert _docx_text(body, links={"a": "https://a.example/"}) == (
            "근거는 [**「개인정보보호법」**](https://a.example/)제15조\n\n"
            "근거는 [법 **「시행령」**](https://a.example/)제2조\n\n"
            "근거는 제[**「법」**](https://a.example/) 이다")
        assert _html_text('<p>전체의 <a href="https://a.example/"><b>67%</b></a>으로</p>'
                          '<p>전체의 <b><a href="https://a.example/">67%</a></b>으로</p>') == (
            "전체의 [**67%**](https://a.example/)으로\n\n전체의 [**67%**](https://a.example/)으로")

    def test_span_inside_a_link_against_a_word_or_a_bare_address_is_not_marked(self):
        """Away from the brackets, or in a link written as its bare address, the mark stands against the word."""
        assert _html_text('<p>전체의 <a href="https://a.example/"><b>67%</b>는</a> 늘고</p>'
                          '<p>주소 <a href="https://a.example/x%"><b>https://a.example/x%</b></a>으로</p>') == (
            "전체의 [67%는](https://a.example/) 늘고\n\n주소 https://a.example/x%으로")

    def test_combining_mark_counts_as_a_letter_and_a_removed_character_does_not(self):
        """CommonMark reads anything but whitespace and punctuation as a letter here: `**%**́` showed its asterisks. A private-use
        character is removed when the text is cleaned, so the whitespace behind it is what the mark stands against."""
        assert _html_text("<p>앞 <b>%</b>&#x301; 뒤</p><p>앞 <b>%</b>&#xE000; 뒤</p>") == "앞 %\u0301 뒤\n\n앞 **%** 뒤"

    def test_span_with_whitespace_or_punctuation_beyond_its_edge_is_marked(self):
        body = _paragraph(_bold("「개인정보보호법」"), _run(" 제15조, "), _bold("맺음말"), _run(": 언급, "), _bold("(보충)"), _run("."))

        assert _docx_text(body) == "**「개인정보보호법」** 제15조, **맺음말**: 언급, **(보충)**."

    def test_span_judged_as_it_is_written_once_cleaned(self):
        """The marks meet the text as cleaning writes it: a span of private-use bullets only, which cleaning removes, left
        `****`; one in front of a space left `** 추진`, the space no longer at the edge the writer moves it from; a private-use
        character or symbol-font glyph at the span's own edge hid the `%` or `•` the mark meets; and a line separator after a
        span, written as a line break, counted as a letter and dropped a span that closes there."""
        bullet, separator = chr(0xF081), chr(0x2028)

        assert _docx_text(_paragraph(_run("항목 "), _bold(bullet), _run(" 다음 문장"))) == "항목 다음 문장"
        assert _docx_text(_paragraph(_run("비율 "), _bold("67%" + chr(0xE000)), _run("으로 늘었다"))) == "비율 67%으로 늘었다"
        assert _docx_text(_paragraph(_run("앞 "), _bold("법" + chr(0xF0B7)), _run("으로 늘었다"))) == "앞 법•으로 늘었다"
        assert _docx_text(_paragraph(_run("비율 "), _bold("67%"), _run(separator + "다음 줄"))) == "비율 **67%**\n다음 줄"
        assert _docx_text(_paragraph(_run("비율 "), _bold("67%"), _run("\x85다음 줄"))) == "비율 **67%**\n다음 줄"

    def test_each_piece_of_a_span_is_judged_as_it_is_written(self):
        """A span is written apart at every link group, and each piece is judged on its own with what is written next to it:
        a bad piece took a good one's marks with it (`추진[word](url)`), an edge at a link bracket was never looked at
        (`[** 추진**](url)`), a space before a private-use bullet stayed inside the marks (`** 추진 배경**`), and a neighbour
        that cleaning removes hid the word beyond it (`**67%**` + italic U+E000 + `으로`)."""
        bullet, links = chr(0xF081), {"u": "https://a.example/x"}

        assert (_docx_text(_paragraph(_run("앞 "), _bold(bullet + " 추진 "), _link("u", _bold("word")), _run(" 뒤")), links=links)
                == "앞 추진 [**word**](https://a.example/x) 뒤")
        assert (_docx_text(_paragraph(_run("앞 "), _bold("word"), _link("u", _bold(bullet + " 추진")), _run(" 뒤")), links=links)
                == "앞 **word**[ 추진](https://a.example/x) 뒤")
        assert _docx_text(_paragraph(_run("항목"), _bold(f" {bullet} 추진 배경"), _run(" 다음"))) == "항목 추진 배경 다음"
        assert _docx_text(_paragraph(_run("비율 "), _bold("67%"), _italic(chr(0xE000)), _run("으로"))) == "비율 67%으로"
        # bold at the start of an italic span: the rest of the span is the same stressed words, not part of a word
        assert (_docx_text(_paragraph(_run("앞 "), _run("요금제", "<w:b/><w:i/>"), _italic("를 꼭 확인하세요"), _run(" 뒤")))
                == "앞 ***요금제****를 꼭 확인하세요* 뒤")
        # bold that starts before the italic: `**신규 *요금제****를 확인*` cannot close, the glued piece goes unmarked
        assert (_docx_text(_paragraph(_run("앞 "), _bold("신규 "), _run("요금제", "<w:b/><w:i/>"), _italic("를 확인"), _run(" 뒤")))
                == "앞 **신규 *요금제***를 확인 뒤")
        # a link edge is an edge of the words: mid-word bold after it stays unmarked, and two pieces whose marks would touch
        # around a bare address (`**word****https://…**`) do not both keep them
        assert (_docx_text(_paragraph(_run("x 1"), _bold("2"), _link("u", _bold("34")), _run(",5 y")), links=links)
                == "x 12[34](https://a.example/x),5 y")
        assert (_docx_text(_paragraph(_run("앞 "), _bold("word"), _link("b", _bold("https://b.example")), _run(" 뒤")),
                           links={"b": "https://b.example"}) == "앞 **word**https://b.example 뒤")
        # italic is written apart on each side of a bold edge: `*—****67%?***` left `*—*` unclosed
        assert _docx_text(_paragraph(_run("앞 "), _italic("—"), _run("67%?", "<w:b/><w:i/>"), _run(" 뒤"))) == "앞 —***67%?*** 뒤"
        # a private-use bullet first or last in a link still has the bracket on its far side
        assert (_docx_text(_paragraph(_run("앞 제"), _link("u", _run(bullet), _bold("「법」")), _run(" 뒤")), links=links)
                == "앞 제[**「법」**](https://a.example/x) 뒤")
        assert (_docx_text(_paragraph(_run("비율 "), _link("u", _bold("67%"), _run(bullet)), _run("으로 뒤")), links=links)
                == "비율 [**67%**](https://a.example/x)으로 뒤")

    def test_hangul_span_of_private_use_bullets_leaves_no_marks(self):
        from tests.test_hwp_emphasis import _hwpx, _runs

        # a number the Wingdings table does not hold: Hangul draws U+F081 as a circled 1, which is kept (`_hancom_symbols`)
        bullet = chr(0xF021)

        assert convert(_hwpx(_runs((1, bullet), (0, " 추진 배경을 설명한다"))), "a.hwpx").text == "추진 배경을 설명한다"
        assert convert(_hwpx(_runs((1, bullet + " 추진 배경"), (0, " 을 설명한다"))), "a.hwpx").text == "추진 배경 을 설명한다"


class TestPptx:
    def test_link_and_emphasis_in_a_text_box(self):
        data = _deck(lambda slide: _text_box(slide, ("출시 전에 ", {}), ("배포 안내서", {"link": "https://example.com/guide"}),
                                             ("를 읽고 ", {}), ("필수", {"bold": True}), (" 항목과 ", {}), ("참고", {"italic": True}),
                                             (" 항목을 확인", {})))

        assert convert(data, "a.pptx").sections[0].text == (
            "출시 전에 [배포 안내서](https://example.com/guide)를 읽고 **필수** 항목과 *참고* 항목을 확인")

    def test_runs_of_one_link_are_one_link_and_bold_inside_it_is_kept(self):
        """PowerPoint puts the link on every run (a:hlinkClick in a:rPr). Runs that follow each other with the same address are
        one link."""
        link = {"link": "https://example.com/plan"}
        data = _deck(lambda slide: _text_box(slide, ("2026 ", link), ("출시", {**link, "bold": True}), (" 계획", link), (" 참고", {})))

        assert convert(data, "a.pptx").sections[0].text == "[2026 **출시** 계획](https://example.com/plan) 참고"

    def test_caption_that_is_bold_throughout_is_not_marked(self):
        """Slide captions and labels are whole lines in bold."""
        def build(slide):
            _text_box(slide, ("핵심 지표", {"bold": True}))
            _text_box(slide, ("매출 ", {}), ("12%", {"bold": True}), (" 증가", {}))

        assert convert(_deck(build), "a.pptx").sections[0].text == "핵심 지표\n\n매출 **12%** 증가"

    def test_bold_set_to_false_and_a_jump_to_another_slide_are_plain(self):
        def build(slide):
            paragraph = _text_box(slide, ("꺼진 굵게 ", {"bold": False}), ("다음 슬라이드", {}), (" 보기", {}))
            properties = paragraph.runs[1]._r.get_or_add_rPr()
            jump = etree.SubElement(properties, "{http://schemas.openxmlformats.org/drawingml/2006/main}hlinkClick")
            jump.set(f"{{{_R}}}id", "")
            jump.set("action", "ppaction://hlinkshowjump?jump=nextslide")

        assert convert(_deck(build), "a.pptx").sections[0].text == "꺼진 굵게 다음 슬라이드 보기"

    def test_table_cell(self):
        def build(slide):
            table = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(6), Inches(1)).table
            for column, (text, look) in enumerate([("구분", {"bold": True}), ("출처", {"bold": True})]):
                _add_runs(table.cell(0, column).text_frame.paragraphs[0], ((text, look),))
            _add_runs(table.cell(1, 0).text_frame.paragraphs[0], (("매출 ", {}), ("최대", {"bold": True})))
            _add_runs(table.cell(1, 1).text_frame.paragraphs[0], (("통계청", {"link": "https://kostat.example/a|b"}),))

        assert convert(_deck(build), "a.pptx").sections[0].text == (
            "| 구분 | 출처 |\n| --- | --- |\n| 매출 **최대** | [통계청](https://kostat.example/a%7Cb) |")

    def test_slide_title_stays_plain(self):
        """The title is the heading of the slide section."""
        def build(slide):
            _add_runs(slide.shapes.title.text_frame.paragraphs[0], (("출시 ", {}), ("계획", {"bold": True, "link": "https://example.com/"})))
            _text_box(slide, ("본문", {}))

        result = convert(_deck(build), "a.pptx")

        assert result.sections[0].title == "출시 계획"
        assert result.text == "## Slide 1: 출시 계획\n\n본문"

    def test_options_off_give_the_text_only(self):
        data = _deck(lambda slide: _text_box(slide, ("출시 전에 ", {}), ("안내서", {"link": "https://example.com/guide", "bold": True}),
                                             (" 확인", {})))

        assert convert(data, "a.pptx", _PLAIN).sections[0].text == "출시 전에 안내서 확인"
        assert convert(data, "a.pptx", ConvertOptions(keep_links=False)).sections[0].text == "출시 전에 **안내서** 확인"
        assert convert(data, "a.pptx", ConvertOptions(keep_emphasis=False)).sections[0].text == (
            "출시 전에 [안내서](https://example.com/guide) 확인")


class TestHtmlLinks:
    def test_absolute_link_is_kept_and_other_addresses_stay_text(self):
        """Nothing is resolved against a page address (a saved file has none) and nothing is fetched."""
        html = ('<p><a href="https://example.com/guide">배포 안내서</a>, <a href="/docs/faq">상대 주소</a>, <a href="#top">맨 위</a>, '
                '<a href="javascript:open()">스크립트</a>, <a href="">빈 주소</a>, <a>주소 없음</a>, '
                '<a href="mailto:team@example.com?subject=문의 사항">메일 보내기</a></p>')

        assert _html_text(html) == ("[배포 안내서](https://example.com/guide), 상대 주소, 맨 위, 스크립트, 빈 주소, 주소 없음, "
                                    "[메일 보내기](mailto:team@example.com?subject=문의%20사항)")

    def test_link_whose_text_is_its_address_stays_the_bare_address(self):
        html = '<p><a href="https://example.com/docs">https://example.com/docs</a> / <a href="mailto:a@example.com">a@example.com</a></p>'

        assert _html_text(html) == "https://example.com/docs / a@example.com"

    def test_address_cannot_close_the_link_or_split_a_table_row(self):
        html = ('<table><tr><th>이름</th><th>링크</th></tr><tr><td>보고서</td>'
                '<td><a href="https://example.com/a) [x](https://evil.example/|b c">열기</a></td></tr></table>')

        assert _html_text(html) == ("| 이름 | 링크 |\n| --- | --- |\n"
                                    "| 보고서 | [열기](https://example.com/a%29%20[x]%28https://evil.example/%7Cb%20c) |")

    def test_link_around_a_picture_keeps_the_placeholder(self):
        """An external picture is not fetched and keeps its alt text; the link around it has no text to carry."""
        html = ('<p><a href="https://example.com/"><img src="logo.png" alt="회사 로고"></a> '
                '<a href="https://example.com/chart"><img src="chart.png" alt="차트"> 차트 보기</a></p>')

        assert _html_text(html) == "[Image: 회사 로고] [Image: 차트] [차트 보기](https://example.com/chart)"

    def test_link_around_one_heading_is_written_inside_the_heading(self):
        """Card layouts wrap the heading in the link (`<a><h3>…</h3></a>`). The mark goes after the `#`."""
        html = '<a href="https://example.com/post/1"><h3>첫 번째 글</h3></a><p>요약</p>'

        assert _html_text(html) == "### [첫 번째 글](https://example.com/post/1)\n\n요약"

    def test_link_around_several_blocks_or_a_table_stays_text(self):
        """A Markdown link cannot hold a blank line, a table or a list. The text is kept; the address is not written."""
        html = ('<a href="https://example.com/card"><div>제목</div><p>요약 문장</p></a>'
                '<a href="https://example.com/t"><table><tr><td>가</td><td>나</td></tr><tr><td>1</td><td>2</td></tr></table></a>'
                '<a href="https://example.com/l"><ul><li>항목</li></ul></a>')

        assert _html_text(html) == "제목\n\n요약 문장\n\n| 가 | 나 |\n| --- | --- |\n| 1 | 2 |\n\n- 항목"

    def test_link_around_a_nested_list_of_an_item_stays_text(self):
        """Inside a list item the nested list is set aside while the item is drawn; a span around it is still a span around
        a list, closed or not, and so is emphasis."""
        options = ConvertOptions(keep_links=True, keep_emphasis=True)

        assert _html_text('<ul><li><a href="https://example.com/d">문서<ul><li>안내</li></ul></a></li></ul>',
                          options) == "- 문서\n  - 안내"
        assert _html_text('<ul><li><a href="https://example.com/d">문서<ul><li>안내</li></ul></li></ul>',
                          options) == "- 문서\n  - 안내"
        assert _html_text('<ul><li><b>단계</b> 설명 <em>더<ol><li>가</li></ol> 뒤</em></li></ul>',
                          options) == "- **단계** 설명 더\n  1. 가\n\n뒤"

    def test_link_in_a_heading_a_list_item_and_a_quote(self):
        html = ('<h2><a href="https://example.com/h">공지</a> 사항</h2><ul><li><a href="https://example.com/1">첫째</a> 항목</li></ul>'
                '<blockquote><p>인용 <a href="https://example.com/q">출처</a></p></blockquote>')

        assert _html_text(html) == ("## [공지](https://example.com/h) 사항\n\n- [첫째](https://example.com/1) 항목\n\n"
                                    "> 인용 [출처](https://example.com/q)")

    def test_control_characters_in_the_page_cannot_forge_a_link(self):
        """DOCX and PPTX announce a link with control characters inside the text, which XML cannot hold. HTML can (`&#18;`), so
        the HTML extractor never uses them: the characters are removed like any other control character."""
        html = "<p>보기 &#18;여기&#19;https://evil.example/&#20; 끝 &#14;굵게&#15;</p>"

        assert _html_text(html) == "보기 여기https://evil.example/ 끝 굵게"

    def test_links_off_gives_the_text_only(self):
        html = '<p><a href="https://example.com/guide">배포 <b>안내서</b></a> 참고</p>'

        assert _html_text(html, ConvertOptions(keep_links=False)) == "배포 **안내서** 참고"
        assert _html_text(html, _PLAIN) == "배포 안내서 참고"


class TestHtmlEmphasis:
    def test_bold_and_italic_elements(self):
        html = "<p><b>굵게</b> 와 <strong>강조</strong>, <i>기울임</i> 과 <em>강세</em>, <b><i>둘 다</i></b> 입니다.</p>"

        assert _html_text(html) == "**굵게** 와 **강조**, *기울임* 과 *강세*, ***둘 다*** 입니다."

    def test_cite_var_and_css_weight_are_not_emphasis(self):
        """Deliberately only the four emphasis elements. CSS weight and the italic of `<cite>` / `<var>` are how a page is styled."""
        html = ('<p><cite>보고서 제목</cite> 의 <var>x</var> 값과 <span style="font-weight:bold">CSS 굵게</span>, '
                '<span style="font-style:italic">CSS 기울임</span></p>')

        assert _html_text(html) == "보고서 제목 의 x 값과 CSS 굵게, CSS 기울임"

    def test_code_is_not_emphasized(self):
        """`*` is a character of the code there."""
        html = "<pre>a = <b>b</b> * c</pre><p>명령 <code>run <b>--force</b></code> 과 <kbd><i>Ctrl</i>+C</kbd> 입력</p>"

        assert _html_text(html) == "```\na = b * c\n```\n\n명령 run --force 과 Ctrl+C 입력"

    def test_heading_and_caption_are_not_emphasized(self):
        html = ("<h2><b>1장</b> <em>개요</em></h2><table><caption>표 1. <b>매출</b> 현황</caption>"
                "<tr><th>연도</th><th>값</th></tr><tr><td>2024</td><td>1</td></tr></table>")

        assert _html_text(html) == "## 1장 개요\n\n표 1. 매출 현황\n\n| 연도 | 값 |\n| --- | --- |\n| 2024 | 1 |"

    def test_cell_that_is_bold_throughout_is_not_marked_and_rows_stay_whole(self):
        html = ("<table><tr><td><b>구분</b></td><td><strong>내용</strong></td></tr>"
                "<tr><td><b>합계</b></td><td>매출 <b>1,200|900</b> 억원<br><i>잠정</i> 수치</td></tr></table>")

        assert _html_text(html) == "| 구분 | 내용 |\n| --- | --- |\n| 합계 | 매출 **1,200\\|900** 억원<br>*잠정* 수치 |"

    def test_paragraph_and_list_item_that_are_bold_throughout_are_not_marked(self):
        html = "<p><strong>공지 사항</strong></p><ul><li><b>전체가 굵은 항목</b></li><li><b>용어</b>: 설명</li></ul>"

        assert _html_text(html) == "공지 사항\n\n- 전체가 굵은 항목\n- **용어**: 설명"

    def test_unclosed_bold_element_does_not_mark_the_rest_of_the_page(self):
        """A `<b>` that is never closed wraps everything after it. Emphasis does not cross paragraphs, so nothing is marked — but
        emphasis inside those paragraphs still is."""
        html = "<p>첫 문단 <b>굵게 시작</p><p>둘째 문단 <i>기울임</i> 포함</p><ul><li>항목</li></ul><p>끝 문단</p>"

        assert _html_text(html) == "첫 문단 **굵게 시작**\n\n둘째 문단 *기울임* 포함\n\n- 항목\n\n끝 문단"

    def test_emphasis_around_a_single_paragraph_marks_nothing_but_words_inside_it(self):
        html = "<b><p>문단 전체가 굵은 요소 안</p></b><i><div>기울임 안의 <b>굵은 단어</b> 하나</div></i>"

        assert _html_text(html) == "문단 전체가 굵은 요소 안\n\n기울임 안의 **굵은 단어** 하나"

    def test_strikethrough_and_emphasis_nest(self):
        """The marks must close in the order they opened: `~~구 **판~~**` is neither."""
        html = "<p><s>이전 <b>가격</b></s> 과 <b><del>삭제</del> 후 유지</b>, <s><b>굵게</b> 시작</s> 끝</p>"

        assert _html_text(html) == "~~이전 **가격**~~ 과 **~~삭제~~ 후 유지**, ~~**굵게** 시작~~ 끝"

    def test_line_break_closes_and_reopens_the_span(self):
        html = "<p>요약: <b>첫 줄<br>둘째 줄</b> 끝</p>"

        assert _html_text(html) == "요약: **첫 줄**\n**둘째 줄** 끝"

    def test_title_is_found_in_a_first_line_that_carries_marks(self):
        """`<title>` becomes a heading only when the body does not already start with it. The marks must not hide it."""
        html = "<html><head><title>주간 보고</title></head><body><p><b>주간</b> 보고 (3월)</p><p>본문</p></body></html>"

        assert _html_text(html) == "**주간** 보고 (3월)\n\n본문"

    def test_emphasis_off_gives_the_text_only(self):
        html = '<p><b>굵게</b> 와 <i>기울임</i>, <a href="https://example.com/"><b>링크</b> 글</a></p>'

        assert _html_text(html, ConvertOptions(keep_emphasis=False)) == "굵게 와 기울임, [링크 글](https://example.com/)"
        assert _html_text(html, _PLAIN) == "굵게 와 기울임, 링크 글"


class TestResolver:
    """`_inline.resolve_inline` on its own: the shapes the extractors hand over."""

    def test_span_with_words_in_two_blocks_is_not_written(self):
        tokens = ["앞 ", BOLD_ON, "첫 블록", "\n\n", "둘째 블록", BOLD_OFF, " ", LINK_ON, "한 블록", link_off("https://a.example/"), " ",
                  LINK_ON, "링크\n\n둘", link_off("https://b.example/")]

        assert resolve_inline(tokens) == "앞 첫 블록\n\n둘째 블록 [한 블록](https://a.example/) 링크\n\n둘"

    def test_block_rendered_on_its_own_breaks_the_span_around_it(self):
        tokens = [BOLD_ON, "앞", BLOCK_INSIDE, "\n\n| 가 | 나 |\n\n", "뒤", BOLD_OFF, " 그리고 ", BOLD_ON, "굵게", BOLD_OFF]

        assert resolve_inline(tokens) == "앞\n\n| 가 | 나 |\n\n뒤 그리고 **굵게**"

    def test_link_that_is_never_closed_is_not_written(self):
        assert resolve_inline(f"앞 {LINK_OPEN}열린 채 끝나는 링크") == "앞 열린 채 끝나는 링크"

    def test_inner_link_wins_over_the_link_around_it(self):
        marked = f"{LINK_OPEN}바깥 {LINK_OPEN}안쪽{link_close('https://in.example/')} 글{link_close('https://out.example/')}"

        assert resolve_inline(marked) == "[바깥](https://out.example/) [안쪽](https://in.example/) [글](https://out.example/)"

    def test_emphasis_stops_at_the_edge_of_a_link(self):
        """`**앞 [링크**](url)` would cross the two notations."""
        marked = merge_emphasis_marks(f"{mark_emphasis('굵은 앞 ', True, False)}{LINK_OPEN}{mark_emphasis('링크', True, False)}"
                                      f"{link_close('https://a.example/')}{mark_emphasis(' 굵은 뒤', True, False)} 보통")

        assert resolve_inline(marked) == "**굵은 앞** [**링크**](https://a.example/) **굵은 뒤** 보통"

    def test_placeholders_are_not_emphasized(self):
        marked = mark_emphasis("⟦IMG:abc:1⟧", True, False) + " " + mark_emphasis("[^1]", True, False) + " 본문 " + mark_emphasis("굵게", True, False)

        assert resolve_inline(marked) == "⟦IMG:abc:1⟧ [^1] 본문 **굵게**"


class TestTextRightBeforeAMark:
    """A backslash escaped the mark after it, a `!` made a picture of the link after it, and a literal `*` joined the mark of
    italic. Only the text before a mark that is written is escaped."""

    @staticmethod
    def _paragraph(before: str, properties: str) -> str:
        data = _docx(f"<w:p><w:r><w:t>{before}</w:t></w:r><w:r><w:rPr>{properties}</w:rPr><w:t>word</w:t></w:r>"
                     '<w:r><w:t xml:space="preserve"> after</w:t></w:r></w:p>')
        return convert(data, "a.docx").text

    @pytest.mark.parametrize(("before", "properties", "expected"), [
        ("C:\\", "<w:b/>", "C:\\\\**word** after"),
        ("C:\\", "<w:i/>", "C:\\\\*word* after"),
        ("C:\\", "<w:b/><w:i/>", "C:\\\\***word*** after"),
        ("C:\\", "<w:b/><w:strike/>", "C:\\\\**~~word~~** after"),
        ("C:\\\\", "<w:b/>", "C:\\\\**word** after"),  # two backslashes escape no mark
        ("*", "<w:i/>", "\\**word* after"),
        ("*", "<w:b/>", "***word** after"),  # reads as an asterisk and bold
        ("New!", "<w:b/>", "New!**word** after"),
    ])
    def test_emphasis(self, before, properties, expected):
        assert self._paragraph(before, properties) == expected

    def test_struck_text_after_a_backslash(self):
        assert self._paragraph("C:\\", "<w:strike/>") == "C:\\\\~~word~~ after"
        assert convert(b"<p>C:\\<s>old</s> x</p>", "a.html").text == "C:\\\\~~old~~ x"
        assert convert(b"<p>C:\\<b><s>old</s></b> x</p>", "a.html").text == "C:\\\\**~~old~~** x"
        assert convert(b"<p>C:\\<s><b>old</b> y</s> x</p>", "a.html").text == "C:\\\\~~**old** y~~ x"

    def test_italic_inside_bold(self):
        text = convert(b"<p>x <b>C:\\<i>dir</i> or *<i>w</i> y</b> z</p>", "a.html").text

        assert text == "x **C:\\\\*dir* or \\**w* y** z"

    def test_link_after_a_backslash(self):
        body = ('<w:p><w:r><w:t>D:\\docs\\</w:t></w:r><w:hyperlink r:id="{report}"><w:r><w:t>report</w:t></w:r></w:hyperlink></w:p>')

        assert convert(_docx(body, links={"report": "https://a.example/r"}), "a.docx").text == "D:\\docs\\\\[report](https://a.example/r)"

    @pytest.mark.parametrize(("before", "expected"), [
        ("공지!", "공지\\![바로가기](https://a.example/)"),
        ("공지\\!", "공지\\![바로가기](https://a.example/)"),  # escaped already
        ("공지! ", "공지! [바로가기](https://a.example/)"),
    ])
    def test_link_after_an_exclamation_mark(self, before, expected):
        assert resolve_inline([before, LINK_ON, "바로가기", link_off("https://a.example/")]) == expected

    @pytest.mark.parametrize(("tokens", "expected"), [
        (["see![1] ", BOLD_ON, "b", BOLD_OFF, " c"], "see![1] **b** c"),
        (["new!", BOLD_ON, "[Image: logo]", BOLD_OFF, " c"], "new![Image: logo] c"),
        (["new!", LINK_ON, "[Image: logo] go", link_off("https://a.example/")], "new![Image: logo] [go](https://a.example/)"),
        (["at!", LINK_ON, "https://a.example/", link_off("https://a.example/")], "at!https://a.example/"),
        (["a\\", LINK_ON, "https://a.example/", link_off("https://a.example/")], "a\\https://a.example/"),
    ])
    def test_text_that_is_no_mark_leaves_the_text_before_it(self, tokens, expected):
        assert resolve_inline(tokens) == expected


class TestCharacterLimit:
    """`exceeded` must equal "the full conversion is longer than `max_chars`". The marks and addresses are part of the text, so
    they count — but nothing may be counted while reading that is not in the final text."""

    @staticmethod
    def _check(data: bytes, name: str) -> tuple[int, int]:
        full = convert(data, name, ConvertOptions(max_chars=None))
        plain = convert(data, name, ConvertOptions(max_chars=None, keep_links=False, keep_emphasis=False))
        assert full.char_count == len(full.text) > plain.char_count
        for limit in (plain.char_count - 1, plain.char_count, (plain.char_count + full.char_count) // 2, full.char_count - 1,
                      full.char_count, full.char_count + 1):
            result = convert(data, name, ConvertOptions(max_chars=limit))
            assert result.exceeded == (full.char_count > limit), limit
        return full.char_count, plain.char_count

    def test_docx_paragraphs_with_links_and_emphasis(self):
        body = "".join(_paragraph(_run(f"{index}번 문단의 "), _bold("강조"), _run(" 와 "), _link("a", _run("링크")), _run(" 입니다."))
                       for index in range(200))

        self._check(_docx(body, links={"a": "https://example.com/a-long-address-for-the-link"}), "a.docx")

    def test_docx_table_whose_cells_are_bold_throughout_is_not_counted_with_marks(self):
        """A table is counted cell by cell while it is read (`TableBudget`). The cells here are bold from start to end and come
        out unmarked; counting the marks that were never written stopped a document that is within the limit."""
        rows = [[_paragraph(_bold(f"항목 {row}")), _paragraph(_bold("값")), _paragraph(_run("보통 "), _bold("일부"))] for row in range(300)]
        data = _docx(_table(*rows))

        full, plain = self._check(data, "a.docx")

        assert full - plain == 300 * 4  # only the partly bold cell of every row is marked
        assert not convert(data, "a.docx", ConvertOptions(max_chars=full)).exceeded

    def test_pptx_slides(self):
        def build(slide):
            for index in range(40):
                _text_box(slide, (f"{index}번 ", {}), ("강조", {"bold": True}), (" 와 ", {}), ("링크", {"link": "https://example.com/a"}))

        self._check(_deck(build), "a.pptx")

    def test_html_page_with_links_and_emphasis(self):
        html = "".join(f'<p>{index}번 문단의 <b>강조</b> 와 <a href="https://example.com/a-long-address/{index}">링크</a></p>'
                       for index in range(2000))

        self._check(html.encode(), "a.html")

    def test_front_of_a_large_page_does_not_count_link_addresses(self, monkeypatch):
        """A large page is first judged from its front part alone. A heading cut at the end of the front part holds links there;
        in the whole page the same heading turns out to hold a list and is read as text only, without the addresses. Counting
        the addresses in the front part stopped a page that is within the limit."""
        links = "".join(f'<a href="https://example.com/a/very/long/address/for/item/{index}">글{index}</a> ' for index in range(80))
        html = f"<p>머리말</p><h2>{links}<ul><li>목록</li></ul></h2>" + "<!-- 주석 -->" * 2000 + "<p>끝</p>"
        full = convert(html.encode(), "a.html", ConvertOptions(max_chars=None))
        limit = 2000
        assert full.char_count < limit < len(html) // 8 and "https://" not in full.text

        assert not convert(html.encode(), "a.html", ConvertOptions(max_chars=limit)).exceeded

        # The same page is stopped early when the addresses are counted — the case really goes through the front part
        monkeypatch.setattr(html_extractor, "_LINK_ADDRESS", html_extractor.re.compile(r"(?!)"))
        assert convert(html.encode(), "a.html", ConvertOptions(max_chars=limit)).exceeded

    def test_link_cut_at_the_end_of_the_front_part_stays_text_there(self):
        """The front part of a large page ends inside a link whose text goes on. With the address written, the front part would
        hold a shorter link text than the whole page — text that is not in the whole conversion."""
        words = "<span>긴 링크 글</span> " * 2000
        html = f'<p><a href="https://example.com/long">{words}</a></p>' + "<p>본문 문단</p>" * 4000

        full = convert(html.encode(), "a.html", ConvertOptions(max_chars=None))
        stopped = convert(html.encode(), "a.html", ConvertOptions(max_chars=1000))

        assert full.text.startswith("[긴 링크 글") and stopped.exceeded
        assert stopped.text.startswith("긴 링크 글")


class TestLinearTime:
    """Tens of thousands of runs, links or nested elements must take time proportional to their number."""

    @pytest.mark.timing
    def test_docx_paragraph_with_many_formatted_runs(self):
        def document(count: int) -> bytes:
            runs = (_run(f"단어{index} ", ("<w:b/>", "<w:i/>", "")[index % 3]) for index in range(count))
            return _docx(_paragraph(*runs))

        small, large = document(5_000), document(20_000)
        assert convert(large, "a.docx").text.startswith("**단어0** *단어1* 단어2 **단어3**")

        assert fastest(lambda: convert(large, "a.docx")) < 8 * fastest(lambda: convert(small, "a.docx"))

    @pytest.mark.timing
    def test_docx_paragraph_with_many_links(self):
        def document(count: int) -> bytes:
            return _docx(_paragraph(*(_link("a", _run(f"링크{index}")) + _run(" ") for index in range(count))),
                         links={"a": "https://example.com/a"})

        small, large = document(5_000), document(20_000)

        assert fastest(lambda: convert(large, "a.docx")) < 8 * fastest(lambda: convert(small, "a.docx"))

    @pytest.mark.timing
    def test_html_page_with_many_links(self):
        def page(count: int) -> bytes:
            return ("<p>" + " ".join(f'<a href="https://example.com/p/{index}?q=(x)">[{index}] 링크</a>' for index in range(count))
                    + "</p>").encode()

        options = ConvertOptions(max_chars=None)
        small, large = page(10_000), page(40_000)
        assert convert(large, "a.html", options).text.startswith("[[0] 링크](https://example.com/p/0?q=%28x%29) [[1] 링크]")

        # Four times the links: 4x when linear, 16x when quadratic. The bound is 12, not 8: on a Linux virtual machine short of
        # memory the large page measured 8.3x in two runs of five while the time per link was flat from 10,000 to 80,000 links.
        assert fastest(lambda: convert(large, "a.html", options)) < 12 * fastest(lambda: convert(small, "a.html", options))

    @pytest.mark.timing
    def test_html_unclosed_emphasis_elements_nested_once_per_paragraph(self):
        """The parser nests an unclosed `<b>` one level deeper every time it appears. Each of them holds every block after it."""
        def page(count: int) -> bytes:
            return "".join(f'<b>굵게{index}<p>문단 <i>기울임</i> <a href="https://example.com/{index}">링크</a></p>'
                           for index in range(count)).encode()

        options = ConvertOptions(max_chars=None)
        small, large = page(5_000), page(20_000)

        assert fastest(lambda: convert(large, "a.html", options)) < 8 * fastest(lambda: convert(small, "a.html", options))

    @pytest.mark.timing
    def test_resolver_with_many_lines_placeholders_and_brackets(self):
        def text(count: int) -> str:
            line = (mark_emphasis("- 항목", True, False) + " " + LINK_OPEN + "[" * 3 + " ⟦IMG:ab:1⟧ 글 ](" + link_close("https://a.example/")
                    + mark_emphasis(" 기울임*", False, True))
            return "\n".join([line] * count)

        small, large = text(10_000), text(40_000)

        assert fastest(lambda: resolve_inline(large)) < 8 * fastest(lambda: resolve_inline(small))


class TestStruckScriptRuns:
    """A struck-through superscript or subscript run kept the whitespace of its run inside the strikethrough marks: `~~^2 ~~`
    is not strikethrough for a Markdown renderer (the closing `~~` follows a space), and a struck script run of spaces alone gave
    `~~ ~~`. The whitespace goes outside the marks, the script stays inside."""

    _STRUCK_SUPERSCRIPT = '<w:strike/><w:vertAlign w:val="superscript"/>'

    @pytest.mark.parametrize(("runs", "expected"), [
        ((("면적 10", ""), ("2 ", _STRUCK_SUPERSCRIPT), ("m", "")), "면적 10~~^2~~ m"),
        ((("가격 ", ""), (" 주1) ", _STRUCK_SUPERSCRIPT), ("신규", "")), "가격 ~~주1)~~ 신규"),
        ((("x", ""), ("  ", _STRUCK_SUPERSCRIPT), ("y", "")), "x y"),
        ((("H", ""), ("2", '<w:strike/><w:vertAlign w:val="subscript"/>'), ("O", "")), "H~~_2~~O"),
    ])
    def test_docx(self, runs, expected):
        assert _docx_text(_paragraph(*(_run(text, properties) for text, properties in runs))) == expected

    def test_pptx(self):
        def build(slide):
            paragraph = _text_box(slide, ("면적 10", {}))
            run = paragraph.add_run()
            run.text = "2 "
            run.font._rPr.set("baseline", "30000")
            run.font._rPr.set("strike", "sngStrike")
            paragraph.add_run().text = "m"

        assert convert(_deck(build), "a.pptx").sections[0].text == "면적 10~~^2~~ m"


class TestScriptAndStrikeAcrossALineBreak:
    """The script and strikethrough marks of a run held its line break: a superscript run with a line break joined the two lines
    (`x^{a b}`), and a struck superscript followed by a struck line break gave `10~~^{2~~}`, neither superscript nor strikethrough.
    The marks close before a line break and open again after it."""

    _STRUCK_SUPERSCRIPT = '<w:rPr><w:strike/><w:vertAlign w:val="superscript"/></w:rPr>'
    _SUPERSCRIPT = '<w:rPr><w:vertAlign w:val="superscript"/></w:rPr>'

    def test_struck_superscript_before_a_struck_line_break(self):
        body = (f'<w:p><w:r><w:t>10</w:t></w:r><w:r>{self._STRUCK_SUPERSCRIPT}<w:t>2</w:t></w:r>'
                f'<w:r>{self._STRUCK_SUPERSCRIPT}<w:br/></w:r><w:r><w:t>next line</w:t></w:r></w:p>')

        assert _docx_text(body) == "10~~^2~~\nnext line"

    def test_struck_superscript_run_ending_in_a_line_break(self):
        body = (f'<w:p><w:r><w:t>x</w:t></w:r><w:r>{self._STRUCK_SUPERSCRIPT}<w:t>2</w:t><w:br/></w:r>'
                '<w:r><w:t>y</w:t></w:r></w:p>')

        assert _docx_text(body) == "x~~^2~~\ny"

    def test_superscript_run_holding_a_line_break_keeps_both_lines(self):
        body = f'<w:p><w:r><w:t>x</w:t></w:r><w:r>{self._SUPERSCRIPT}<w:t>a</w:t><w:br/><w:t>b</w:t></w:r></w:p>'

        assert _docx_text(body) == "x^a\n^b"

    def test_struck_line_break_in_a_bold_superscript_run_leaves_the_bullet_of_the_next_line_outside(self):
        """The strikethrough marks close before a line break too: left around the line break of an emphasized script run, they
        took the bullet of the struck line after it inside (`~~- 삭제 항목~~`, not a list item)."""
        body = (f'<w:p><w:r><w:t>가</w:t></w:r><w:r>{self._STRUCK_SUPERSCRIPT.replace("<w:strike/>", "<w:strike/><w:b/>")}<w:br/></w:r>'
                '<w:r><w:rPr><w:strike/></w:rPr><w:t xml:space="preserve">- 삭제 항목</w:t></w:r></w:p>')

        assert _docx_text(body, ConvertOptions(keep_emphasis=True)) == "가\n- ~~삭제 항목~~"

    def test_marks_without_a_line_break_are_unchanged(self):
        from opendockit.extractors._inline import SUPERSCRIPT, mark_script, mark_strike, resolve_scripts, resolve_strikes

        assert resolve_scripts(resolve_strikes("x" + mark_strike(mark_script("2", SUPERSCRIPT)))) == "x~~^2~~"


class TestInvisibleCharacters:
    """A run of nothing but invisible characters (zero-width space, soft hyphen), which cleaning removes, was a span of its own:
    its marks were left with nothing inside (`x **** y`, `~~~~`), and one between two runs of the same formatting kept them
    apart (`**a****b**`). The characters are taken out before the marks are resolved."""

    _BOLD, _ITALIC, _STRIKE = "<w:b/>", "<w:i/>", "<w:strike/>"

    @pytest.mark.parametrize(("runs", "expected"), [
        ((("x ", ""), ("\u200b", _BOLD), (" y", "")), "x y"),
        ((("\xad", _ITALIC), ("z", "")), "z"),
        ((("a", _BOLD), ("\u200b", ""), ("b", _BOLD), (" tail", "")), "**ab** tail"),
        ((("x ", ""), ("\u200b", _STRIKE), (" y", "")), "x y"),
        ((("a", _STRIKE), ("\u200b", ""), ("b", _STRIKE), (" tail", "")), "~~ab~~ tail"),
        ((("x", ""), ("\u200b", '<w:vertAlign w:val="superscript"/>'), (" y", "")), "x y"),
    ])
    def test_docx(self, runs, expected):
        assert _docx_text(_paragraph(*(_run(text, properties) for text, properties in runs))) == expected

    @pytest.mark.parametrize(("html", "expected"), [
        ("<p><b>&#8203;</b>x</p>", "x"),
        ("<p><b>a</b>&#8203;<b>b</b> tail</p>", "**ab** tail"),
        ("<p><b>a<br>&#8203;<br>b</b></p>", "a\n\nb"),
        ('<p><a href="https://example.com">&#8203;</a>z</p>', "z"),
    ])
    def test_html(self, html, expected):
        assert convert(f"<html><body>{html}</body></html>".encode(), "a.html").text == expected

    @pytest.mark.parametrize("character", ["\u200b", "\ufeff", "\u00ad", "\u200e", "\ue000", "\uf8ff", "\x90"])
    @pytest.mark.parametrize("properties", ["", _BOLD, _ITALIC])
    def test_paragraph_of_invisible_characters_is_empty(self, character, properties):
        """Whether a paragraph is empty was decided with these characters still in it, and a formatted run lost them only
        afterwards: a list paragraph holding only one in bold had no text for its item, and the whole document was rejected
        as corrupted. Unformatted it wrote a bare number, or a bare `#` for a heading. It is an empty paragraph now: a DOCX one
        keeps its number and writes nothing, a heading writes nothing, and a PPTX one is skipped, as empty ones are."""
        item = _paragraph(_run(character, properties), style="ListNumber")
        numbered = _paragraph(_run("first"), style="ListNumber") + item + _paragraph(_run("third"), style="ListNumber")
        heading = _paragraph(_run("before")) + _paragraph(_run(character, properties), style="Heading1") + _paragraph(_run("after"))

        assert _docx_text(numbered) == "1. first\n3. third"
        assert _docx_text(_table([item, _paragraph(_run("x"))])) == "x"
        assert _docx_text(heading) == "before\n\nafter"

        def build(slide):
            frame = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(6), Inches(1)).text_frame
            look = {"bold": True} if properties == self._BOLD else {"italic": True} if properties == self._ITALIC else {}
            for number, text in enumerate(["one", character, "three"]):
                paragraph = frame.paragraphs[0] if number == 0 else frame.add_paragraph()
                etree.SubElement(paragraph._p.get_or_add_pPr(), f"{{{_A}}}buAutoNum", type="arabicPeriod")
                _add_runs(paragraph, ((text, look),))

        assert convert(_deck(build), "a.pptx").text.endswith("1. one\n2. three")


class TestEnclosedNumbersAsScripts:
    """A raised number in a circle numbers an item or marks a note, as a dagger does: it is no exponent. Python calls
    most of them digits, so they were marked: `^❶GMO`, `일반^➊`."""

    @pytest.mark.parametrize("enclosed", ["①", "⑴", "⒈", "Ⓐ", "⓫", "❶", "➀", "➊", "㉑",
                                          "㊱", "㉠", "㉮", "①②", "➊)"])
    @pytest.mark.parametrize("mark", [SUPERSCRIPT, SUBSCRIPT])
    def test_script_that_starts_with_one_is_left_as_it_is(self, enclosed, mark):
        assert format_script(enclosed, mark, "word") == enclosed

    @pytest.mark.parametrize(("script", "marked"), [("2", "^2"), ("-3", "^{-3}"), ("n", "^n"), ("½", "^½"), ("2①", "^{2①}")])
    def test_other_scripts_are_marked_as_before(self, script, marked):
        assert format_script(script, SUPERSCRIPT, "x") == marked

    def test_html(self):
        html = "<p><sup>❶</sup>GMO labelling, general<sup>➊</sup>, 10<sup>6</sup></p>"

        assert convert(html.encode(), "a.html").text == "❶GMO labelling, general➊, 10^6"

    def test_hwpx(self):
        def with_shapes(header):
            return header.replace("<hh:styles>", '<hh:charProperties><hh:charPr id="0"/><hh:charPr id="1"><hh:supscript/></hh:charPr>'
                                                 "</hh:charProperties><hh:styles>")

        def run(shape, text):
            return f'<hp:run charPrIDRef="{shape}"><hp:t>{text}</hp:t></hp:run>'

        body = "<hp:p>" + run(1, "❶") + run(0, "GMO labelling, general") + run(1, "➊") + run(0, ", 10") + run(1, "6") + "</hp:p>"
        data = builder.zip_with(builder.hwpx_bytes(body), edit={"Contents/header.xml": with_shapes})

        assert convert(data, "a.hwpx").text == "❶GMO labelling, general➊, 10^6"

    def test_docx(self):
        document = Document()
        paragraph = document.add_paragraph()
        for text, raised in (("❶", True), ("GMO labelling, general", False), ("➊", True), (", 10", False), ("6", True)):
            paragraph.add_run(text).font.superscript = raised
        buffer = BytesIO()
        document.save(buffer)

        assert convert(buffer.getvalue(), "a.docx").text == "❶GMO labelling, general➊, 10^6"


class TestTextShownInCapitals:
    """Capitals a document only shows are a look of the text, not the text: 'pH' written 'PH' cannot be told from it again."""

    def test_docx_text_is_written_as_typed(self):
        from docx import Document

        document = Document()
        document.add_paragraph().add_run("The pH of an eBay sample").font.all_caps = True
        stream = BytesIO()
        document.save(stream)

        assert convert(stream.getvalue(), "a.docx").text == "The pH of an eBay sample"

    def test_pptx_text_is_written_as_typed(self):
        from pptx import Presentation
        from pptx.util import Inches

        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        frame = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(1)).text_frame
        run = frame.paragraphs[0].add_run()
        run.text = "The pH of an eBay sample"
        run.font._element.set("cap", "all")
        stream = BytesIO()
        deck.save(stream)

        assert "The pH of an eBay sample" in convert(stream.getvalue(), "a.pptx").text
