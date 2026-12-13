"""The head of a section of a Korean report told by its mark: '□' and a short title on a line of its own, set at the size
of the text under it, and '부칙' over the addenda of a statute (`_hangul.section_mark_title`).

The releases of Korean ministries write the sections of an attachment this way, in the 바탕글 style and at the body size,
so neither a style nor a size said what the line was: as HWP, as HWPX and as PDF a release came out with the bar of its
attachment as its last heading. On 134 Korean documents whose headings were judged twice from their pages, such a line
was a heading 58 times and text once, '부칙' alone 31 times and never text (`docs/decisions/hwp.md`).
"""

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._hangul import section_mark_title
from tests.test_hwp_heads_and_shapes import _hwpx_picture
from tests.test_hwp_size_headings import _BODY, _HWPX_HEAD, _hwp, _hwp_box, _hwpx, _hwpx_box, _hwpx_paragraph, _paragraph


_ITEM = "ㅇ 일시와 장소는 다음과 같이 정하고 참석 대상은 관계 부처와 기관으로 한다"


def _both(*texts: str) -> tuple[str, str]:
    """The paragraphs, each in the body size, as HWP and as HWPX."""
    return (convert(_hwp(*(_paragraph(text) for text in texts)), "a.hwp").text,
            convert(_hwpx(*(_hwpx_paragraph(text) for text in texts)), "a.hwpx").text)


class TestSectionMarkTitles:
    @pytest.mark.parametrize("line", ["□ 추진 배경", "□ 개요", "□ 개 요", "□ 세부 일정(안)", "□ 1호펀드 추진현황", "□행사 개요",
                                      "□ 천체물리 연구, 왜 중요한가", "□ 2026년 크리스마스 씰 도안", "□ 종사자(’26.10월 말)", "□ 장관표창 6점",
                                      "□ 하루 평균 수출액 42.3억 달러", "부칙", "부 칙", "부  칙"])
    def test_a_short_title_after_the_square_and_the_addenda_are_heads(self, line):
        assert section_mark_title(line)

    @pytest.mark.parametrize("line", [
        "□ 일시 : 11. 30.(월) 14:00", "□ 장소：대회의실",           # an item with its value
        "□ (시기) 분기별 시행", "□ (참석자)",                       # an item with its label in brackets
        "□ 2020년3월19일대출취급분부터적용", "□ 3월 19일부터 적용", "□ 11. 30.(월) 개최",   # a line that states a day
        "□ 이번 인사는", "□ 합동참모의장에는", "□ 추진 방안은",      # a line that goes on in the next
        "□ 서류를 제출합니다", "□ 기한 내에 제출한다.",              # a sentence
        "□ 통계표 48", "□ 사회조사 개요 138",                       # an entry of a contents list
        "□ 동의함 □ 동의하지 않음", "□ 예 ■ 아니오", "□ 예",        # the choices of a form
        "□ 추진 배경 3쪽", "□ 추진 배경 p.3", "□ 사업비 1,000", "□ 붙임 1부",   # a page, a figure or a count at the end
        "□ 문의 02-123-4567", "□ 신청인 (인)", "□ 홍길동 귀하", "□ 누리집 www.example.kr",  # contact, signature, addressee
        "□ 문의 02)123-4567", "□ 문의 (02) 123-4567", "□ 문의 044.123.4567",      # a telephone number however it is written
        "□ 10.15(수) 개최", "□ 11/30(월) 개최",                                  # a day told by its weekday
        "□ 기타 (        )", "□ 기타 ________", "□ 성명 ______",                 # a blank to fill in
        "□ 장소\t세종컨벤션센터", "□ 신청 대상\n중소기업",                        # a value after a tab, a second line
        "□ 2026. 11. 30.", "□ KOSIS", "□",                         # nothing with a Korean word
        "□ 관계 부처와 기관이 함께 추진하는 사업 개요",               # longer than a title
        "■ 추진 배경", "○ 추진 배경", "- 추진 배경", "부칙 제1조", "부칙 <제123호>"])
    def test_items_sentences_entries_and_choices_are_no_heads(self, line):
        assert not section_mark_title(line)


