"""The definitions a DOCX body refers to: paragraph styles with their outline levels and numbering, and the numbering
definitions with the number format, start and indent of each level.
"""

from dataclasses import dataclass
import re
from typing import TypeAlias

from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.parts.styles import StylesPart
from lxml import etree

from opendockit.extractors._docx_runs import _half_points, _int_attr, _int_value, _is_on, _w
from opendockit.extractors._lists import DOCX_NUMBER_SHAPES, NumberLevel, start_number
from opendockit.extractors._package import decimal_int, measure_int, parse_part, related_part


@dataclass(slots=True)
class _Style:
    style_id: str
    name: str
    outline_level: int | None
    num_id: str | None
    ilvl: int | None   # the level the style writes in its own numPr; None when it writes none
    based_on: str | None
    indent: dict[str, int]  # left indent written directly on the style (`_indent_values`)
    size: int | None  # font size written directly on the style (w:sz, half-points). The paragraph size follows basedOn (`_paragraph_size`)
    default: bool  # the default paragraph style (w:default), used by paragraphs with no paragraph style set
    bold: bool | None  # bold written directly on the style (w:b), None when it writes none (`_DocxRenderer.wholly_bold`)


# Number level definition w:lvl → (numFmt, lvlText, start number, legal-style numbering w:isLgl, restart w:lvlRestart — None means the
# default). `_level_definition`
_LevelDefinition: TypeAlias = tuple[str, str, int, bool, int | None]


@dataclass(slots=True)
class _NumberList:
    """One numbered list (w:num). Its level definitions are those of the number definition (w:abstractNum) it points at."""

    abstract_id: str
    levels: dict[int, _LevelDefinition]  # level → level definition. Includes levels replaced by w:lvlOverride/w:lvl
    style_levels: dict[str, int]  # paragraph style id → the level bound to that style (w:lvl/w:pStyle)
    restarts: dict[int, int]  # start-number overrides (the w:startOverride of w:lvlOverride): level → start number
    indents: dict[int, dict[str, int]]  # level → left indent of that level definition (w:lvl/w:pPr/w:ind) (`_indent_values`)


def _outline_to_heading(level: int) -> int | None:
    """w:outlineLvl starts at 0, and 9 is body text."""
    return min(level + 1, 6) if 0 <= level < 9 else None


def _raw_part_root(part: object, kind: str) -> etree._Element | None:
    """Root of the styles or numbering part (`kind`) parsed from its bytes, None when it is not XML. A part declared with a generic
    content type (application/xml) comes back from python-docx as a plain `Part` with no parsed tree, and asking it for its styles
    or element raised AttributeError, which rejected the whole document. It is read the way the footnotes and comments parts are
    (Pinned by: test_audit_office.py::TestDocxStylesAndNumberingWithAGenericContentType).

    Also used when two relationships have the type (python-docx raises ValueError): the first one is read, and a part python-docx
    parsed itself is used as it is (`_package.related_part`. Pinned by: test_audit_office.py::TestRelationshipTypeGivenTwice)."""
    related = next((rel.target_part for rel in part.rels.values() if not rel.is_external and (rel.reltype or "").endswith(f"/{kind}")), None)
    element = getattr(related, "element", None)
    if element is not None:
        return element
    blob = getattr(related, "blob", None)
    return parse_part(blob) if blob else None


def _styles_root(document: object) -> etree._Element | None:
    """Root of the styles part. Without a styles relationship python-docx's default styles are used, as before.

    A styles part python-docx did not load as one (another kind of part, a generic content type) is read from its bytes and
    `document.styles` is not asked: for a relationship pointing back at word/document.xml python-docx asked the document part
    for its styles again, recursed without end, and the document was rejected as corrupted (Pinned by: test_audit_office.py::
    TestRelationshipPointingBackAtTheMainPart::test_docx_styles_relationship_to_the_document_reads_the_body_without_styles)."""
    try:
        related = related_part(document.part, RT.STYLES)
    except KeyError:  # no internal styles relationship
        try:
            return document.styles.element
        except (AttributeError, ValueError):
            return _raw_part_root(document.part, "styles")
    return related.element if isinstance(related, StylesPart) else _raw_part_root(document.part, "styles")


def _on_off(element: etree._Element | None) -> bool | None:
    """What an on/off element of a style says: None when it is not there, on when it has no `w:val`."""
    return None if element is None else element.get(_w("val"), "1") not in ("0", "false", "off")


