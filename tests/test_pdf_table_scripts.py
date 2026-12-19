"""Every way a table stands on a page of a PDF, in every kind of script: the cells hold their words in the order they are
read in. Each way of finding a table has its own code for the text of its cells, and one of them joined the letters of
every script from left to right while the others, and the tests of the direction, read Arabic and Hebrew right."""

import pytest

from opendockit import ConvertOptions, convert
from tests.builder import pdf_of_glyphs


_OPTIONS = ConvertOptions(page_markers=False)
_LEFTWARDS = {"Arabic", "Hebrew", "Persian"}
# script → a line of running text and the rows of a table, as they are read
_SCRIPTS = {
    "Latin": ("The cells of this table are read line by line", [
        ("Name", "Full address", "Age"), ("Anna", "High Street", "31"), ("David", "Market Square", "45"), ("Maria", "Old Harbour", "28")]),
    "Hangul": ("이 표의 칸은 한 줄씩 차례대로 읽어야 합니다", [
        ("이름", "주소 전체", "나이"), ("김민수", "서울 종로구", "31"), ("이영희", "부산 해운대구", "45"), ("박지성", "대구 수성구", "28")]),
    "Japanese": ("この表のセルは一行ずつ順番に読まれます", [
        ("氏名", "住所", "年齢"), ("山田太郎", "東京都港区", "31"), ("鈴木花子", "大阪市北区", "45"), ("佐藤一郎", "京都市左京区", "28")]),
    "Chinese": ("本表的单元格应当逐行按顺序阅读", [
        ("姓名", "住址", "年龄"), ("王小明", "北京市海淀区", "31"), ("李小红", "上海市徐汇区", "45"), ("张三丰", "广州市天河区", "28")]),
    "Cyrillic": ("Ячейки этой таблицы читаются строка за строкой", [
        ("Имя", "Полный адрес", "Лет"), ("Анна", "Верхняя улица", "31"), ("Иван", "Рыночная площадь", "45"), ("Мария", "Старый порт", "28")]),
    "Greek": ("Τα κελιά αυτού του πίνακα διαβάζονται ανά γραμμή", [
        ("Όνομα", "Πλήρης διεύθυνση", "Έτη"), ("Άννα", "Κεντρική οδός", "31"), ("Νίκος", "Πλατεία αγοράς", "45"), ("Μαρία", "Παλιό λιμάνι", "28")]),
    "Devanagari": ("इस तालिका के खाने एक एक पंक्ति करके पढ़े जाते हैं", [
        ("नगर", "भवन पथ", "वय"), ("कमल", "नगर पथ", "31"), ("अमर", "जल महल", "45"), ("पवन", "वन भवन", "28")]),
    "Thai": ("ชองในตารางนอานทละแถวจากซายไปขวา", [
        ("นาม", "ถนนสายหลก", "ปี"), ("สมชาย", "ถนนพระราม", "31"), ("มาล", "ตลาดกลาง", "45"), ("วชย", "ทาเรอเกา", "28")]),
    "Arabic": ("تقرأ خلايا هذا الجدول سطرا بعد سطر من اليمين", [
        ("الاسم", "العنوان الكامل", "العمر"), ("محمد", "شارع النيل", "31"), ("فاطمة", "ساحة السوق", "45"), ("يوسف", "الميناء القديم", "28")]),
    "Hebrew": ("התאים של הטבלה הזאת נקראים שורה אחר שורה", [
        ("שם", "כתובת מלאה", "גיל"), ("דוד", "רחוב הרצל", "31"), ("שרה", "כיכר השוק", "45"), ("יוסי", "נמל ישן", "28")]),
    "Persian": ("خانه های این جدول سطر به سطر خوانده می شوند", [
        ("نام", "نشانی کامل", "سن"), ("پرویز", "خیابان آزادی", "31"), ("ژاله", "میدان بازار", "45"), ("گیتی", "بندر کهنه", "28")]),
}
_COLUMNS = (72, 202, 372, 502)  # the edges of the columns
_TOP, _HEIGHT = 640, 24
_ROWS = 4


def _grid() -> bytes:
    """Rules around every cell."""
    lines = [(_COLUMNS[0], _TOP - _HEIGHT * row, _COLUMNS[-1], _TOP - _HEIGHT * row) for row in range(_ROWS + 1)]
    lines += [(x, _TOP, x, _TOP - _HEIGHT * _ROWS) for x in _COLUMNS]
    return b"".join(b"%d %d m %d %d l S\n" % line for line in lines)


def _rules() -> bytes:
    """A rule above the header, under it and under the last row."""
    return b"".join(b"%d %d m %d %d l S\n" % (_COLUMNS[0], y, _COLUMNS[-1], y)
                    for y in (_TOP, _TOP - _HEIGHT, _TOP - _HEIGHT * _ROWS))


def _stripes() -> bytes:
    """Every other row on a shade."""
    return b"0.85 g\n" + b"".join(b"%d %d %d %d re f\n" % (_COLUMNS[0], _TOP - _HEIGHT * (row + 1), _COLUMNS[-1] - _COLUMNS[0], _HEIGHT)
                                  for row in range(0, _ROWS, 2)) + b"0 g\n"


# how the table is drawn → what is drawn under its text, the program, whether a clip is set around each cell
_WAYS = {
    "rules around every cell": (_grid, None, False),
    "rules around every cell, by Word": (_grid, "Microsoft Word for Microsoft 365", False),
    "horizontal rules only": (_rules, None, False),
    "shaded rows": (_stripes, None, False),
    "no rules": (lambda: b"", None, False),
    "the clips of Hangul": (lambda: b"", "Hancom PDF 1.3.0.550", True),
    "the clips of Word": (lambda: b"", "Microsoft Word for Microsoft 365", True),
}


def _as_drawn(text: str, leftwards: bool) -> str:
    """The glyphs of a text from left to right on the page: a text of one direction without digits is turned as a whole."""
    return text[::-1] if leftwards and not text.isdigit() else text


@pytest.mark.parametrize("way", _WAYS)
@pytest.mark.parametrize("script", _SCRIPTS)
def test_the_cells_hold_their_words_as_they_are_read(script, way):
    line, rows = _SCRIPTS[script]
    under, producer, clipped = _WAYS[way]
    leftwards = script in _LEFTWARDS
    runs = [(72, 780 - 14 * number, 10, _as_drawn(line, leftwards), False) for number in range(4)]
    clips = {}
    for number, row in enumerate(rows):
        for column, cell in enumerate(reversed(row) if leftwards else row):
            if clipped:
                clips[len(runs)] = (_COLUMNS[column], _TOP - _HEIGHT * (number + 1), _COLUMNS[column + 1], _TOP - _HEIGHT * number)
            runs.append((_COLUMNS[column] + 6, _TOP - _HEIGHT * number - 16, 10, _as_drawn(cell, leftwards), False))

    text = convert(pdf_of_glyphs(runs, producer=producer, clips=clips, around=(under(), b"")), "a.pdf", _OPTIONS).text

    assert line in text
    assert [written for written in text.splitlines() if written.startswith("|") and "---" not in written] == [
        f"| {' | '.join(row)} |" for row in rows]
