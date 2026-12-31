"""A stable code for each warning of a conversion, for a program to act on what a person reads.

The warnings of a result are sentences written for a person (`ConversionResult.warnings`), and a program had only their
words to tell one kind from another: a host that sends the pages of a scan to OCR, or marks a result that was cut short,
had to match English sentences that a later release may word better. `ConversionResult.warning_codes` gives, for each
warning in the same order, one of the codes below. A code names what happened to the content, not which reader said it,
and stays the same when the sentence is reworded; a new kind of warning gets a new code, never another's.

The code is read from the sentence, which is fixed English by the rule of the project (never document content, apart from
names of sheets and attachments in quotes or brackets): every sentence the readers can write has its pattern here, and a
sentence of none is `other` (Pinned by: test_warning_codes.py).
"""

from functools import cache
import re


# The codes, with what a program may do about each (docs/options.md lists the same)
WARNING_CODES: dict[str, str] = {
    "text_limit": "The conversion stopped at the character limit (`max_chars`): the text is cut short (`exceeded`).",
    "page_limit": "Only the first pages were converted (`max_pages`).",
    "content_limit": "A bound of the reader left part of the content out: rows of a very large table, columns past "
                     "`max_sheet_cols`, chapters, sections, messages, pages of a TIFF, pictures past a count or a size, "
                     "parts that hold too much markup, pictures past `max_images` left undescribed.",
    "needs_ocr": "Pages whose text exists only as a picture are empty, or hold little text besides pictures, or "
                 "have lost much of their text because their fonts give no Unicode for it or because it is drawn as shapes, "
                 "or the file holds nothing but "
                 "pictures: they were not read by a vision model.",
    "pages_as_images": "Pages without body text in their text layer, or whose fonts give no Unicode for much of it, were "
                       "handed over whole as pictures, for a vision model to read.",
    "pages_simplified": "Pages were read with less analysis than the others (no tables or headings, or no reading "
                        "order): the time budget ran out, or a page was too crowded or failed to be analysed.",
    "pages_unread": "Pages could not be read at all and are empty.",
    "characters_missing": "Some characters may be missing or wrong: a font gives no Unicode for them, or draws them "
                          "as shapes.",
    "damaged_part": "A damaged, missing or malformed part of the file was left out or read as well as it could be "
                    "(cells, quoting, a part listed twice); the rest was read.",
    "objects_not_converted": "Embedded objects or content of a kind that is not converted were left out (OLE objects, "
                             "imported chunks, videos, charts of XLS, pages of an EPUB that are not text, a web page's body inside a frame).",
    "attachments_not_read": "Attachments of a mail or a PDF were not read; the sentence names them.",
    "hidden_content": "Hidden content was left out (hidden sheets, `include_hidden_sheets`).",
    "hidden_included": "Rows or columns that are hidden in the workbook (a filter, a closed outline) were converted like the "
                       "visible ones: the text holds values a person does not see when opening it.",
    "changes_accepted": "The document has tracked changes nobody accepted or rejected yet: the text is that with every "
                        "change accepted, without the deleted words and with nothing to tell the inserted ones.",
    "images_not_read": "Pictures could not be read or were not extracted and stay as placeholders.",
    "images_not_described": "The vision model call failed for some pictures, which stay as placeholders: "
                            "`describe_images` may be asked again.",
    "pages_not_refined": "The vision model was to correct the tables or headings of these pages and gave no answer, or the page could "
                         "not be drawn: they are as the conversion read them, and `refine_pages` may be asked again.",
    "heading_levels_missing": "The vision model chose the headings of the document and gave no levels for some: `refine_pages` may be "
                              "asked again.",
    "descriptions_cut": "The vision model ended its answer for some pictures before it was complete (its length limit, a "
                        "filter): the text holds what it gave (`DocumentImage.cut_short`).",
    "formulas_not_evaluated": "Formula results are not stored in the workbook: formulas are written as written, or "
                              "their cells left blank.",
    "encoding_uncertain": "The character encoding of the text was guessed or some bytes could not be decoded.",
    "format_mismatch": "The file extension names another format than the content: the file was read as its content.",
    "preview_text": "The body could not be read, and the preview text the program saved in the file was used (it may "
                    "hold only the beginning).",
    "converted_elsewhere": "A legacy document was converted by LibreOffice before it was read: the layout may differ.",
    "reader_missing": "A legacy document was read without LibreOffice, which is not installed: headers, footers and "
                      "charts are not kept. Installing LibreOffice reads them.",
    "read_differently": "The document was read in a way other than usual (another parser, another order), so some "
                        "content may be placed or kept differently.",
    "no_text": "No text was extracted.",
    "more_warnings": "The reader gave more warnings than a result lists; this one counts the rest.",
    "other": "A warning of no kind above (a sentence this release does not know).",
}

