"""The branch of an `mc:AlternateContent` that is read (ECMA-376 Part 3, Markup Compatibility and Extensibility)."""

from collections.abc import Iterator

from lxml import etree

from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors._xml import TOO_MUCH_MARKUP


MARKUP_COMPATIBILITY = "http://schemas.openxmlformats.org/markup-compatibility/2006"
ALTERNATE_CONTENT = f"{{{MARKUP_COMPATIBILITY}}}AlternateContent"
CHOICE = f"{{{MARKUP_COMPATIBILITY}}}Choice"
FALLBACK = f"{{{MARKUP_COMPATIBILITY}}}Fallback"

# The namespaces Word understands, measured: Word (16.118 for Mac) was given a document with one `mc:AlternateContent` for each
# of 2,518 names, every name the program files of Word, Excel and PowerPoint hold and every namespace 1,451 real Office files
# declare, the choice requiring that name, and showed the choice for these 305 and the fallback for the rest. Among the rest
# are namespaces made up under Microsoft's address, those of other programs (WPS Office, Hancom Office), those Office for Mac
# alone writes, and a few of Excel and PowerPoint that Word does not take; one name, `office/word/2003/wordml`, Word does not
# open a document for, and it is not here either. A namespace a later Word adds is not here until it is asked again
# (`settle_alternate_content`): its choice gives way to the fallback, which is what the Word of today shows.
_UNDERSTOOD_NAMES = {
    "http://schemas.microsoft.com/office/": """
    2004/7/core 2006/01/customui 2006/01/customui/currentDocument 2006/01/customui/special 2006/activeX 2006/digsig 2006/xmlPackage
    2007/6/19/audiovideo 2009/07/customui 2018/1/dataController 2018/1/formulaDataSource 2019/extlst 2020/mipLabelMetadata 2026/docMark
    comments/2020/reactions drawing/2007/8/2/chart drawing/2008/diagram drawing/2010/chartDrawing drawing/2010/compatibility
    drawing/2010/diagram drawing/2010/main drawing/2010/picture drawing/2010/slicer drawing/2012/chart drawing/2012/chartStyle drawing/2012/main
    drawing/2012/slicer drawing/2012/timeslicer drawing/2013/diagram/command drawing/2013/main/command drawing/2014/chart drawing/2014/chart/ac
    drawing/2014/chart/command drawing/2014/chartex drawing/2014/main drawing/2015/06/chart drawing/2015/10/21/chartex drawing/2015/9/8/chartex
    drawing/2016/11/diagram drawing/2016/11/main drawing/2016/12/diagram drawing/2016/5/10/chartex drawing/2016/5/12/chartex
    drawing/2016/5/13/chartex drawing/2016/5/9/chartex drawing/2016/SVG/main drawing/2016/ink drawing/2017/03/chart drawing/2017/biplat/command
    drawing/2017/decorative drawing/2017/model3d drawing/2018/hyperlinkcolor drawing/2018/sketchyshapes drawing/2019/03/chart
    drawing/2021/scriptlink drawing/2022/imageformula excel/2006/7/main excel/2006/main excel/2010/spreadsheetDrawing
    excel/2013/spreadsheetDrawing/command graphics/2017/inkAnalysisData intelligence/2020/intelligence office/2005/8
    office/2011/9/metroDictionary officeart/2005/8/oss powerpoint/2010/main powerpoint/2012/main powerpoint/2012/roamingSettings
    powerpoint/2013/contentapp powerpoint/2013/main/command powerpoint/2014/autolayout powerpoint/2014/inkAction powerpoint/2015/09/main
    powerpoint/2015/10/main powerpoint/2015/main powerpoint/2015/main/appState powerpoint/2015/realtimeCollab powerpoint/2016/4/main
    powerpoint/2016/6/main powerpoint/2016/sectionzoom powerpoint/2016/slidezoom powerpoint/2016/summaryzoom powerpoint/2016/tableofcontents
    powerpoint/2017/10/main powerpoint/2017/3/main powerpoint/2018/4/main powerpoint/2018/8/main powerpoint/2019/04/main powerpoint/2019/08/main
    powerpoint/2019/09/main powerpoint/2019/12/main powerpoint/2019/9/main/command powerpoint/2020/02/main powerpoint/2020/12/main
    powerpoint/2021/06/main powerpoint/2022/03/main powerpoint/2022/06/main/command powerpoint/2022/08/main powerpoint/2023/02/main
    powerpoint/2026/10/main/morphV2 reactions/2026/reactionDetails spreadsheetml/2009/9/ac spreadsheetml/2009/9/main spreadsheetml/2010/11/ac
    spreadsheetml/2010/11/main spreadsheetml/2011/1/ac spreadsheetml/2014/11/main spreadsheetml/2014/revision spreadsheetml/2015/02/main
    spreadsheetml/2015/revision2 spreadsheetml/2016/01/main spreadsheetml/2016/pivotdefaultlayout spreadsheetml/2016/revision10
    spreadsheetml/2016/revision11 spreadsheetml/2016/revision12 spreadsheetml/2016/revision13 spreadsheetml/2016/revision14
    spreadsheetml/2016/revision15 spreadsheetml/2016/revision3 spreadsheetml/2016/revision4 spreadsheetml/2016/revision5
    spreadsheetml/2016/revision6 spreadsheetml/2016/revision7 spreadsheetml/2016/revision8 spreadsheetml/2016/revision9
    spreadsheetml/2017/dynamicarray spreadsheetml/2017/revision16 spreadsheetml/2017/revision17 spreadsheetml/2017/revision18
    spreadsheetml/2017/revision19 spreadsheetml/2017/revision20 spreadsheetml/2017/revisiondn spreadsheetml/2017/revisionxd
    spreadsheetml/2017/richdata spreadsheetml/2017/richdata2 spreadsheetml/2018/08/main spreadsheetml/2018/calcfeatures
    spreadsheetml/2018/revision21 spreadsheetml/2018/revision22 spreadsheetml/2018/revision23 spreadsheetml/2018/revision24
    spreadsheetml/2018/revision25 spreadsheetml/2018/revision26 spreadsheetml/2018/revision27 spreadsheetml/2018/revision28
    spreadsheetml/2018/revision29 spreadsheetml/2018/revision30 spreadsheetml/2018/revisionshte spreadsheetml/2018/threadedcomments
    spreadsheetml/2019/03/main spreadsheetml/2019/documenttasks spreadsheetml/2019/extlinksprops spreadsheetml/2019/namedsheetviews
    spreadsheetml/2019/revision31 spreadsheetml/2019/revision32 spreadsheetml/2019/revision33 spreadsheetml/2019/revision34
    spreadsheetml/2019/revision35 spreadsheetml/2019/revision36 spreadsheetml/2019/revision38 spreadsheetml/2019/revision39
    spreadsheetml/2019/revision40 spreadsheetml/2020/10/main spreadsheetml/2020/pivotNov2020 spreadsheetml/2020/revisionvr
    spreadsheetml/2020/richdatawebimage spreadsheetml/2020/richdataweblink spreadsheetml/2020/richvaluerefresh
    spreadsheetml/2020/threadedcomments2 spreadsheetml/2021/extlinks2021 spreadsheetml/2021/lineagehistory spreadsheetml/2022/featurepropertybag
    spreadsheetml/2022/pivotRichData spreadsheetml/2022/pivotVersionInfo spreadsheetml/2022/pythonscript spreadsheetml/2022/revisionsb
    spreadsheetml/2022/richvaluerel spreadsheetml/2023/dataSourceVersioning spreadsheetml/2023/externalCodeService
    spreadsheetml/2023/externalCodeShowDiagnostic spreadsheetml/2023/externalDataModel spreadsheetml/2023/msForms
    spreadsheetml/2023/pivot2023Calculation spreadsheetml/2023/python spreadsheetml/2023/showDataTypeIcons spreadsheetml/2024/pivotAutoRefresh
    spreadsheetml/2024/workbookCompatibilityVersion spreadsheetml/2025/externalCodeService2 spreadsheetml/2025/functionCache
    spreadsheetml/2025/pivotDataHasHeaders spreadsheetml/2025/pivotDataSource spreadsheetml/2026/extlinks2026
    spreadsheetml/2026/pivotDataSourceClean spreadsheetml/2026/pivotRichDataCompat spreadsheetml/2026/pythonRuntime tasks/2019/documenttasks
    thememl/2012/main visio/2012/main visio/2012/theme webextensions/taskpanes/2010/11 webextensions/webextension/2010/11 word/2003/auxHint
    word/2003/wordml/sp2 word/2005/10/wordml word/2005/11/1/wordml word/2005/12/wordml word/2006/1/wordml word/2006/wordml word/2010/11/wordml
    word/2010/wordml word/2010/wordprocessingCanvas word/2010/wordprocessingDrawing word/2010/wordprocessingGroup word/2010/wordprocessingInk
    word/2010/wordprocessingShape word/2012/wordml word/2012/wordprocessingDrawing word/2014/wordprocessingDrawing/command
    word/2015/wordml/symex word/2016/wordml/cid word/2018/wordml word/2018/wordml/cex word/2018/wordml/inkalignment word/2020/oembed
    word/2020/wordml/sdtdatahash word/2023/wordml/word16du word/2024/wordml/sdtformatlock word/2026/wordml/cei
    """,
    "http://schemas.microsoft.com/": """
    LiveSearch/2008/04/XML/element LiveSearch/2008/04/XML/multimedia NLG/2011/OfficeDefinitions aml/2001/core ink/2010/main internal/ID/AirBud
    internal/ID/Story/test internal/bishared internal/chart/test internal/diagram/test internal/docs/desktop/test internal/docs/test
    internal/drawing/SceneGraph/test internal/drawing/test internal/powerpoint/test projectml/2012/main schemaLibrary/2003/core
    server/powerpoint/2009/main server/powerpoint/2009/mobile
    """,
    "http://schemas.openxmlformats.org/": """
    drawingml/2006/3/chartdr drawingml/2006/chart drawingml/2006/chartDrawing drawingml/2006/compatibility drawingml/2006/diagram
    drawingml/2006/lockedCanvas drawingml/2006/main drawingml/2006/picture drawingml/2006/presentationDrawing drawingml/2006/spreadsheetDrawing
    drawingml/2006/table drawingml/2006/wordprocessingDrawing markup-compatibility/2006 officeDocument/2006/2/activeX
    officeDocument/2006/bibliography officeDocument/2006/customXml officeDocument/2006/math officeDocument/2006/relationships
    package/2006/digital-signature package/2006/relationships pageml/2006/3/main presentationml/2006/main presentationml/2006/ole
    projectml/2010/main schemaLibrary/2006/main spreadsheetml/2006/5/main spreadsheetml/2006/7/main spreadsheetml/2006/main
    wordprocessingml/2006/2/main wordprocessingml/2006/3/main wordprocessingml/2006/5/main wordprocessingml/2006/6/main
    wordprocessingml/2006/main
    """,
    "http://purl.oclc.org/ooxml/": """
    drawingml/chart drawingml/chartDrawing drawingml/diagram drawingml/lockedCanvas drawingml/main drawingml/picture
    drawingml/spreadsheetDrawing drawingml/wordprocessingDrawing officeDocument/bibliography officeDocument/customXml officeDocument/math
    officeDocument/relationships presentationml/main schemaLibrary/main spreadsheetml/main wordprocessingml/main
    """,
    "urn:schemas-microsoft-com:": "office:odc office:office office:word vml",
    "": """
    http://www.w3.org/1998/Math/MathML
    http://www.w3.org/2001/XMLSchema-instance
    http://www.w3.org/2003/04/emma
    http://www.w3.org/2003/InkML
    uuid:C2F41010-65B3-11d1-A29F-00AA00C14882
    """,
}
_UNDERSTOOD = frozenset(root + name for root, names in _UNDERSTOOD_NAMES.items() for name in names.split())


