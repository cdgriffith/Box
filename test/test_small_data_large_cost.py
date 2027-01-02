#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Small data that took minutes, all memory or the whole process. Without the fixes these tests don't come to an end"""

import threading
from typing import Any

import pytest

from box import Box, BoxError, BoxList, ConfigBox, DDBox
from box.converters import pyyaml_available, ruamel_available
from box.exceptions import BoxTypeError
from test.common import needs_recursion_error


@pytest.fixture(params=["rt", "safe", "pyyaml"])
def options(request, monkeypatch):
    """The options for each loader"""
    if not (pyyaml_available if request.param == "pyyaml" else ruamel_available):
        pytest.skip("not installed")
    monkeypatch.setattr("box.converters.ruamel_available", request.param != "pyyaml")
    return {"ruamel_typ": request.param} if request.param != "pyyaml" else {}


@pytest.mark.parametrize("text", ["&x {%s}", "&x {<<: {a: 1}, %s}", "{b: &x {%s}, c: {<<: *x}}", "&x !!omap [%s]"])
def test_aliases_of_a_mapping_to_itself_are_counted(options, text):
    """Each one becomes a copy of what the Box holds so far, so every key doubled it"""
    with pytest.raises(BoxError, match="max_alias_items"):
        Box.from_yaml(text % ", ".join(f"k{i}: *x" for i in range(60)), **options)


def test_a_mapping_in_itself_still_loads(options):
    assert Box.from_yaml("&x {a: 1, b: *x, c: *x}", **options) == {"a": 1, "b": {"a": 1}, "c": {"a": 1, "b": {"a": 1}}}


@pytest.mark.parametrize("text", ["s: &a %s\nl: [*a, *a]\n", "? &a %s\n: 1\nl: [*a, {*a : 1}]\n"])
def test_an_aliased_text_is_kept_once(options, text):
    """A text of 100 KB with 10,000 aliases to it took a gigabyte"""
    bx = Box.from_yaml(text % "long", **options)
    first, second = bx.l
    assert first == "long" and (first is second or next(iter(second)) is first) and type(first) is str


@pytest.mark.skipif(not ruamel_available, reason="needs comments")
def test_an_aliased_key_with_comments_is_kept_once():
    bx = Box.from_yaml("a: &k long\nb:\n  *k : 1 # one\nc:\n  *k : 2 # two\n")
    assert bx.b.get_comment("long") == {"eol": "one"}
    comments = [next(iter(child._comment_store())) for child in (bx.b, bx.c)]
    assert comments[0] is comments[1]


@needs_recursion_error
def test_a_list_in_itself_is_not_copied_before_it_is_rejected(options):
    """It was copied with everything in front of the alias, until the recursion limit"""
    for text in ("a: &x [1, [2], *x]", "a: [&x [1, *x]]"):
        if options.get("ruamel_typ") != "rt":  # the round trip loader gives None for a list that isn't complete
            with pytest.raises(RecursionError, match="contains itself"):
                Box.from_yaml(text, frozen_box=True, **options)


@pytest.mark.skipif(not ruamel_available, reason="needs comments")
def test_comments_below_a_dash_of_a_list_with_an_anchor():
    lines = 20_000
    bx = Box.from_yaml("a: &x\n# before\n- # eol\n" + "  # line\n" * lines + "  b: 1\n- c: 2 # two\n")
    assert bx.a == [{"b": 1}, {"c": 2}]
    assert str(bx.a.to_yaml()).count("# line") == lines
    assert bx.a[1].get_comment("c") == {"eol": "two"}


def nested_lists(depth):
    data: dict = {"n": "1"}
    for _ in range(depth):
        data = {"kids": [data], "n": "1"}
    return data


class Kids(BoxList):
    pass


