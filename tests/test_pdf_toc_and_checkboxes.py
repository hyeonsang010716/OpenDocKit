"""Page numbers at the end of the dot leaders of a PDF table of contents, and checkboxes drawn with lines."""

from io import BytesIO

import pytest

from opendockit import ConvertOptions, convert
from tests.test_pdf import _FONT, _korean_pdf


class TestDotLeaderPageNumbers:
    """A one-digit page number in a table of contents is further than twice the character width from the end of the dot leader, so pdfminer grouped
    it separately and the numbers came out in a bunch after the entries."""

    _ENTRIES = [(0, "Ⅰ. 사업 개요", 1), (1, "1. 추진 배경", 2), (1, "2. 사업 목표", 3), (0, "Ⅱ. 추진 계획", 5),
                (1, "1. 단계별 일정", 6), (2, "가. 인건비", 8), (0, "Ⅲ. 기대 효과", 11), (0, "붙임", 13)]

    def test_page_numbers_stay_at_the_end_of_their_dot_leaders(self):
        def draw(pdf, index):
            pdf.setFont(_FONT, 18)
            pdf.drawCentredString(297, 760, "목  차")
            y = 710.0
            for level, title, number in self._ENTRIES:
                pdf.setFont(_FONT, 11)
                x = 60 + level * 20
                pdf.drawString(x, y, title)
                start = x + pdf.stringWidth(title, _FONT, 11) + 5
                dots = int((490 - start) / pdf.stringWidth(".", _FONT, 11))
                pdf.drawString(start, y, "." * dots)
                pdf.drawRightString(515, y, str(number))
                y -= 24

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        lines = [line for line in result.text.splitlines() if line.strip()]
        for _, title, number in self._ENTRIES:
            line = next(line for line in lines if line.startswith(title))
            assert line == f"{title} … {number}", line
        assert not any(line.strip().isdigit() for line in lines)

    def test_dot_leaders_are_shortened_to_one_ellipsis(self):
        """Leaving the dot leaders (tab fill) of a table of contents as they are left more than 1,300 dots on one page, and the character count
        grew more than fivefold (1,696 chars) over the DOCX of the same document (325 chars). A dot leader is shortened to a single ellipsis (' …
        ')."""
        def draw(pdf, index):
            y = 760.0
            for level, title, number in self._ENTRIES:
                pdf.setFont(_FONT, 11)
                x = 60 + level * 20
                pdf.drawString(x, y, title)
                start = x + pdf.stringWidth(title, _FONT, 11) + 5
                pdf.drawString(start, y, "." * int((490 - start) / pdf.stringWidth(".", _FONT, 11)))
                pdf.drawRightString(515, y, str(number))
                y -= 24

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert [line for line in result.text.splitlines() if line] == [f"{title} … {number}" for _, title, number in self._ENTRIES]

    def test_long_dot_leaders_do_not_count_against_the_limit_before_they_are_shortened(self):
        """The running character count (`_countable_chars`) included the dot leaders before they were shortened, so a table-of-contents document
        that converts to 2,741 chars was rejected as exceeded at a limit of 8,223 chars. The running decision must not be larger than the character
        count of the full conversion."""
        def draw(pdf, index):
            pdf.setFont(_FONT, 9)
            for row in range(45):
                pdf.drawString(72, 780 - row * 16, f"제{index * 45 + row + 1}절 세부 추진 과제 " + "." * 110 + f" {row + 3}")

        data = _korean_pdf(draw, pages=3)
        full = convert(data, "a.pdf", ConvertOptions(page_markers=False))

        limited = convert(data, "a.pdf", ConvertOptions(page_markers=False, max_chars=full.char_count))

        assert not full.exceeded and not limited.exceeded
        assert limited.text == full.text

    @pytest.mark.parametrize(("text", "shortened"), [
        ("서론 . . . . . . . . 1", "서론 … 1"), ("서론·········1", "서론 … 1"), ("서론 ………… 1", "서론 … 1"),
        ("| 서론 .......... | 1 |", "| 서론 … | 1 |"), ("..........\n끝", "…\n끝"),
        ("그런데…… 말이다", "그런데…… 말이다"), ("1.2.3.4", "1.2.3.4"), ("다....", "다....")])
    def test_only_runs_of_leader_dots_are_shortened(self, text, shortened):
        """Leaders made of spaced dots, middle dots and ellipsis characters are shortened too, while an ellipsis inside prose ('……'), numbering and
        short runs of dots are left as they are."""
        from opendockit.extractors._pdf_paragraphs import _shortened_leaders

        result = _shortened_leaders(text)

        assert result == shortened

    def test_right_aligned_fees_stay_at_the_end_of_their_dot_leaders(self):
        fees = [("계좌 개설", "무료"), ("타행 이체(창구)", "3,000원"), ("타행 이체(인터넷)", "500원"), ("해외 송금", "10,000원")]

        def draw(pdf, index):
            y = 760.0
            for item, fee in fees:
                pdf.setFont(_FONT, 11)
                pdf.drawString(60, y, item)
                start = 60 + pdf.stringWidth(item, _FONT, 11) + 5
                dots = int((515 - pdf.stringWidth(fee, _FONT, 11) - 16 - start) / pdf.stringWidth(".", _FONT, 11))
                pdf.drawString(start, y, "." * dots)
                pdf.drawRightString(515, y, fee)
                y -= 22

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        lines = result.text.splitlines()
        for item, fee in fees:
            assert next(line for line in lines if line.startswith(item)) == f"{item} … {fee}"


def _box(pdf, x, y, mark=None):
    """A 9pt checkbox beside the text baseline y. `mark` is None (empty box), 'check' (a bent line), 'cross' (the two lines of an X) or 'fill' (a
    filled rectangle inside)."""
    pdf.rect(x, y - 1, 9, 9)
    if mark == "check":
        path = pdf.beginPath()
        path.moveTo(x + 1.5, y + 3.5)
        path.lineTo(x + 4, y + 1)
        path.lineTo(x + 8, y + 7)
        pdf.drawPath(path, stroke=1, fill=0)
    elif mark == "cross":
        pdf.line(x + 1.5, y + 0.5, x + 7.5, y + 6.5)
        pdf.line(x + 1.5, y + 6.5, x + 7.5, y + 0.5)
    elif mark == "fill":
        pdf.rect(x + 2, y + 1, 5, 5, stroke=0, fill=1)


class TestCheckboxesDrawnAsShapes:
    """When the checkboxes of a consent form are drawn with rectangles and lines there are no characters, so which option was chosen was lost. Only
    small square boxes right at the left of text are considered: ☑ is put before that text when there is a line or a filled rectangle inside, ☐
    when the box is empty."""

    @pytest.mark.parametrize("mark", ["check", "cross", "fill"])
    def test_ticked_and_empty_boxes_before_their_labels_are_marked(self, mark):
        def draw(pdf, index):
            pdf.drawString(60, 700, "위 개인정보 수집·이용에 동의하십니까?")
            _box(pdf, 330, 700, mark)
            pdf.drawString(343, 700, "동의함")
            _box(pdf, 400, 700)
            pdf.drawString(413, 700, "동의하지 않음")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☑ 동의함" in result.text
        assert "☐ 동의하지 않음" in result.text
        assert result.text.count("☑") == 1

    @pytest.mark.parametrize("ground", ["rect", "rounded"])
    def test_the_white_ground_of_a_box_is_no_tick(self, ground):
        """Forms draw the white ground of a box and then its outline: each box of a form nobody had filled in was ticked (52 on the first
        page of a tax return). A tick over the ground is still one."""
        def box(pdf, x, y, ticked):
            pdf.setFillGray(1)
            if ground == "rect":
                pdf.rect(x, y, 9, 9, stroke=0, fill=1)
            else:
                pdf.roundRect(x, y, 9, 9, 1.5, stroke=0, fill=1)
            pdf.rect(x, y, 9, 9)
            pdf.setFillGray(0)
            if ticked:
                pdf.line(x + 2, y + 2, x + 7, y + 7)
                pdf.line(x + 2, y + 7, x + 7, y + 2)

        def draw(pdf, index):
            for x, label, ticked in ((60, "동의함", True), (200, "동의하지 않음", False)):
                box(pdf, x, 699, ticked)
                pdf.drawString(x + 13, 700, label)

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "☑ 동의함" in text and "☐ 동의하지 않음" in text and text.count("☑") == 1

    def test_squares_that_are_not_checkboxes_are_left_alone(self):
        """A row of character-cell boxes (abutting squares), a filled square bullet, a box far away from text and a large rectangle are not
        checkboxes."""
        def draw(pdf, index):
            pdf.drawString(60, 700, "주민등록번호")
            for column in range(6):
                pdf.rect(140 + column * 12, 699, 12, 12)
            pdf.drawString(220, 700, "앞자리")
            pdf.rect(60, 671, 6, 6, stroke=0, fill=1)
            pdf.drawString(72, 670, "칠한 글머리 항목")
            pdf.rect(60, 639, 9, 9)
            pdf.drawString(200, 640, "멀리 떨어진 글")
            pdf.rect(60, 560, 60, 60)
            pdf.drawString(130, 600, "큰 상자 옆 글")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☐" not in result.text
        assert "☑" not in result.text

    def test_boxes_inside_a_frame_around_the_question_are_still_marked(self):
        def draw(pdf, index):
            pdf.rect(50, 680, 480, 40)
            pdf.drawString(60, 700, "마케팅 정보 수신에 동의하십니까?")
            _box(pdf, 330, 700)
            pdf.drawString(343, 700, "동의함")
            _box(pdf, 400, 700, "check")
            pdf.drawString(413, 700, "동의하지 않음")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☐ 동의함" in result.text
        assert "☑ 동의하지 않음" in result.text


def test_dot_leaders_drawn_apart_from_the_titles_stay_on_one_line():
    """A table of contents drawn in the order entry text, page number, dot leader is grouped as three separate pieces. They must be joined into one
    line (not just the leader and the number)."""
    entries = [("제1장 서론", 3), ("1. 연구 배경", 3), ("2. 연구 목적", 5), ("제2장 현황 분석", 8)]

    def draw(pdf, index):
        y = 750.0
        for title, number in entries:
            pdf.setFont(_FONT, 11)
            pdf.drawString(80, y, title)
            pdf.drawRightString(500, y, str(number))
            start = 80 + pdf.stringWidth(title, _FONT, 11) + 5  # drawing the leader after the number makes pdfminer leave three pieces
            pdf.drawString(start, y, "." * int((481 - start) / pdf.stringWidth(".", _FONT, 11)))
            y -= 22

    result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

    lines = result.text.splitlines()
    for title, number in entries:
        line = next(line for line in lines if line.startswith(title))
        assert line == f"{title} … {number}", line


