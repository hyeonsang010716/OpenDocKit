"""Every place where OpenDocKit puts its own code in a library's is listed here with the library code it was checked
against, so that a new release of the library cannot change that code unnoticed.

OpenDocKit replaces about seventy functions of pdfminer, pdfplumber, openpyxl, xlrd and python-docx: to bound memory and
time, to read what the library drops, to keep the order of the text the same from run to run. Many are the library's
function copied and changed. The dependencies have no upper bound and the lock is moved every week, and a release that
fixes or reworks one of those functions would leave the copy running as before, silently: the suite notices only where
one of its documents happens to go through that path. Here each replaced function is fingerprinted as the library ships
it (`tests/library_patches.py`), and the test fails when the fingerprint is not one the patch was checked against.

When it fails: read the library's new code under the name it gives beside the place of OpenDocKit's code, carry over
what changed or confirm that nothing needs to, then add the new fingerprint to `CHECKED`. A patch added or removed is
added to or removed from `CHECKED`. Library code OpenDocKit stands in for on one object, or whose private attribute it
writes, is listed the same way in `RELIED_ON` (Pinned by: this module; docs/decisions/core.md).
"""

import json
from pathlib import Path
import subprocess
import sys


_SCRIPT = Path(__file__).with_name("library_patches.py")