@pytest.mark.parametrize("recast", [BoxList, Kids, lambda value: BoxList(value), lambda value: value])
def test_copies_with_lists_in_box_recast(recast):
    """Every list was copied twice, and so was each in it"""
    data = nested_lists(40)
    bx = Box(data, box_recast={"kids": recast, "n": int})
    plain = Box(data)
    copies = [bx.copy(), bx | {}, bx + {}, bx[:], Box(plain, box_recast={"kids": recast, "n": int})]
    copies += [Box(box_recast={"kids": recast, "n": int}) | plain]
    for new in copies:
        assert new.to_dict() == bx.to_dict()
        assert type(new.kids) is type(bx.kids)
        new.kids[0].n = 2
        new.kids.append(3)
        assert bx.kids[0].n == 1 and len(bx.kids) == 1 and plain.kids == data["kids"]
        assert new.kids[0].kids[0]._box_config["box_namespace"] == ("kids", "kids")


def test_list_functions_in_box_recast_are_called_once_per_value():
    calls = []
    bx = Box({"rows": [{"n": 1}]}, box_recast={"rows": lambda value: calls.append(type(value)) or value})
    assert bx.copy().rows == bx.rows and calls == [list]
    other = Box(box_recast={"rows": lambda value: calls.append(type(value)) or value}) | Box(rows=[{"n": 1}])
    assert other.rows == [{"n": 1}] and calls == [list, BoxList]


def test_config_box_path_in_another_case():
    """`in` tried every part of the path twice"""
    data: dict = {"end": 1}
    for _ in range(60):
        data = {"part": data}
    cb = ConfigBox(data, camel_killer_box=True, box_dots=True)
    assert "PART." * 60 + "END" in cb
    assert "PART." * 60 + "missing" not in cb
    assert cb.get("Part." * 60 + "missing", 2) == 2


def test_config_box_reads_what_it_contains():
    cb = ConfigBox({"foo_bar": {"x": 1}, "foobar": {"y": 2}}, camel_killer_box=True, box_dots=True)
    for key in ("FooBar.x", "FooBar.y", "foo_bar.X", "FOOBAR.Y", "FooBar"):
        try:
            cb[key]
        except KeyError:
            assert key not in cb and cb.get(key) is None
        else:
            assert key in cb


def test_config_box_keeps_its_index():
    """A dict behind a path to the same key made it read all keys again"""
    cb = ConfigBox(box_dots=True, default_box=True)
    cb.first = 0
    index = cb._ci_index()
    for number in range(5):
        cb[f"Key{number}.x"] = 1
        cb[f"Key{number}"] = {"y": 2}
    assert cb._ci_index() is index
    assert index == {key.lower(): key for key in cb} and cb.KEY3.Y == 2


@pytest.mark.skipif(not ruamel_available, reason="needs comments")
@needs_recursion_error
@pytest.mark.parametrize("container", [dict, tuple])
def test_to_yaml_of_deep_values_with_comments(container):
    """Ended the process in compiled builds"""
    data: Any = container()
    for _ in range(20_000):
        data = {"a": data} if container is dict else (data,)
    bx = Box(a=data, b=1, box_intact_types=(dict,))
    bx.set_comment("b", "note")
    raised = []

    def write():
        with pytest.raises(RecursionError):
            bx.to_yaml()
        raised.append(True)

    size = threading.stack_size(2 * 1024 * 1024)
    try:
        thread = threading.Thread(target=write)
        thread.start()
        thread.join()
    finally:
        threading.stack_size(size)
    assert raised


def test_a_default_below_thousands_of_list_indexes_cannot_be_written_to():
    """It made lists that were nested too deep for every other method"""
    bx = DDBox()
    child = bx["a" + "[0]" * 20_000 + ".b"]
    with pytest.raises(BoxTypeError, match="Too many parts"):
        child.c = 1
    assert bx == {}
    bx["a" + "[0]" * 50 + ".b"].c = 1
    assert bx["a" + "[0]" * 50 + ".b.c"] == 1
