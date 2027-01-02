#!/usr/bin/env python
# -*- coding: utf-8 -*-
import pytest

from box import Box
from box.converters import ruamel_available

pytestmark = pytest.mark.skipif(not ruamel_available, reason="ruamel.yaml not installed")


@pytest.mark.parametrize("ruamel_typ", ["rt", "safe"])
@pytest.mark.parametrize("flow_style", [False, True, None])
@pytest.mark.parametrize(
    "text",
    [
        "a" * 117 + " bbbb",
        "a" * 115 + "  b c",
        "\n" + "a" * 112 + " \\- b c",
        "\n" + "a" * 112 + "\n  b c",
        "a" * 116 + " --- b",
        "a" * 116 + " ... 'b'",
        "next\x85line",
        "line\u2028separator",
        "\u2029--- ",
        "? admin",
        ": value",
    ],
)
def test_text_is_loaded_as_it_was(text, flow_style, ruamel_typ):
    """ruamel.yaml writes these in a way that is loaded as other text or not at all"""
    data = {text: 1, "value": text, "list": [text]}
    for width in (120, 10):
        written = Box(data).to_yaml(default_flow_style=flow_style, ruamel_typ=ruamel_typ, width=width)
        assert Box.from_yaml(written) == data


@pytest.mark.parametrize("text", ["é: " * 60, "naïve " * 30 + "end", "x\n" + "日本 " * 50 + "y"])
def test_escaped_text(text):
    for width in (120, 20):
        written = Box(text=text).to_yaml(ruamel_attrs={"allow_unicode": False}, width=width)
        assert written.isascii() and Box.from_yaml(written) == {"text": text}


def test_comments_and_long_text():
    bx = Box({"a" * 117 + " bbbb": "a" * 115 + "  b c"})
    bx.set_comment("a" * 117 + " bbbb", "note")
    assert Box.from_yaml(bx.to_yaml()) == bx and "# note" in bx.to_yaml()


def test_ordinary_text_is_still_wrapped():
    text = "word " * 60 + "end"
    assert max(map(len, Box(a=text, b=f"'{text}'").to_yaml().splitlines())) <= 125


def test_line_breaks_are_not_folded_by_older_versions(monkeypatch):
    """Up to 0.18.10 ruamel.yaml added a space where it folded a line behind a line break"""
    text = " longer text \n\n# b" * 10
    monkeypatch.setattr("box.converters.version_info", (0, 18, 10))
    written = Box(a=text).to_yaml()
    assert len(written.splitlines()) == 1 and Box.from_yaml(written).a == text


@pytest.mark.parametrize("flow_style", [False, True, None])
@pytest.mark.parametrize(
    "lines",
    [
        ["Usage:", "", "  * " + "word " * 40, "  * short", "", "End."],
        ["{", '  "text": "' + "word " * 40 + '"', "}"],
        ["Targets:", "\tmake all", "\tmake test", "and more"],
        ["\tstarts with a tab", "goes on", "here"],
        ["one", "two", "three " + "word " * 40],
    ],
)
def test_folded_blocks(lines, flow_style):
    """Lines that start with a space or tab can't be folded, and ruamel.yaml marks the folds in the text with "\\a\""""
    block = "".join(f"  {line}\n" if line else "\n" for line in lines)
    for start in ("a: >\n", "a: >-\n", "? >\n", "? >-\n"):
        bx = Box.from_yaml(start + block)
        for width in (120, 20):
            written = bx.to_yaml(default_flow_style=flow_style, width=width)
            assert "\\a" not in written and Box.from_yaml(written) == bx


def test_folds_are_kept():
    text = "a: >\n  one\n  two\n\n    more\n    lines\n\n  three\n"
    assert Box.from_yaml(text).to_yaml() == text