_PATTERNS: tuple[tuple[str, str], ...] = (
    ("text_limit", r"The conversion was stopped because the text exceeded [\d,]+ characters\."),
    ("page_limit", r"Of the PDF's \d+ page\(s\), only the first \d+ were converted\."),
    # Rows, cells, columns, chapters, sections, messages, pictures and markup past a bound of the reader
    ("content_limit", r"The table is too large; the bottom \d+ row\(s\) could not be converted\."),
    ("content_limit", r"Sheet '.*': columns beyond column [\d,]+ were excluded\."),
    ("content_limit", r"Sheet '.*': [\d,]+ consecutive empty rows were found, so nothing was read from row [\d,]+ on\."),
    ("content_limit", r"Sheet '.*': a row repeated [\d,]+ times was read [\d,]+ times only\."),
    ("content_limit", r"Sheet '.*': a repeated cell was read fewer times than written\."),
    ("content_limit", r"Sheet '.*': there are too many merged cells, so vertical merge values were left in the first "
                      r"cell only\."),
    ("content_limit", r"A table row or cell repeated more than [\d,]+ times \(or beyond the repeat budget\) was cut short\."),
    ("content_limit", r"The EPUB lists more than [\d,]+ chapters; the rest were not read\."),
    ("content_limit", r"The HWPX document lists more than [\d,]+ sections; the rest were not read\."),
    ("content_limit", r"The mailbox \(mbox\) holds [\d,]+ messages, but only the first [\d,]+ were read\..*"),
    ("content_limit", r"(?:Page \d+ of the TIFF is corrupted or too large to read|The pages of the TIFF are too large in "
                      r"total|The TIFF has too many pages), so only the first \d+ page\(s\) were read as images\."),
    ("content_limit", r"The document has more than [\d,]+ pictures; the rest were left out\."),
    ("content_limit", r"Groups nested deeper than \d+ levels were not read\."),
    ("content_limit", r"A table has more than [\d,]+ cells; the cells after that were left out\."),
    ("content_limit", r"A table holds more than [\d,]+ tables inside it; the tables after that were left out\."),
    ("content_limit", r"Tables or text boxes are nested too deeply, so \d+ inner part\(s\) were not read\."),
    ("content_limit", r"A chapter of the EPUB is nested too deeply to be read completely, so some of its text may be "
                      r"missing\."),
    ("content_limit", r"There are too many pictures, so \d+ of them were not extracted as images\."),
    ("content_limit", r"\d+ picture\(s\) were not extracted because the pictures of the EPUB exceed \d+ MB in total\."),
    ("content_limit", r"The images take too much memory once prepared \(more than max_uncompressed_bytes\), so \d+ "
                      r"image\(s\) were left as placeholders only\."),
    ("content_limit", r"(?:The form controls of a sheet were left out because their drawing holds"
                      r"|The cell comments of sheet '.*' were left out because they hold) too much markup to read\.|"
                      r"A chart was left out because it holds too much markup to read\."),
    ("content_limit", r"The workbook's style table is unusually large, so only number and date display formats were "
                      r"read\..*"),
    ("content_limit", r"The form field values of \d+ PDF page\(s\) \(.*\) read with simple extraction were not read, "
                      r"as the document has too many annotations\."),
    ("needs_ocr", r"\d+ page\(s\) whose text exists only as an image \(.*\) are empty because they did not go through "
                  r"image description \(OCR\)\."),
    ("needs_ocr", r"The file holds only pictures, and what they show was not read because they did not go through image "
                  r"description \(OCR\)\."),
    ("needs_ocr", r"\d+ page\(s\) \(.*\) whose text exists only as images are empty because they need OCR\."),
    ("needs_ocr", r"\d+ PDF page\(s\) \(.*\) hold little text besides pictures, and what the pictures show was not "
                  r"read: they may need OCR\."),
    ("needs_ocr", r"The images take too much memory once prepared \(more than max_uncompressed_bytes\), so \d+ "
                  r"page\(s\) whose text exists only as an image \(.*\) were left out and are empty.*"),
    ("needs_ocr", r"There are many images, so only \d+ were selected for description \(scanned pages first\)\. \d+ "
                  r"page\(s\) whose text exists only as an image \(.*\) were left out and are empty.*"),
    ("needs_ocr", r"\d+ PDF page\(s\) \(.*\) have their text drawn as shapes, so it was not read: they need OCR\."),
    ("needs_ocr", r"\d+ PDF page\(s\) \(.*\) have lost much of their text because their fonts give no Unicode for it: "
                  r"they need OCR\."),
    ("pages_as_images", r"\d+ PDF page\(s\) \(.*\) have lost much of their text because their fonts give no Unicode for "
                        r"it, so each whole page was handed over as an image\."),
    ("pages_as_images", r"\d+ PDF page\(s\) \(.*\) appear to have no body text in their text layer \(no Hangul and "
                        r"sparse characters\), so each whole page was handed over as an image\."),
    ("pages_simplified", r"\d+ PDF page\(s\) \(.*\) appear to have no body text in their text layer, but (?:there were "
                         r"too many pictures to hand them over as images|they could not be rendered as images), so only "
                         r"their text layer was read\."),
    ("pages_simplified", r"PDF structure analysis exceeded the time budget \(.*\), so the remaining \d+ page\(s\) were "
                         r"read with simple extraction \(no tables or headings\)\."),
    ("pages_simplified", r"Structure analysis failed for \d+ PDF page\(s\) \(.*\), so they were read with simple "
                         r"extraction \(no tables or headings\)\."),
    ("pages_simplified", r"\d+ PDF page\(s\) \(.*\) have too many drawing elements and were read with simple extraction "
                         r"\(no tables or headings\)\."),
    ("pages_simplified", r"\d+ PDF page\(s\) \(.*\) have too many text pieces and were read without text-box "
                         r"reading-order analysis \(the order may be off\)\."),
    ("pages_simplified", r"\d+ PDF page\(s\) \(.*\) have too many ruling lines, so ruled tables were not looked for on "
                         r"them \(their text is read as if the lines were not drawn\)\."),
    ("pages_unread", r"\d+ PDF page\(s\) \(.*\) were not read because they have too many drawing elements or forms "
                     r"\(Form XObject\) nested too deeply\."),
    ("pages_unread", r"\d+ page\(s\) of the PDF could not be reached through its page list and were not read\."),
    ("pages_unread", r"The content of \d+ PDF page\(s\) \(.*\) could not be decoded \(the file may be corrupted\)\."),
    ("characters_missing", r"[\d,]+ character\(s\) on \d+ PDF page\(s\) \(.*\) could not be read because their font "
                           r"gives no Unicode for them\."),
    ("characters_missing", r"The character width or Unicode mapping table ranges of a PDF font are abnormally large, so "
                           r"part of them was not read \(some characters may be missing or misplaced\)\."),
    ("characters_missing", r"\d+ PDF page\(s\) \(.*\) draw some of their characters as shapes and not as text, so those "
                           r"characters \(often digits or Latin letters\) are missing\."),
    # Parts of the file that are damaged or missing
    ("damaged_part", r"The cross-reference table of the PDF is damaged, so it was rebuilt from the objects in the file "
                     r"\(some content may be read from an older version of the document\)\."),
    ("damaged_part", r"Slide \d+: skipped (?:because its part could not be read|because the slide could not be read|the "
                     r"speaker notes because they could not be read|\d+ unreadable shape\(s\))\."),
    ("damaged_part", r"Section \d+: (?:corrupted and could not be read|the compressed data is broken and could not be "
                     r"read|the stream is truncated, so only the part that could be read was converted)\."),
    # The second sentence follows the first when both happened (`_package.repair_package`)
    ("damaged_part", r"(?!\s*$)(?:Read after detaching \d+ missing or broken part\(s\)(?: \(.*\))?\. The contents of those parts "
                     r"\(pictures, numbering, styles, etc\.\) may be missing\. ?)?(?:Read after leaving out \d+ "
                     r"relationship\(s\) with no Id, Type or Target\. Whatever they pointed at may be missing\.)?"),
    ("damaged_part", r"The document style information \((?:DocInfo|header\.xml)\) could not be read, so the document was "
                     r"converted without .*\."),
    ("damaged_part", r"The style information \(styles\.xml\) could not be read, so the document was converted without "
                     r".*\."),
    ("damaged_part", r"The RTF document ends before it is complete; only the part that could be read was converted\."),
    ("damaged_part", r"\d+ chapter\(s\) listed in the reading order of the EPUB were missing, too large or not readable "
                     r"and were left out\."),
    ("damaged_part", r"Sheet '.*' was left out because its part is missing from the file\."),
    ("damaged_part", r"The relationship part of sheet '.*' is corrupted, so its comments, pictures, charts and form "
                     r"controls were left out\."),
    ("damaged_part", r"The cell comment part of sheet '.*' is corrupted, so its comments could not be read\."),
    ("damaged_part", r"Pictures and charts of a sheet that have no relationship information were left out\."),
    ("damaged_part", r"Some cell style information is corrupted, so .*\."),
    ("damaged_part", r"[\d,]+ malformed cell value\(s\) were copied as the text written in the file \(a shared-string "
                     r"index that points to no text is left blank\)\."),
    ("damaged_part", r"[\d,]+ in-cell picture or data-type value\(s\) could not be found and were left blank\."),
    ("damaged_part", r"[\d,]+ number cell value\(s\) that are not finite numbers were (?:left blank|copied as the text "
                     r"written in the file)\."),
    ("damaged_part", r"Non-integer cell position and merge attributes \(.*\) were ignored\. Cells may have been placed "
                     r"in a different column\."),
    ("damaged_part", r"Sheet '.*': [\d,]+ picture\(s\) could not be read\."),
    ("damaged_part", r"[\d,]+ cell comment\(s\) of the XLS could not be read\."),
    ("damaged_part", r"The quoting in the CSV is inconsistent from line [\d,]+ on, so the rest was split by the "
                     r"delimiter only\."),
    ("damaged_part", r"(?:The presentation lists the same slide|The workbook points to the same sheet) more than once, "
                     r"so it was read only once\."),
    ("objects_not_converted", r"The contents of \d+ OLE object\(s\) \(pasted tables, charts, etc\.\) could not be "
                              r"converted\."),
    ("objects_not_converted", r"\d+ imported content item\(s\) \(altChunk: RTF, embedded Word documents, etc\.\) could "
                              r"not be converted\."),
    ("objects_not_converted", r"\d+ video\(s\) could not be converted\."),
    ("objects_not_converted", r"Chart sheet '.*' was not read \(XLS charts are not converted to value tables — saving "
                              r"as XLSX converts them\)\."),
    ("objects_not_converted", r"Text box and shape text and pictures in the XLS could not be read, so only cell contents "
                              r"were converted\."),
    ("objects_not_converted", r"\d+ page\(s\) of the EPUB that are not XHTML \(SVG or picture pages\) were left out\."),
    ("objects_not_converted", r"This is an XFA form document, so the content of the form may not have been read\..*"),
    # One sentence, the other or both in turn (`_mail.mail_attachment_warning`)
    ("attachments_not_read", r"(?!\s*$)(?:\d+ (?:mail|PDF) attachment\(s\) \(.*\) were not read\. Convert attachments "
                             r"separately\.)? ?(?:\d+ Outlook-only attachment\(s\) \(winmail\.dat\) cannot be read\. "
                             r"Attachments or formatted body text inside may be missing\.)?"),
    ("hidden_content", r"Hidden sheet '.*' was excluded\."),
    ("hidden_content", r"Text that cannot be seen on the page was left out on \d+ PDF page\(s\) \(.*\)\."),
    ("changes_accepted", r"The document has tracked changes that were neither accepted nor rejected \(\d+ insertion\(s\), "
                         r"\d+ deletion\(s\)\): the text is that with every change accepted\."),
    ("hidden_included", r"[\d,]+ hidden row\(s\) and [\d,]+ hidden column\(s\) were converted like the visible ones, in [\d,]+ "
                        r"sheet\(s\): .*\."),
    ("images_not_read", r"\d+ image\(s\) (?:are in an unreadable format \(WMF/EMF vectors, etc\.\) or corrupted|are "
                        r"too large \(.*\)|were too large to process in the memory available) and were left as "
                        r"placeholder text\."),
    ("images_not_read", r"\d+ picture\(s\) of the PDF were not extracted: it holds a JPEG 2000 picture that stops the "
                        r"PDF renderer when drawn\."),
    ("images_not_read", r"This is an image file, but .+ is turned off, so its content was not read\."),
    ("images_not_described", r"\d+ image\(s\) could not be described \(the vision model call failed\) and were left as "
                             r"placeholder text\."),
    ("pages_not_refined", r"\d+ page\(s\) \(.*\) were to be corrected by the vision model and are as the conversion read them "
                          r"\(its call failed or the page could not be drawn\)\."),
    ("heading_levels_missing", r"The vision model gave no levels for some of the headings \(its call failed\): those it found stand "
                               r"at level 2\."),
    ("descriptions_cut", r"The description of \d+ image\(s\) is incomplete: the vision model's answer was cut off "
                         r"before its end\."),
    ("content_limit", r"There are many images, so only \d+ were selected for description \(scanned pages "
                             r"first\) and \d+ were left as placeholders only\."),
    ("formulas_not_evaluated", r"(?:Sheet '.*': [\d,]+ formula\(s\) with no stored result were copied as written|Formula "
                               r"results are not stored in the file, so the formulas were copied as written|All formula "
                               r"results are stored as 0 \(the file was made by a program that does not calculate\), so "
                               r"the formulas were copied as written|The results of [\d,]+ formula\(s\) are (?:not stored "
                               r"in the file|stored only as 0 \(the file was made by a program that does not "
                               r"calculate\)), so those cells were read as blank) \(opening and re-saving the file in "
                               r"Excel converts them to values\)\."),
    ("encoding_uncertain", r"The text was read as .+ but some bytes could not be decoded and were replaced with �\."),
    ("encoding_uncertain", r"The character encoding could not be determined, so some characters may be garbled\."),
    ("format_mismatch", r"The file extension \(.*\) does not match the actual format \([^()]*\), so the file was converted "
                        r"as the actual format\."),
    ("preview_text", r"No text was found in the body, so the preview text saved by Hancom Office was used instead \(it "
                     r"may contain only the beginning\)\."),
    ("preview_text", r"This is a distribution \(copy-protected\) document, so only the preview text \(the beginning\) "
                     r"was converted instead of the body\."),
    ("converted_elsewhere", r"The document was converted with LibreOffice before reading, so layout details may differ "
                            r"from the original\."),
    ("reader_missing", r"The (?:Word 97-2003 document|Word 6\.0 / 95 document|PowerPoint 97-2003 presentation|PowerPoint 95 presentation) "
                       r"was read without LibreOffice: .*"),
    ("read_differently", r"(?:The installed lxml bundles an HTML parser older than libxml2 2\.14 .*|This page is too "
                         r"large or too deeply nested to read with the HTML5 parser, .*)"),
    ("objects_not_converted", r"The body of the web page seems to be inside a frame \(iframe\)\..*"),
    ("read_differently", r"The EPUB has no reading order \(spine\), so its chapters were read in the order the package "
                         r"lists them\."),
    ("no_text", r"No text was extracted\."),
    ("more_warnings", r"[\d,]+ more warning\(s\) of the same document are not listed\."),
)

@cache
def _compiled() -> tuple[tuple[str, re.Pattern[str]], ...]:
    """The patterns compiled, on the first warning asked about: compiled on import they took 5 ms of the 110 ms of
    `import opendockit`, which every worker of `IsolatedConverter` pays, for results nobody asks the codes of."""
    return tuple((code, re.compile(pattern, re.S)) for code, pattern in _PATTERNS)


def warning_code(message: str) -> str:
    """The code of a warning sentence (`WARNING_CODES`); `other` for a sentence of no known kind."""
    for code, pattern in _compiled():
        if pattern.fullmatch(message):
            return code
    return "other"
