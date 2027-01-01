#!/usr/bin/env python
# -*- coding: utf-8 -*-
import sys

import pytest

from box import Box, BoxList, DDBox
from box.exceptions import BoxTypeError
from box.recursion import limit_recursion


@pytest.fixture(params=["ruamel", "pyyaml"])
def yaml_library(request, monkeypatch):
    if request.param == "ruamel":
        pytest.importorskip("ruamel.yaml")
    else:
        pytest.importorskip("yaml", exc_type=ImportError)
        monkeypatch.setattr("box.converters.ruamel_available", False)


def test_aliases_to_their_own_container_load(yaml_library):
    box_list = BoxList.from_yaml("&x [1, *x]")
    assert box_list[0] == 1 and box_list[1] is box_list
    box = Box.from_yaml("&x\n# comment\na: 1\nb: *x\n")
    assert box.a == 1 and box.b.a == 1


@pytest.mark.parametrize("text", ["&x [&y [*x, *y]]", "&x [{a: *x}]", "&x [{b: {c: *x}}]"])
def test_longer_loops_raise_instead_of_crashing(yaml_library, text):
    with pytest.raises(RecursionError):
        BoxList.from_yaml(text)


def test_a_list_in_itself_in_a_frozen_box_raises():
    loop: list = [1]
    loop.append(loop)
    with pytest.raises(RecursionError):
        Box(a=loop, frozen_box=True)


def test_repeated_aliases_are_not_loops(yaml_library):
    assert Box.from_yaml("a: &x {n: [1]}\nb: *x\nc: [*x, *x]\n") == {
        "a": {"n": [1]},
        "b": {"n": [1]},
        "c": [{"n": [1]}, {"n": [1]}],
    }


def test_hash_of_a_list_in_itself(yaml_library):
    with pytest.raises(BoxTypeError, match="contains itself"):
        hash(BoxList.from_yaml("&x [1, *x]", frozen_box=True))


@pytest.mark.skipif(sys.implementation.name == "pypy", reason="PyPy's own limit depends on the stack")
def test_very_long_dotted_keys_raise_instead_of_crashing():
    with pytest.raises(RecursionError):
        DDBox({".".join("a" * 20000): 1})


def test_limit_recursion():
    def function():
        """Python functions already count"""

    assert limit_recursion(function) is function
    if sys.implementation.name != "pypy":
        assert limit_recursion(len) is not len and limit_recursion(len)("ab") == 2
