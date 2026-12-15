"""What the Langflow extension needs of the package, checked without Langflow: in the suite of every install and before a
release, where `tests/test_langflow.py`, which needs Langflow, is skipped."""

import ast
import json
from pathlib import Path
import tomllib

from opendockit.integrations import langflow as extension


ROOT = Path(__file__).resolve().parent.parent
EXTENSION = Path(extension.__file__).parent
BUNDLE = EXTENSION / "components" / "opendockit"


def _project() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_the_manifest_version_is_the_package_version():
    """Langflow shows the manifest's version; it is the release that installs it."""
    manifest = json.loads((EXTENSION / "extension.json").read_text(encoding="utf-8"))

    assert manifest["version"] == _project()["project"]["version"]


def test_langflow_is_pointed_at_the_package_of_the_manifest():
    """An editable install is found through the entry point; a wheel through `extension.json` among its files."""
    entry_points = _project()["project"]["entry-points"]["langflow.extensions"]
    manifest = json.loads((EXTENSION / "extension.json").read_text(encoding="utf-8"))

    assert entry_points == {"opendockit": "opendockit.integrations.langflow"}
    assert [bundle["path"] for bundle in manifest["bundles"]] == ["components/opendockit"]


def test_the_wheel_ships_the_manifest():
    """Hatch packs every file of the package; nothing in the build settings may leave `extension.json` out."""
    wheel = _project()["tool"]["hatch"]["build"]["targets"]["wheel"]

    assert wheel["packages"] == ["src/opendockit"]
    assert not wheel.get("exclude") and not wheel.get("only-include")


def test_the_bundle_folder_holds_one_module_with_one_component():
    """Langflow imports every `.py` file of the bundle folder but `__init__.py`, and registers the classes defined in it."""
    modules = sorted(path.name for path in BUNDLE.glob("*.py") if path.name != "__init__.py")
    tree = ast.parse((BUNDLE / "opendockit_document.py").read_text(encoding="utf-8"))

    assert modules == ["opendockit_document.py"]
    assert [node.name for node in tree.body if isinstance(node, ast.ClassDef) and node.name.endswith("Component")] == [
        "OpenDocKitComponent"]


def test_what_a_saved_flow_imports_from_the_package_stays_importable():
    """A saved flow keeps the component's source and runs it again after an upgrade: each name it imports from the package
    is a promise. Rename one and the flows saved with this source fail; keep it, or keep an alias."""
    import importlib

    tree = ast.parse((BUNDLE / "opendockit_document.py").read_text(encoding="utf-8"))
    imported = sorted((node.module, alias.name) for node in tree.body if isinstance(node, ast.ImportFrom)
                      and node.module.startswith("opendockit") for alias in node.names)

    assert imported == [
        ("opendockit.converter", "convert"), ("opendockit.converter", "read_limited"),
        ("opendockit.detect", "SUPPORTED_EXTENSIONS"), ("opendockit.exceptions", "ConversionError"),
        ("opendockit.integrations._documents", "pieces"), ("opendockit.integrations._documents", "text_options"),
        ("opendockit.isolated", "IsolatedConverter"), ("opendockit.models", "ConversionResult"),
        ("opendockit.models", "ConvertOptions")]
    for module, name in imported:
        assert hasattr(importlib.import_module(module), name), (module, name)