class TestCheckboxesBesideTheirLabels:
    """Boxes placed after their labels, forms with a slightly wide gap between box and label, and marks that overflow the box a little."""

    def test_boxes_after_their_labels_belong_to_the_label_on_their_left(self):
        """The boxes of '동의함 ☑ 동의하지 않음 ☐' were attached to the label on their right, which swapped the chosen option."""
        def draw(pdf, index):
            pdf.drawString(60, 740, "개인정보 수집·이용에 동의하십니까?")
            pdf.drawString(300, 712, "동의함")
            _box(pdf, 333, 712, "check")
            pdf.drawString(355, 712, "동의하지 않음")
            _box(pdf, 420, 712)
            pdf.drawString(60, 680, "마케팅 정보 수신에 동의하십니까?")
            pdf.drawString(300, 652, "동의함")
            _box(pdf, 333, 652)
            pdf.drawString(355, 652, "동의하지 않음")
            _box(pdf, 420, 652, "cross")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        text = result.text
        assert text.index("동의함 ☑") < text.index("동의하지 않음 ☐") < text.index("동의함 ☐") < text.index("동의하지 않음 ☑")
        assert text.count("☑") == 2
        assert text.count("☐") == 2

    def test_label_a_little_further_than_one_and_a_half_box_widths_still_gets_the_mark(self):
        """With 14pt between an 8pt box and its label (1.75x the box width) the choice silently disappeared."""
        def draw(pdf, index):
            pdf.drawString(60, 780, "희망 교육 과정을 선택하십시오.")
            for row, (label, ticked) in enumerate([("기초 과정", True), ("심화 과정", False), ("실무 과정", True)]):
                y = 750 - row * 20
                pdf.rect(70, y, 8, 8)
                if ticked:
                    pdf.rect(72, y + 2, 4, 4, stroke=0, fill=1)
                pdf.drawString(92, y + 0.5, label)

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☑ 기초 과정" in result.text
        assert "☐ 심화 과정" in result.text
        assert "☑ 실무 과정" in result.text

    def test_mark_that_overflows_the_box_a_little_is_still_a_tick(self):
        """A hand-drawn X that goes 1.5pt beyond the corners of the box (outside the 1pt tolerance) made it an empty box."""
        def draw(pdf, index):
            pdf.drawString(60, 780, "개인정보 수집·이용에 동의하십니까?")
            pdf.rect(60, 710, 10, 10)
            pdf.line(58.5, 708.5, 71.5, 721.5)
            pdf.line(58.5, 721.5, 71.5, 708.5)
            pdf.drawString(75, 711, "동의함")
            pdf.rect(60, 690, 10, 10)
            pdf.drawString(75, 691, "동의하지 않음")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☑ 동의함" in result.text
        assert "☐ 동의하지 않음" in result.text

    def test_rule_running_through_a_box_is_not_a_tick(self):
        """A long line running across a box (underline, separator rule) is not a mark inside the box."""
        def draw(pdf, index):
            pdf.drawString(60, 780, "다음 중 해당하는 곳에 표시하십시오.")
            pdf.rect(60, 740, 10, 10)
            pdf.line(40, 745, 400, 745)
            pdf.drawString(75, 741, "해당 있음")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☐ 해당 있음" in result.text


class TestCheckboxesDrawnAsCurves:
    """Choice marks drawn as rounded boxes and circles (radio buttons). Only rectangles were considered, so which option was chosen was lost in
    PDFs printed from web and Word form controls."""

    @staticmethod
    def _tick(pdf, x, y):
        path = pdf.beginPath()
        path.moveTo(x + 2, y + 4)
        path.lineTo(x + 4.5, y + 1.5)
        path.lineTo(x + 8.5, y + 7.5)
        pdf.drawPath(path, stroke=1, fill=0)

    def test_rounded_boxes_and_radio_circles_are_marked(self):
        def draw(pdf, index):
            pdf.drawString(60, 780, "개인정보 수집·이용에 동의하십니까?")
            for x, label, ticked in [(60, "동의함", True), (160, "동의하지 않음", False)]:
                pdf.roundRect(x, 749, 10, 10, 2, stroke=1, fill=0)
                if ticked:
                    self._tick(pdf, x, 750)
                pdf.drawString(x + 14, 750, label)
            pdf.drawString(60, 720, "마케팅 정보 수신:")
            for x, label, chosen in [(170, "예", False), (220, "아니오", True)]:
                pdf.circle(x + 5, 724, 5, stroke=1, fill=0)
                if chosen:
                    pdf.circle(x + 5, 724, 2.5, stroke=0, fill=1)
                pdf.drawString(x + 14, 720, label)

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☑ 동의함" in result.text
        assert "☐ 동의하지 않음" in result.text
        assert "☐ 예" in result.text
        assert "☑ 아니오" in result.text

    def test_browser_controls_drawn_over_a_white_backing_are_marked(self):
        """Chrome first paints a white backing for every control, then draws a ticked box as a white check inside a colour-filled rounded box and
        an unticked box as a grey outline only. Taking the white backing for a mark would turn empty boxes into ☑ too."""
        def control(pdf, x, y, ticked):
            pdf.setFillColorRGB(1, 1, 1)
            pdf.roundRect(x, y, 9.5, 9.5, 2, stroke=0, fill=1)
            if ticked:
                pdf.setFillColorRGB(0, 0.46, 1)
                pdf.roundRect(x - 0.1, y - 0.1, 9.7, 9.7, 2, stroke=0, fill=1)
                pdf.setStrokeColorRGB(1, 1, 1)
                self._tick(pdf, x - 0.5, y)
            else:
                pdf.setStrokeColorRGB(0.46, 0.46, 0.46)
                pdf.roundRect(x + 0.25, y + 0.25, 9, 9, 2, stroke=1, fill=0)
            pdf.setFillColorRGB(0, 0, 0)
            pdf.setStrokeColorRGB(0, 0, 0)

        def draw(pdf, index):
            pdf.drawString(60, 780, "개인정보 수집·이용 동의")
            control(pdf, 60, 749, True)
            pdf.drawString(74, 750, "동의함")
            control(pdf, 130, 749, False)
            pdf.drawString(144, 750, "동의하지 않음")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☑ 동의함" in result.text
        assert "☐ 동의하지 않음" in result.text

    def test_round_bullets_down_a_list_are_not_checkboxes(self):
        """Round bullets placed one per line (outlined or filled circles) are not choice marks. A curved box is considered only when it has a mark
        or there is another curved box on the same row."""
        def draw(pdf, index):
            for row, label in enumerate(["첫째 항목입니다", "둘째 항목입니다", "셋째 항목입니다"]):
                y = 760 - row * 20
                pdf.circle(65, y + 4, 3, stroke=1, fill=0)
                pdf.circle(65, y - 56, 3, stroke=0, fill=1)
                pdf.roundRect(60, y - 121, 8, 8, 2, stroke=1, fill=0)
                pdf.drawString(74, y, label)
                pdf.drawString(74, y - 60, label)
                pdf.drawString(74, y - 120, label)

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☐" not in result.text
        assert "☑" not in result.text


def test_section_numbers_set_apart_from_the_titles_of_a_table_of_contents_stay_on_their_lines():
    """In a table of contents whose chapter/section number column ('제1장', '1.1') is more than 3x the font size away from the entry text, the
    numbers were bunched separately and became '1.1\\n1.2'."""
    entries = [(0, "제1장", "서론", "1"), (1, "1.1", "연구 배경", "2"), (1, "1.2", "연구 목적", "5"), (0, "제2장", "이론적 배경", "9"),
               (1, "2.1", "선행 연구 검토", "10"), (0, "제3장", "결론", "103")]

    def draw(pdf, index):
        y = 740.0
        for level, number, title, page in entries:
            x = 60 + level * 20
            pdf.drawString(x, y, number)
            start = x + 50
            pdf.drawString(start, y, title)
            dots_start = start + pdf.stringWidth(title, _FONT, 10) + 6
            right = 535 - pdf.stringWidth(page, _FONT, 10)
            pdf.drawString(dots_start, y, "." * int((right - 8 - dots_start) / pdf.stringWidth(".", _FONT, 10)))
            pdf.drawString(right, y, page)
            y -= 22

    result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

    lines = [line for line in result.text.splitlines() if line.strip()]
    for _, number, title, page in entries:
        line = next(line for line in lines if title in line)
        assert line == f"{number} {title} … {page}", line


class TestPiecesOfLogos:
    """A logo or an icon is a coloured tile with a drawing in white or another colour: its pieces are no boxes and no bullets."""

    @staticmethod
    def _convert(*, tile=(0.2, 0.4, 0.3), side=34, height=34, left=60, piece="hexagon", outline=0, inside="", tiles=1):
        def draw(pdf, index):
            pdf.drawString(60, 780, "본문은 이 줄에서 시작합니다.")
            for number in range(tiles):
                pdf.setFillColorRGB(*tile)
                pdf.rect(left - 40 * number, 700, side, height, stroke=0, fill=1)
            pdf.setFillColorRGB(0.9, 0.9, 0.9)
            pdf.setStrokeColorRGB(0.9, 0.9, 0.9)
            if piece == "hexagon":
                path = pdf.beginPath()
                path.moveTo(80, 712)
                for x, y in ((85, 710), (90, 712), (90, 718), (85, 720), (80, 718), (80, 712)):
                    path.lineTo(x, y)
                pdf.drawPath(path, stroke=outline, fill=1)
                pdf.setFillColorRGB(0.2, 0.4, 0.3)
                pdf.rect(82, 713.5, 6, 2, stroke=0, fill=1)
            else:
                pdf.circle(88, 715, 1.7, stroke=0, fill=1)
            pdf.setFillColorRGB(0, 0, 0)
            pdf.drawString(63, 702, inside)
            pdf.drawString(98, 711, "영양 연구")

        return convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

    @pytest.mark.parametrize("piece", ["hexagon", "dot"])
    def test_a_piece_of_a_logo_before_a_name_is_no_mark(self, piece):
        text = self._convert(piece=piece)

        assert "영양 연구" in text
        assert not any(mark in text for mark in "☑☐•◦")

    @pytest.mark.parametrize("other", [{"tile": (1, 1, 1)}, {"side": 120}, {"side": 74, "height": 74, "left": 20}, {"outline": 1}, {"inside": "가"}],
                             ids=["white ground", "the ground of a row", "a card", "drawn outline", "a tile with text"])
    def test_a_box_on_any_other_ground_stays_one(self, other):
        assert "☑ 영양 연구" in self._convert(**other)

    def test_a_dot_on_a_white_ground_stays_a_bullet(self):
        assert "• 영양 연구" in self._convert(piece="dot", tile=(1, 1, 1))

    @pytest.mark.parametrize(("points", "kept"), [(((0, 0), (40, 0), (40, 3), (3, 3), (3, 40), (0, 40)), True),
                                                  (((0, 5), (5, 0), (40, 0), (40, 40), (0, 40)), False)], ids=["an ornament", "a tile"])
    def test_bullets_inside_an_ornament_stay(self, points, kept):
        """An L in the corner of a list has a square box, and the bullets in it stand on the paper."""
        def draw(pdf, index):
            pdf.setFillColorRGB(0.2, 0.4, 0.3)
            path = pdf.beginPath()
            path.moveTo(60 + points[0][0], 700 + points[0][1])
            for x, y in points[1:]:
                path.lineTo(60 + x, 700 + y)
            path.close()
            pdf.drawPath(path, stroke=0, fill=1)
            pdf.setFillColorRGB(0, 0, 0)
            pdf.circle(90, 715, 1.7, stroke=0, fill=1)
            pdf.drawString(102, 711, "영양 연구")

        assert ("• 영양 연구" in convert(_korean_pdf(draw), "a.pdf").text) is kept

    def test_a_page_of_many_tiles_is_not_searched(self, monkeypatch):
        """Each of them would be asked for every shape of the page."""
        from opendockit.extractors import _pdf_marks

        monkeypatch.setattr(_pdf_marks, "_TILES_MAX", 1)

        assert "☑" in self._convert(tiles=2) and "☑" not in self._convert(tiles=1)


