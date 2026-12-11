"""The plugin folders moved under `plugins/`; the old folders at the top stay until the catalogs point at the new ones.

The Hermes plugin catalog installs `hermes-plugin/` at a pinned commit and links its page from `main`, so that folder
cannot go before the catalog entry is moved. Until then both copies are on `main`, and a change made in one only would
ship differently depending on which path a user came from. This test fails when they differ in anything but the path
itself, and is deleted together with the old folders.
"""

from pathlib import Path

import pytest


ROOT = Path(__file__).parent.parent
MOVED = ["hermes-plugin", "claude-plugin", "dify-plugin"]


def _files(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts}


@pytest.mark.parametrize("name", MOVED)
def test_old_folder_is_the_new_one_but_for_its_path(name):
    old, new = ROOT / name, ROOT / "plugins" / name
    if not old.is_dir():
        pytest.skip(f"{name}/ is gone: delete this test")
    old_files, new_files = _files(old), _files(new)

    assert sorted(old_files) == sorted(new_files)
    for path, content in new_files.items():
        # The new copy names its own place: `tree/main/plugins/<name>`, `#plugins/<name>`, and links one folder deeper.
        written_back = content.replace(f"plugins/{name}".encode(), name.encode()).replace(b"](../../", b"](../")
        assert written_back == old_files[path], f"{name}/{path} differs from plugins/{name}/{path}"