def _load_styles(document: object) -> dict[str, _Style]:
    styles: dict[str, _Style] = {}
    root = _styles_root(document)
    for style in root.iterchildren(_w("style")) if root is not None else ():
        style_id = style.get(_w("styleId"))
        if not style_id:
            continue
        name = style.find(_w("name"))
        outline = style.find(f"{_w('pPr')}/{_w('outlineLvl')}")
        num_pr = style.find(f"{_w('pPr')}/{_w('numPr')}")
        num_id = num_pr.find(_w("numId")) if num_pr is not None else None
        level = num_pr.find(_w("ilvl")) if num_pr is not None else None
        based_on = style.find(_w("basedOn"))
        styles[style_id] = _Style(
            style_id=style_id,
            name=name.get(_w("val"), "") if name is not None else "",
            outline_level=_int_attr(outline, 9) if outline is not None else None,
            num_id=num_id.get(_w("val")) if num_id is not None else None,
            ilvl=_int_attr(level, 0) if level is not None else None,
            based_on=based_on.get(_w("val")) if based_on is not None else None,
            indent=_indent_values(style.find(f"{_w('pPr')}/{_w('ind')}")),
            size=_half_points(style.find(f"{_w('rPr')}/{_w('sz')}"), 0) or None,
            default=style.get(_w("type")) == "paragraph" and style.get(_w("default")) in ("1", "true", "on"),
            bold=_on_off(style.find(f"{_w('rPr')}/{_w('b')}")),
        )
    return styles


def _load_numbering(document: object) -> dict[str, _NumberList]:
    """numId → numbered list. Used to tell bullets from numbered lists and to build number strings such as "제%1조".

    A number definition that points at a numbering style (w:numStyleLink) has empty level definitions. It is read as the number
    definition that defines that style (w:styleLink) instead — left as it was, it became bullets
    (Pinned by: test_office.py::TestDocxNumbering::test_definition_linked_to_a_numbering_style_uses_that_style_levels).
    The start-number override of a w:num (w:lvlOverride/w:startOverride) is kept in `_NumberList.restarts`
    (Pinned by: test_office.py::TestDocxObjects::test_numbering_uses_start_and_level_text).
    When a w:lvlOverride holds a whole level definition (w:lvl), the look of that level (number text, format) changes for that
    list only. With only startOverride read, '제3조' came out as '3.'. The start number of the definition (w:start) does not restart
    the count — only startOverride does. Restarting on a definition alone turned 'B', 'C', '4' of a file saved by Word (Tika
    testWORD_override_list_numbering.docx 'Test 4') into 'A', 'B', '3'
    (Pinned by: test_office.py::TestDocxNumbering::test_level_override_with_its_own_definition_replaces_the_level,
    test_level_override_restarts_only_with_a_start_override).
    Only levels 0–8 of a definition are kept, like the level overrides: a list level is clamped to 0–8 before it is looked up, so
    other levels are never used. Kept, every w:num with a level override copied all of them — 100,000 levels and 5,000 w:num
    (312 KB) took 44 s. The paragraph style a level points at (w:pStyle) is still read for any level
    (Pinned by: test_office_scaling_and_note_order.py::TestDocxNumberingLevelsPastEight).
    """
    try:
        numbering = document.part.numbering_part.element
    except (KeyError, NotImplementedError):
        return {}
    except (AttributeError, ValueError):
        numbering = _raw_part_root(document.part, "numbering")
        if numbering is None:
            return {}

    abstract_levels: dict[str, dict[int, _LevelDefinition]] = {}
    abstract_indents: dict[str, dict[int, dict[str, int]]] = {}
    style_levels: dict[str, dict[str, int]] = {}
    style_definitions: dict[str, str] = {}  # numbering style name → the abstractNumId that defines that style
    style_links: dict[str, str] = {}  # abstractNumId → the numbering style name it points at
    for abstract in numbering.iterchildren(_w("abstractNum")):
        abstract_id = abstract.get(_w("abstractNumId"), "")
        levels, linked_styles, indents = {}, {}, {}
        for level in abstract.iterchildren(_w("lvl")):
            index = _int_value(level.get(_w("ilvl")), 0)
            style = level.find(_w("pStyle"))
            if style is not None:
                linked_styles[style.get(_w("val"), "")] = index
            if not 0 <= index <= 8:
                continue
            levels[index] = _level_definition(level, index)
            indents[index] = _indent_values(level.find(f"{_w('pPr')}/{_w('ind')}"))
        abstract_levels[abstract_id], style_levels[abstract_id], abstract_indents[abstract_id] = levels, linked_styles, indents
        # A link without a value names no style: taken as the style '', it drew every list that has no link of its own (Pinned
        # by: test_office.py::TestDocxNumbering::test_style_link_without_a_value_does_not_take_over_other_lists)
        definition, link = abstract.find(_w("styleLink")), abstract.find(_w("numStyleLink"))
        if definition is not None and definition.get(_w("val")):
            style_definitions[definition.get(_w("val"))] = abstract_id
        if link is not None and link.get(_w("val")):
            style_links[abstract_id] = link.get(_w("val"))

    nums = {num.get(_w("numId"), ""): num for num in numbering.iterchildren(_w("num"))}
    style_lists = _numbering_style_lists(document) if style_links else {}
    resolved: dict[str, str] = {}  # definition → the definition its links end at (`_linked_definition`)
    lists = {}
    for num in numbering.iterchildren(_w("num")):
        abstract_ref = num.find(_w("abstractNumId"))
        if abstract_ref is None:
            continue
        abstract_id = abstract_ref.get(_w("val"), "")
        abstract_id = _linked_definition(abstract_id, style_definitions, style_links, nums, style_lists, resolved)
        levels, restarts, indents = abstract_levels.get(abstract_id, {}), {}, abstract_indents.get(abstract_id, {})
        for override in num.iterchildren(_w("lvlOverride")):
            index = _int_value(override.get(_w("ilvl")), -1)
            if not 0 <= index <= 8:
                continue
            level, start = override.find(_w("lvl")), override.find(_w("startOverride"))
            if level is not None:
                levels = {**levels, index: _level_definition(level, index)}
                indents = {**indents, index: _indent_values(level.find(f"{_w('pPr')}/{_w('ind')}"))}
            if start is not None:
                restarts[index] = start_number(_int_attr(start, 1))
        lists[num.get(_w("numId"), "")] = _NumberList(abstract_id, levels, style_levels.get(abstract_id, {}), restarts, indents)
    return lists


