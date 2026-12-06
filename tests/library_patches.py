"""What OpenDocKit puts in the place of the libraries' own code, and the fingerprint of the code it replaces.

Run as a script in a fresh interpreter (`tests/test_library_patches.py` does), because both questions must be asked of
a process nothing else has touched:

- `patched`: imports every module of OpenDocKit, then names each function, method or property of a library module that
  is now one of OpenDocKit's (by the file its code comes from), with the place of that code;
- `pristine NAME...`: without importing OpenDocKit, gives the fingerprint of the library's own code under each name.

A fingerprint is the SHA-256 of the tokens of the source without comments and blank lines, so that a release that
only touches comments or white space does not count as a change. For a method it is the code the class finds (an
inherited one too, so that a new override in the subclass shows), for a name of a module the code the name held and
also every function of that module that uses the name: those are the callers the replacement changes.
"""

import ast
import hashlib
import importlib
import inspect
import io
import json
import os
import pkgutil
import sys
import textwrap
import tokenize
import types


# The libraries whose modules are looked through for code of OpenDocKit's
LIBRARIES = ("bs4", "charset_normalizer", "docx", "html5lib", "lxml", "olefile", "openpyxl", "pdfminer", "pdfplumber", "PIL",
             "pptx", "pypdfium2", "xlrd")
# Modules that need an extra (they import optional packages) or a system: they patch no library
_LEFT_OUT = ("opendockit.integrations", "opendockit.mcp_server", "opendockit.open_webui", "opendockit._windows")
_SKIPPED_TOKENS = frozenset({tokenize.COMMENT, tokenize.NL, tokenize.ENCODING, tokenize.ENDMARKER})


def _tokens(source: str) -> str:
    """The source as its tokens, comments and blank lines left out, white space inside a line ignored."""
    kept = []
    for token in tokenize.generate_tokens(io.StringIO(textwrap.dedent(source)).readline):
        if token.type in _SKIPPED_TOKENS:
            continue
        kept.append(f"{tokenize.tok_name[token.type]}:{token.string if token.type != tokenize.INDENT else ''}")
    return "\n".join(kept)


def _code_of(value: object) -> object:
    """The function holding the code of a value found in a module or a class: a property's getter, the function of a
    static or class method; None for anything without Python code."""
    if isinstance(value, property):  # asked by type: a library object may answer any attribute (pypdfium2's version)
        value = value.fget
    elif isinstance(value, (staticmethod, classmethod)):
        value = value.__func__
    return value if isinstance(value, types.FunctionType) else None


def patched() -> dict[str, str]:
    """`module:qualified name` of each value of a library module that holds OpenDocKit's code, with its file and line."""
    import opendockit

    root = os.path.dirname(os.path.abspath(opendockit.__file__))
    for module in pkgutil.walk_packages(opendockit.__path__, "opendockit."):
        if not module.name.startswith(_LEFT_OUT):
            importlib.import_module(module.name)

    def ours(value: object) -> str | None:
        function = _code_of(value)
        if function is None:
            return None
        path = os.path.abspath(function.__code__.co_filename)
        if not path.startswith(root + os.sep):
            return None
        return f"{os.path.relpath(path, os.path.dirname(root)).replace(os.sep, '/')}:{function.__code__.co_firstlineno}"

    found = {}
    for name, module in sorted(sys.modules.items()):
        if not isinstance(module, types.ModuleType) or name.split(".")[0] not in LIBRARIES:
            continue
        for key, value in list(vars(module).items()):
            place = ours(value)
            if place:
                found[f"{name}:{key}"] = place
            if isinstance(value, type) and value.__module__ == name:
                for member, member_value in list(vars(value).items()):
                    place = ours(member_value)
                    if place:
                        found[f"{name}:{value.__qualname__}.{member}"] = place
    return found


def _callers(module: types.ModuleType, name: str) -> list[str]:
    """The source of every function of the module that reads the name, in the order of the file."""
    try:
        source = inspect.getsource(module)
    except (OSError, TypeError):
        return ["<no source>"]
    tree = ast.parse(source)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                isinstance(inner, ast.Name) and inner.id == name for inner in ast.walk(node)):
            found.append((node.lineno, ast.get_source_segment(source, node) or ""))
    return [segment for _, segment in sorted(found)]


def fingerprint(key: str) -> str:
    """The fingerprint of the library's own code under `module:qualified name` (see the module's docstring)."""
    module_name, _, qualified = key.partition(":")
    module = importlib.import_module(module_name)
    owner: object = module
    *path, attribute = qualified.split(".")
    for part in path:
        owner = getattr(owner, part)
    try:
        value = inspect.getattr_static(owner, attribute)
    except AttributeError:
        parts = ["<absent>"]
    else:
        function = _code_of(value)
        if function is not None:
            try:
                parts = [_tokens(inspect.getsource(function))]
            except (OSError, TypeError):
                parts = [f"<no source> {function.__module__}.{function.__qualname__}"]
        elif value is None:
            parts = ["<None>"]
        else:
            parts = [f"<{type(value).__name__}> {getattr(value, '__module__', '')}.{getattr(value, '__qualname__', '')}"]
        if isinstance(owner, type):
            parts.append(f"<defined in> {next(cls.__qualname__ for cls in owner.__mro__ if attribute in vars(cls))}")
    if not path:
        parts.extend(_tokens(caller) for caller in _callers(module, attribute))
    return hashlib.sha256("\n\x00\n".join(parts).encode()).hexdigest()[:16]


if __name__ == "__main__":
    if sys.argv[1] == "patched":
        print(json.dumps(patched()))
    else:
        print(json.dumps({key: fingerprint(key) for key in sys.argv[2:]}))
