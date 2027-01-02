#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Box makes a copy for every YAML alias, so a few hundred bytes could take all memory"""

import io
from typing import Any

import pytest

from box import Box, BoxError, BoxList, box_from_file, box_from_string
from box.converters import pyyaml_available, ruamel_available
from test.common import needs_recursion_error


@pytest.fixture(params=["rt", "safe", "pyyaml"])
def options(request, monkeypatch):
    """The options for each loader"""
    if not (pyyaml_available if request.param == "pyyaml" else ruamel_available):
        pytest.skip("not installed")
    monkeypatch.setattr("box.converters.ruamel_available", request.param != "pyyaml")
    return {"ruamel_typ": request.param} if request.param != "pyyaml" else {}


def ladder(levels, width=10):
    lines = [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * width)}]" for i in range(1, levels)]
    return "\n".join([f"a0: &a0 [{', '.join('x' * width)}]", *lines])


def needed(load, text, options):
    """The lowest limit with which a document loads"""
    limit = 0
    while True:
        try:
            load(text, max_alias_items=limit, **options)
        except BoxError as error:
            assert "max_alias_items" in str(error)
            limit += 1
        else:
            return limit


def stream(value) -> Any:
    """Not part of the type hints, but the parsers take it"""
    return value


def test_nested_aliases(options, tmp_path):
    text, path = ladder(40), tmp_path / "bomb.yaml"
    path.write_text(text)
    for load in (
        lambda: Box.from_yaml(text, **options),
        lambda: Box.from_yaml(text.encode(), **options),
        lambda: Box.from_yaml(yaml_string=stream(io.StringIO(text)), **options),
        lambda: Box.from_yaml(yaml_string=stream(io.BytesIO(text.encode())), **options),
        lambda: Box.from_yaml(filename=path, **options),
        lambda: BoxList.from_yaml("- " + text.replace("\n", "\n  "), **options),
        lambda: box_from_file(path, **options),
        lambda: box_from_string(text, "yaml", **options),
        lambda: Box.from_yaml("{? " + ladder(40).replace("\n", ", ").join("{}") + ": 1}", **options),
    ):
        with pytest.raises(BoxError, match="aliases in the YAML document add more than 1000000 items"):
            load()


@pytest.mark.parametrize(
    "text, items",
    [
        ("[&a [1, 2], [3], '*']", 0),
        ("[&a 1, *a, *a]", 0),
        ("[&a [1, 2], *a]", 2),
        ("[&a [1, 2], *a, *a, x: *a]", 6),
        ("[&a {x: [1, 2], y: 3}, *a]", 4),
        ("[&a [1, 2], &b [*a, *a], *b]", 4 + 6),
        ("[&a {x: [1, 2]}, {<<: *a, y: 1}]", 3),
        ("[&a {x: 1}, &b {<<: *a, y: 1}, {<<: *b}]", 1 + 2),
        ("[&a {x: 1}, {<<: [*a, {y: 1}]}]", 1),
        ("[{<<: {x: 1, y: 2}}, '*']", 0),
        ("[&a {x: 1}, &s [*a, *a], {<<: *s}]", 2 + 2),
        ("[&a {x: 1}, !!omap [y: *a, z: *a]]", 1 + 1),
        ("[&a !!omap [y: 1, z: 2], *a]", 2 + 2),
    ],
)
def test_what_is_counted(options, text, items):
    assert needed(BoxList.from_yaml, text, options) == items


def test_a_higher_limit_and_none(options, tmp_path):
    text, path = ladder(3, width=3), tmp_path / "file.yml"
    path.write_text(text)
    added = 3 * 3 + 3 * 12
    for limit in (added, added + 1, None):
        for loaded in (
            Box.from_yaml(text, max_alias_items=limit, **options),
            box_from_file(path, max_alias_items=limit, **options),
        ):
            assert loaded["a2"][2][2] == ["x"] * 3  # type: ignore[call-overload]
    assert box_from_string(text, "yaml", max_alias_items=added, **options) == Box.from_yaml(text)
    with pytest.raises(BoxError):
        box_from_string(text, "yaml", max_alias_items=added - 1, **options)


