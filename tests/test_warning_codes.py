"""Every warning a reader can write has a code (`opendockit.warning_codes`), and the code stays with its sentence.

The codes are read from the sentences, so a new sentence without a pattern would come out as `other` and a program
branching on the codes would miss it. Every place in the source that adds a warning is read here (`_sites`): the
sentence it writes, an f-string with each value set to 1, is given its code; a place whose sentence cannot be read from
the source is named in `_PASSED_ON`, with where its sentences come from.
"""

import ast
from functools import cache
import io
from pathlib import Path
import re

import openpyxl
import pytest

from opendockit import ConvertOptions, WarningDetail, convert, render
from opendockit.warning_codes import _PATTERNS, WARNING_CODES, warning_code
from tests import builder


_SOURCE = Path(__file__).resolve().parent.parent / "src" / "opendockit"
_DOCS = Path(__file__).resolve().parent.parent / "docs"

# Places that pass on warnings made elsewhere: file and expression added, and the functions whose sentences they pass on
# (read here as the sentences those functions return), or none where the warnings come from another place read here
# (another reader's result, a list filled above)
_PASSED_ON: dict[tuple[str, str], tuple[str, ...]] = {
    ("converter.py", "mismatch"): ("extension_mismatch",),
    ("converter.py", "warning"): ("_past_budget_warning",),
    ("extractors/_package.py", "repaired[1]"): ("repair_package", "incomplete_relationships_warning"),
    ("extractors/_sheet_layout.py", "message"): (),
    ("extractors/odf.py", "message"): (),
    ("extractors/csv_text.py", "warning"): ("decoding_warning",),
    ("extractors/docx.py", "warnings"): (),
    ("extractors/docx.py", "(warning for warning in imported.warnings if warning not in self._extraction.warnings)"): (),
    ("extractors/epub.py", "(warning for warning in inner.warnings if warning not in self._extraction.warnings)"): (),
    ("extractors/epub.py", "warning"): (),
    ("extractors/html.py", "(warning for warning in decoding_warnings(encodings) if warning not in extraction.warnings)"):
        ("decoding_warning",),
    ("extractors/html.py", "(warning for warning in (mail_attachment_warning(*mails), mail_box_warning(len(mails), total)) "
                           "if warning)"): ("mail_box_warning",),
    ("extractors/html.py", "warning"): ("decoding_warning", "_unread_frame_warning"),
    ("extractors/html.py", "(warning for warning in piece.warnings if warning not in combined.warnings)"): (),
    ("extractors/hwpx.py", "renderer.unread_warnings()"): (),   # `str.format` of `_UNREAD_OBJECTS`: `test_joined_sentences`
    ("extractors/legacy.py", "decoding_warnings([encoding])"): ("decoding_warning",),
    ("extractors/text.py", "decoding_warnings(encodings)"): ("decoding_warning",),
    ("extractors/text.py", "(warning for warning in (mail_attachment_warning(*mails), mail_box_warning(len(mails), total)) "
                           "if warning)"): ("mail_box_warning",),
    ("extractors/xml_spreadsheet.py", "warning"): ("decoding_warning",),
    ("extractors/html.py", "mail_attachment_warning(*mails)"): (),   # joined sentences: `test_joined_sentences`
    ("extractors/text.py", "mail_attachment_warning(*mails)"): (),
}
# `mail_attachment_warning` joins the sentences it adds (read where they are added) into one: `test_joined_sentences`


def _module_constants(tree: ast.Module) -> dict[str, ast.expr]:
    return {node.targets[0].id: node.value for node in tree.body
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)}


@cache
def _everywhere() -> dict[str, list[tuple[ast.expr, dict[str, ast.expr]]]]:
    """The constants of every module of the source by name, each with the constants of its module."""
    found: dict[str, list[tuple[ast.expr, dict[str, ast.expr]]]] = {}
    for path in _SOURCE.rglob("*.py"):
        constants = _module_constants(ast.parse(path.read_text(encoding="utf-8")))
        for name, value in constants.items():
            found.setdefault(name, []).append((value, constants))
    return found