_OFFICE = "http://schemas.microsoft.com/office/"
_VML = "urn:schemas-microsoft-com:vml"
# What PowerPoint and Excel understand, measured the same way (both 16.118 for Mac, one text box on a slide or a sheet for
# each of the 2,518 names): PowerPoint showed the choice for 297 and Excel for 306. Neither takes VML, which Word does: the
# choice of an embedded object requires it (`v`), and what they show of the object is the picture in its fallback.
# PowerPoint does not take ten names Word and Excel do, nine of them its own; both take two names of Word that Word does
# not (for the first Word does not open a document), and PowerPoint one more
# (Pinned by: test_office_alternate_content.py::TestPptxAlternateContent, TestXlsxDrawingAlternateContent).
_NOT_WORD = frozenset((_OFFICE + "word/2003/wordml", _OFFICE + "word/2026/wordml/icanvas"))
_NOT_POWERPOINT = frozenset((_VML, _OFFICE + "drawing/2022/imageformula", *(_OFFICE + "powerpoint/" + name for name in (
    "2016/4/main", "2016/tableofcontents", "2018/4/main", "2019/04/main", "2019/08/main", "2019/09/main", "2019/12/main",
    "2021/06/main", "2026/10/main/morphV2"))))
UNDERSTOOD_BY_WORD = _UNDERSTOOD
UNDERSTOOD_BY_POWERPOINT = (_UNDERSTOOD - _NOT_POWERPOINT) | _NOT_WORD | {_OFFICE + "drawing/2021/livefeed"}
UNDERSTOOD_BY_EXCEL = (_UNDERSTOOD - {_VML}) | _NOT_WORD