class TestMarkedHeadsInTheBody:
    def test_a_marked_line_at_the_body_size_is_a_heading_in_both_formats(self):
        for text in _both(_BODY, "□ 추진 배경", _ITEM, _ITEM, "□ 세부 일정", _ITEM):
            lines = text.splitlines()
            assert "### □ 추진 배경" in lines and "### □ 세부 일정" in lines
            assert sum(line.startswith("#") for line in lines) == 2

    def test_the_addenda_of_a_statute_are_a_heading(self):
        for text in _both(_BODY, "부 칙", "이 규정은 공포한 날부터 시행한다.", "부칙", "이 규정은 2026년 1월 1일부터 시행한다."):
            assert "### 부 칙" in text.splitlines() and "### 부칙" in text.splitlines()

    def test_a_marked_line_set_large_keeps_the_level_of_its_size(self):
        hwp = convert(_hwp(_paragraph("□ 추진 배경", (0, 2)), _paragraph(_BODY), _paragraph(_BODY)), "a.hwp").text
        hwpx = convert(_hwpx(_hwpx_paragraph("□ 추진 배경", (2, "□ 추진 배경")), _hwpx_paragraph(_BODY), _hwpx_paragraph(_BODY)),
                       "a.hwpx").text

        assert hwp.splitlines()[0] == "# □ 추진 배경" and hwpx.splitlines()[0] == "# □ 추진 배경"

    def test_a_marked_line_in_the_small_print_of_a_note_is_text(self):
        # character shape 4 is 9 pt under a body of 10 pt and 0.9 times its size is the least a head has; 3 is 11 pt
        small = convert(_hwpx(_hwpx_paragraph(_BODY, (3, _BODY)), _hwpx_paragraph("□ 추진 배경", (4, "□ 추진 배경")),
                              _hwpx_paragraph(_ITEM, (4, _ITEM))), "a.hwpx").text
        a_little_smaller = convert(_hwpx(_hwpx_paragraph(_BODY, (3, _BODY)), _hwpx_paragraph("□ 추진 배경"), _hwpx_paragraph(_ITEM)),
                                   "a.hwpx").text

        assert "#" not in small and "□ 추진 배경" in small
        assert "### □ 추진 배경" in a_little_smaller.splitlines()

    @pytest.mark.parametrize("line", ["□ 일시 : 11. 30.(월) 14:00", "□ (시기) 분기별 시행", "□ 이번 인사는", "□ 통계표 48",
                                      "□ 관계 부처와 기관이 함께 추진하는 사업 개요"])
    def test_other_lines_after_the_square_stay_text(self, line):
        for text in _both(_BODY, line, _ITEM):
            assert "#" not in text and line in text


class TestRowsOfMarkedLines:
    def test_a_row_of_marked_lines_is_a_list_of_items(self):
        for text in _both(_BODY, "□ 동의함", "□ 동의하지 않음", _BODY):
            assert "#" not in text and "□ 동의함" in text and "□ 동의하지 않음" in text

    def test_a_marked_line_over_another_item_with_the_square_is_text(self):
        for text in _both(_BODY, "□ 향후 계획", "□ 일시 : 11. 30.(월) 14:00", _BODY):
            assert "#" not in text

    def test_a_head_after_an_item_with_the_square_is_a_heading(self):
        for text in _both(_BODY, "□ 일시 : 11. 30.(월) 14:00", "□ 참석자", _ITEM):
            assert [line for line in text.splitlines() if line.startswith("#")] == ["### □ 참석자"]

    def test_the_last_short_entry_of_a_check_list_is_text(self):
        for text in _both(_BODY, "□ 주민등록등본 1부(최근 3개월 이내 발급분)", "□ 사업자등록증 사본 1부(해당자에 한함)", "□ 기타 증빙자료",
                          "※ 제출된 서류는 반환하지 않습니다", _BODY):
            assert "#" not in text
        for text in _both(_BODY, "□ 일시 : 11. 30.(월) 14:00", "□ 기타", "2026. 11. 30.", "신청인 홍길동 (인)"):
            assert "#" not in text

    @pytest.mark.parametrize("note", ["* 제출된 서류는 반환하지 않습니다", "- 제출된 서류는 반환하지 않습니다"])
    def test_a_note_with_a_star_or_a_dash_under_the_last_entry_is_no_item_of_it(self, note):
        for text in _both(_BODY, "□ 주민등록등본 1부(최근 3개월 이내 발급분)", "□ 기타 증빙자료", note, _BODY):
            assert "#" not in text

    def test_the_marks_of_bold_are_no_mark_of_an_item(self):
        from opendockit.extractors._hangul import heads_its_items

        assert not heads_its_items("**유의사항** 제출된 서류는 일체 반환하지 않습니다") and not heads_its_items("* 제출된 서류")
        assert heads_its_items("**○ 일시** : 11. 30.") and heads_its_items("ㅇ 일시 : 11. 30.")

    def test_the_last_line_of_a_document_heads_nothing(self):
        for text in _both(_BODY, "□ 추진 배경"):
            assert "#" not in text and "□ 추진 배경" in text


