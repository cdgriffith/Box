#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Data from outside: small input that took minutes, and keys that change how a Box behaves"""

import sys
from collections import OrderedDict
from typing import Any

import pytest

from box import Box, BoxError, BoxList, ConfigBox, box_from_string
from box.converters import ruamel_available
from box.recursion import limit_recursion

needs_ruamel = pytest.mark.skipif(not ruamel_available, reason="ruamel.yaml not installed")


def test_attribute_of_a_very_long_name():
    """Normalizing 80,000 combining characters takes 6 seconds in Python 3.11.9, 3.12.3, 3.13.0 and 3.14.0"""
    long, short = "ﬁ" * 256, "ﬁ" * 5
    bx = Box({long: 1, short: 2, "a" + "\u0301" * 100_000 + "\u0316" * 100_000: 3})
    assert getattr(bx, long) == 1 and not hasattr(bx, "fi" * 256)
    assert getattr(bx, short) == getattr(bx, "fi" * 5) == 2


@needs_ruamel
def test_mappings_that_merge_each_other_more_than_once():
    """Every line took twice as long as the one before"""
    lines = ["a0: &a0 {x: {y: 1}}"] + [f"a{i}: &a{i} {{<<: [*a{i - 1}, *a{i - 1}], k: {i}}}" for i in range(1, 100)]
    bx = Box.from_yaml("\n".join(lines))
    assert bx.a99 == {"k": 99, "x": {"y": 1}} and bx.a99.x is not bx.a98.x


@needs_ruamel
def test_first_merged_mapping_wins_when_it_was_incomplete():
    text = "- - &a\n    x: 1\n- &b\n  x: 2\n  y: 2\n- <<: [*a, *b]\n"
    assert BoxList.from_yaml(text)[2] == BoxList.from_yaml(text, ruamel_typ="safe")[2] == {"x": 1, "y": 2}


@needs_ruamel
def test_long_comment_below_a_dash():
    """Took the square of its length"""
    text = "- # first\n" + "  # more\n" * 30_000 + "  a: 1\n"
    box_list = BoxList.from_yaml(text)
    assert box_list.get_comment(0) == {"eol": "first"}
    assert box_list[0].get_comment("a") == {"before": "\n".join(["more"] * 30_000)}


@needs_ruamel
def test_comments_below_a_long_key_with_camel_killer_box():
    """The key was converted again for every comment"""
    key = "K" + "aB" * 50_000
    text = f"? {key}\n:\n" + "".join(f"  k{i}:\n    a: 1  # note {i}\n" for i in range(3000))
    bx = Box.from_yaml(text, camel_killer_box=True)
    assert next(iter(bx.values())).k2999.get_comment("a") == {"eol": "note 2999"}


def test_attribute_of_the_keys_left_after_deleting():
    names = [f"a{'!' * i}" for i in range(1, 9)]
    for deleted in (names[::-1], names, names[4:] + names[:4], names[::2] + names[1::2]):
        bx = Box({name: name for name in names})
        for name in deleted:
            del bx[name]
            assert getattr(bx, "a", None) == (list(bx)[-1] if bx else None)


def frozen_box(data):
    return Box({"o": {"a": 1}, **data}, box_dots=True, frozen_box=True)


def union(data):
    return Box({"o": OrderedDict(a=1)}, box_dots=True, box_intact_types=(OrderedDict,)) | data


def addition(data):
    return Box({"o": OrderedDict(a=1)}, box_dots=True, box_intact_types=(OrderedDict,)) + data


@pytest.mark.parametrize("make", [frozen_box, union, addition])
def test_many_paths_below_the_same_list_item(make):
    """The list, and everything in the item so far, was copied again for every path"""
    paths = {f"l[1][0].x{i}": i for i in range(4000)}
    result = make({"l": [1, [{"y": 1}]], **paths, **{f"o.{i}": i for i in range(4000)}})
    assert result["l[1][0]"] == {"y": 1, **{f"x{i}": i for i in range(4000)}}
    assert result["l[1][0]"]._box_config["box_namespace"] == ("l",)
    assert len(result.o) == 4001 and "__own" not in result._box_config


@pytest.mark.parametrize("frozen", [False, True])
def test_paths_through_a_list_leave_the_operand_alone(frozen):
    options: dict[str, Any] = {"box_dots": True, "default_box": True, "frozen_box": frozen}
    data = {"l": [{"a": {"b": 1}}, [{"c": 1}]], "n": {"m": [{"d": 1}]}}
    paths = {"l[0].a.b": 2, "l[0].a.z": 3, "l[1][0].c": 2, "l[1][0].z": 3, "l[3]": 4, "n.m[0].d": 2, "n.m[0].z": 3}
    operand = Box(data, **options)
    for result in (operand | paths, operand + paths):
        assert result == Box({**data, **paths}, **options)
        assert operand == Box(data, **options)


@pytest.mark.parametrize("value", [True, 1, "yes"])
def test_data_cannot_unfreeze_a_box(value):
    bx = Box({"a": 1, "b": {"c": 1}}, frozen_box=True)
    with pytest.raises(BoxError, match="frozen"):
        bx.merge_update(**{"_force_unfrozen": value, "a": 2, "b": {"c": 2}})
    assert bx == {"a": 1, "b": {"c": 1}}
    other = Box()
    other.merge_update(_force_unfrozen=value)
    assert other == {"_force_unfrozen": value}


@pytest.mark.skipif(sys.implementation.name == "pypy", reason="PyPy's own limit depends on the stack")
def test_compiled_functions_are_limited_to_the_depth_of_python_functions():
    """Compiled wheels for 3.12 and 3.13 needed more than 2 MB of stack for data that is 750 levels deep"""
    depth = 0

    class NotAFunction:
        def __call__(self):
            nonlocal depth
            depth += 1
            return counted()

    counted = limit_recursion(NotAFunction())
    with pytest.raises(RecursionError):
        counted()
    assert depth <= sys.getrecursionlimit() / 3


@pytest.mark.skipif(sys.implementation.name == "pypy", reason="PyPy's own limit depends on the stack")
@pytest.mark.parametrize("box_class", [Box, ConfigBox])
def test_writing_below_thousands_of_missing_keys(box_class):
    """Ended the process when compiled"""
    bx = node = box_class(default_box=True, box_namespace=False)
    for _ in range(50_000):
        node = node["a"]
    with pytest.raises(RecursionError):
        node["x"] = 1
    assert bx == {}


@pytest.mark.parametrize("library", ["ruamel", "pyyaml"])
@pytest.mark.parametrize("text", ["a: !!bool x", "a: !!int ''", "a: !!float ''", "a: !!int x"])
def test_yaml_values_that_do_not_fit_their_tag(monkeypatch, library, text):
    """They raised KeyError, IndexError or AttributeError"""
    pytest.importorskip("ruamel.yaml" if library == "ruamel" else "yaml", exc_type=ImportError)
    monkeypatch.setattr("box.converters.ruamel_available", library == "ruamel")
    with pytest.raises(ValueError):
        Box.from_yaml(text)
    with pytest.raises(BoxError, match="File is not YAML as expected"):
        box_from_string(text, "yaml")