# The most prefixes that may be bound one after the other, with no alternate content and no end of an element between
# them, inside a child of the root that holds alternate content (`_settle_under`). The root Word writes binds 37.
_MOST_BOUND_IN_A_ROW = 1024
# The most answers kept for the prefixes as they are bound (`_settle_under`): a document of 300,000 different `Requires`
# held them all, 19 MB
_MOST_ANSWERS = 256


def _understood(required: str, namespaces: dict, understood: frozenset[str]) -> bool:
    """Whether every prefix of a `Requires` names a namespace that is understood, as the prefixes are bound where it stands.
    A prefix bound to nothing is passed over (`settle_alternate_content`)."""
    return all(namespaces[prefix] in understood for prefix in required.split() if prefix in namespaces)


def children_shown(parent: etree._Element, *tags: str) -> Iterator[etree._Element]:
    """The children of these names under `parent`, a settled part, with those the choice of an `mc:AlternateContent` holds
    in the place of the element: for a reader that counts entries by their place (the cell formats of a stylesheet).

    lxml is asked for the names, which it matches without making the name of any child: a name is as long as its
    namespace, and 900,000 children under one of 100,000 letters took 21 s to be passed over (0.2 s now). For the same
    reason a child is not asked whether it is an alternate content: a second search holds the next one (Pinned by:
    test_office_alternate_content.py::TestTimeOfSettling::test_time_of_the_children_shown_does_not_follow_the_names_of_the_others)."""
    # One search for each alternate content that is open: a call for each would need as many calls left as they are deep
    def search(held_by: etree._Element) -> list:
        alternates = held_by.iterchildren(ALTERNATE_CONTENT)
        return [held_by.iterchildren(ALTERNATE_CONTENT, *tags), alternates, next(alternates, None)]

    searches = [search(parent)]
    while searches:
        children, alternates, alternate = searches[-1]
        child = next(children, None)
        if child is None:
            searches.pop()
        elif child is not alternate:
            yield child
        else:
            searches[-1][2] = next(alternates, None)
            if (choice := next(child.iterchildren(CHOICE), None)) is not None:
                searches.append(search(choice))