class TestMarkedHeadsInBoxes:
    """The text of an attachment often stands in a table of one column under its bar: a head by its mark is one there too."""

    def test_a_marked_line_in_a_layout_box_is_a_heading(self):
        cells = [("□ 추진 배경", 0), (_ITEM, 0), (_ITEM, 0), ("□ 세부 일정", 0)]
        hwp = convert(_hwp(_hwp_box(cells), _paragraph(_BODY), _paragraph(_BODY)), "a.hwp").text
        hwpx = convert(_hwpx(_hwpx_box(cells), _hwpx_paragraph(_BODY), _hwpx_paragraph(_BODY)), "a.hwpx").text

        for text in (hwp, hwpx):
            # the last paragraph of the box stands over what follows the box
            assert [line for line in text.splitlines() if line.startswith("#")] == ["### □ 추진 배경", "### □ 세부 일정"]
            assert text.count("ㅇ 일시와 장소는") == 2

    def test_a_row_of_marked_lines_in_a_box_is_written_as_before(self):
        cells = [("□ 동의함", 0), ("□ 동의하지 않음", 0), (_ITEM, 0)]
        text = convert(_hwpx(_hwpx_box(cells), _hwpx_paragraph(_BODY), _hwpx_paragraph(_BODY)), "a.hwpx").text

        assert "#" not in text and "□ 동의함" in text

    def test_a_row_goes_on_from_cell_to_cell_and_out_of_the_box(self):
        one_a_cell = convert(_hwpx(_hwpx_box([("□ 동의함", 0)], [("□ 동의하지 않음", 0)], [(_ITEM, 0)]), _hwpx_paragraph(_BODY)), "a.hwpx").text
        into_the_body = convert(_hwpx(_hwpx_box([(_ITEM, 0), ("□ 추진 배경", 0)]), _hwpx_paragraph("□ 세부 일정"),
                                      _hwpx_paragraph(_ITEM), _hwpx_paragraph(_BODY)), "a.hwpx").text
        as_hwp = convert(_hwp(_hwp_box([("□ 동의함", 0)], [("□ 동의하지 않음", 0)], [(_ITEM, 0)]), _paragraph(_BODY)), "a.hwp").text

        assert "#" not in one_a_cell and "#" not in into_the_body and "#" not in as_hwp

    def test_the_last_paragraph_of_a_box_that_ends_the_document_heads_nothing(self):
        text = convert(_hwpx(_hwpx_paragraph(_BODY), _hwpx_paragraph(_BODY), _hwpx_box([(_ITEM, 0), ("□ 기타", 0)])), "a.hwpx").text

        assert "#" not in text

    def test_a_marked_head_is_no_line_of_the_title_over_it(self):
        # titles of one size following each other in a box are one title set on several lines; a head by its mark, set as
        # large as they are, was the last line of that title
        cells = [("산림청, 전국 산지관리", 2), ("담당자 워크숍 개최", 2), ("□ 행사 개요", 2), (_ITEM, 0)]
        text = convert(_hwpx(_hwpx_box(cells), _hwpx_paragraph(_BODY), _hwpx_paragraph(_BODY)), "a.hwpx").text

        assert text.splitlines()[:3] == ["# 산림청, 전국 산지관리 담당자 워크숍 개최", "", "# □ 행사 개요"]