# The fingerprints of the library code each patch was checked against: the versions of uv.lock (pdfminer.six 20260107,
# pdfplumber 0.11.11, openpyxl 3.1.5, python-docx 1.2.0, python-pptx 1.0.2, xlrd 2.0.2) and the lowest ones pyproject.toml allows, which a
# job of CI runs (pdfminer.six 20251230, pdfplumber 0.11.9, openpyxl 3.1.4, python-docx 1.1.0, python-pptx 1.0.0, xlrd 2.0.1).
CHECKED = {
    "docx.opc.part:PartFactory.part_class_selector": {"6d1a86ffbfcb9dbe"},
    "docx.opc.part:parse_xml": {"332796af61274b18", "f7fad36e3ffa4237"},
    "docx.opc.pkgreader:parse_xml": {"f6b0ffee1c7ca2b1"},
    "openpyxl.packaging.manifest:fromstring": {"f9fde9d896ba502c"},
    "openpyxl.packaging.relationship:fromstring": {"96b8bd4e418bf5cc"},
    "openpyxl.reader.drawings:fromstring": {"b583326888f90238"},
    "openpyxl.reader.excel:ExcelReader.read_chartsheet": {"ae3bb58af47deada"},
    "openpyxl.reader.excel:ExcelReader.read_custom": {"984e1500f65e4407"},
    "openpyxl.reader.excel:ExcelReader.read_properties": {"55fd1c075c749de6"},
    "openpyxl.reader.excel:apply_stylesheet": {"de1788065de3e6d5"},
    "openpyxl.reader.excel:fromstring": {"72ab2a0041a23511"},
    "openpyxl.reader.excel:get_dependents": {"8793da39e3872b91"},
    "openpyxl.reader.excel:read_rich_text": {"65e9a6c5c7533a15"},
    "openpyxl.reader.excel:read_string_table": {"3300a644cd864994"},
    "openpyxl.reader.workbook:WorkbookParser.find_sheets": {"171dfee35580ceda"},
    "openpyxl.reader.workbook:WorkbookParser.pivot_caches": {"676109855247bad9"},
    "openpyxl.reader.workbook:fromstring": {"c608c9f23318cf57"},
    "openpyxl.reader.workbook:get_dependents": {"97d435b8070b3f9e"},
    "openpyxl.styles.cell_style:CellStyleList.__getitem__": {"f281944eee2a1878"},
    "openpyxl.worksheet._read_only:ReadOnlyWorksheet._get_size": {"f05ea43c6358b529"},
    "openpyxl.worksheet._reader:WorkSheetParser.parse": {"57124edf5037fea0"},
    "openpyxl.worksheet._reader:WorkSheetParser.parse_cell": {"c5026156eea6d602"},
    "openpyxl.worksheet._reader:WorkSheetParser.parse_column_dimensions": {"26d453e22ef684d7"},
    "openpyxl.worksheet._reader:WorkSheetParser.parse_formula": {"28c78ebfba75f85b"},
    "openpyxl.worksheet._reader:WorkSheetParser.parse_row": {"ed4742bfb68645e9"},
    "openpyxl.worksheet._reader:WorksheetReader.bind_col_dimensions": {"e76e8db2571971ca"},
    "openpyxl.worksheet._reader:WorksheetReader.bind_row_dimensions": {"746775391c551f4c"},
    "openpyxl.worksheet._reader:from_excel": {"a9340bc17bf0d338"},
    "openpyxl.worksheet._reader:parse_richtext_string": {"d4ca2d44c3e0c9bf"},
    "pdfminer.cmapdb:CMapDB._load_data": {"ac0983fcb2dc7577"},
    "pdfminer.cmapdb:CMapParser.do_keyword": {"53b8c285a34c3779"},
    "pdfminer.cmapdb:FileUnicodeMap.add_cid2unichr": {"be954e96b69dac77"},
    "pdfminer.layout:LTLayoutContainer.group_textboxes": {"610472926f032fa3"},
    "pdfminer.layout:LTLayoutContainer.group_textlines": {"e68f0b5d2836b27a"},
    "pdfminer.layout:LTTextLineHorizontal.add": {"37520fe0ca4bf948"},
    "pdfminer.layout:id": {"9399ce1c956b3b0a"},
    "pdfminer.layout:uniq": {"97fc59fd6c169041"},
    "pdfminer.pdfdevice:PDFTextDevice.render_string": {"1b7930fa98477852"},
    "pdfminer.pdffont:PDFCIDFont.__init__": {"342e13ed364f2c78"},
    "pdfminer.pdffont:PDFCIDFont.get_cmap_from_spec": {"4353b51ebc883559"},
    "pdfminer.pdffont:PDFSimpleFont.__init__": {"c5467801ff3e6880"},
    "pdfminer.pdffont:PDFType1Font.__init__": {"657c3f57495c1ba0"},
    "pdfminer.pdffont:PDFTrueTypeFont.__init__": {"657c3f57495c1ba0"},
    "pdfminer.pdffont:PDFType3Font.__init__": {"3a3783d029310471"},
    "pdfminer.pdffont:TrueTypeFont.create_unicode_map": {"27d74f3608312bbe", "542e41de675668c0"},
    "pdfminer.pdffont:get_widths": {"7633c3d0ae722131", "c0c8fdefc2ae7151"},
    "pdfminer.pdffont:get_widths2": {"0e3e1f86bf226915"},
    "pdfminer.pdfinterp:PDFContentParser._parse_hexstring": {"85c1794c31417235"},
    "pdfminer.pdfinterp:PDFContentParser._parse_main": {"f4c77e610badf26f"},
    "pdfminer.pdfinterp:PDFContentParser._parse_string": {"89430ffda9137c12"},
    "pdfminer.pdfinterp:PDFContentParser.get_inline_data": {"3d2d8e9415f2fd65"},
    "pdfminer.pdfinterp:PDFGraphicState.copy": {"a2619cee7f00cf89"},
    "pdfminer.pdfinterp:PDFPageInterpreter.process_page": {"82f40b989a89e2a3"},
    "pdfminer.pdfinterp:PDFPageInterpreter.do_B": {"72193435abb583e8"},
    "pdfminer.pdfinterp:PDFPageInterpreter.do_B_a": {"e3b66fe1e1e3f9b1"},
    "pdfminer.pdfinterp:PDFPageInterpreter.do_Do": {"4a7c45a6ce79c9db"},
    "pdfminer.pdfinterp:PDFPageInterpreter.do_EI": {"28d051a944c23893"},
    "pdfminer.pdfinterp:PDFPageInterpreter.do_F": {"3b4e689f75817a36"},
    "pdfminer.pdfinterp:PDFPageInterpreter.do_S": {"8cf8eb2c382a1bab"},
    "pdfminer.pdfinterp:PDFPageInterpreter.do_W": {"33ddc0047550efc7"},
    "pdfminer.pdfinterp:PDFPageInterpreter.do_W_a": {"f649e8d49386faa4"},
    "pdfminer.pdfinterp:PDFPageInterpreter.do_f": {"1b3a3939e3e3da9c"},
    "pdfminer.pdfinterp:PDFPageInterpreter.do_f_a": {"db39983d260b7b0f"},
    "pdfminer.pdfinterp:PDFPageInterpreter.do_gs": {"3eaee37c5c1c08e3"},
    "pdfminer.pdfinterp:PDFPageInterpreter.do_n": {"fb4cc4dba197394e"},
    "pdfminer.pdfinterp:PDFPageInterpreter.execute": {"8d7198351c86e247"},
    "pdfminer.pdfinterp:PDFPageInterpreter.init_resources": {"7cdcec0131fb606a"},
    "pdfminer.pdfinterp:PDFPageInterpreter.init_state": {"ec0f4aa9b0d3b2f2"},
    "pdfminer.pdftypes:PDFObjRef.resolve": {"bf99a0b18d351f20"},
    "pdfminer.pdftypes:PDFStream.decode": {"68a30fe12060545b"},
    "pdfminer.pdftypes:ascii85decode": {"3ce4ac4be4054f3e"},
    "pdfminer.utils:Plane.extend": {"d1608bf883ada3ee"},
    "pdfminer.utils:Plane.find": {"456c6d2832cf644e"},
    "pdfplumber.page:PDFPageAggregatorWithMarkedContent.begin_tag": {"2d71a1a810009564"},
    "pdfplumber.page:PDFPageAggregatorWithMarkedContent.end_page": {"0da0a1d496d61723"},
    "pdfplumber.page:PDFPageAggregatorWithMarkedContent.end_tag": {"f21560ec017c0155"},
    "pdfplumber.page:PDFPageAggregatorWithMarkedContent.paint_path": {"0997ce01ab0637da"},
    "pdfplumber.page:PDFPageAggregatorWithMarkedContent.render_char": {"d4162e21dbe710af"},
    "pdfplumber.page:PDFPageAggregatorWithMarkedContent.render_image": {"8037cd4f7f4e73ee"},
    "pdfplumber.page:Page.process_object": {"543c148b143bdd1a"},
    "pdfplumber.utils.geometry:sum": {"743646e83475564a"},
    "pptx.opc.package:parse_xml": {"c722dddccee29084"},
    "xlrd.book:evaluate_name_formula": {"0cc3602739f41c12", "7dba179633f85dda"},
    "xlrd.sheet:Sheet.handle_note": {"0f789820b485a6e5"},
}


