# -*- coding: utf-8 -*-
"""The pull request scanner in .claude/skills/maintainer-check, fed with made-up GitHub answers."""

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / ".claude/skills/maintainer-check/scripts/maintainer_check.py"

pytestmark = pytest.mark.skipif(not SCRIPT.exists(), reason="the skill is not part of the source distribution")


@pytest.fixture
def scan(monkeypatch):
    spec = importlib.util.spec_from_file_location("maintainer_check", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def run(name="box/box.py", patch="@@ -1 +1 @@\n+x = 1", changed_files=1, heads=("a", "a"), title="Fix", argv=None):
        shas = iter(heads)

        def run_gh(args, allow_fail=False):
            if "/files?" in args[1]:
                return [{"filename": name, "status": "modified", "additions": 1, "deletions": 0, "patch": patch}]
            if "/commits?" in args[1] or args[1].startswith("users/"):
                return []
            return {
                "title": title,
                "user": {"login": "someone"},
                "head": {"sha": next(shas)},
                "base": {"ref": "develop"},
                "html_url": "",
                "changed_files": changed_files,
            }

        monkeypatch.setattr(module, "run_gh", run_gh)
        if argv:
            return module.main(argv)
        return {finding["reason"] for finding in module.scan_pull_request("cdgriffith/box", 1, [])["findings"]}

    return run


@pytest.mark.parametrize("before", ["", "++", "\x0c", "# comment\r", "x = '\u2028'; "])
def test_added_code_is_scanned(scan, before):
    assert "dynamic code execution" in scan(patch=f"@@ -1 +1 @@\n+{before}exec(payload)")


@pytest.mark.parametrize("char", ["\x0c", "\r", "\x85", "\u2028", "\u202e"])
def test_characters_that_hide_code_are_reported(scan, char):
    assert any(f"U+{ord(char):04X}" in reason for reason in scan(patch=f"@@ -1 +1 @@\n+# a{char}b"))


def test_windows_line_ends_and_tabs_are_fine(scan):
    assert scan(patch="@@ -1,2 +1,2 @@\r\n+x = 1\r\n+\ty = 2\r") == set()


def test_incomplete_scans_say_so(scan):
    assert any("too long" in reason for reason in scan(patch="@@ -1 +1 @@\n" + "+x = 1\n" * 40_000))
    assert any("1 of 3001" in reason for reason in scan(changed_files=3001))


@pytest.mark.parametrize(
    "name", ["CLAUDE.md", "Claude.md", ".Claude/settings.json", "CLAUDE.local.md", ".mypy.ini", "pytest.toml", "a.pth"]
)
def test_files_that_run_code_or_steer_agents(scan, name):
    assert len(scan(name=name)) == 1


def test_a_push_during_the_scan_stops_it(scan):
    with pytest.raises(SystemExit, match="scan again"):
        scan(heads=("a", "b"))


def test_output_shows_invisible_characters(scan, capsys):
    title = "Fix \U000e0041\u200b\u00e9"
    scan(title=title, argv=["scan-pr", "--repo", "cdgriffith/box", "--pr", "1"])
    out = capsys.readouterr().out
    assert "\\udb40\\udc41\\u200b\u00e9" in out
    assert json.loads(out)["title"] == title