@cache
def _functions() -> dict[str, list[tuple[ast.FunctionDef, dict[str, ast.expr]]]]:
    """Every function of the source by name, with the constants of its module."""
    found: dict[str, list[tuple[ast.FunctionDef, dict[str, ast.expr]]]] = {}
    for path in _SOURCE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        constants = _module_constants(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                found.setdefault(node.name, []).append((node, constants))
    return found


def _assigned(function: ast.AST | None) -> dict[str, list[ast.expr]]:
    """What each name is set to inside a function (every assignment of it)."""
    found: dict[str, list[ast.expr]] = {}
    for node in ast.walk(function) if function is not None else ():
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found.setdefault(target.id, []).append(node.value)
        elif isinstance(node, ast.NamedExpr):
            found.setdefault(node.target.id, []).append(node.value)
    return found


def _sentences(node: ast.expr, constants: dict[str, ast.expr], depth: int = 0,
               local: dict[str, list[ast.expr]] | None = None) -> list[str] | None:
    """The sentences an expression can give, each value of an f-string set to 1, a name set inside its function to each
    of its values; None when the source does not say."""
    if depth > 8:
        return None
    local = local or {}
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        parts = [_sentences(value, constants, depth + 1, local) if isinstance(value, ast.Constant)
                 else _embedded(value, constants, depth, local) for value in node.values]
        if any(part is None for part in parts):
            return None
        joined = [""]
        for part in parts:
            joined = [head + tail for head in joined for tail in part]
        return joined
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _sentences(node.left, constants, depth + 1, local), _sentences(node.right, constants, depth + 1, local)
        return None if left is None or right is None else [head + tail for head in left for tail in right]
    if isinstance(node, ast.IfExp):
        branches = [branch for branch in (node.body, node.orelse) if not (isinstance(branch, ast.Constant) and branch.value is None)]
        found = [_sentences(branch, constants, depth + 1, local) for branch in branches]
        return None if any(part is None for part in found) else [sentence for part in found for sentence in part]
    if isinstance(node, ast.Name) and node.id in local:
        found = [_sentences(value, constants, depth + 1, local) for value in local[node.id]]
        return None if any(part is None for part in found) else [sentence for part in found for sentence in part]
    if isinstance(node, ast.Name) and node.id in constants:
        return _sentences(constants[node.id], constants, depth + 1)
    if isinstance(node, ast.Name) and len(_everywhere().get(node.id, ())) == 1:   # a constant imported from another module
        value, module_constants = _everywhere()[node.id][0]
        return _sentences(value, module_constants, depth + 1)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and "warning" in node.func.id:
        sentences = []
        for function, function_constants in _functions().get(node.func.id, []):
            for inner in ast.walk(function):
                if isinstance(inner, ast.Return) and inner.value is not None:
                    if isinstance(inner.value, ast.Constant) and inner.value.value is None:
                        continue
                    if isinstance(inner.value, ast.Tuple):   # (what was read, its warning): `_package.repair_package`
                        inner = ast.Return(value=inner.value.elts[-1])
                        if isinstance(inner.value, ast.Constant) and inner.value.value is None:
                            continue
                    returned = _sentences(inner.value, function_constants, depth + 1, _assigned(function))
                    if returned is None:
                        return None
                    sentences.extend(returned)
        return sentences or None
    return None


def _embedded(value: ast.expr, constants: dict[str, ast.expr], depth: int, local: dict[str, list[ast.expr]]) -> list[str]:
    """What a value inside an f-string gives: a nested sentence where the source holds one (`f'{detached} {left_out}'`),
    otherwise 1 (a count, a name, a list of pages)."""
    inner = value.value if isinstance(value, ast.FormattedValue) else value
    if isinstance(inner, (ast.JoinedStr, ast.IfExp, ast.Name)):
        found = _sentences(inner, constants, depth + 1, local)
        if found is not None:
            return found
    return ["1"]


def _sites() -> list[tuple[str, str, list[str] | None]]:
    """Every place that adds a warning: file, the expression added, and the sentences it can write."""
    sites = []
    for path in sorted(_SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        constants = _module_constants(tree)
        functions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and node.args):
                continue
            if isinstance(node.func, ast.Attribute) and node.func.attr in ("append", "extend", "insert"):
                owner = node.func.value
                name = owner.attr if isinstance(owner, ast.Attribute) else getattr(owner, "id", "")
                if "warning" not in name.lower():
                    continue
            elif not (isinstance(node.func, ast.Name) and node.func.id == "_warn_once"
                      or isinstance(node.func, ast.Attribute) and node.func.attr == "_warn_once"):
                continue
            # The innermost function holding the call: the names set there
            holder = min((function for function in functions if function.lineno <= node.lineno <= function.end_lineno),
                         key=lambda function: function.end_lineno - function.lineno, default=None)
            added = node.args[-1]
            sites.append((path.relative_to(_SOURCE).as_posix(), ast.unparse(added),
                          _sentences(added, constants, local=_assigned(holder))))
        for added, holder in _listed(tree, functions):
            sites.append((path.relative_to(_SOURCE).as_posix(), ast.unparse(added),
                          _sentences(added, constants, local=_assigned(holder))))
    return sites


def _listed(tree: ast.Module, functions: list[ast.AST]) -> list[tuple[ast.expr, ast.AST | None]]:
    """The sentences written into a list of warnings without a call to add them: the items of a tuple or list a loop
    over `warning` goes through (`for warning in (decoding_warning(...), _TOO_DEEP_WARNING if ... else None)`), and
    of a list given as `warnings=` (`Extraction(warnings=[...])`); each with the function that holds it."""
    found = []
    for node in ast.walk(tree):
        if (isinstance(node, (ast.For, ast.comprehension)) and isinstance(node.target, ast.Name)
                and "warning" in node.target.id.lower() and isinstance(node.iter, (ast.Tuple, ast.List))):
            items = node.iter.elts
        elif isinstance(node, ast.keyword) and node.arg == "warnings" and isinstance(node.value, (ast.Tuple, ast.List)):
            items = node.value.elts
        else:
            continue
        line = getattr(node, "lineno", None) or items[0].lineno if items else 0
        holder = min((function for function in functions if function.lineno <= line <= function.end_lineno),
                     key=lambda function: function.end_lineno - function.lineno, default=None)
        found.extend((item, holder) for item in items if not isinstance(item, ast.Starred))
    return found


def test_every_warning_the_source_writes_has_a_code():
    sites = _sites()
    assert len(sites) > 100   # the search reads the source: it would pass on nothing if the source moved
    unread = [(file, added) for file, added, sentences in sites if sentences is None and (file, added) not in _PASSED_ON]
    assert unread == [], "say in _PASSED_ON where these sentences are made"
    uncoded = [sentence for _, _, sentences in sites for sentence in sentences or () if warning_code(sentence) == "other"]
    assert uncoded == [], "give these sentences a pattern in opendockit/warning_codes.py"


def _returned(name: str) -> list[str] | None:
    """The sentences the functions of that name return; None when the source does not say."""
    sentences: list[str] = []
    for function, constants in _functions().get(name, []):
        for node in ast.walk(function):
            if not isinstance(node, ast.Return) or node.value is None:
                continue
            value = node.value.elts[-1] if isinstance(node.value, ast.Tuple) else node.value   # (what was read, its warning)
            if isinstance(value, ast.Constant) and value.value is None:
                continue
            found = _sentences(value, constants, local=_assigned(function))
            if found is None:
                return None
            sentences.extend(found)
    return sentences or None


def test_every_warning_a_place_passes_on_has_a_code():
    for name in sorted({name for names in _PASSED_ON.values() for name in names}):
        sentences = _returned(name)
        assert sentences, name
        assert [sentence for sentence in sentences if warning_code(sentence) == "other"] == [], name


def test_joined_sentences():
    """Sentences a function joins into one warning keep the code of their kind, as do those filled in from a template."""
    from opendockit.extractors import hwpx

    attachments = "2 mail attachment(s) (a.pdf, b.pdf) were not read. Convert attachments separately."
    outlook = "1 Outlook-only attachment(s) (winmail.dat) cannot be read. Attachments or formatted body text inside may be missing."
    for sentence in (attachments, outlook, f"{attachments} {outlook}"):
        assert warning_code(sentence) == "attachments_not_read"
    assert [warning_code(template.format(1)) for _, template in hwpx._UNREAD_OBJECTS.values()] == ["objects_not_converted"] * 2


def test_every_place_named_as_passing_warnings_on_still_does():
    present = {(file, added) for file, added, _ in _sites()}
    assert set(_PASSED_ON) <= present


def test_a_sentence_has_one_kind_only():
    """No two patterns take the same sentence: a code that depends on the order of the patterns would change when one is
    added."""
    sentences = [sentence for _, _, found in _sites() for sentence in found or ()]
    for sentence in sentences:
        codes = {code for code, pattern in _PATTERNS if re.fullmatch(pattern, sentence, re.S)}
        assert len(codes) == 1, (sentence, codes)


def test_every_code_is_documented_and_used():
    documented = (_DOCS / "options.md").read_text(encoding="utf-8")
    assert [code for code in WARNING_CODES if f"`{code}`" not in documented] == []
    assert {code for code, _ in _PATTERNS} == set(WARNING_CODES) - {"other"}


def test_a_sentence_of_no_known_kind_is_other():
    assert warning_code("Something no release has written.") == "other"
    assert warning_code("") == "other"


@pytest.mark.parametrize("name", ["x' was excluded.", "The conversion was stopped because the text exceeded 1 characters.",
                                  "Hidden sheet 'a' was excluded.", "\n"])
def test_content_inside_a_sentence_does_not_change_its_code(name):
    """A sheet's name is document content: whatever it says, the sentence keeps its kind."""
    assert warning_code(f"Hidden sheet '{name}' was excluded.") == "hidden_content"
    assert warning_code(f"Sheet '{name}': columns beyond column 100 were excluded.") == "content_limit"


def test_the_codes_of_a_result_follow_its_warnings():
    workbook = openpyxl.Workbook()
    workbook.active.append(["shown"])
    secret = workbook.create_sheet("Secret")
    secret.append(["hidden words"])
    secret.sheet_state = "hidden"
    buffer = io.BytesIO()
    workbook.save(buffer)
    result = convert(buffer.getvalue(), "book.docx")
    assert result.warning_codes == ["format_mismatch", "hidden_content"]
    assert result.warning_codes == [warning_code(warning) for warning in result.warnings]
    assert convert(buffer.getvalue(), "book.xlsx", ConvertOptions(max_chars=1)).warning_codes == ["text_limit"]
    assert convert(b"plain words", "note.txt").warning_codes == []


class TestDetails:
    """`warning_details`: a sentence names ten pages at most, and a program that sends the rest of a scan to OCR needs them all."""

    @staticmethod
    def _scan(pages: int) -> bytes:
        return builder.pdf_scanned_in_strips([[]] * pages, strips=1)

    def test_all_the_pages_of_a_scan(self):
        result = convert(self._scan(14), "s.pdf", ConvertOptions(extract_images=False))
        detail = next(detail for detail in result.warning_details if detail.code == "needs_ocr")

        assert detail.pages == tuple(range(1, 15))
        assert detail.message in result.warnings and "(1, 2, 3, 4, 5, 6, 7, 8, 9, 10 and more)" in detail.message

    def test_they_follow_the_warnings(self):
        result = convert(self._scan(2), "s.docx", ConvertOptions(max_chars=0, page_markers=True))

        assert [detail.message for detail in result.warning_details] == result.warnings
        assert [detail.code for detail in result.warning_details] == result.warning_codes
        assert len(result.warnings) > 1
        assert all(type(warning) is str for warning in result.warnings)

    def test_the_warnings_of_a_scan_name_each_page_once(self):
        """Over `max_images` three warnings say that pages are empty, each of others."""
        result = convert(self._scan(14), "s.pdf", ConvertOptions(max_images=2))
        named = [detail.pages for detail in result.warning_details if detail.code == "needs_ocr"]

        assert len(named) == 3
        assert sorted(page for pages in named for page in pages) == list(range(1, 15))

    def test_pages_past_the_memory_of_the_pictures(self):
        from opendockit.converter import _prepare_images
        from opendockit.models import Extraction, ImageKind, Section, SectionKind, marker_key

        extraction = Extraction()
        with marker_key("k"):
            sections = [Section(SectionKind.PAGE, page, "", None, extraction.add_image(builder.png_bytes(400, 300, seed=page),
                                                                                         kind=ImageKind.PAGE)) for page in range(1, 15)]
        warnings: list[str] = []
        _prepare_images(extraction.images, sections, ConvertOptions(max_uncompressed_bytes=1), warnings, "k", extraction.warning_pages)

        assert len(warnings) == 1 and "too much memory" in warnings[0]
        assert extraction.warning_pages == {warnings[0]: tuple(range(2, 15))}   # the first is kept whatever its size

    def test_pages_described_since_are_not_named(self):
        result = convert(self._scan(3), "s.pdf")
        assert [detail.pages for detail in result.warning_details if detail.code == "needs_ocr"] == [(1, 2, 3)]

        result.images[1].description = "words of page two"
        described = render(result)

        assert [detail.pages for detail in described.warning_details] == [(1, 3)]
        assert set(described.warning_pages) == set(described.warnings)

    def test_pages_not_described_are_named_whole_and_the_first_result_stays(self):
        result = convert(self._scan(14), "s.pdf")
        before = dict(result.warning_pages)
        result.images[0].description = "words"
        described = render(result)

        assert [detail.pages for detail in described.warning_details] == [tuple(range(2, 15))]
        assert result.warning_pages == before

    def test_the_pages_are_in_order(self):
        from opendockit.models import Extraction

        extraction = Extraction(warnings=["of pages"])
        extraction.note_pages({30, 4, 11})
        assert extraction.warning_pages == {"of pages": (4, 11, 30)}

    def test_a_result_stored_by_an_earlier_release(self):
        """Unpickled, it lacks the field: it has no pages to give, and can still be rendered with descriptions."""
        result = convert(self._scan(3), "s.pdf")
        del result.warning_pages

        assert [detail.pages for detail in result.warning_details if detail.code == "needs_ocr"] == [()]
        assert next(detail.pages for detail in render(result).warning_details if detail.code == "needs_ocr") == (1, 2, 3)

    def test_a_warning_that_names_none(self):
        result = convert(b"plain words", "a.docx")

        assert result.warning_details == [WarningDetail("format_mismatch", result.warnings[0], ())]

    def test_every_warning_that_lists_pages_keeps_them_all(self):
        """In the source: a sentence made with `_page_list(numbers)` is followed by `note_pages` with the same numbers."""
        for node in ast.walk(ast.parse((_SOURCE / "extractors" / "pdf.py").read_text(encoding="utf-8"))):
            for body in (getattr(node, "body", None), getattr(node, "orelse", None), getattr(node, "finalbody", None)):
                for index, statement in enumerate(body if isinstance(body, list) else ()):
                    if not isinstance(statement, ast.Expr) or "warnings.append" not in ast.unparse(statement):
                        continue
                    named = [ast.unparse(call.args[0]) for call in ast.walk(statement)
                             if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "_page_list"]
                    if named:
                        following = ast.unparse(body[index + 1]) if index + 1 < len(body) else ""
                        assert following in {f"extraction.note_pages({name})" for name in (*named, named[0].removeprefix("sorted(")[:-1])}
                        self._found = getattr(self, "_found", 0) + 1
        assert self._found == 12