# Library code OpenDocKit does not replace in the library but stands in for on one object, or whose private attribute it
# sets: a method replaced on one instance, and a property whose cache or value OpenDocKit fills (it reads the attribute
# OpenDocKit writes). The library's own search above sees neither, and a release that renamed the attribute or reworked the
# method would leave OpenDocKit's assignment doing nothing, silently. Each with the fingerprints of the versions of
# uv.lock and of the lowest ones pyproject.toml allows (python-docx 1.1.0 lacks the `-> str` of `reltype`).
RELIED_ON = {
    "PIL.Image:Image.size": {"497039fa5f5b1826"},  # image.py, the size of a JPEG whose header said another while it was read
    "bs4.builder:TreeBuilder._replace_cdata_list_attribute_values": {"689adc2965877544"},  # _html_base.py, `counted`
    "docx.opc.rel:_Relationship.reltype": {"3993fa4be219cf7d", "7ed02e59f5040eb1"},  # docx.py, a part's missing type
    "openpyxl.worksheet._read_only:ReadOnlyWorksheet._get_row": {"6b7e82853f51a492"},  # spreadsheet.py, `bounded_row`
    "pdfminer.converter:PDFLayoutAnalyzer.begin_figure": {"31ed1de67fdf36ee"},  # _pdf_form_drawing.py, `_characters`
    "pdfminer.layout:LTChar.get_text": {"c18686413a5d978d"},  # the text of a letter OpenDocKit corrects (`._text`)
    "pdfminer.layout:LTContainer.add": {"a0cc6a0e4f253fd2"},  # _pdf_form_drawing.py, the blanks taken from under a value
    "pdfplumber.page:FilteredPage.objects": {"ec6ba87cc4467637"},  # _pdf_model.py, the objects of a cropped search
    "pdfplumber.pdf:PDF.pages": {"9b5a81af6517bf6d"},  # pdf.py, the pages read again after an xref repair
}