def branches_read(alternate: etree._Element) -> tuple[etree._Element, ...]:
    """The branches of a settled `mc:AlternateContent` in the order a reader tries them: its choice, then the fallback
    kept beside it, wherever each stands in the element. The fallback is for the reader that can make nothing of what the
    choice holds (a new kind of shape, an equation in a drawing). PowerPoint and Excel do not open a document whose
    fallback is written before its choice, so there the choice is read first as in a DOCX
    (Pinned by: test_office_alternate_content.py::TestBranchesRead)."""
    choice = fallback = None
    for branch in alternate:
        if branch.tag == CHOICE:
            choice = branch if choice is None else choice
        elif branch.tag == FALLBACK and fallback is None:
            fallback = branch
    return tuple(branch for branch in (choice, fallback) if branch is not None)


def _leave_shown(alternate: etree._Element, shown: etree._Element | None, choices: int) -> None:
    """Take out of an `mc:AlternateContent` the choices that are not shown, and name its fallback a choice when no choice is.

    A branch is emptied before it is taken out, and nothing is moved: lxml's `remove` took 4.8 s for one branch of 200,000
    children (four times the time for twice the children) where emptying it takes 4 ms, and putting the content of a
    fallback in the place of its element cost a search through the namespaces bound above for every element moved, 22 s
    in a document of 659 KB that binds 128,000 (Pinned by: test_office_alternate_content.py::TestTimeOfSettling)."""
    if choices > (shown is not None):
        # Looked for by name, which lxml matches without making it: the name of anything else that stands there is as long
        # as its namespace (100,000 elements of one of 100,000 letters took 0.8 s)
        branch = next(alternate.iterchildren(CHOICE), None)
        while branch is not None:
            following = next(branch.itersiblings(CHOICE), None)
            if branch is not shown:
                branch.clear()
                alternate.remove(branch)
            branch = following
    named = shown is None
    if named:
        shown = next(alternate.iterchildren(FALLBACK), None)
        if shown is None:
            return
        shown.tag = CHOICE
        # A choice requires nothing once it is the one shown: `Requires` on a fallback, which means nothing there,
        # took the branch out when the part was settled a second time
        shown.attrib.pop("Requires", None)
    # A fallback is kept only beside a choice that is shown and holds something: for the reader that can make nothing of
    # what the choice holds. Beside one that holds nothing, nothing is what the program shows (PowerPoint, for a shape and
    # for a paragraph), and beside a fallback that is shown, a second one is not the content of anything: either was read
    # by the readers that take the fallback when the choice gives them nothing, text that nobody sees
    # (Pinned by: test_office_alternate_content.py::TestBranchesRead). Deliberate: a comment counts as something held.
    # Telling it from an element costs every alternate content of every document a look at its children, 4 % of the
    # time of a DOCX of 60,000 emoji, for a choice no program writes
    if (named or not len(shown)) and len(alternate) > 1:
        for fallback in list(alternate.iterchildren(FALLBACK)):
            fallback.clear()  # emptied first, as a choice is
            alternate.remove(fallback)


