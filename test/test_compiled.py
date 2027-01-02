#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""The compiled and the pure Python version must give the same results"""

import sys
from collections import OrderedDict
from types import FunctionType

import pytest

from box import Box, BoxList, ConfigBox, box_from_file, box_from_string
from box.exceptions import BoxValueError


class Text(str):
    """Such as the LiteralScalarString ruamel.yaml reads a block scalar as"""


# These only failed when Box was compiled with Cython, which enforced the annotations at run time


def test_text_in_other_string_types():
    assert Box.from_json(b'{"a": 1}') == Box.from_json(Text('{"a": 1}')) == {"a": 1}
    assert BoxList.from_json(b"[1]") == BoxList.from_json(Text("[1]")) == [1]
    assert Box.from_yaml(b"a: 1") == Box.from_yaml(Text("a: 1")) == {"a": 1}
    assert Box.from_toml(Text("a = 1")) == {"a": 1}
    assert Box.from_msgpack(bytearray(b"\x81\xa1a\x01")) == {"a": 1}  # ty: ignore[invalid-argument-type]
    assert BoxList.from_csv(Text("a\n1")) == [{"a": "1"}]
    assert box_from_string(Text('{"a": 1}'), string_type=Text("json")) == {"a": 1}


def test_json_in_a_yaml_block():
    outer = Box.from_yaml('payload: |\n  {"a": 1}\n')
    assert Box.from_json(outer.payload) == {"a": 1}


def test_options_in_other_types(tmp_path):
    path = tmp_path / "a.txt"
    Box(a=1).to_json(path, encoding=Text("utf-8"), errors=None)  # ty: ignore[invalid-argument-type]
    assert box_from_file(path, file_type=Text("json"), encoding=None, errors=None) == {"a": 1}  # ty: ignore[invalid-argument-type]
    assert Box(a=[1]).to_yaml(ruamel_attrs=OrderedDict(explicit_start=True)) == "---\na:\n- 1\n"
    assert ConfigBox(a="1 2").list("a", spliter=None) == ["1", "2"]  # ty: ignore[invalid-argument-type]


def test_yaml_flow_style_none():
    """None lets the YAML library choose, it is not the same as False"""
    assert Box(a={"b": 1}).to_yaml(default_flow_style=None) == "a: {b: 1}\n"


def test_comment_text_and_position():
    bx = Box(a=1)
    bx.set_comment("a", Text("note"), Text("before"))
    assert bx.get_comment("a") == {"before": "note"}
    with pytest.raises(BoxValueError, match="position must be one of"):
        bx.set_comment("a", "note", 3)  # ty: ignore[invalid-argument-type]


# A compiled function does not count towards the recursion limit, so these ended the process


def self_containing_dict():
    data: dict = {"a": {}}
    data["a"]["b"] = data
    return data


def self_containing_box():
    bx = Box(rows=[], box_intact_types=(Box,))  # any other Box is copied when it is added
    bx.rows.append(bx)
    return bx


def nested(depth):
    data: dict = {}
    for _ in range(depth):
        data = {"a": data}
    return data


@pytest.mark.skipif(
    sys.implementation.name == "pypy" and not isinstance(Box.to_dict, FunctionType),
    reason="PyPy itself crashes on a RecursionError in compiled code",
)
@pytest.mark.parametrize(
    "call",
    [
        lambda: Box(self_containing_dict()),
        lambda: BoxList([self_containing_dict()]),
        lambda: Box(self_containing_dict(), frozen_box=True),
        lambda: Box(nested(20000)),
        lambda: repr(self_containing_box()),
        lambda: self_containing_box().to_json(),
        lambda: self_containing_box().rows.to_list(),
        lambda: Box(self_containing_box()),
        lambda: Box(self_containing_box(), frozen_box=True),
        lambda: Box() | self_containing_box(),
        lambda: BoxList(self_containing_box().rows),
        lambda: BoxList(box_dots=True, default_box=True).__setitem__("[0]" * 20000, 1),
        lambda: box_from_string("&a {b: [*a]}", string_type="yaml"),
    ],
)
def test_recursion_limit(call):
    with pytest.raises(RecursionError):
        call()


@pytest.mark.skipif(sys.implementation.name == "pypy", reason="PyPy limits the stack, not the number of calls")
def test_lists_in_dicts_count_as_levels_too():
    """They take as much of the stack, which Windows has little of"""
    data: dict = {}
    for _ in range(300):
        data = {"a": [data]}
    with pytest.raises(RecursionError):
        Box(data)