# Each private attribute OpenDocKit sets on an object of another's (an assignment to `x._name` where x is not `self` or
# `cls`) and the library code it stands for: a key of CHECKED or RELIED_ON. None marks an attribute of OpenDocKit's own,
# kept on a library object or on an object of OpenDocKit's that is not `self`.
_PRIVATE_ASSIGNMENTS = {
    "_get_row": "openpyxl.worksheet._read_only:ReadOnlyWorksheet._get_row",
    "_get_size": "openpyxl.worksheet._read_only:ReadOnlyWorksheet._get_size",
    "_load_data": "pdfminer.cmapdb:CMapDB._load_data",
    "_objects": "pdfplumber.page:FilteredPage.objects",
    "_objs": "pdfminer.layout:LTContainer.add",
    "_pages": "pdfplumber.pdf:PDF.pages",
    "_parse_hexstring": "pdfminer.pdfinterp:PDFContentParser._parse_hexstring",
    "_parse_main": "pdfminer.pdfinterp:PDFContentParser._parse_main",
    "_parse_string": "pdfminer.pdfinterp:PDFContentParser._parse_string",
    "_reltype": "docx.opc.rel:_Relationship.reltype",
    "_replace_cdata_list_attribute_values": "bs4.builder:TreeBuilder._replace_cdata_list_attribute_values",
    "_size": "PIL.Image:Image.size",
    "_text": "pdfminer.layout:LTChar.get_text",
    # OpenDocKit's own: a mark on a pdfminer graphic state, a nested table of markdown.py being drawn
    "_opendockit_blended": None,
    "_drawn": None,
    "_room": None,
}
# The prefix of the caches OpenDocKit keeps on python-pptx parts (pptx.py)
_OWN_PREFIX = "_converter_"