class TestHeadsOverPictures:
    """A head over a picture is a head, and two of them, each over its picture, are no row of items."""

    _PICTURE = f'<hp:p paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0">{_hwpx_picture()}</hp:run></hp:p>'

    def _converted(self, *paragraphs: str, extract_images: bool = True) -> list[str]:
        from tests import builder

        data = builder.zip_with(builder.hwpx_with_picture("".join(paragraphs)), edit={
            "Contents/header.xml": lambda xml: xml.replace("</hh:refList>", _HWPX_HEAD + "</hh:refList>")})
        text = convert(data, "a.hwpx", options=ConvertOptions(extract_images=extract_images)).text
        return [line for line in text.splitlines() if line.startswith("#")]

    def test_two_heads_each_over_its_picture_are_headings(self):
        paragraphs = (_hwpx_paragraph(_BODY), _hwpx_paragraph("□ 수행 체계도"), self._PICTURE, _hwpx_paragraph("□ 전국 감시지점"),
                      self._PICTURE, _hwpx_paragraph(_BODY))

        assert self._converted(*paragraphs) == ["### □ 수행 체계도", "### □ 전국 감시지점"]

    def test_without_the_pictures_the_two_heads_are_a_row(self):
        # deliberate: a picture that is not written leaves no block, and nothing tells the two lines from a list
        paragraphs = (_hwpx_paragraph(_BODY), _hwpx_paragraph("□ 수행 체계도"), self._PICTURE, _hwpx_paragraph("□ 전국 감시지점"),
                      self._PICTURE, _hwpx_paragraph(_BODY))

        assert self._converted(*paragraphs, extract_images=False) == []

    @pytest.mark.parametrize("extract_images", [True, False])
    def test_a_picture_in_the_paragraph_under_a_marked_line_makes_no_head_of_it(self, extract_images):
        with_text = ('<hp:p paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0"><hp:t>위 내용을 확인하고 서명한 뒤 접수 창구에 '
                     f'내 주시기 바랍니다.</hp:t>{_hwpx_picture()}</hp:run></hp:p>')
        choice = f'<hp:p paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0"><hp:t>□ 동의하지 않음</hp:t>{_hwpx_picture()}</hp:run></hp:p>'

        assert self._converted(_hwpx_paragraph(_BODY), _hwpx_paragraph("□ 일시 : 11. 30.(월) 14:00"), _hwpx_paragraph("□ 기타 증빙자료"),
                               with_text, _hwpx_paragraph(_BODY), extract_images=extract_images) == []
        assert self._converted(_hwpx_paragraph(_BODY), _hwpx_paragraph("□ 동의함"), choice, _hwpx_paragraph(_BODY),
                               extract_images=extract_images) == []


class TestMarkedLinesElsewhere:
    def test_a_marked_line_in_a_cell_of_a_table_is_text(self):
        from tests import builder

        table = ('<hp:p paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0"><hp:tbl rowCnt="2" colCnt="2">'
                 + "".join(f'<hp:tr>{"".join(builder._hwpx_cell(row, col, text) for col, text in enumerate(texts))}</hp:tr>'
                           for row, texts in enumerate((("□ 추진 배경", "□ 세부 일정"), ("내용", "내용"))))
                 + "</hp:tbl></hp:run></hp:p>")
        text = convert(_hwpx(_hwpx_paragraph(_BODY), table, _hwpx_paragraph(_BODY)), "a.hwpx").text

        assert "#" not in text and "□ 추진 배경" in text


