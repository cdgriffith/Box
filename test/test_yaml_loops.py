#!/usr/bin/env python
# -*- coding: utf-8 -*-
import gc
import sys

import pytest

from box import Box, BoxList, DDBox, StrictBox
from box.exceptions import BoxTypeError
from box.recursion import limit_recursion
from test.common import needs_recursion_error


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


@needs_recursion_error
@pytest.mark.parametrize("text", ["&x [&y [*x, *y]]", "&x [{a: *x}]", "&x [{b: {c: *x}}]"])
def test_longer_loops_raise_instead_of_crashing(yaml_library, text):
    with pytest.raises(RecursionError):
        BoxList.from_yaml(text)


@needs_recursion_error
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


def _looped_list():
    items: list = [1]
    items.append(items)
    return items


def _deep_box(**options):
    bx = node = Box(box_namespace=False, **options)
    for _ in range(20_000):
        node["a"] = {}
        node = node["a"]
    return bx


def _looped_intact_box():
    bx = Box(x=1, box_intact_types=(dict,))
    bx.d = bx
    return bx


@needs_recursion_error
@pytest.mark.parametrize(
    "call",
    [
        lambda: Box({"a": _looped_list()}, box_dots=True).keys(dotted=True),
        lambda: Box({"a": _looped_list()}, box_dots=True).items(dotted=True),
        lambda: Box(a=_looped_list()).merge_update(Box(a=_looped_list()), box_merge_lists="merge"),
        lambda: _deep_box() - _deep_box(),
        lambda: _looped_intact_box() - _looped_intact_box(),
        lambda: _deep_box(box_dots=True).keys(dotted=True),
        lambda: setattr(StrictBox({"a": _looped_list()}, box_dots=True), "a" + "[1]" * 50_000 + "[0]", 2),
        lambda: hash(Box(_looped_intact_box(), frozen_box=True, box_intact_types=(dict,))),
    ],
)
def test_methods_raise_instead_of_crashing(call):
    with pytest.raises(RecursionError):
        call()


@pytest.mark.parametrize("length", [10, 2000])
def test_subclasses_get_long_paths_like_short_ones(length):
    class Plain(Box):
        def __getitem__(self, item):  # ty: ignore[incompatible-method-override]
            return super().__getitem__(item)

    class Keywords(Box):
        def __getitem__(self, item, **kwargs):  # ty: ignore[incompatible-method-override]
            return super().__getitem__(item, **kwargs)

    key = "k" * length
    for cls in (Plain, Keywords):
        bx = cls({"a": {key: 1}, "rows": [{key: 2}]}, box_dots=True)
        assert bx[f"a.{key}"] == 1 and bx[f"rows[0].{key}"] == 2
    assert bx.get(f"a.{key}") == 1 and f"rows[0].{key}" in bx


@pytest.mark.skipif(sys.implementation.name == "pypy", reason="needs reference counting")
def test_lists_in_a_frozen_box_are_freed_at_once():
    gc.collect()
    gc.disable()
    try:
        for _ in range(10):
            Box(a=[1, [2]], frozen_box=True)
        assert gc.collect() == 0
    finally:
        gc.enable()