def settle_alternate_content(root: etree._Element, understood: frozenset[str] = UNDERSTOOD_BY_WORD) -> int:
    """Leave, in the copy of a part being read, of every `mc:AlternateContent` under `root` the branch that is shown as its
    only `mc:Choice`: its first `mc:Choice` whose required namespaces (`Requires`, a list of prefixes) are all understood
    by the program of the format (`understood`: Word's table, PowerPoint's or Excel's), otherwise its `mc:Fallback`,
    otherwise nothing: what that program shows. What is read after that takes the one choice there is and leaves any
    fallback, as it always has.

    The first `mc:Choice` was read whatever it required, and inside a paragraph every choice was. A document can then say
    one thing to the person who opens it and another to the program that reads it: a choice requiring a namespace no
    program knows holds the text to be read, and the fallback, which is what Word shows, the text to be seen (the amount of
    a contract, a clause). The prefix is looked up where the choice stands, so a known prefix bound to another namespace is
    not taken for the known one (Pinned by: test_office_alternate_content.py::TestBranchThatIsShown).

    The choices that are not shown are taken out, so that nothing that reads the part meets them; a fallback that is shown is
    named a choice where it stands; the fallback beside a choice that is shown stays, as the picture of a chart that cannot
    be read. An element with a single choice that is shown, which is what Office writes nearly always, is not touched, and a
    part without any is not walked (Pinned by: test_office_alternate_content.py::TestSettledTree).

    Deliberate: a prefix bound to no namespace is passed over, so a choice without `Requires`, or requiring only such
    prefixes, counts as understood. Word does not open a document that has one, so there is nothing shown to follow, and a
    document written by hand or by a small generator has its content there.

    Only the children of `root` that hold alternate content are walked, each in one pass that follows the prefixes as they
    are bound and unbound, and a choice that is not shown is not walked into. Asking each choice for the namespaces in
    scope (`nsmap`) builds the whole table of them every time: a document of 216 KB with 32,000 prefixes bound on its root
    and 32,000 choices took 67 s. Walking the whole part costs every document that has one text box a quarter of a
    microsecond for each of its elements, 60 ms of a real one with 253,000
    (Pinned by: test_office_alternate_content.py::TestTimeOfSettling).

    Returns the most namespace declarations there can be around one of them, 0 when there is none: what a reader that
    moves an element there has lxml search through (`pptx._unwrap_alternate_content`). The prefixes in scope at `root` are
    counted once for `root` and once for each element above it, since each may declare them again and nothing tells
    without the cost that is to be avoided."""
    found = root.iter(ALTERNATE_CONTENT)
    alternate = next(found, None)
    if alternate is None:
        return 0
    namespaces: dict = root.nsmap  # a table of its own each time it is asked for
    answers: dict[str, bool] = {}
    most = 0
    while alternate is not None:
        block = alternate
        while block is not root and (parent := block.getparent()) is not root:
            block = parent
        following = None
        for _ in block.iter(ALTERNATE_CONTENT):
            following = next(found, None)  # the first one past this child of the root, taken before the child is changed
        most = max(most, _settle_under(block, namespaces, answers, understood))
        alternate = following
    return len(namespaces) * (1 + len(tuple(root.iterancestors()))) + most