def _numbering_style_lists(document: object) -> dict[str, str]:
    """Numbering style id (w:style w:type="numbering") → the numbered list (numId) its w:pPr/w:numPr names."""
    root = _styles_root(document)
    found = {}
    for style in root.iterchildren(_w("style")) if root is not None else ():
        num_id = style.find(f"{_w('pPr')}/{_w('numPr')}/{_w('numId')}")
        if style.get(_w("type")) == "numbering" and num_id is not None:
            found[style.get(_w("styleId"), "")] = num_id.get(_w("val"), "")
    return found


def _linked_definition(abstract_id: str, definitions: dict[str, str], links: dict[str, str], nums: dict[str, etree._Element],
                       style_lists: dict[str, str], resolved: dict[str, str]) -> str:
    """The number definition a definition that points at a numbering style (w:numStyleLink) stands for: the one that defines
    that style (w:styleLink); when none says so, the definition of the list the numbering style itself names (its
    w:pPr/w:numPr), as ECMA-376 17.9.21 has it. The latter is followed through further links, never round a loop. Without it,
    the levels of such a list stayed empty and its items came out as plain paragraphs (Pinned by: test_office.py::TestDocxNumbering::
    test_numbering_style_without_a_defining_style_link_uses_the_list_it_names).

    Every definition walked through is noted in `resolved` with the definition the walk ends at, and a later walk stops at the
    first one noted, so each link is followed once for the whole document. Walked again for every w:num, a chain of 2,000
    linked definitions (77 KB) took 2.8 s, 4,000 of them 10 s (Pinned by: test_office.py::TestDocxNumbering::
    test_long_chain_of_numbering_style_links_takes_linear_time)."""
    path: list[str] = []
    seen: set[str] = set()
    while True:
        if abstract_id in resolved:
            result = resolved[abstract_id]
            break
        path.append(abstract_id)
        seen.add(abstract_id)
        style = links.get(abstract_id)
        if style is None:
            result = abstract_id
            break
        if style in definitions:
            result = definitions[style]
            break
        num = nums.get(style_lists.get(style, ""))
        reference = num.find(_w("abstractNumId")) if num is not None else None
        linked = reference.get(_w("val"), "") if reference is not None else ""
        if not linked or linked in seen:
            result = abstract_id
            break
        abstract_id = linked
    for walked in path:
        resolved[walked] = result
    return result