class TestIconsAreNoBoxes:
    """The sign of an ORCID after an author, the logo of a journal, the badge of CrossMark beside a title: small filled shapes
    with a mark in them, told by where they link to, or by their words drawn as shapes."""

    @staticmethod
    def _convert(*, link=None, url="https://orcid.org/0000-0002-1825-0097", letters=0, outline=0, dot=False, label_inside=False):
        """A green round shape with a mark in it before a name. `link` is the rectangle of a link (x0, y0, x1, y1), `letters` the
        number of letters drawn as shapes in the frame around it."""
        def draw(pdf, index):
            pdf.drawString(60, 780, "본문은 이 줄에서 시작합니다.")
            if letters:
                side = 62 if label_inside else 27
                pdf.rect(52, 686, side, side, stroke=1, fill=0)
                for letter in range(letters):
                    path = pdf.beginPath()
                    path.moveTo(53 + 1.2 * letter, 688)
                    path.lineTo(54 + 1.2 * letter, 688)
                    path.lineTo(53.5 + 1.2 * letter, 690)
                    path.close()
                    pdf.drawPath(path, stroke=0, fill=1)
            pdf.setFillColorRGB(0.45, 0.75, 0.27)
            pdf.roundRect(60, 699, 12, 12, 5, stroke=outline, fill=1)
            pdf.setFillColorRGB(0.95, 0.9, 0.5)
            pdf.rect(62, 701, 6, 3, stroke=0, fill=1)
            if dot:
                pdf.circle(69, 704.5, 1.5, stroke=0, fill=1)
            pdf.setFillColorRGB(0, 0, 0)
            pdf.drawString(82 if letters else 76, 701, "김하나")
            if link:
                pdf.linkURL(url, link)

        return convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

    @pytest.mark.parametrize(("url", "link"), [
        ("https://orcid.org/0000-0002-1825-0097", (60, 699, 72, 711)), ("http://www.orcid.org/0000-0002-1825-0097", (60, 699, 120, 711)),
        ("https://crossmark.crossref.org/dialog?doi=10.1000/rows", (48, 690, 75, 717)), ("https://example.org/journal/rows", (50, 690, 130, 726))])
    @pytest.mark.parametrize("outline", [0, 1])
    def test_a_shape_that_links_to_an_author_or_a_journal_is_an_icon(self, url, link, outline):
        """Nor is a dot of it a bullet."""
        text = self._convert(link=link, url=url, outline=outline, dot=True)

        assert "김하나" in text
        assert not any(mark in text for mark in "☑☐•◦▪▫")

    @pytest.mark.parametrize("url", ["https://example.org/survey?choice=2", "https://example.org/orcid.org/", "https://notorcid.org/1", "https://orcid.org/register",
                                     "https://example.org/journal/12/article"])
    @pytest.mark.parametrize("link", [(60, 699, 72, 711), (50, 690, 130, 726)], ids=["the box alone", "a card"])
    def test_a_box_that_links_anywhere_else_stays_one(self, url, link):
        """The choice of a survey in a mail is a link, and so is a card with its ticks."""
        assert "☑" in self._convert(link=link, url=url)

    def test_an_item_that_links_to_a_journal_stays_one(self):
        """The link is as high as the line: no logo."""
        assert "☑" in self._convert(link=(60, 698, 140, 712), url="https://example.org/journal/rows")

    @pytest.mark.parametrize(("url", "heading"), [("https://orcid.org/0000-0002-1825-0097", False),
                                                  ("https://crossmark.crossref.org/dialog?doi=10.1000/rows", True)])
    def test_the_line_after_the_sign_of_an_author_is_no_heading(self, url, heading):
        """A piece of the line of the authors, as large as a heading; a title may stand beside a badge."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        pdf.setFont("Helvetica-Bold", 20)
        pdf.drawString(60, 780, "Reading the rows of a table")
        pdf.setFillColorRGB(0.45, 0.75, 0.27)
        pdf.roundRect(60, 699, 12, 12, 5, stroke=0, fill=1)
        pdf.setFillColorRGB(0.95, 0.9, 0.5)
        pdf.rect(62, 701, 6, 3, stroke=0, fill=1)
        pdf.linkURL(url, (60, 699, 72, 711))
        pdf.setFillColorRGB(0, 0, 0)
        pdf.setFont("Helvetica", 14)
        pdf.drawString(76, 700, "Mary Smith and others")
        pdf.setFont("Helvetica", 10)
        for row in range(8):
            pdf.drawString(60, 660 - 12 * row, "The rows of a table are read from the page and its rules say where each of them ends.")
        pdf.save()

        text = convert(buffer.getvalue(), "a.pdf").text

        assert "☑" not in text
        assert ("# Mary Smith and others" in text) is heading

    @pytest.mark.parametrize(("gap", "heading"), [(4, False), (40, True)])
    def test_a_title_in_the_next_column_stays_one(self, gap, heading):
        """A name with its sign in the margin, and the title beside it: a line as high as a title is looked for no further off."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        pdf.setFillColorRGB(0.45, 0.75, 0.27)
        pdf.roundRect(100, 779, 12, 12, 5, stroke=0, fill=1)
        pdf.setFillColorRGB(0.95, 0.9, 0.5)
        pdf.rect(102, 781, 6, 3, stroke=0, fill=1)
        pdf.linkURL("https://orcid.org/0000-0002-1825-0097", (100, 779, 112, 791))
        pdf.setFillColorRGB(0, 0, 0)
        pdf.setFont("Helvetica-Bold", 20)
        pdf.drawString(112 + gap, 778, "Reading the rows of a table")
        pdf.setFont("Helvetica", 10)
        for row in range(8):
            pdf.drawString(112 + gap, 740 - 12 * row, "The rows of a table are read from the page, and its rules say where they end.")
        pdf.save()

        assert ("# Reading the rows of a table" in convert(buffer.getvalue(), "a.pdf").text) is heading

    def test_a_link_beside_the_box_says_nothing(self):
        assert "☑" in self._convert(link=(76, 698, 110, 712))

    @pytest.mark.parametrize(("letters", "marked"), [(5, True), (18, False)])
    def test_the_mark_on_a_badge_is_no_tick(self, letters, marked):
        """A badge has its words drawn as shapes under the mark."""
        assert ("☑" in self._convert(letters=letters)) is marked

    def test_a_card_with_its_label_is_no_badge(self):
        """Small ornaments in a row, and the words of the box as characters."""
        assert "☑" in self._convert(letters=18, label_inside=True)


class TestBulletsDrawnAsCircles:
    """Chrome draws `<ul>` bullets not as characters but as 3pt curves (a filled circle at level 1, an outlined circle at level 2), so the bullets
    disappeared and the list hierarchy was flattened."""

    def test_filled_and_hollow_circle_bullets_become_bullet_characters(self):
        items = [(0, "CI 파이프라인이 모두 통과했는지 확인한다."), (1, "단위 테스트 커버리지 80% 이상"), (1, "보안 스캔 경고 0건"),
                 (0, "배포 공지를 채널에 올린다.")]

        def draw(pdf, index):
            pdf.setFont(_FONT, 10.5)
            pdf.drawString(72, 780, "1. 사전 점검")
            for number, (level, text) in enumerate(items):
                y = 760 - number * 16
                x = 92 + level * 30
                pdf.circle(x + 1.5, y + 3.5, 1.5, stroke=level, fill=1 - level)
                pdf.drawString(x + 11.5, y, text)

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert ("• CI 파이프라인이 모두 통과했는지 확인한다.\n\n◦ 단위 테스트 커버리지 80% 이상\n\n◦ 보안 스캔 경고 0건\n\n"
                "• 배포 공지를 채널에 올린다.") in result.text

    def test_third_level_square_bullets_are_kept(self):
        """Chrome draws level-3 bullets as filled squares of the same size, so they disappeared in a check that looked at circles only."""
        items = [(0, "1단계: 현황 분석"), (1, "이해관계자 인터뷰"), (2, "내부 부서 12곳"), (2, "외부 협력사 5곳")]

        def draw(pdf, index):
            pdf.setFont(_FONT, 10.5)
            for number, (level, text) in enumerate(items):
                y = 760 - number * 16
                x = 92 + level * 30
                if level == 2:
                    pdf.rect(x, y + 2, 3.75, 3.75, stroke=0, fill=1)
                else:
                    pdf.circle(x + 1.5, y + 3.5, 1.5, stroke=level, fill=1 - level)
                pdf.drawString(x + 11.5, y, text)

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "◦ 이해관계자 인터뷰\n\n▪ 내부 부서 12곳\n\n▪ 외부 협력사 5곳" in result.text

    def test_large_circle_next_to_a_label_is_not_a_bullet(self):
        """A circle as large as the line height (a radio button, for example) is not a bullet."""
        def draw(pdf, index):
            pdf.setFont(_FONT, 10.5)
            pdf.circle(96, 763.5, 4.5, stroke=1, fill=0)
            pdf.drawString(104, 760, "예")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "◦" not in result.text and "•" not in result.text


class TestTableOfContentsWithoutLeaders:
    """In a table of contents without leaders, with only the page numbers aligned at the right edge, the entries indented by level have different
    left edges, so the 'label value' group was broken and the page numbers came out in a bunch after all the entries had been read."""

    _ENTRIES = [(0, "Ⅰ. 사업 개요", 1), (1, "1. 추진 배경", 2), (1, "2. 사업 목표", 4), (0, "Ⅱ. 현황 분석", 7),
                (1, "1. 시장 동향", 8), (1, "2. 경쟁사 분석", 11), (0, "Ⅲ. 추진 전략", 18), (0, "Ⅳ. 기대 효과", 27)]

    def test_indented_entries_keep_their_right_aligned_page_numbers(self):
        def draw(pdf, index):
            pdf.setFont(_FONT, 18)
            pdf.drawString(72, 770, "목 차")
            y = 720.0
            for level, title, number in self._ENTRIES:
                pdf.setFont(_FONT, 12 if level == 0 else 11)
                pdf.drawString(72 + level * 20, y, title)
                pdf.drawRightString(523, y, str(number))
                y -= 26

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        lines = result.text.splitlines()
        for _, title, number in self._ENTRIES:
            assert f"{title} {number}" in lines