def _settle_under(block: etree._Element, namespaces: dict, answers: dict[str, bool], understood: frozenset[str]) -> int:
    """Settle the alternate content of one child of the root. `namespaces` are the prefixes bound above it, and are the same
    when the pass is over; `answers` holds, for the prefixes as they are bound, whether a `Requires` is understood. Returns
    the most prefixes bound inside the child around one of its `mc:AlternateContent`.

    Deliberate: a child in which more than `_MOST_BOUND_IN_A_ROW` prefixes are bound in a row is too much markup, and the
    document is not converted. lxml hands the bindings of one element out from the front of a list, which costs the square
    of their number, at its start and again at its end: a paragraph binding 200,000 prefixes around one emoji (1 MB) took
    4.8 s for 0.1 s, twelve of 266,000 (15 MB, inside the budget of markup) 105 s for 1.2 s, and nothing else tells what
    one element binds without building the table of all that is in scope. No program writes such an element
    (Pinned by: test_office_alternate_content.py::TestPrefixesBoundInARow)."""
    replaced: list[tuple[str, str | None]] = []
    inside: list[list] = []  # of each element the pass is in: the element, its choice that is shown, its choices so far
    in_a_row = most = 0
    walk = etree.iterwalk(block, events=("start-ns", "end-ns", "start", "end"), tag=(ALTERNATE_CONTENT, CHOICE))
    for event, item in walk:
        if event == "start-ns":
            in_a_row += 1
            if in_a_row > _MOST_BOUND_IN_A_ROW:
                raise DocumentTooLargeError(TOO_MUCH_MARKUP)
            replaced.append((item[0], namespaces.get(item[0])))
            namespaces[item[0]] = item[1]
            if answers:
                answers.clear()
            continue
        in_a_row = 0
        if event == "end-ns":
            prefix, before = replaced.pop()
            if before is None:
                del namespaces[prefix]
            else:
                namespaces[prefix] = before
            if answers:
                answers.clear()
        elif item.tag == CHOICE:
            if event == "start" and inside and item.getparent() is inside[-1][0]:
                state = inside[-1]
                state[2] += 1
                required = item.get("Requires") or ""
                answer = answers.get(required) if state[1] is None else False
                if answer is None:
                    if len(answers) >= _MOST_ANSWERS:
                        answers.clear()
                    answer = answers[required] = _understood(required, namespaces, understood)
                if answer:
                    state[1] = item
                else:
                    walk.skip_subtree()
        elif event == "start":
            inside.append([item, None, 0])
            most = max(most, len(replaced))
        else:
            _leave_shown(*inside.pop())
    return most
