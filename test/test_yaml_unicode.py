#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""to_yaml writes accents and other scripts as they are, with PyYAML too"""

from typing import Any

import pytest

from box import Box, BoxList
from box.converters import pyyaml_available

if not pyyaml_available:
    pytest.skip("PyYAML is not installed", allow_module_level=True)

import yaml


@pytest.fixture(autouse=True)
def use_pyyaml(monkeypatch):
    monkeypatch.setattr("box.converters.ruamel_available", False)


def test_text_is_readable():
    assert Box(name="é 你好 😀").to_yaml() == "name: é 你好 😀\n"
    assert BoxList(["é"]).to_yaml() == "- é\n"
    assert Box({"é": 1}).to_yaml(Dumper=yaml.SafeDumper) == "é: 1\n"


@pytest.mark.parametrize("encoding", ["utf-8", "UTF8", "utf-8-sig", "utf-16", "utf-32", "latin-1", "ascii"])
def test_files(tmp_path, encoding):
    path = tmp_path / "out.yaml"
    Box(name="é").to_yaml(filename=path, encoding=encoding)
    assert path.read_text(encoding=encoding) == ("name: é\n" if "utf" in encoding.lower() else 'name: "\\xE9"\n')
    assert Box.from_yaml(filename=path, encoding=encoding) == {"name": "é"}


def test_escaped_on_request():
    assert Box(name="é").to_yaml(allow_unicode=False) == 'name: "\\xE9"\n'
    for encoding in (None, "none"):
        options: dict[str, Any] = {"encoding": encoding}
        assert Box(name="é").to_yaml(**options) == 'name: "\\xE9"\n'


@pytest.mark.parametrize("dumper", [None, yaml.SafeDumper, yaml.Dumper])
@pytest.mark.parametrize("text", ["a\x85b é", "a\u2028b", "\u2029", "a\x85 \\ b", "\ufeff", "\ud800"])
def test_line_breaks_of_unicode_are_kept(text, dumper):
    """PyYAML loads some of these as a space if they are not escaped"""
    for data in ({text: 1, "a": [text]}, {"é": [{"b": [[text + " c" * 9]]}]}):
        for width in (120, 4):
            written = Box(data).to_yaml(width=width, **({"Dumper": dumper} if dumper else {}))
            if width == 120 or not dumper:
                assert Box.from_yaml(written) == data


def test_dumping_to_a_stream(tmp_path):
    with open(tmp_path / "out.yaml", "w+", encoding="utf-8") as stream:
        assert Box(name="é").to_yaml(stream=stream) is None
        stream.seek(0)
        assert stream.read() == "name: é\n"
