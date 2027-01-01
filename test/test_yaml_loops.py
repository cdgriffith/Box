#!/usr/bin/env python
# -*- coding: utf-8 -*-
import gc
import sys
from types import FunctionType

import pytest

from box import Box, BoxList, ConfigBox, DDBox, StrictBox
from box.exceptions import BoxTypeError
from box.recursion import limit_recursion

# Box only ships pure Python to PyPy, where compiled code can't pass on a RecursionError and ends the process
needs_recursion_error = pytest.mark.skipif(
    sys.implementation.name == "pypy" and not isinstance(Box.to_dict, FunctionType),
    reason="PyPy crashes on a RecursionError in compiled code",
)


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


def _looped():
    items = BoxList([1, 2], box_dots=True)
    list.__setitem__(items, 0, items)
    bx = Box({"v": 1}, box_dots=True)
    dict.__setitem__(bx, "a", bx)
    dict.__setitem__(bx, "x", items)
    return bx


@pytest.mark.skipif(sys.implementation.name == "pypy", reason="PyPy's own limit depends on the stack")
@pytest.mark.parametrize("path", ["a." * 20_000 + "v", "x" + "[0]" * 20_000 + "[1]"])
def test_very_long_paths_through_a_loop_raise_instead_of_crashing(path):
    for call in (
        lambda: _looped()[path],
        lambda: _looped().get(path),
        lambda: path in _looped(),
        lambda: _looped().__setitem__(path, 2),
        lambda: _looped().__delitem__(path),
        lambda: _looped().set_comment(path, "x"),
    ):
        with pytest.raises(RecursionError):
            call()


def test_long_paths():
    long = "k" * 2000
    data = {"a": {"b": {long: 1}}, "rows": [[{long: 2}]]}
    for bx in (Box(data, box_dots=True), Box(data, box_dots=True, frozen_box=True)):
        for path, value in ((f"a.b.{long}", 1), (f"rows[0][0].{long}", 2)):
            assert bx[path] == bx.get(path) == value and path in bx and f"{path}x" not in bx
            assert bx.get(f"{path}x", 3) == 3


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