def _run(*arguments: str) -> dict[str, str]:
    """The script in a fresh interpreter, without the folder of the tests on its path (`-P`). Not isolated from the
    environment (`-I`): the job of CI that runs the suite in code page 949 finds the packages through `PYTHONPATH`."""
    done = subprocess.run([sys.executable, "-P", str(_SCRIPT), *arguments], capture_output=True, text=True, timeout=120,
                          check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


# Patches put in place only on the Pythons before the one named: what they make the same is the library's own from there on
# (`_pdf_pdfminer`: pdfplumber's sum on 3.11).
_BEFORE = {"pdfplumber.utils.geometry:sum": (3, 12)}


def test_every_patch_of_a_library_is_listed():
    """A function of OpenDocKit's found in a library module is listed, and every listed one is in place. The three
    rewrites of `_pdf_rewrites` are put in place only where the library's files are ones they were compared with."""
    patched = _run("patched")
    unlisted = {name: place for name, place in patched.items() if name not in CHECKED}
    missing = sorted(name for name in set(CHECKED) - set(patched) if sys.version_info < _BEFORE.get(name, (99,)))
    assert not unlisted, f"patches not in CHECKED (check them, then add their fingerprints): {unlisted}"
    assert not missing, f"listed in CHECKED but no longer patched (remove them): {missing}"


def test_the_library_code_each_patch_replaces_is_the_code_it_was_checked_against():
    patched = _run("patched")
    fingerprints = _run("pristine", *sorted(CHECKED))
    changed = {name: f"{fingerprints[name]} (OpenDocKit's code: {patched.get(name, 'not in place')})"
               for name in sorted(CHECKED) if fingerprints[name] not in CHECKED[name]}
    assert not changed, ("the library's code under these names is not the code the patch was checked against: read it, "
                         f"carry over what changed, then add the new fingerprint to CHECKED: {changed}")


def test_a_fingerprint_ignores_comments_and_white_space_but_not_code():
    from tests import library_patches

    base = "def f(a):\n    return a + 1\n"
    assert library_patches._tokens(base) == library_patches._tokens("def f(a):  # note\n\n    return a+1\n")
    assert library_patches._tokens(base) != library_patches._tokens("def f(a):\n    return a + 2\n")
    assert library_patches._tokens(base) != library_patches._tokens("def f(a):\n    if a:\n        return a + 1\n")


def test_an_f_string_is_one_token_on_every_python():
    """Python 3.12 splits an f-string into pieces and 3.11 does not: kept whole, a fingerprint is the same under both."""
    from tests import library_patches

    nested = "def f(a, b):\n    return f\"{a!r:>{b}} {f'{a}' + 'x'}\" + 'y'\n"
    tokens = library_patches._tokens(nested).splitlines()
    assert "STRING:f\"{a!r:>{b}} {f'{a}' + 'x'}\"" in tokens and "STRING:'y'" in tokens
    assert not any(token.startswith("FSTRING") for token in tokens)
    multiline = "def f(a):\n    return f'''{a}\n    x'''\n"
    assert "\nSTRING:f'''{a}\n    x'''\n" in library_patches._tokens(multiline)
    assert library_patches._tokens(nested) != library_patches._tokens(nested.replace("!r", "!s"))
    # A form feed or a line separator ends no line of the tokenizer's: the f-string after one is still sliced whole
    for separator in ("\x0c", "\u2028", "\x85"):
        after = f"def f(a):\n    x = '{separator}'\n    return f'{{a}}'\n"
        assert "\nSTRING:f'{a}'\n" in library_patches._tokens(after), repr(separator)


def test_the_library_code_each_assignment_relies_on_is_the_code_it_was_checked_against():
    fingerprints = _run("pristine", *sorted(RELIED_ON))
    changed = {name: fingerprints[name] for name in sorted(RELIED_ON) if fingerprints[name] not in RELIED_ON[name]}
    assert not changed, ("the library's code under these names is not the code OpenDocKit's assignment was checked "
                         f"against: read it, see that the assignment still does what it says, then add the fingerprint: {changed}")


def test_every_private_attribute_set_on_another_object_is_listed():
    """An assignment to the private attribute of an object that is not `self` or `cls` is named in `_PRIVATE_ASSIGNMENTS`,
    and the library code it names is fingerprinted: `bounded_row` replaced openpyxl's `_get_row` on one sheet, and nothing
    would have noticed a release that renamed it."""
    import ast

    found: dict[str, list[str]] = {}
    root = Path(__file__).resolve().parent.parent / "src" / "opendockit"
    for path in sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else []
            for target in targets:
                for element in target.elts if isinstance(target, ast.Tuple) else [target]:
                    if (isinstance(element, ast.Attribute) and element.attr.startswith("_") and not element.attr.startswith("__")
                            and not (isinstance(element.value, ast.Name) and element.value.id in ("self", "cls"))):
                        found.setdefault(element.attr, []).append(f"{path.relative_to(root)}:{node.lineno}")
    unlisted = {name: places for name, places in found.items() if name not in _PRIVATE_ASSIGNMENTS and not name.startswith(_OWN_PREFIX)}
    assert not unlisted, f"private attributes set on another object, not in _PRIVATE_ASSIGNMENTS: {unlisted}"
    unchecked = {name: key for name, key in _PRIVATE_ASSIGNMENTS.items() if key is not None and key not in CHECKED and key not in RELIED_ON}
    assert not unchecked, f"named in _PRIVATE_ASSIGNMENTS but fingerprinted in neither CHECKED nor RELIED_ON: {unchecked}"