def test_merge_keys_that_grow(options):
    """PyYAML and the "safe" loader copy the keys of a merged mapping every time, which doubles them in every line"""
    lines = ["a0: &a0 {x: 1}"] + [f"a{i}: &a{i} {{<<: [*a{i - 1}, *a{i - 1}], k: {i}}}" for i in range(1, 60)]
    if options.get("ruamel_typ") == "rt":
        assert Box.from_yaml("\n".join(lines), **options).a59 == {"x": 1, "k": 59}
    else:
        with pytest.raises(BoxError, match="max_alias_items"):
            Box.from_yaml("\n".join(lines), **options)


def test_merged_mappings_in_themselves(options):
    """The one that merges it holds whole copies of it, which triples the items in every level: 300 bytes took 3 GB"""
    for merge in ("{<<: &a%d {x: %s, y: *a%d}}", "{<<: [&a%d {x: %s, y: *a%d}]}"):
        text = "1"
        for level in range(8):
            text = merge % (level, text, level)
        with pytest.raises(BoxError, match="max_alias_items"):
            Box.from_yaml(text, max_alias_items=5_000, **options)
    assert Box.from_yaml("a: &a {x: 1}\nb: {<<: *a, y: 2}", **options).b == {"x": 1, "y": 2}


@pytest.mark.parametrize("line", ["!!omap [<<: [*a{0}, *a{0}]]", "{{x: !!pairs [<<: [*a{0}, *a{0}]]}}"])
def test_merge_key_in_a_list_of_pairs(options, line):
    """The default loader merges nothing there and builds all of it, 600 bytes took 1.5 GB"""
    text = "a0: &a0 {x: 1}\n" + "".join(f"a{i}: &a{i} {line.format(i - 1)}\n" for i in range(1, 30))
    with pytest.raises(BoxError, match="max_alias_items"):
        Box.from_yaml(text, **options)
    with pytest.raises(BoxError, match="max_alias_items"):
        Box.from_yaml(f"a: &a !!omap [{', '.join(f'k{i}: *a' for i in range(20))}]", **options)


@needs_recursion_error
def test_loops(options):
    """They are copied until the recursion limit is reached"""
    assert BoxList.from_yaml("&x [1, *x]", max_alias_items=0, **options)[0] == 1
    with pytest.raises(RecursionError):
        BoxList.from_yaml("&x [[*x]]", **options)
    with pytest.raises(BoxError, match="max_alias_items"):
        BoxList.from_yaml(f"- &a [{', '.join('1' * 2000)}]\n- &x [*a, [*x]]", **options)
    with pytest.raises(BoxError, match="max_alias_items"):
        Box.from_yaml(
            f"x: &x {{a: {{<<: *x}}, b: [{', '.join('1' * 1000)}]}}\ny: [{', '.join(['{<<: *x}'] * 2000)}]", **options
        )


@pytest.mark.parametrize("text", ["[{<<: [1, 2]}, '*']", "[&a [1], {<<: [*a]}]", "[&a 1, {<<: *a}]"])
def test_merging_something_else_is_still_an_error(options, text):
    with pytest.raises(Exception, match="expected a mapping"):
        BoxList.from_yaml(text, **options)


@pytest.mark.parametrize("text", ["[!!omap {x: 1}, '*']", "[!!omap [a, b: 1], '*']", "[!!pairs [[1, 2]], '*']"])
def test_wrong_list_of_pairs_is_still_an_error_of_the_parser(options, text):
    with pytest.raises(Exception, match="expected a (sequence|mapping of length 1), but found"):
        BoxList.from_yaml(text, **options)


@pytest.mark.parametrize("entry", ["{x: [1], y: [1]}", "[[1], [1]]", "[[1]]"])
def test_wrong_entries_in_a_list_of_pairs_are_not_looked_into(options, entry):
    """A list of all that is in them, for every alias to a long one, took 500 MB for 100 kilobytes"""
    with pytest.raises(Exception, match="expected a (single mapping item|mapping of length 1), but found"):
        BoxList.from_yaml(f"[&a {entry}, !!omap [*a, *a]]", max_alias_items=0, **options)


def test_documents_without_items(options):
    assert Box.from_yaml("# *", max_alias_items=0, **options) == {}
    with pytest.raises(BoxError, match="not returned as a dictionary"):
        Box.from_yaml("'*'", max_alias_items=0, **options)