def _level_definition(level: etree._Element, index: int) -> _LevelDefinition:
    """w:lvl → (numFmt, lvlText, start number, legal-style numbering w:isLgl, restart w:lvlRestart). Shared by number definitions
    (w:abstractNum) and the level overrides of a list (w:lvlOverride).

    w:lvlRestart was not read, so the count restarted from 1 whenever a higher level appeared — '제N조' (Article N) running on across
    chapters was '제1조' in every chapter. The value is the deepest higher level that restarts the count (from 1); 0 means never
    restart. A missing or unreadable value is the default (the level right above)
    (Pinned by: test_office_revisions_and_numbering.py::TestDocxLevelRestart)."""
    text, restart = level.find(_w("lvlText")), level.find(_w("lvlRestart"))
    restart_after = _int_attr(restart, -1) if restart is not None else -1
    return (_level_format(level),
            text.get(_w("val"), "") if text is not None else f"%{index + 1}.",
            start_number(_int_attr(level.find(_w("start")), 1)),
            _is_on(level.find(_w("isLgl"))),
            restart_after if 0 <= restart_after <= index else None)


_MC_CHOICE = "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent/" \
             "{http://schemas.openxmlformats.org/markup-compatibility/2006}Choice"
_MC_FALLBACK = _MC_CHOICE.replace("}Choice", "}Fallback")
# A custom number format of zero-padded digits (`001, 002, 003, ...`), and the shape it is written in (`_number_levels`).
_ZERO_PADDED_SAMPLE = re.compile(r"\s*(0+1)\s*(?:,|$)")
_CUSTOM_ZERO_PADDED = "custom:zero-padded:"


def _level_format(level: etree._Element) -> str:
    """The number format of a w:lvl. Word 2010 and later write the formats Word 2007 lacks (`001, 002, 003, ...`) as
    `w:numFmt w:val="custom" w:format="…"` in `mc:Choice`, beside a plain one in `mc:Fallback`; looked for only right under
    w:lvl, such a level was `1. 2.` (Pinned by: test_office.py::TestDocxNumbering::test_zero_padded_custom_format_keeps_its_width).
    A custom format of zero-padded digits gives that width; any other custom format is the fallback's."""
    direct = level.find(_w("numFmt"))
    if direct is not None:
        return direct.get(_w("val"), "decimal")
    choice, fallback = level.find(f"{_MC_CHOICE}/{_w('numFmt')}"), level.find(f"{_MC_FALLBACK}/{_w('numFmt')}")
    if choice is not None and choice.get(_w("val")) == "custom":
        sample = _ZERO_PADDED_SAMPLE.match(choice.get(_w("format"), ""))
        if sample is not None and len(sample.group(1)) <= 9:
            return f"{_CUSTOM_ZERO_PADDED}{len(sample.group(1))}"
    elif choice is not None:
        return choice.get(_w("val"), "decimal")
    return fallback.get(_w("val"), "decimal") if fallback is not None else "decimal"


def _indent_values(indent: etree._Element | None) -> dict[str, int]:
    """Left indent of a w:ind: "left" (w:left / w:start, twips) and "chars" (w:leftChars / w:startChars, 1/100 character). Only what
    is written is included — each attribute is overridden in the order paragraph → number level → style
    (`_DocxRenderer._paragraph_indent`)."""
    values: dict[str, int] = {}
    if indent is None:
        return values
    for key, names in (("left", ("left", "start")), ("chars", ("leftChars", "startChars"))):
        value = next((indent.get(_w(name)) for name in names if indent.get(_w(name)) is not None), None)
        # The left indent is a length: Word writes it as `36pt` in Strict Open XML (`_package.measure_int`)
        number = measure_int(value, 20, None) if key == "left" else decimal_int(value, None, signed=True)
        if number is not None:
            values[key] = number
    return values


def _number_levels(levels: dict[int, _LevelDefinition]) -> list[NumberLevel]:
    """Number definitions of levels 0–8. A missing level is "%n." in Arabic digits. An unknown number format is written in Arabic
    digits too."""
    defined = (levels.get(index, ("decimal", f"%{index + 1}.", 1, False, None)) for index in range(9))
    return [NumberLevel(text, _number_shape(number_format), start, legal, restart_after)
            for number_format, text, start, legal, restart_after in defined]


def _number_shape(number_format: str) -> str:
    """The number shape of a level's number format: `DOCX_NUMBER_SHAPES`, a zero-padded width of a custom format, else digits."""
    if number_format.startswith(_CUSTOM_ZERO_PADDED):
        return f"ZERO_PADDED_DIGIT_{number_format[len(_CUSTOM_ZERO_PADDED):]}"
    return DOCX_NUMBER_SHAPES.get(number_format, "DIGIT")