class TestPageNumbersWithoutLeaders:
    """A table of contents set without leaders: the number of a page stands far to the right of its entry, pdfminer reads
    the numbers as a column of their own, and they came out bunched after the entries ('Introduction', 'Section 1.1: …'
    and then 'v', 'vi', '1', '3', '5'): nobody could tell which page an entry is on."""

    _FRONT = [("Acknowledgment of Country", "v"), ("Accessibility Information", "vi"), ("About the Authors", "viii"),
              ("Introduction", "1")]
    _BODY = [("Section 1.1: Data and Types of Statistical Variables", "3"), ("Section 1.2: Descriptive Statistics", "5"),
             ("Section 1.3: Missing Data", "6"), ("Section 1.4: A Rather Longer Title of a Section of the Book", "10")]

    @staticmethod
    def _lines(entries: list[tuple[str, str]], *, part: str | None = None, right: float = 520, size: float = 10,
               number_size: float | None = None, body: bool = False) -> list[str]:
        def draw(pdf, index):
            pdf.setFont("Helvetica", 22)
            pdf.drawString(60, 780, "Contents")
            y = 720.0
            if body:
                pdf.setFont("Helvetica", size)
                for line in range(4):
                    pdf.drawString(60, y, f"A paragraph of the page says something on line {line + 1} of it here.")
                    y -= 15
                y -= 15
            for place, (title, number) in enumerate(entries):
                if part and place == len(entries) // 2:
                    pdf.setFont("Helvetica", size * 1.2)
                    pdf.drawString(60, y - 6, part)
                    y -= 30
                pdf.setFont("Helvetica", size)
                pdf.drawString(60, y, title)
                pdf.setFont("Helvetica", number_size or size)
                pdf.drawRightString(right, y, number)
                y -= 17

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text
        return [line for line in text.splitlines() if line.strip()]

    def test_each_number_stays_on_the_line_of_its_entry(self):
        lines = self._lines([*self._FRONT, *self._BODY])

        for title, number in [*self._FRONT, *self._BODY]:
            assert f"{title} {number}" in lines
        assert not any(line in {number for _, number in [*self._FRONT, *self._BODY]} for line in lines)

    def test_a_line_between_the_groups_of_entries_is_no_hindrance(self):
        lines = self._lines([*self._FRONT, *self._BODY], part="Part I. Chapter One - Exploring Your Data")

        assert "Introduction 1" in lines and "Section 1.1: Data and Types of Statistical Variables 3" in lines

    def test_two_rows_are_too_few(self):
        """Three rows and more: two numbers at one edge are what any two lines may have."""
        assert "Introduction 1" not in self._lines([("Acknowledgments", "v"), ("Introduction", "1")], body=True)
        assert "Introduction 1" in self._lines([("Acknowledgments", "v"), ("Preface", "ix"), ("Introduction", "1")], body=True)

    def test_numbers_that_fall_are_no_page_numbers(self):
        """A column of values beside their labels: the pages of a book do not go back."""
        values = [("Apples of the season sold in the first week", "40"), ("Pears from the south", "12"), ("Plums", "30"),
                  ("Cherries of the valley", "7")]
        lines = self._lines(values, body=True)

        # joined by the rule of labels and values or left apart: every number is there once
        assert sorted(number for _, number in values) == sorted(n for line in lines for n in [line.rsplit(" ", 1)[-1]] if n.isdigit())

    def test_line_numbers_in_the_margin_of_a_text_are_not_written_into_its_sentences(self):
        """A statute or a poem numbered every third line: most of its lines have no number."""
        prose = ["This agreement is made between the seller and the buyer named below,", "who agree to the sale of the house at the sum named in the same, now",
                 "and for ever, free of every charge and claim that any other may hold,", "and the seller shall give up the keys of it on the day first written",
                 "above, when the whole of the sum has been paid into the account named", "by the seller for that end and the deed has been signed by them both,",
                 "and neither shall afterwards ask anything more of the other for it at", "any time or in any place, whatever may be found in or about the house",
                 "once the keys are given, save what the law of the land gives to each."]

        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            for row, line in enumerate(prose):
                pdf.drawString(60, 720 - row * 15, line)
                if row % 3 == 2:
                    pdf.drawRightString(540, 720 - row * 15, str(row + 1))

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "named in the same, now\nand for ever" in text and "now 3" not in text and "hold, 6" not in text

    def test_numbers_set_to_the_left_of_their_column_are_joined_too(self):
        def draw(pdf, index):
            pdf.setFont("Helvetica", 22)
            pdf.drawString(60, 780, "Contents")
            pdf.setFont("Helvetica", 10)
            for row, (title, number) in enumerate([*self._FRONT, *self._BODY]):
                pdf.drawString(60, 720 - row * 17, title)
                pdf.drawString(500, 720 - row * 17, number)

        lines = [line for line in convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text.splitlines() if line.strip()]

        for title, number in [*self._FRONT, *self._BODY]:
            assert f"{title} {number}" in lines

    def test_two_entries_on_one_page_and_capital_numerals(self):
        lines = self._lines([("Foreword", "IV"), ("Thanks", "IV"), ("Introduction", "1"), ("A first look", "1"), ("A second look", "2")], body=True)

        assert "Foreword IV" in lines and "Thanks IV" in lines and "A first look 1" in lines

    def test_roman_numerals_come_before_digits_and_in_their_order(self):
        from opendockit.extractors._pdf_row_joins import _page_of

        labels = ["i", "iv", "v", "ix", "xiv", "XL", "xc", "1", "2", "10", "311"]

        assert [_page_of(label) for label in labels] == sorted(_page_of(label) for label in labels)
        assert _page_of("xiv") == (0, 14) and _page_of("XL") == (0, 40) and _page_of("7") == (1, 7)
        assert _page_of("12\u201313") == (1, 12) and _page_of("12-13") == (1, 12)   # of a range of pages, the first

    def test_rows_of_one_edge_in_turn_are_found_and_others_are_not(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _page_number_rows

        def row(top: float, title: str, number: str, edge: float = 520.0, size: float = 10.0, number_size: float | None = None) -> list:
            return [_Line(top=top, bottom=top + size, x0=60.0, x1=60.0 + len(title) * 5, text=title, size=size),
                    _Line(top=top, bottom=top + size, x0=edge - len(number) * 5, x1=edge, text=number, size=number_size or size)]

        rows = [row(100, "Preface", "v"), row(120, "Introduction", "1"), row(140, "Methods", "12"), row(160, "Results", "30")]

        assert _page_number_rows(rows, set()) == rows
        assert _page_number_rows(rows[:2], set()) == []                                               # too few
        assert _page_number_rows([*rows[:3], row(160, "Results", "9")], set()) == []                  # the pages go back
        assert _page_number_rows([*rows[:2], row(140, "Methods", "12", edge=480.0)], set()) == []     # another edge
        assert _page_number_rows([*rows[:2], row(140, "Methods", "12", number_size=14.0)], set()) == []   # another size
        assert _page_number_rows([*rows[:2], row(140, "Methods", "about 12")], set()) == []           # no page number
        assert _page_number_rows([*rows[:2], row(140, "7", "12")], set()) == []                       # two numbers are no entry
        assert _page_number_rows(rows, {id(rows[1][0])}) == [rows[0], rows[2], rows[3]]               # a line taken before
        assert _page_number_rows([[*rows[0], rows[1][1]], *rows[1:]], set()) == rows[1:]              # three pieces are no pair
        swapped = [row(100, "v", "Preface"), row(120, "1", "Introduction"), row(140, "12", "Methods")]
        assert _page_number_rows(swapped, set()) == []                                                # the number stands to the right
        assert _page_number_rows([*rows[:2], row(140, "Methods", "12345")], set()) == []              # five digits are no page
        drifting = [row(100 + 20 * step, f"Entry {step}", str(step + 1), edge=520.0 + step * 2.0) for step in range(6)]
        assert _page_number_rows(drifting, set()) != drifting                                         # one edge, not a slope
        ranged = [*rows[:3], row(160, "Results", "30\u201334")]
        assert _page_number_rows(ranged, set()) == ranged                                             # a range of pages is a page
        dated = [rows[0], row(110, "The transfers are not yet done", "17-04-2020", edge=530.0), rows[1], rows[2], rows[3]]
        assert _page_number_rows(dated, set()) == []                                                  # a date among the numbers
        spread = [rows[0], *([[_Line(top=105.0 + 2 * n, bottom=112.0, x0=60.0, x1=300.0, text="prose", size=10.0)] for n in range(5)]),
                  rows[1], rows[2]]
        spread.sort(key=lambda found: found[0].top)
        assert _page_number_rows(spread, set()) == []                                                 # most rows have no number

    def test_a_column_is_joined_whole_or_not_at_all(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _page_number_rows

        def row(top: float, title: str, number: str, edge: float = 520.0, left: float | None = None, number_size: float = 10.0) -> list:
            x0 = edge - len(number) * 5 if left is None else left
            return [_Line(top=top, bottom=top + 10, x0=60.0, x1=60.0 + len(title) * 5, text=title, size=10.0),
                    _Line(top=top, bottom=top + 10, x0=x0, x1=x0 + len(number) * 5, text=number, size=number_size)]

        def column(numbers: list[str], **how) -> list:
            return [row(100 + 20 * index, f"Entry {index} of the list", number, **how) for index, number in enumerate(numbers)]

        # numbers of one and of two digits are one column, whichever edge they share: none of them is joined without the others
        assert _page_number_rows(column(["8", "9", "10", "11", "12", "3"]), set()) == []              # the last falls: none
        assert _page_number_rows(column(["3", "5", "9", "12", "15", "2", "4"]), set()) == []
        left = [row(100 + 20 * index, f"Entry {index}", number, left=500.0) for index, number in enumerate(["7", "9", "10", "11", "100"])]
        assert _page_number_rows(left, set()) == left                                                 # set to the left: all
        middle = [row(100 + 20 * index, f"Entry {index}", number, left=500.0 - len(number) * 2.5)
                  for index, number in enumerate(["7", "9", "10", "1100", "1101"])]   # left and right edges 7.5pt apart
        assert _page_number_rows(middle, set()) == middle                                             # about one middle
        # of eight rows one may fall, or stand off the edge: an entry out of its order, the running foot of the page
        long = column(["3", "10", "17", "24", "31", "38", "45", "52", "7"])
        assert _page_number_rows(long, set()) == long
        assert _page_number_rows(column(["3", "10", "17", "24", "31", "38", "45", "9", "7"]), set()) == []   # two falls of nine
        astray = column(["3", "10", "17", "24", "31", "38", "45", "52"])
        astray[3] = row(160, "Entry 3 of the list", "24", edge=512.0)
        assert _page_number_rows(astray, set()) == astray
        astray[5] = row(200, "Entry 5 of the list", "38", edge=512.0)
        assert _page_number_rows(astray, set()) == []
        # a number smaller than its entry belongs to the column; a larger one is no number of it
        small = column(["3", "10", "17"])
        small[1] = row(120, "Entry 1 of the list", "10", number_size=8.0)
        assert _page_number_rows(small, set()) == small
        small[1] = row(120, "Entry 1 of the list", "10", number_size=5.0)
        assert _page_number_rows(small, set()) == []

    def test_rows_among_the_numbered_ones(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _page_number_rows

        def line(top: float, text: str, x0: float = 60.0, x1: float | None = None) -> _Line:
            return _Line(top=top, bottom=top + 10, x0=x0, x1=x0 + len(text) * 5 if x1 is None else x1, text=text, size=10.0)

        def row(top: float, title: str, number: str) -> list:
            return [line(top, title), line(top, number, x0=520.0 - len(number) * 5)]

        entries = [row(100, "Preface", "v"), row(200, "Introduction", "1"), row(300, "Methods", "12")]
        plain = [[line(110 + 10 * index, "A line of the description of it")] for index in range(18) if index % 10 != 9]
        # 3 rows of 19 are too few ...
        assert _page_number_rows(sorted([*entries, *plain], key=lambda found: found[0].top), set()) == []
        some = sorted([*entries, *plain[:5]], key=lambda found: found[0].top)       # 3 of 8 rows are too few, 3 of 7 enough
        assert _page_number_rows(some, set()) == [] and _page_number_rows(some[:-4] + some[-3:], set()) == entries
        # ... but not when the rows between are entries read whole, each with its page number at the end in the column,
        whole = [[line(110 + 10 * index, f"1.{index} A part . . . . . . {index + 1}", x1=520.0)] for index in range(18) if index % 10 != 9]
        assert _page_number_rows(sorted([*entries, *whole], key=lambda found: found[0].top), set()) == entries
        # or entries in three pieces; those are left as they are
        three = [[line(110 + 10 * index, f"1.{index}"), line(110 + 10 * index, "A part", x0=90.0), line(110 + 10 * index, "7", x0=515.0)]
                 for index in range(18) if index % 10 != 9]
        assert _page_number_rows(sorted([*entries, *three], key=lambda found: found[0].top), set()) == entries
        # rows another rule has joined are not counted among the rows
        taken = {id(found[0]) for found in plain}
        assert _page_number_rows(sorted([*entries, *plain], key=lambda found: found[0].top), taken) == entries
        # a date or a sum in the column: a column of another kind
        for value in ("17-04-2020", "1,250.00"):
            dated = [*entries, [line(150, "The transfers are not yet done"), line(150, value, x0=480.0)]]
            assert _page_number_rows(sorted(dated, key=lambda found: found[0].top), set()) == []
        worded = [*entries, [line(150, "The transfers are"), line(150, "not yet done", x0=480.0)]]
        assert _page_number_rows(sorted(worded, key=lambda found: found[0].top), set()) == entries

    def test_the_lines_of_running_text_are_no_entries(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _page_number_rows, _running_text

        def row(top: float, text: str, number: str, width: float | None = None) -> list:
            return [_Line(top=top, bottom=top + 10, x0=60.0, x1=60.0 + (len(text) * 5 if width is None else width), text=text, size=10.0),
                    _Line(top=top, bottom=top + 10, x0=520.0 - len(number) * 5, x1=520.0, text=number, size=10.0)]

        # a third of the lines start with a small letter
        sentence = [row(100, "This agreement is made between the", "1"), row(120, "seller and the buyer named below", "2"),
                    row(140, "Who agree to the sale of the house", "3")]
        assert _running_text(sentence, sentence) and _page_number_rows(sentence, set()) == []
        capitals = [row(100, "This agreement is made between the", "1"), row(120, "Seller and the buyer named below", "2"),
                    row(140, "Who agree to the sale of the house", "3"), row(160, "At the sum named in it", "4")]
        assert not _running_text(capitals, capitals) and _page_number_rows(capitals, set()) == capitals
        # long lines of one measure
        measure = [row(100 + 20 * index, f"Line {index} of the deed says what the party of the first part must do.", str(index + 1), width=340.0 + index)
                   for index in range(4)]
        assert _running_text(measure, measure)
        ragged = [row(100 + 20 * index, f"Line {index} of the deed says what the party of the first part must do.", str(index + 1), width=340.0 - 40 * index)
                  for index in range(4)]
        assert not _running_text(ragged, ragged)
        short = [row(100 + 20 * index, f"Line {index} of the deed", str(index + 1), width=190.0) for index in range(4)]
        assert not _running_text(short, short)
        # the length is counted in sizes: a full line of Korean holds few characters
        korean = [row(100 + 20 * index, "\uc774 \ubc95\uc740 \uad6d\ubbfc\uc758 \uad8c\ub9ac\ub97c \uaddc\uc815\ud568\uc73c\ub85c", str(index + 1), width=400.0)
                  for index in range(4)]
        assert _running_text(korean, korean) and _page_number_rows(korean, set()) == []
        # never entries with their leaders: the second line of a long entry starts with a small letter too
        leaders = [row(100, "35A Further information or documents to support an application …", "12", width=340.0),
                   row(120, "licence in certain cases) …", "13", width=340.0), row(140, "under this part . . . .", "14", width=340.0),
                   row(160, "36 Renewal of a licence that has ended … ..", "15", width=340.0)]
        assert not _running_text(leaders, leaders) and _page_number_rows(leaders, set()) == leaders
        stops = [row(100 + 20 * index, f"Line {index} of the deed says what the party of the first part must do.", str(index + 1), width=340.0)
                 for index in range(4)]
        assert _running_text(stops, stops)                                                            # a full stop is no leader


class TestLinesAmongEntriesAreNoHeadings:
    """A contents page sets the titles of its parts in bold and often its entries larger than the body of the document,
    and each became a heading ('## Part I. Chapter One', '### Introduction 1'): every title of the document twice, the
    first time over nothing but page numbers."""

    _PARTS = [("Part I. Exploring Your Data", [("Section 1.1: Data and Types of Statistical Variables in a Study", "3"),
                                               ("Section 1.2: Descriptive Statistics and what they say of a Sample", "5"),
                                               ("Section 1.3: Missing Data", "6")]),
              ("Part II. Test Statistics", [("Section 2.1: Values of p", "12"), ("Section 2.2: Significance and what it does not mean at all", "13"),
                                            ("Section 2.3: Confidence Intervals and the Sizes of Effects", "14")])]

    @staticmethod
    def _text(parts, *, entry_size: float = 10, part_font: str = "Helvetica-Bold", part_size: float = 10, part_x: float = 60,
              restart: bool = False, with_body: bool = True) -> str:
        def draw(pdf, index):
            if index == 1:
                pdf.setFont("Helvetica-Bold", 10)
                pdf.drawString(60, 760, "Part I. Exploring Your Data")
                pdf.setFont("Helvetica", 10)
                for row in range(30):
                    pdf.drawString(60, 740 - row * 14, f"The body of the document says something on line {row + 1} of this page of it.")
                return
            pdf.setFont("Helvetica", 22)
            pdf.drawString(60, 780, "Contents")
            y = 730.0
            for place, (part, entries) in enumerate(parts):
                pdf.setFont(part_font, part_size)
                pdf.drawString(part_x, y, part)
                y -= 20
                for title, number in entries:
                    pdf.setFont("Helvetica", entry_size)
                    pdf.drawString(75, y, title)
                    pdf.drawRightString(520, y, str(int(number) - (11 if restart and place else 0)))
                    y -= 17
                y -= 8

        return convert(_korean_pdf(draw, pages=2 if with_body else 1), "a.pdf", ConvertOptions(page_markers=False)).text

    def test_the_bold_title_of_a_part_among_the_entries_is_no_heading(self):
        lines = self._text(self._PARTS).splitlines()

        assert "# Contents" in lines and "Part II. Test Statistics" in lines
        assert not any(line.startswith("#") and "Part II" in line for line in lines)
        assert "Section 2.1: Values of p 12" in lines
        # the same title over the body of the document is a heading
        assert any(line.startswith("#") and "Part I. Exploring Your Data" in line for line in lines)

    def test_a_larger_title_of_a_part_and_one_set_to_the_left_are_none_either(self):
        larger = self._text(self._PARTS, part_font="Helvetica", part_size=13).splitlines()
        outdent = self._text(self._PARTS, part_x=40).splitlines()

        for lines in (larger, outdent):
            assert "Part II. Test Statistics" in lines

    def test_entries_set_larger_than_the_body_are_no_headings(self):
        lines = self._text(self._PARTS, entry_size=13).splitlines()

        assert "Section 1.3: Missing Data 6" in lines and "Section 2.1: Values of p 12" in lines
        assert [line for line in lines if line.startswith("#") and "Section" in line] == []

    def test_the_head_of_a_list_whose_numbers_start_again_stays_a_heading(self):
        lists = [("Contents of the Book", [(f"Chapter {index} of the Book and its Title", str(index * 9)) for index in range(1, 9)]),
                 ("List of Figures", [("Figure 1: The first of them", "12"), ("Figure 2: The second", "13"), ("Figure 3: The third", "14")])]

        lines = self._text(lists, restart=True, part_size=13).splitlines()

        assert "Figure 2: The second 2" in lines
        assert any(line.startswith("#") and "List of Figures" in line for line in lines)

    def test_the_heads_of_a_list_of_labels_and_values_stay_headings(self):
        """A menu, a data sheet, a ranking: rows of labels and rising numbers, none joined by the rule of page numbers."""
        menu = [("STARTERS", [("Soup of the day", "5"), ("Bread and olives", "6"), ("Smoked fish", "7")]),
                ("MAINS", [("Roast chicken", "12"), ("Grilled trout", "14"), ("Steak and chips", "18")]),
                ("AFTERS", [("Apple tart", "19"), ("Cheese", "20"), ("Ice cream", "21")])]

        lines = self._text(menu, with_body=False).splitlines()

        assert "Roast chicken 12" in lines
        assert [line.lstrip("# ") for line in lines if line.startswith("#")][-3:] == ["STARTERS", "MAINS", "AFTERS"]

    def test_a_line_outside_the_column_is_judged_as_before(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _mark_the_entries

        def line(top: float, text: str, x0: float = 75.0, x1: float | None = None) -> _Line:
            return _Line(top=top, bottom=top + 10, x0=x0, x1=x0 + len(text) * 5 if x1 is None else x1, text=text, size=10.0)

        column = [[line(100 + 20 * index, f"Entry {index}"), line(100 + 20 * index, str(index + 1), x0=510.0)] for index in range(4)]
        among, before, after = line(110, "Part One"), line(80, "Contents"), line(175, "Notes")
        left, far_left, right = line(130, "Part Two", x0=40.0), line(130, "A column beside", x0=10.0, x1=28.0), line(150, "Beside", x0=530.0)
        lines = [among, before, after, left, far_left, right]

        _mark_the_entries(column, lines)

        assert [found.among_entries for found in lines] == [True, False, False, True, False, False]


class TestEntriesWithLeadersBeforeTables:
    """LaTeX sets the dots of a leader half a size apart, each in a box of its own: pdfminer reads one entry whole and the next
    in forty pieces of one dot. The dots of all leaders of a page stand on one grid, so the entries became a table with a
    dot in each cell, or a paragraph of one dot each; and where every leader was read whole, the entries, their page
    numbers and the words of the chapters set without a leader were the three columns of a table."""

    _ENTRIES = [(0, "1 Introduction", "2"), (1, "1.1 Background of the work", "2"), (1, "1.2 Aims", "3"), (0, "2 Methods", "5"),
                (1, "2.1 Data", "5"), (1, "2.2 The model and its parts", "11"), (0, "References", "61")]
    _LINES = ["1 Introduction 2", "1.1 Background of the work \u2026 2", "1.2 Aims \u2026 3", "2 Methods 5", "2.1 Data \u2026 5",
              "2.2 The model and its parts \u2026 11", "References 61"]
    # how far apart the dots are drawn: read one by one, and read as one line with their entry
    _APART, _CLOSE = 9.0, 7.5

    @staticmethod
    def _dots(pdf, start: float, end: float, y: float, pitch: float = 9.0) -> float:
        """Draw the dots of a leader on the grid of `pitch` from `start` to `end`, each with a call of its own; where the
        last one stands."""
        place = int(start / pitch) + 1
        while place * pitch < end:
            pdf.drawString(place * pitch, y, ".")
            place += 1
        return (place - 1) * pitch

    @classmethod
    def _contents(cls, pitches: list[float], *, glued: bool = False, number_column: bool = False) -> list[str]:
        """The lines of a contents page whose chapters are set in bold without a leader, followed by the page the first
        chapter starts on. The leaders of the entries are drawn at `pitches` in turn; `glued` runs the dots up to the number of
        the page, which is then read with the last of them, and `number_column` the number of a chapter in a column of its own."""
        def draw(pdf, index):
            if index == 1:
                pdf.setFont("Helvetica-Bold", 14)
                pdf.drawString(72, 760, "1 Introduction")
                pdf.setFont("Helvetica", 10)
                for row in range(30):
                    pdf.drawString(72, 735 - row * 14, f"The body of the document says something on line {row + 1} of this page of it.")
                return
            pdf.setFont("Helvetica-Bold", 20)
            pdf.drawString(72, 760, "Contents")
            y, drawn = 720.0, 0
            for level, title, number in cls._ENTRIES:
                font = "Helvetica" if level else "Helvetica-Bold"
                pdf.setFont(font, 10)
                x = 72 + level * 15
                if number_column and not level and title[0].isdigit():
                    pdf.drawString(x, y, title.split(" ", 1)[0])
                    pdf.drawString(x + 15, y, title.split(" ", 1)[1])
                else:
                    pdf.drawString(x, y, title)
                if level:
                    # the numbers end at one edge, as a table of contents sets them: `glued`, the dots run up to them
                    end = 523 - pdf.stringWidth(number, font, 10) - 3 if glued else 496
                    cls._dots(pdf, x + pdf.stringWidth(title, font, 10), end, y, pitches[drawn % len(pitches)])
                    drawn += 1
                pdf.drawRightString(523, y, number)
                y -= 12

        text = convert(_korean_pdf(draw, pages=2), "a.pdf", ConvertOptions(page_markers=False)).text
        return [line for line in text.splitlines() if line.strip()]

    @pytest.mark.parametrize(("pitches", "how"), [
        ([_APART], {}),                              # every dot a piece of its own
        ([_CLOSE], {}),                              # every leader read whole with its entry, the number apart
        ([_APART, _CLOSE], {}),                      # one entry in pieces, the next whole
        ([_APART], {"glued": True}),                 # the number read with the last dot: '. 11'
        ([_APART], {"number_column": True}),         # '1' and 'Introduction' apart
        ([_CLOSE], {"number_column": True}),
    ])
    def test_each_entry_is_one_line_with_its_page(self, pitches, how):
        lines = self._contents(pitches, **how)

        assert lines[:8] == ["# Contents", *self._LINES], lines[:12]
        # no entry is a heading, and the chapter over the body still is
        assert [line for line in lines if line.startswith("#")] == ["# Contents", "## 1 Introduction"]
        assert not any(line.startswith("|") or line.strip(". ") == "" or line.strip().isdigit() for line in lines)

    @staticmethod
    def _joined(draw) -> int:
        """How many pieces `_join_leader_entries` joined into others on the page that `draw` draws."""
        from opendockit.extractors import pdf as pdf_module
        from opendockit.extractors._pdf_row_joins import _join_leader_entries

        joined = []

        def spy(page):
            before = len(page.lines)
            _join_leader_entries(page)
            joined.append(before - len(page.lines))

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(pdf_module, "_join_leader_entries", spy)
            convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))
        assert joined
        return sum(joined)

    def test_entries_side_by_side_are_one_line_each(self):
        left = [("1.1 First things", "5"), ("1.2 Second things", "7"), ("1.3 Third things", "9")]
        right = [("4.1 A series", "15"), ("4.2 The rest", "16"), ("4.3 More of it", "18")]

        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            for row, entries in enumerate(zip(left, right, strict=True)):
                for x, edge, (title, number) in zip((72, 295), (270, 510), entries, strict=True):
                    pdf.drawString(x, 730 - row * 14, title)
                    self._dots(pdf, x + pdf.stringWidth(title, "Helvetica", 10) + 2, edge - 20, 730 - row * 14)
                    pdf.drawRightString(edge, 730 - row * 14, number)

        lines = [line for line in convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text.splitlines() if line.strip()]

        assert lines == [f"{title} \u2026 {number}" for title, number in [*left, *right]]

    def test_the_missing_values_of_a_table_are_no_leader(self):
        rows = [("North", [".", ".", ".", ".", ".", "12"]), ("South", ["7", ".", ".", ".", ".", "15"]),
                ("East", [".", ".", ".", ".", ".", "9"]), ("West", ["3", "4", ".", ".", ".", "11"])]

        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            pdf.drawString(72, 760, "Missing values by year of the survey, as the office gave them in its report.")
            for row, (name, values) in enumerate(rows):
                pdf.drawString(72, 730 - row * 14, name)
                for column, value in enumerate(values):
                    pdf.drawRightString(190 + column * 24, 730 - row * 14, value)

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "| North | . | . | . | . | . | 12 |" in text and "| West | 3 | 4 | . | . | . | 11 |" in text

    def test_dots_in_the_narrow_columns_of_a_table_are_no_leader(self):
        """The columns of twelve months stand no farther apart than the pieces of a leader may: five missing values
        before the last one read as a leader that leads to it."""
        rows = [("Region", [*"JFMAMJJASOND"]), ("North", ["1", "2", "2", "3", "5", "8", "9", "9", "7", "4", "2", "1"]),
                ("East", ["3", "4", "6", "8", "9", "11", ".", ".", ".", ".", ".", "5"]),
                ("West", ["21", ".", ".", ".", ".", ".", ".", ".", ".", ".", ".", "24"]),
                ("South", ["2", "2", "3", "3", "4", "6", "7", "7", "5", "3", "2", "2"])]

        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            pdf.drawString(72, 760, "Visitors by month in thousands, as the offices of the four regions counted them.")
            for row, (name, values) in enumerate(rows):
                pdf.drawString(72, 730 - row * 14, name)
                for column, value in enumerate(values):
                    pdf.drawRightString(149 + column * 17, 730 - row * 14, value)

        assert self._joined(draw) == 0
        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text
        assert "| East | 3 | 4 | 6 | 8 | 9 | 11 | . | . | . | . | . | 5 |" in text and "\u2026" not in text

    @pytest.mark.parametrize("values", [
        [".75", "1.50", ".25", "2.00"],     # the point of a price is no dot of the leader, and '75' no page
        ["120", "87", "14", "9"],           # the sums of a balance do not count upwards as pages do
        ["C", "V", "I", "X"],               # nor do the answers of a key, roman numerals though they are
    ])
    def test_what_a_leader_leads_to_is_no_page_of_a_table_of_contents(self, values):
        """The rows are left as they were: joined, the rows that happen to end in a number were lines, and the values
        of the others stood apart from their labels."""
        labels = ["Coffee with milk", "Tea", "Water", "Juice of the day"]

        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            for row, (label, value) in enumerate(zip(labels, values, strict=True)):
                y = 730 - row * 14
                pdf.drawString(72, y, label)
                end = 400 - pdf.stringWidth(value, "Helvetica", 10)
                self._dots(pdf, 72 + pdf.stringWidth(label, "Helvetica", 10) + 2, end - 3, y)
                pdf.drawRightString(400, y, value)

        assert self._joined(draw) == 0

    def _leader_rows_page(self, rows, *, edge: float = 400.0, left: float = 72.0, behind=(), behind_size: float = 10.0,
                          before=(), heads=(), head_size: float = 13.0, text_between: int = 0, step: float = 14.0):
        """A page of rows 'label . . . . number' with the dots in pieces, the labels starting at `left` and the numbers
        ending at `edge`; `behind`, a further cell of each row, and `before`, a cell at the left margin; `heads`, a
        bold line before the row of that index; `text_between`, lines of text before each row but the first."""
        def draw(pdf, index):
            y = 730.0
            for place, (label, number) in enumerate(rows):
                if place in heads:
                    pdf.setFont("Helvetica-Bold", head_size)
                    pdf.drawString(72, y - 6, heads[place])
                    y -= 26
                pdf.setFont("Helvetica", 10)
                for _ in range(text_between if place else 0):
                    pdf.drawString(72, y, "This line of the page says something about the thing that follows it here.")
                    y -= step
                if before:
                    pdf.drawString(72, y, before[place])
                pdf.drawString(left, y, label)
                end = edge - pdf.stringWidth(number, "Helvetica", 10)
                self._dots(pdf, left + pdf.stringWidth(label, "Helvetica", 10) + 2, end - 12, y)
                pdf.drawRightString(edge, y, number)
                if behind:
                    pdf.setFont("Helvetica", behind_size)
                    pdf.drawString(edge + 30, y, behind[place])
                y -= step
        return draw

    @pytest.mark.parametrize(("rows", "how"), [
        # the towns of a table of winners, the first column of which rises
        ([("Anna Berg", "1987"), ("Carl Dahl", "1991"), ("Eva Falk", "1996"), ("Ida Holm", "2003")],
         {"behind": ["Oslo", "Bergen", "n/a", "1 250"]}),
        # notes behind the years, each longer than a value is; towns in a smaller size; one row in four with a word
        ([("Anna Berg", "1987"), ("Carl Dahl", "1991"), ("Eva Falk", "1996"), ("Ida Holm", "2003")],
         {"edge": 300.0, "behind": ["for the book on the roads of the north"] * 4}),
        ([("Anna Berg", "1987"), ("Carl Dahl", "1991"), ("Eva Falk", "1996"), ("Ida Holm", "2003")],
         {"behind": ["Oslo", "Bergen", "Narvik", "Hamar"], "behind_size": 8.0}),
        ([("Anna Berg", "1987"), ("Carl Dahl", "1991"), ("Eva Falk", "1996"), ("Ida Holm", "2003")], {"behind": ["", "", "shared", ""]}),
        # the years in a column far before the names
        ([("Anna Berg", "12"), ("Carl Dahl", "15"), ("Eva Falk", "21"), ("Ida Holm", "30")],
         {"left": 232.0, "edge": 500.0, "before": ["1987", "1991", "1996", "2003"]}),
        # the prices of a list in order, three of which are no whole numbers
        ([("Tea", "2"), ("Juice", "3.50"), ("Coffee", "4"), ("Pie", "5.50"), ("Soup", "6"), ("Sandwich", "8.50"), ("Steak", "14")], {}),
    ])
    def test_rows_with_a_leader_that_are_no_column_of_a_table_of_contents_are_left(self, rows, how):
        """The conditions of `_contents_column`: nothing beside the entries, no dots among the rows that lead to no
        number of a page."""
        assert self._joined(self._leader_rows_page(rows, **how)) == 0

    @pytest.mark.parametrize("second_lines", [(0, 2), (0, 1, 2, 3)])
    def test_the_values_of_a_table_that_run_over_two_lines_are_no_column_beside(self, second_lines):
        """The towns of a table of winners, some or all with a second line under them: lines stand between the rows
        with a leader, but no more than the rows are (`_column_beside`)."""
        rows = [("Anna Berg", "1987"), ("Carl Dahl", "1991"), ("Eva Falk", "1996"), ("Ida Holm", "2003")]

        def draw(pdf, index):
            self._leader_rows_page(rows, behind=["Oslo", "Bergen", "Narvik", "Hamar"], step=28.0)(pdf, index)
            pdf.setFont("Helvetica", 10)
            for place in second_lines:
                pdf.drawString(430, 730 - place * 28 - 12, "of the society")

        assert self._joined(draw) == 0

    def test_the_column_of_code_beside_the_contents_is_no_column_of_values(self):
        """Lines stand behind the numbers at a step of their own, many between the rows of the entries for each that
        is level with one: a column of the page of its own."""
        rows = [("1.1 Data", "5"), ("1.2 Models", "7"), ("1.3 Trees", "9"), ("1.4 Graphs", "11"), ("1.5 Flows", "14")]

        def draw(pdf, index):
            self._leader_rows_page(rows, edge=280.0, step=42.0)(pdf, index)
            pdf.setFont("Helvetica", 7)
            for line in range(40):
                pdf.drawString(320, 733 - line * 7, f"total = total + step * {line}")

        lines = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text.splitlines()

        assert self._joined(draw) > 0
        assert all(f"{label} \u2026 {number}" in lines for label, number in rows)

    def test_a_list_of_two_entries_beside_a_column_of_contents_is_joined_with_it(self):
        """The dots of the column that is joined are no other dots of the page."""
        column = [("1.1 Data", "5"), ("1.2 Models", "7"), ("1.3 Trees", "9"), ("1.4 Graphs", "11")]
        short = [("4.3 More of it", "18"), ("4.4 Last", "21")]

        def draw(pdf, index):
            self._leader_rows_page(column, edge=280.0)(pdf, index)
            self._leader_rows_page(short, left=320.0, edge=523.0)(pdf, index)

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert all(f"{label} \u2026 {number}" in text for label, number in [*column, *short])
        assert "\n.\n" not in text

    @pytest.mark.parametrize(("size", "heading"), [(16.0, True), (13.0, True), (12.0, False)])
    def test_the_title_of_the_next_list_among_the_entries_is_a_heading(self, size, heading):
        """'List of Tables' under the contents, the pages of its tables counting on: set much larger than the entries.
        The title of a part, a size above them, is a line of the contents."""
        rows = [("1.1 Data", "5"), ("1.2 Models", "7"), ("1.3 Trees", "9"), ("1.4 Graphs", "11"), ("A.1 Counts", "17"), ("A.2 Sums", "37")]

        def draw(pdf, index):
            pdf.setFont("Helvetica-Bold", 16)
            pdf.drawString(72, 760, "Contents")
            self._leader_rows_page(rows, edge=523.0, heads={4: "List of Tables"}, head_size=size)(pdf, index)

        lines = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text.splitlines()

        assert "# Contents" in lines and ("List of Tables" in lines) is not heading
        assert any(line.startswith("#") and line.endswith(" List of Tables") for line in lines) is heading
        assert all(f"{label} \u2026 {number}" in lines for label, number in rows)

    def test_the_chapters_of_two_columns_on_level_lines_are_joined_with_their_pages(self):
        """A contents in two columns on one grid of lines: the chapter of the left column and that of the right are
        one row of the page, four pieces or six, and each is joined with the number of its own column."""
        expected = []

        def draw(pdf, index):
            pdf.setFont("Helvetica-Bold", 16)
            pdf.drawString(72, 780, "Contents")
            for x, edge, first in ((72, 290, 1), (310, 523, 3)):
                y, page = 740.0, 1 + 30 * (first - 1)
                for chapter in (first, first + 1):
                    pdf.setFont("Helvetica-Bold", 10)
                    pdf.drawString(x, y, f"{chapter} Chapter {chapter}")
                    pdf.drawRightString(edge, y, str(page))
                    expected.append(f"{chapter} Chapter {chapter} {page}")
                    pdf.setFont("Helvetica", 10)
                    for section in (1, 2, 3):
                        y, page = y - 14, page + 3
                        title = f"{chapter}.{section} Part {section} of it"
                        pdf.drawString(x + 12, y, title)
                        self._dots(pdf, x + 14 + pdf.stringWidth(title, "Helvetica", 10), edge - pdf.stringWidth(str(page), "Helvetica", 10) - 12, y)
                        pdf.drawRightString(edge, y, str(page))
                        expected.append(f"{title} \u2026 {page}")
                    y, page = y - 14, page + 4

        lines = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text.splitlines()

        assert len(expected) == 16 and all(line in lines for line in expected)
        assert [line for line in lines if line.startswith("#")] == ["# Contents"]

    def test_two_chapters_under_a_title_set_as_they_are_are_joined(self):
        """'Annual report of the society' and '2024' over the chapters, in their size and weight: the year counts on
        from no chapter, and the two rows under it that count on are chapters all the same."""
        rows = [("1.1 First things", "5"), ("1.2 Second things", "7"), ("2.1 Third things", "9"), ("2.2 The rest", "11")]

        def draw(pdf, index):
            pdf.setFont("Helvetica-Bold", 12)
            for y, title, number in ((790, "Annual report of the society", "2024"), (766, "1 Introduction", "1"), (748, "2 The method", "3")):
                pdf.drawString(72, y, title)
                pdf.drawRightString(523, y, number)
            self._leader_rows_page(rows, edge=523.0)(pdf, index)

        lines = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text.splitlines()

        assert "1 Introduction 1" in lines and "2 The method 3" in lines
        assert all(f"{label} \u2026 {number}" in lines for label, number in rows)
        assert not any("2024" in line and "Introduction" in line for line in lines)

    def test_the_heads_between_lines_with_a_leader_far_apart_are_headings(self):
        """Three lines of marks among the text and the heads of a page: each is a line, and no list with the others."""
        rows = [("Marks for question 1", "10"), ("Marks for question 2", "10"), ("Marks for question 3", "20")]
        heads = {1: "Question 2: the second task", 2: "Question 3: the third task"}

        text = convert(_korean_pdf(self._leader_rows_page(rows, text_between=5, heads=heads)), "a.pdf", ConvertOptions(page_markers=False)).text

        lines = text.splitlines()
        assert all(f"# {head}" in lines for head in heads.values())
        assert all(f"{label} \u2026 {number}" in lines for label, number in rows)

    @pytest.mark.parametrize(("chapter", "under", "number", "joined"), [
        (True, "References", "14", True),                          # set as the chapter over the entries is, and counting on
        (True, "Minutes of the general meeting", "2024", False),   # the head of what follows the contents, with its year
        (True, "Summary of the first part", "3", False),           # a number that falls from the entry above it
        (False, "Results of the year", "24", False),               # no entry of the column has the size of this row, 12pt
    ])
    def test_a_row_under_the_entries_is_a_chapter_only_when_it_counts_on(self, chapter, under, number, joined):
        entries = [("1.1 First things", "5"), ("1.2 Second things", "7"), ("1.3 Third things", "9"), ("1.4 Fourth", "11")]

        def draw(pdf, index):
            self._leader_rows_page(entries, edge=523.0)(pdf, index)
            pdf.setFont("Helvetica-Bold", 10)
            if chapter:
                pdf.drawString(72, 750, "1 The first chapter")
                pdf.drawRightString(523, 750, "5")
            pdf.setFont("Helvetica-Bold", 10 if chapter else 12)
            pdf.drawString(72, 664, under)
            pdf.drawRightString(523, 664, number)

        lines = [line for line in convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text.splitlines() if line.strip()]

        assert [f"{title} \u2026 {page}" for title, page in entries] == [line for line in lines if "\u2026" in line]
        assert ("1 The first chapter 5" in lines) is chapter
        assert (f"{under} {number}" in lines) is joined

    def test_a_list_of_two_entries_is_joined_when_no_other_dots_are_on_the_page(self):
        """The list of tables of a thesis with two tables. Beside the blank of a form the two rows are rows of the form."""
        def page(blank: bool):
            def draw(pdf, index):
                pdf.setFont("Helvetica-Bold", 16)
                pdf.drawString(72, 760, "List of Tables")
                pdf.setFont("Helvetica", 10)
                for row, (title, number) in enumerate([("3.1 Parameters of the model", "9"), ("3.2 Results by year", "10")]):
                    pdf.drawString(72, 730 - row * 14, title)
                    self._dots(pdf, 72 + pdf.stringWidth(title, "Helvetica", 10) + 2, 500, 730 - row * 14)
                    pdf.drawRightString(523, 730 - row * 14, number)
                if blank:
                    pdf.drawString(72, 690, "Signed by")
                    self._dots(pdf, 130, 300, 690)
            return draw

        text = convert(_korean_pdf(page(blank=False)), "a.pdf", ConvertOptions(page_markers=False)).text
        assert [line for line in text.splitlines() if line.strip()] == [
            "# List of Tables", "3.1 Parameters of the model \u2026 9", "3.2 Results by year \u2026 10"]
        assert self._joined(page(blank=False)) > 0 and self._joined(page(blank=True)) == 0

    @pytest.mark.parametrize("numbers_at", [250.0, 400.0])
    def test_two_rows_with_a_leader_of_a_sheet_of_labels_and_values_are_left(self, numbers_at):
        """The rows next to them are labels and values: at the place of the numbers, or starting where the entries do."""
        sheet = [("Model", "TX-200"), ("Weight in kg", "14"), ("Width in cm", "60"), ("Maker", "Nordwerk")]

        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            for row, (label, value) in enumerate(sheet):
                pdf.drawString(72, 730 - row * 14, label)
                if value.isdigit():
                    self._dots(pdf, 72 + pdf.stringWidth(label, "Helvetica", 10) + 2, numbers_at - 10, 730 - row * 14)
                pdf.drawString(numbers_at if value.isdigit() else 250, 730 - row * 14, value)

        assert self._joined(draw) == 0

    def test_a_column_of_text_beside_the_contents_is_not_written_into_the_entries(self):
        """A column of text a narrow gutter to the left of the entries: its lines stand as close before them as the
        number of a section does."""
        entries = [("4.1 A series", "15"), ("4.2 The rest", "16"), ("4.3 More of it", "18"), ("4.4 Last", "21")]

        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            for row in range(6):
                pdf.drawString(72, 730 - row * 14, f"Prose of the column on its line {row + 1} that ends")
            for row, (title, number) in enumerate(entries):
                pdf.drawString(290, 730 - row * 14, title)
                self._dots(pdf, 290 + pdf.stringWidth(title, "Helvetica", 10) + 2, 500, 730 - row * 14)
                pdf.drawRightString(523, 730 - row * 14, number)

        lines = [line for line in convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text.splitlines() if line.strip()]

        assert [line for line in lines if "\u2026" in line] == [f"{title} \u2026 {number}" for title, number in entries]
        assert [line for line in lines if line.startswith("Prose")] == [f"Prose of the column on its line {row} that ends" for row in range(1, 7)]

    def test_what_is_an_entry_and_what_is_not(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _entries_with_leaders

        def pieces(*texts: str, gap: float = 6.0, last_gap: float = 15.0, size: float = 10.0) -> list:
            row, x = [], 60.0
            for place, text in enumerate(texts):
                x += last_gap if place and place == len(texts) - 1 else gap if place else 0.0
                row.append(_Line(top=100.0, bottom=100.0 + size, x0=x, x1=x + len(text) * 3.0, text=text, size=size))
                x = row[-1].x1
            return row

        def found(row: list) -> list[tuple[str, str]]:
            return [(text, number) for _, text, number in _entries_with_leaders(row)]

        assert found(pieces("2.1 Data .", ".", "..", ".", ".", "5")) == [("2.1 Data ...... 5", "5")]
        assert found(pieces("2.1 Data . . . . . .", "5")) == [("2.1 Data ...... 5", "5")]                # read whole, the number apart
        assert found(pieces("2.1", "Data .", ".", ".", ".", ".", "xii")) == [("2.1 Data ..... xii", "xii")]  # its number in a column
        assert found(pieces("2.1 Data .", ".", ".", ".", ". 57")) == [("2.1 Data ..... 57", "57")]       # the page read with the last dot
        assert found(pieces("Total fees.", ".", ".", ".", ".", ".", "12")) == [("Total fees. ..... 12", "12")]   # its own full stop stays
        assert found(pieces("Heart murmur .", ".", ".", ".", ".", "Yes No")) == []                        # the answers of a question
        assert found(pieces("a1", ".", ".", ".", ".", ".", "an")) == []                                   # a formula
        assert found(pieces("Name .", ".", ".", ".", ".", ".")) == []                                     # the blank of a form
        assert found(pieces("2.1 Data . . . . . .")) == []                                                # nothing in pieces
        assert found(pieces("2.1 Data . . . . . . 5")) == []
        assert found(pieces("a", ".", ".", ".", "b")) == []                                               # the dots of a formula
        assert found(pieces("1", ".", "4")) == []
        assert found(pieces("North", ".", ".", ".", ".", ".", "12", gap=20.0, last_gap=20.0)) == []      # values a column apart
        assert found(pieces("Tea .", ".", ".", ".", ". .75")) == [] and found(pieces("Tea .", ".", ".", ".", ".", ".75")) == []   # a price
        assert found(pieces("West", "3", "4", ".", ".", ".", ".", ".", "11")) == []                       # the cells of a table
        assert found(pieces(".", ".", ".", ".", ".", ".", "5")) == []                                     # no entry before the dots
        assert found(pieces("2.1 Data .", ".", ".", ".", ".", "5", last_gap=40.0)) == []                 # the number far off
        assert found(pieces("\u05de\u05d1\u05d5\u05d0 .", ".", ".", ".", ".", "5")) == []                # Hebrew: the entry is on the right
        side_by_side = pieces("1.1 First .", ".", ".", ".", ".", "5", "4.1 Other .", ".", ".", ".", ".", "15", last_gap=6.0)
        assert found(side_by_side) == [("1.1 First ..... 5", "5"), ("4.1 Other ..... 15", "15")]         # two columns of entries

    def test_a_chapter_far_from_the_entries_is_left(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _entries_without_leaders

        def line(top: float, text: str, x0: float, x1: float, bold: bool = False) -> _Line:
            return _Line(top=top, bottom=top + 10.0, x0=x0, x1=x1, text=text, size=10.0, bold=bold)

        def chapter(top: float, title: str, number: str, edge: float = 520.0, bold: bool = False) -> list:
            return [line(top, title, 60.0, 60.0 + len(title) * 5, bold), line(top, number, edge - len(number) * 5, edge)]

        entries = [([line(top, "1.1 An entry .....", 75.0, 500.0), line(top, "7", 515.0, 520.0)], "", "7") for top in (120.0, 132.0)]
        over, among, under, next_one = chapter(100, "1 First", "7"), chapter(126, "Part", "7"), chapter(150, "2 Second", "9"), chapter(170, "Index", "11")
        far, edge, prose = chapter(260, "Notes", "12"), chapter(150, "Other", "9", edge=480.0), chapter(150, "7", "9")

        def joined(*rows: list) -> list[str]:
            lines = sorted((piece for row in rows for piece in row), key=lambda piece: piece.top)
            return [text for _, text, _ in _entries_without_leaders(list(rows), entries, set(), lines)]

        assert joined(over, among, under, next_one) == ["Part 7", "1 First 7", "2 Second 9", "Index 11"]
        assert joined(over, far) == ["1 First 7"] and joined(over, under, far) == ["1 First 7", "2 Second 9"]   # no farther than a chapter is set off
        assert joined(edge) == [] and joined(prose) == []                           # another edge; two numbers
        assert joined(over, [line(150, "2", 60.0, 65.0), line(150, "Second", 80.0, 110.0), line(150, "9", 515.0, 520.0)]) == ["1 First 7", "2 Second 9"]
        # under the last entry, only a row of the size of a chapter or an entry of the column
        large = [_Line(top=150.0, bottom=162.0, x0=60.0, x1=120.0, text="Results", size=12.0), line(150, "9", 515.0, 520.0)]
        assert joined(under) == ["2 Second 9"] and joined(over, large) == ["1 First 7"]
        # a number that does not count on from the entry above it, or up to the one below, is no page of the contents
        assert joined(chapter(126, "Part", "8")) == [] and joined(chapter(126, "Part", "6")) == []
        assert joined(over, chapter(150, "Sum", "3")) == ["1 First 7"] and joined(chapter(100, "Sum", "30")) == []
        # one row that counts on before a row of its kind that does not is taken no more than that one; a row of
        # another kind ends the run, and so does any row after two that count on
        assert joined(over, under, chapter(162, "Issue", "3")) == ["1 First 7"]
        assert joined(over, under, chapter(162, "Issue", "3", bold=True)) == ["1 First 7", "2 Second 9"]
        assert joined(over, chapter(88, "Annual report", "9", bold=True)) == ["1 First 7"] and joined(over, chapter(88, "Annual report", "9")) == []
        assert joined(over, under, next_one, chapter(182, "Issue", "3")) == ["1 First 7", "2 Second 9", "Index 11"]
        assert joined(over, chapter(88, "Before it", "3"), chapter(76, "Annual report", "2024")) == ["1 First 7", "Before it 3"]
        # a roman numeral says nothing beside digits: the front matter, and the back matter of a thesis
        assert joined(chapter(100, "Preface", "v"), chapter(150, "References", "i")) == ["Preface v", "References i"]
        # no line stands between the last entry and the row that follows it
        head = [line(141, "Key figures of the year", 60.0, 200.0)]
        assert joined(over, head, under) == ["1 First 7"] and joined(over, [line(141, "Margin", 540.0, 580.0)], under) == ["1 First 7", "2 Second 9"]
        # over an entry, a line set as the entry is its first line; one in another weight is the title of the contents
        first_line, title = [line(108, "A long title that runs on", 75.0, 400.0)], [line(108, "Contents", 60.0, 110.0, bold=True)]
        assert joined(chapter(96, "1 First", "7"), first_line) == ["1 First 7"] and joined(chapter(96, "1 First", "7"), title) == []
        whole = [([line(200.0, "3.1 Read whole . . . . . 14", 75.0, 520.0)], "", "14")]
        third = chapter(188, "3 Third", "14")
        assert [text for _, text, _ in _entries_without_leaders([third], whole, set(), third)] == ["3 Third 14"]

    def test_a_row_is_cut_where_a_column_of_entries_ends(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _rows_of_the_columns

        def line(text: str, x0: float, x1: float) -> _Line:
            return _Line(top=100.0, bottom=110.0, x0=x0, x1=x1, text=text, size=10.0)

        entry, number = line("1.1 An entry .....", 80.0, 270.0), line("7", 285.0, 290.0)
        columns = [[([entry, number], "", "7")], [([line("4.1 Another ..... 70", 320.0, 520.0)], "", "70")]]

        def parts(*texts_and_places) -> list[list[str]]:
            row = [piece if isinstance(piece, _Line) else line(*piece) for piece in texts_and_places]
            return [[piece.text for piece in part] for part in _rows_of_the_columns([row], columns)]

        # the chapters of two columns in one row; a chapter beside an entry of the other column, on either side
        assert parts(("1 First", 70.0, 110.0), ("5", 285.0, 290.0), ("4 Fourth", 310.0, 350.0), ("61", 510.0, 520.0)) == [["1 First", "5"], ["4 Fourth", "61"]]
        assert parts(entry, number, ("4 Fourth", 310.0, 350.0), ("61", 510.0, 520.0)) == [["4 Fourth", "61"]]
        assert parts(("1 First", 70.0, 110.0), ("5", 285.0, 290.0), entry, number) == [["1 First", "5"]]
        # a row that ends in something else is left whole: the value behind the number of a page
        assert parts(("Label", 70.0, 110.0), ("5", 285.0, 290.0), ("Oslo", 310.0, 350.0)) == [["Label", "5", "Oslo"]]
        assert parts(("Label", 70.0, 110.0), ("5", 185.0, 190.0), ("Other", 310.0, 350.0), ("61", 510.0, 520.0)) == [["Label", "5", "Other", "61"]]
        assert parts(("1 First", 70.0, 110.0), ("5", 285.0, 290.0)) == [["1 First", "5"]]
