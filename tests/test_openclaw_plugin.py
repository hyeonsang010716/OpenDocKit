"""The OpenClaw skill (`plugins/openclaw-plugin/`) describes the command line this package really ships.

The skill is published to ClawHub from this folder: a `SKILL.md` that tells the agent which `opendockit` commands to run
and how OpenClaw installs them. Nothing here runs when the library is used, so nothing fails when it goes stale: an
option the skill names is renamed, or the pinned release moves in one place and not in the other. These tests notice.
"""

import json
from pathlib import Path
import re
import sys
import tomllib

import pytest

import opendockit
from opendockit import cli


ROOT = Path(__file__).parent.parent
FOLDER = ROOT / "plugins" / "openclaw-plugin"
pytestmark = pytest.mark.skipif(not FOLDER.is_dir(), reason="the plugins/openclaw-plugin folder is not in this copy of the project")

_SKILL_NAME = re.compile(r"(?!.*--)[a-z0-9]+(?:-[a-z0-9]+)*")
# OpenClaw's own check of a `uv` install spec before it runs `uv tool install <package>` (src/skills/lifecycle/install.ts)
_SAFE_UV_PACKAGE = re.compile(r"[a-z0-9][a-z0-9._-]*(\[[a-z0-9,._-]+\])?(([><=!~]=?|===?)[a-z0-9.*_-]+)?", re.IGNORECASE)
_PIN = re.compile(r"opendockit==(\d+\.\d+\.\d+)")
_OPTION = re.compile(r"(?<![\w-])--[a-z][a-z-]+")


def _skill() -> Path:
    skills = sorted(path for path in FOLDER.iterdir() if path.is_dir())
    assert [path.name for path in skills] == ["opendockit"]
    return skills[0] / "SKILL.md"


def _header() -> str:
    text = _skill().read_text(encoding="utf-8")
    assert text.startswith("---\n")
    return text[4:text.index("\n---\n", 4)]


def _fields() -> dict[str, str]:
    """The top-level `key: value` lines of the header (the `metadata` block is read by `_openclaw`)."""
    pairs = (line.split(":", 1) for line in _header().splitlines() if line and not line.startswith(" "))
    return {key: value.strip().strip('"') for key, value in pairs}


def _openclaw() -> dict:
    """The `metadata` block, written as OpenClaw's bundled skills write it: JSON with trailing commas."""
    header = _header()
    block = header[header.index("metadata:") + len("metadata:"):]
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", block))["openclaw"]


def _pinned_version() -> str:
    install = _openclaw()["install"]
    assert len(install) == 1, "the skill must install exactly one way"
    match = _PIN.fullmatch(install[0]["package"])
    assert match, "the skill must install one exact release"
    return match.group(1)


class TestHeader:
    def test_satisfies_the_agent_skills_rules(self):
        fields = _fields()

        assert fields["name"] == _skill().parent.name and _SKILL_NAME.fullmatch(fields["name"])
        assert 1 <= len(fields["description"]) <= 1024

    def test_declares_no_license(self):
        """ClawHub publishes every skill under MIT-0 and refuses terms that conflict with it."""
        assert "license" not in _fields()

    def test_version_is_the_release_the_skill_installs(self):
        assert _fields()["version"] == _pinned_version()

    def test_pinned_release_is_not_newer_than_this_checkout(self):
        """A pin ahead of the code would name a release that does not exist yet."""
        def numbers(version: str) -> tuple[int, ...]:
            return tuple(int(part) for part in version.split(".")[:3])

        assert numbers(_pinned_version()) <= numbers(opendockit.__version__)

    @pytest.mark.skipif(not (ROOT / "plugins" / "hermes-plugin").is_dir(), reason="the plugins/hermes-plugin folder is not in this copy")
    def test_release_moves_with_the_hermes_plugin(self):
        """The release notes move the agent plugins in one commit; a pin left behind would teach an older command."""
        manifest = json.loads((ROOT / "plugins" / "hermes-plugin" / "plugin.json").read_text(encoding="utf-8"))

        assert _pinned_version() == manifest["version"]


class TestInstall:
    def test_installs_the_command_the_skill_requires_with_uv(self):
        metadata = _openclaw()
        (spec,) = metadata["install"]
        scripts = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]

        assert spec["kind"] == "uv"
        assert _SAFE_UV_PACKAGE.fullmatch(spec["package"])
        assert spec["bins"] == metadata["requires"]["bins"] == ["opendockit"]
        assert "opendockit" in scripts

    def test_asks_for_no_secret(self):
        """The conversion is offline. A declared variable would be read as a credential the skill needs."""
        assert set(_openclaw()) <= {"emoji", "requires", "install"}
        assert set(_openclaw()["requires"]) == {"bins"}


# The long options of `opendockit --help` in the release the skill installs, which can be older than this checkout: an
# option added since is not there for the user yet. Copy them from `uvx opendockit==<version> --help` when the pin moves.
_RELEASE_OPTIONS = ("0.4.5", {"--help", "--json", "--count", "--describe", "--transcribe", "--provider", "--model",
                              "--output", "--version", "--max-chars", "--max-pages", "--pdf-time-budget", "--no-images",
                              "--no-page-markers", "--no-links", "--no-emphasis", "--headers-footers", "--hidden-sheets",
                              "--no-speaker-notes", "--no-footnotes", "--keep-repeated-page-lines", "--overwrite",
                              "--refine-tables", "--refine-headings", "--refine-pages", "--preserve-empty-cells"})


class TestCommands:
    def test_options_of_the_pinned_release_are_listed(self):
        """Fails when the pin moves, so the options below are read again from the new release."""
        assert _RELEASE_OPTIONS[0] == _pinned_version()

    def test_every_option_the_skill_names_is_in_the_pinned_release(self):
        named = set(_OPTION.findall(_skill().read_text(encoding="utf-8")))

        assert named and named <= _RELEASE_OPTIONS[1], f"not options of the pinned release: {sorted(named - _RELEASE_OPTIONS[1])}"

    def test_options_of_the_pinned_release_are_still_options_of_the_command(self, monkeypatch, capsys):
        """An option removed since the release would leave the skill teaching what the next pin no longer has."""
        monkeypatch.setattr(sys, "argv", ["opendockit", "--help"])
        with pytest.raises(SystemExit):
            cli.main()
        options = set(_OPTION.findall(capsys.readouterr().out))

        assert _RELEASE_OPTIONS[1] <= options