def _raised(first: str, second: str, shape: int = 3) -> tuple[str, str]:
    """Two titles in character shape `shape` (3 is 11 points over a body of 10), each over a body paragraph, as HWP and HWPX."""
    return (convert(_hwp(_paragraph(_BODY), _paragraph(first, (0, shape)), _paragraph(_BODY), _paragraph(second, (0, shape)),
                         _paragraph(_BODY)), "a.hwp").text,
            convert(_hwpx(_hwpx_paragraph(_BODY), _hwpx_paragraph(first, (shape, first)), _hwpx_paragraph(_BODY),
                          _hwpx_paragraph(second, (shape, second)), _hwpx_paragraph(_BODY)), "a.hwpx").text)


class TestRaisedMarks:
    """A Korean section title with its mark set a little larger than the text, too little for a heading size
    (`raised_mark_kind`, `SizeHeadings._raised`): a heading of level 3, as a head by its square and as the PDF reader writes
    the same line (`test_pdf_section_marks.py::TestRaisedMarks`)."""

    @pytest.mark.parametrize(("first", "second"), [("Ⅰ. 사업 개요", "Ⅱ. 추진 일정"), ("① 인공지능 데이터센터의 기준", "② 진흥 기반 조성"),
                                                   ("제1조 목적", "제2조 정의"), ("〈시험 시작 전〉", "( 금리 인하 )")])
    def test_a_marked_title_a_little_larger_than_the_text_is_a_heading_in_both_formats(self, first, second):
        for text in _raised(first, second):
            assert [line for line in text.splitlines() if line.startswith("#")] == [f"### {first}", f"### {second}"]

    def test_at_the_size_of_the_text_the_mark_alone_makes_no_heading(self):
        for text in _raised("Ⅰ. 사업 개요", "Ⅱ. 추진 일정", shape=0):
            assert "#" not in text

    @pytest.mark.parametrize("line", ["붙임1", "4. 기타 문의사항 : 강원도청 환경과", "Ⅰ. Project overview", "1. 신청서는 기한 내에 제출합니다"])
    def test_a_label_a_value_a_sentence_or_a_line_without_a_korean_word_is_no_heading(self, line):
        for text in _raised(line, line):
            assert "#" not in text

    def test_the_last_block_heads_nothing(self):
        text = convert(_hwpx(_hwpx_paragraph(_BODY), _hwpx_paragraph("Ⅰ. 사업 개요", (3, "Ⅰ. 사업 개요"))), "a.hwpx").text

        assert "#" not in text

    def test_a_numbered_title_keeps_the_level_of_its_number(self):
        for text in _raised("1. 사업 개요", "2. 추진 일정"):
            assert [line for line in text.splitlines() if line.startswith("#")] == ["## 1. 사업 개요", "## 2. 추진 일정"]

    @pytest.mark.parametrize("items", [("① 국비 지원 확대", "② 지방비 매칭 추진"), ("가. 서울 지역", "나. 부산 지역", "다. 대구 지역")])
    def test_a_run_of_marked_lines_is_a_list_not_titles(self, items):
        hwp = _hwp(_paragraph(_BODY), *(_paragraph(item, (0, 3)) for item in items), _paragraph(_BODY))
        hwpx = _hwpx(_hwpx_paragraph(_BODY), *(_hwpx_paragraph(item, (3, item)) for item in items), _hwpx_paragraph(_BODY))

        assert "#" not in convert(hwp, "a.hwp").text
        assert "#" not in convert(hwpx, "a.hwpx").text

    def test_a_title_over_the_first_title_of_another_mark_is_a_heading_too(self):
        # 'Ⅰ.' over '1.' is a section over the first section under it, not a list
        items = ("Ⅰ. 사업 개요", "1. 추진 배경")
        hwp = _hwp(_paragraph(_BODY), *(_paragraph(item, (0, 3)) for item in items), _paragraph(_BODY))
        hwpx = _hwpx(_hwpx_paragraph(_BODY), *(_hwpx_paragraph(item, (3, item)) for item in items), _hwpx_paragraph(_BODY))

        for text in (convert(hwp, "a.hwp").text, convert(hwpx, "a.hwpx").text):
            assert [line for line in text.splitlines() if line.startswith("#")] == ["### Ⅰ. 사업 개요", "### 1. 추진 배경"]
