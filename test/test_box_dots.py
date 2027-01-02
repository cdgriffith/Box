#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""box_dots: every method agrees on which path names which value, and a rejected path or value changes nothing."""

import copy
import datetime
import enum
import pickle
from collections import OrderedDict, UserDict
from types import MappingProxyType
from typing import Any

import pytest

from box import Box, BoxError, BoxKeyError, BoxList, ConfigBox, DDBox, StrictBox
from box.exceptions import BoxTypeError, BoxValueError

DD: dict[str, Any] = {"box_dots": True, "default_box": True}
LONG = "9" * 5000


@pytest.mark.parametrize("segment", ["--5", "-", "--", LONG, f"-{LONG}"])
def test_segments_that_are_no_int_are_plain_keys(segment):
    bx = Box({"u": {5: 1}}, box_dots=True)
    key = f"u.{segment}"
    assert key not in bx
    assert bx.get(key, "missing") == "missing"
    with pytest.raises(BoxKeyError):
        bx[key]
    with pytest.raises(BoxKeyError):
        del bx[key]
    bx[key] = 2
    assert bx[key] == 2
    assert bx.to_dict() == {"u": {5: 1, segment: 2}}


@pytest.mark.parametrize("frozen", [False, True])
def test_list_index_with_too_many_digits_is_out_of_range(frozen):
    bx = Box({"l": [1]}, box_dots=True, frozen_box=frozen)
    key = f"l[{LONG}]"
    assert key not in bx
    assert bx.get(key, "missing") == "missing"
    with pytest.raises(IndexError):
        bx[key]
    with pytest.raises(BoxKeyError):
        bx.set_comment(key, "x")
    if not frozen:
        with pytest.raises(IndexError):
            bx[key] = 1
        with pytest.raises(IndexError):
            del bx[key]
    strict = StrictBox({"l": [1]}, box_dots=True)
    with pytest.raises(BoxKeyError):
        setattr(strict, key, 1)


@pytest.mark.parametrize("frozen", [False, True])
def test_empty_keys_below_a_list_item(frozen):
    data = {"l": [{"": {"a": 1}, "a": 2}, {"": 3}, {"": [4]}]}
    bx = Box(data, box_dots=True, frozen_box=frozen)
    items = {"l[0]..a": 1, "l[0].a": 2, "l[1].": 3, "l[2].[0]": 4}
    assert dict(bx.items(dotted=True)) == items
    for key, value in items.items():
        assert key in bx
        assert bx[key] == value
        assert bx.get_comment(key) is None
    plain = Box({"l": [{"x": 1}]}, box_dots=True, frozen_box=frozen)
    for key in ("l[0].", "l[0]..x"):
        assert key not in plain
        with pytest.raises(BoxKeyError):
            plain[key]


def test_empty_keys_below_a_list_item_are_written_and_deleted():
    bx = Box({"l": [{"": {"a": 1}}]}, box_dots=True)
    bx["l[0]..a"] = 2
    bx.set_comment("l[0]..a", "two")
    assert bx.l[0][""].get_comment("a") == {"eol": "two"}
    assert bx.to_dict() == {"l": [{"": {"a": 2}}]}
    setattr(StrictBox(bx, box_dots=True), "l[0]..a", 3)
    del bx["l[0]..a"]
    assert bx.to_dict() == {"l": [{"": {}}]}


@pytest.mark.parametrize("default_box", [False, True])
def test_keys_dotted_stop_at_keys_kept_by_box_dots_exclude(default_box):
    data = {"10.0.0.1": {"role": "db"}, "s": {"10.0.0.2": {"role": "web"}, "10.0.0.3": ["x"]}, "l": [{"10.0.0.4": {}}]}
    bx = Box(data, box_dots=True, default_box=default_box, box_dots_exclude=r"\d+\.\d+\.\d+\.\d+")
    assert dict(bx.items(dotted=True)) == {
        "10.0.0.1": {"role": "db"},
        "s.10.0.0.2": {"role": "web"},
        "s.10.0.0.3": ["x"],
        "l[0].10.0.0.4": {},
    }
    for key in bx.keys(dotted=True):
        assert key in bx


def test_keys_dotted_leave_out_paths_that_box_dots_exclude_matches():
    bx = Box({"v1": {"a": 1}, "v": {"x": 2}, "w": {"v1": {"b": 3}}}, box_dots=True, box_dots_exclude=r"v\d")
    assert dict(bx.items(dotted=True)) == {"v1": {"a": 1}, "v.x": 2, "w.v1": {"b": 3}}


def test_keys_dotted_stop_at_a_literal_key_below_a_scalar():
    bx = Box({"a": 5}, box_dots=True)
    bx["a.b"] = {"c": 1}
    assert bx.items(dotted=True) == [("a", 5), ("a.b", {"c": 1})]


@pytest.mark.parametrize("value", [Box({"b": {"c": 1}}), BoxList([{"b": 1}])])
def test_keys_dotted_stop_at_an_intact_box_without_box_dots(value):
    bx = Box({"a": value, "b": {"c": value}}, box_dots=True, box_intact_types=(Box, BoxList))
    assert dict(bx.items(dotted=True)) == {"a": value, "b.c": value}


def test_keys_dotted_use_the_value_of_enum_keys():
    class Color(str, enum.Enum):
        RED = "red"

    class Level(enum.IntEnum):
        HIGH = 3

        def __str__(self):
            return "high"

    bx = Box({Color.RED: {Color.RED: 1}, Level.HIGH: {Level.HIGH: 2}}, box_dots=True)
    assert bx.items(dotted=True) == [("3.3", 2), ("red.red", 1)]


@pytest.mark.parametrize("make", [lambda d: OrderedDict(d), lambda d: UserDict(d)])
def test_all_methods_follow_a_path_into_an_intact_mapping(make):
    def build(**options):
        data = {"d": make({"x": 1, "y": None}), "l": [make({"x": 2})]}
        return Box(data, box_dots=True, box_intact_types=(OrderedDict,), **options)

    for options in ({}, {"default_box": True}):
        bx = build(**options)
        assert bx["d.x"] == bx.get("d.x") == bx.setdefault("d.x", 9) == 1
        assert "d.x" in bx and "d.y" in bx and "d.z" not in bx and "d.x.q" not in bx
        assert bx.get("d.z", 5) == 5
        assert bx.pop("d.x") == 1
        assert "x" not in bx.d
        assert bx.pop("d.x", 7) == 7
        bx["l[0].z"] = 3  # keeps the mapping that is there, also with default_box
        assert dict(bx.l[0]) == {"x": 2, "z": 3}


def test_read_only_mapping_is_not_changed_by_pop():
    bx = Box({"d": MappingProxyType({"x": 1})}, box_dots=True)
    assert bx.get("d.x") == bx.setdefault("d.x", 2) == 1
    with pytest.raises(BoxKeyError):
        bx.pop("d.x")
    assert list(bx) == ["d"]


@pytest.mark.parametrize("value", [1, None, "text", (1, 2)])
@pytest.mark.parametrize("path", ["[0].x", "[0][0]"])
def test_write_past_a_plain_list_item_raises_type_error(value, path):
    values = BoxList([value], box_dots=True)
    with pytest.raises(BoxTypeError, match="Cannot set"):
        values[path] = 5
    assert values == [value]


def test_write_with_default_box_keeps_containers_in_a_list():
    bx = Box({"l": [[1, 2], {"x": 1}, [3], 4]}, box_intact_types=(), **DD)
    with pytest.raises(TypeError):
        bx["l[0].x"] = 5
    bx["l[1][0]"] = 5  # as for a Box that is not in a list: Box({"a": {"x": 1}})["a[0]"] = 5
    bx["l[3].x"] = 5  # a scalar makes way
    assert bx.to_dict() == {"l": [[1, 2], {"x": 1, "": [5]}, [3], {"x": 5}]}
    bx["l[1].[0]"] = 6
    assert bx["l[1].[0]"] == 6
    assert bx.l[1].x == 1


@pytest.mark.parametrize("box_class", [Box, ConfigBox])
@pytest.mark.parametrize(
    "key, value, error",
    [
        ("new[x]", 1, BoxTypeError),
        ("new[0][x]", 1, BoxTypeError),
        ("new.a.b[x]", 1, BoxTypeError),
        ("new.port", "abc", BoxValueError),
        ("new[1].port", "abc", BoxValueError),
        ("l[0].port", "abc", BoxValueError),
        ("l[0][x]", 1, BoxTypeError),
        ("l[5][x]", 1, BoxTypeError),
        ("new.a", {"c[x]": 1}, BoxTypeError),
        ("my-key.x", 1, BoxError),
    ],
)
def test_rejected_write_leaves_no_parents_behind(box_class, key, value, error):
    data = {"l": [1], "my_key": 2}
    bx = box_class(data, box_recast={"port": int}, box_duplicates="error", **DD)
    for write in (bx.__setitem__, bx.setdefault, lambda k, v: bx.update({k: v})):
        with pytest.raises(error):
            write(key, value)
        assert bx.to_dict() == data
    with pytest.raises(error):
        bx.missing[key if key != "my-key.x" else "a[x]"] = value if key != "my-key.x" else 1
    assert "missing" not in bx


def test_create_on_get_with_a_bad_path_or_int_key_stores_nothing():
    bx = Box({1: 5}, default_box_create_on_get=True, **DD)
    with pytest.raises(BoxTypeError):
        bx["new[x]"]
    assert bx["1.a"] == {}
    assert bx.to_dict() == {1: 5}


@pytest.mark.parametrize("options", [{}, {"default_box": True}, {"frozen_box": True}])
def test_merge_follows_paths_in_nested_dicts(options):
    bx = Box({"a": {"b": {"x": 1}, 2: {"y": 1}, "l": [{"c": {"z": 1}}]}}, box_dots=True, **options)
    merged = bx + {"a": {"b.c": 1, "2.q": 2, "new": [1, (2, [3])]}}
    lists = (1, (2, [3])) if options.get("frozen_box") else [1, (2, [3])]
    assert merged.a.to_dict() == {
        "b": {"x": 1, "c": 1},
        2: {"y": 1, "q": 2},
        "l": bx.a.to_dict()["l"],
        "new": lists,
    }
    if not options.get("frozen_box"):
        merged.merge_update({"a": {"l": [{"c.w": None, "v": None}, 2]}}, box_merge_lists="merge")
        new = {} if options.get("default_box") else {"v": None}
        new_c = {} if options.get("default_box") else {"w": None}
        assert merged.a.l.to_list() == [{"c": {"z": 1, **new_c}, **new}, 2]
    else:
        assert isinstance(hash(bx + {"a": {"b.c": 1}}), int)


@pytest.mark.parametrize("default_box", [False, True])
def test_frozen_box_is_built_with_list_paths_like_an_unfrozen_one(default_box):
    options: dict[str, Any] = {"box_dots": True, "default_box": default_box}
    sources = [
        {"a": [{"x": 1}], "a[0].b": 1},
        {"a": [1, [2, {"y": 3}]], "a[1][1].y": 4, "a[0]": {"k": [5]}},
        {"a": {"b": [1]}, "a.b[0]": 2},
    ]
    if default_box:
        sources += [{"a[1]": 1}, {"a[0].b": 1, "a[0].c[0][0]": 2}, {"a": [1], "a[0].x": 2, "a[2][0]": 3}]
    for source in sources:
        thawed = Box(source, **options)
        frozen = Box(source, frozen_box=True, **options)
        assert dict(frozen.items(dotted=True)) == dict(thawed.items(dotted=True))
        assert isinstance(hash(frozen), int)
        assert Box(frozen_box=True, default_box=True, box_dots=True) | source == Box(source, frozen_box=True, **DD)
    for key, error in (
        ("a[x]", BoxTypeError),
        ("a[0].x", BoxTypeError),
        ("a[0][0]", BoxTypeError),
        ("a[4]", IndexError),
    ):
        if not default_box or key == "a[x]":
            with pytest.raises(error):
                Box({"a": [1], key: 1}, frozen_box=True, **options)


@pytest.mark.parametrize("source", [{"l": [{"b": [1]}, [{"c": 1}]]}, Box({"l": [{"b": [1]}, [{"c": 1}]]})])
def test_frozen_union_with_a_list_path_leaves_the_original_alone(source):
    original = Box(source, frozen_box=True, box_dots=True)
    before = original.to_dict()
    result = original | {"l[0].b[0]": 2, "l[1][0].c": 3}
    assert type(result.l) is type(original.l)
    assert result.l[0].b[0] == 2 and result.l[1][0].c == 3
    assert original.to_dict() == before
    for changed in (result, result.l[0], result.l[1][0]):
        with pytest.raises(BoxError):
            changed["new"] = 1


@pytest.mark.parametrize("default_box", [False, True])
def test_paths_through_modified_tuples_reach_the_boxes_in_them(default_box):
    data = {"t": (1, {"b": 2, "c": 3}, ({"d": 4},))}
    bx = Box(data, box_dots=True, default_box=default_box, modify_tuples_box=True)
    bx["t[1].b"] = 5
    bx["t[2][0].d"] = 6
    assert bx.pop("t[1].c") == 3
    assert bx.to_dict() == {"t": (1, {"b": 5}, ({"d": 6},))}
    for key in ("t[0]", "t[0].x", "t[x]", "t.x"):
        with pytest.raises(BoxTypeError):
            bx[key] = 1
    with pytest.raises(BoxTypeError):
        del bx["t[0]"]
    with pytest.raises(BoxTypeError):
        bx.t[0] = 1
    assert bx.to_dict() == {"t": (1, {"b": 5}, ({"d": 6},))}


def _with_literal_key():
    bx = Box({"a": 5, "n": {"p": 1}}, box_dots=True)
    bx["a.b"] = 1  # the int can't hold "b", so the whole key is stored
    bx["n.p.q"] = {"r": 2}
    return bx


@pytest.mark.parametrize(
    "make",
    [
        lambda b: b.copy(),
        copy.copy,
        copy.deepcopy,
        lambda b: Box(b, box_dots=True),
        lambda b: b | {},
        lambda b: b + {},
        lambda b: b - {},
        lambda b: b[:],
        lambda b: Box({"n": b}, box_dots=True).n,
    ],
)
@pytest.mark.parametrize("parent", [5, None, {}])
def test_copies_keep_literal_dotted_keys(make, parent):
    bx = _with_literal_key()
    if parent is None:
        del bx["a"]
    else:
        bx["a"] = parent
    out = make(bx)
    assert out == bx
    assert out["a.b"] == 1 and out.n["p.q"] == {"r": 2}
    out["n.new"] = 1  # and paths still work in the copy
    assert out.n.new == 1


def test_camel_killer_finds_a_literal_dotted_key_below_a_string():
    bx = Box({"someKey": "text", "other": {"x": 1}}, camel_killer_box=True, box_dots=True)
    bx["someKey.subKey"] = 1
    assert "someKey.subKey" in bx
    assert bx["someKey.subKey"] == bx.get("someKey.subKey") == 1
    assert bx.pop("someKey.subKey") == 1
    assert bx.to_dict() == {"some_key": "text", "other": {"x": 1}}


@pytest.mark.parametrize("options", [{}, {"default_box": True}, {"camel_killer_box": True}])
def test_writes_find_the_same_literal_key_as_reads(options):
    bx = Box({"a": 5}, box_dots=True, **options)
    bx["a.B"] = 1
    bx["a"] = {"b": 0, "B": 0}
    nested = bx.a.to_dict()
    for write in (lambda: bx.__setitem__("a.B", 2), lambda: bx.update({"a.B": 3}), lambda: bx.merge_update({"a.B": 4})):
        before = bx["a.B"]
        write()
        assert bx["a.B"] == before + 1
        assert bx.a.to_dict() == nested
    del bx["a.B"]
    assert bx["a.B"] == 0


@pytest.mark.parametrize("frozen", [False, True])
def test_order_of_dotted_and_plain_keys_does_not_matter(frozen):
    options: dict[str, Any] = {"frozen_box": frozen, **DD}
    sources = [
        {"a.b.c": 1, "a": {"b": {"d": 2}, "none": None}},
        {"a": {"b": {"d": 2}, "none": None}, "a.b.c": 1},
        {"a.b.c": 1, "a.b": {"d": 2}},
        {"a.b": {"d": 2}, "a": {"b": {"c": 1}}},
    ]
    for source in sources:
        bx = Box(source, **options)
        assert bx.to_dict() == {"a": {"b": {"c": 1, "d": 2}}}
        if frozen:
            assert isinstance(hash(bx), int)


def test_unflattening_dotted_items_gives_the_same_box():
    data = {"a": {"b": [1, {"c": 2}, [3, 4]], "d": {}}, "e": [{"f": []}]}
    for frozen in (False, True):
        bx = DDBox(data, frozen_box=frozen)
        again = DDBox(dict(bx.items(dotted=True)), frozen_box=frozen)
        assert again == bx


@pytest.mark.parametrize("options", [{"box_intact_types": (dict,)}, {"modify_tuples_box": True}])
def test_write_into_an_item_that_is_not_a_box_keeps_its_data(options):
    bx = Box({"l": [{"a": 1, "b": 2}], "t": [({"a": 1, "b": 2},)]}, box_dots=True, default_box=True, **options)
    bx["l[0].a"] = 5
    assert bx.l == [{"a": 5, "b": 2}]
    if "modify_tuples_box" in options:
        bx["t[0][0].a"] = 5
        assert bx.t == [({"a": 5, "b": 2},)]
    bx = Box({"l": [[1, 2], (3, 4)]}, box_dots=True, default_box=True)
    bx["l[0][1]"] = 5
    with pytest.raises(TypeError):
        bx["l[1][0]"] = 5
    assert bx == {"l": [[1, 5], (3, 4)]}


def test_missing_path_through_a_tuple_in_a_list():
    bx = Box({"l": [({"a": 1},)]}, modify_tuples_box=True, box_dots=True, default_box=True)
    assert "l[0][0].a" in bx
    assert "l[0][0].b" not in bx
    assert bx.get("l[0][0].b", 5) == 5


def test_strict_box_attribute_path_through_a_modified_tuple():
    bx = StrictBox({"t": ({"x": 1},)}, box_dots=True, modify_tuples_box=True)
    setattr(bx, "t[0].x", 2)
    with pytest.raises(BoxKeyError):
        setattr(bx, "t[0].y", 2)
    assert bx == {"t": ({"x": 2},)}


@pytest.mark.parametrize("default_box", [False, True])
def test_subtracting_a_dict_only_looks_at_its_keys(default_box):
    bx = Box({"a": {"b": 1, "c": 2}, "n": 1}, box_dots=True, default_box=default_box, box_recast={"n": int})
    assert bx - {"a.b": 0} == {"a": {"c": 2}, "n": 1}
    assert bx - {"n": None} == bx - {"n": "text"} == {"a": {"b": 1, "c": 2}}


@pytest.mark.parametrize("value", [5, None, "text", b"text", bytearray(b"text"), (1, 2)])
@pytest.mark.parametrize("path", ["a.b", "a.b.c", "a[0]", "a[0].b", "n.a.b", "l[0].a.b"])
def test_path_past_a_plain_value_is_a_missing_key(value, path):
    data = {"a": value, "n": {"a": value}, "l": [{"a": value}]}
    bx = Box(data, box_dots=True)
    for read in (bx.__getitem__, bx.pop, lambda key: getattr(bx, key)):
        with pytest.raises(BoxKeyError):
            read(path)
    assert getattr(bx, path, "default") == bx.pop(path, "default") == bx.get(path, "default") == "default"
    assert path not in bx
    default = DDBox(data, default_box_none_transform=False)
    assert default[path] == default.pop(path) == default.get(path, {}) == {}
    assert default == bx == data


def test_path_past_a_value_that_takes_text_keys():
    class Record(tuple):
        def __getitem__(self, item):
            return f"field {item}" if isinstance(item, str) else super().__getitem__(item)

    bx = Box({"a": Record((1, 2)), "l": ["text"]}, box_dots=True)
    assert bx["a.b"] == "field b"
    with pytest.raises(BoxKeyError):
        bx["l[0].x"]
    with pytest.raises(TypeError):  # the path ends in a list, where nothing can be missing
        bx["l.x"]
    frozen = Box({"l": ["text"]}, box_dots=True, frozen_box=True)
    with pytest.raises(TypeError):
        frozen["l.x"]


def test_exclude_keeps_keys_with_brackets_that_match_completely():
    key = "v1.0[beta]"
    for pattern in ("v1.*", r"v1\.0\[beta\]"):
        for cls in (Box, DDBox, ConfigBox):
            bx = cls({key: 1, "n": {key: 2}}, box_dots=True, box_dots_exclude=pattern)
            assert bx.to_dict() == {key: 1, "n": {key: 2}}
            assert bx[key] == bx.get(key) == 1
            assert key in bx and f"n.{key}" in bx
            assert bx[f"n.{key}"] == 2
            assert bx.keys(dotted=True) == [f"n.{key}", key]
            assert bx.copy() == copy.deepcopy(bx) == bx | {} == bx + {} == bx
            bx[key] = 3
            bx.update({key: 4})
            bx.merge_update({key: 5})
            assert bx.pop(key) == 5
            del bx[f"n.{key}"]
            assert bx == {"n": {}}
    with pytest.raises(BoxKeyError):
        Box({key: 1}, box_dots=True, box_dots_exclude="v1")
    form = DDBox({"items[]": 1, "rows[0]": 2}, box_dots_exclude=r"items\[\]")
    assert form == {"items[]": 1, "rows": [2]}


def test_exclude_allows_list_paths_through_excluded_keys():
    bx = Box({"v1": [{"a.b": 1}], "v1.0": 2}, box_dots=True, box_dots_exclude=r"v1|a\.b")
    assert bx["v1[0].a.b"] == 1
    assert bx["v1.0"] == 2
    bx["v1[0].c"] = 3
    assert bx.v1[0].c == 3


@pytest.mark.parametrize("options", [{}, {"box_dots": True}, DD, {"frozen_box": True, **DD}])
def test_a_repeated_key_replaces_the_value(options):
    pairs: list[Any] = [("a", {"x": 1, "n": {"x": 1}}), ("a", {"y": 2, "n": {"y": 2}})]
    last = {"a": {"y": 2, "n": {"y": 2}}}
    assert Box(pairs, **options).to_dict() == last
    assert Box(list(dict(pairs[:1]).items()), a=last["a"], **options).to_dict() == last
    camel = Box({"someKey": {"x": 1}, "some_key": {"y": 2}}, camel_killer_box=True, **options)
    assert camel.to_dict() == {"some_key": {"y": 2}}


@pytest.mark.parametrize("frozen", [False, True])
def test_dotted_keys_still_merge_with_a_repeated_key(frozen):
    options: dict[str, Any] = {"frozen_box": frozen, **DD}
    pairs: list[Any] = [("a", {"n": {"x": 1}}), ("a.b", 1), ("a", {"n": {"y": 2}})]
    assert Box(pairs, **options).to_dict() == {"a": {"n": {"y": 2}, "b": 1}}
    pairs = [("a.b.c", {"d": 1}), ("x", None), ("x", {"y": 1}), ("a.b", {"e": 2}), ("a", {"b": {"c": {"f": 3}}})]
    assert Box(pairs, **options).to_dict() == {"a": {"b": {"c": {"d": 1, "f": 3}, "e": 2}}, "x": {"y": 1}}
    camel = Box({"aB.c": 1, "a_b": {"d": 2}}, camel_killer_box=True, **options)
    assert camel.to_dict() == {"a_b": {"c": 1, "d": 2}}


@pytest.mark.parametrize("make", [Box, ConfigBox])
@pytest.mark.parametrize("frozen", [False, True])
@pytest.mark.parametrize(
    "data, path",
    [
        (lambda mine: {"n": mine}, "n.x"),
        (lambda mine: {"n": mine}, "n.m.x"),
        (lambda mine: {"n": {"n": mine}}, "n.n.x"),
        (lambda mine: {"n": [mine]}, "n[0].x"),
        (lambda mine: {"n": [1, [mine]]}, "n[1][0].m.x"),
        (lambda mine: {"n": [{"n": mine}]}, "n[0].n.x"),
        (lambda mine: {"n": [0], "n[0]": mine, "n[2]": 1}, "n[0].x"),
        (lambda mine: {"n.n": mine}, "n.n.x"),
    ],
)
def test_a_path_does_not_change_a_frozen_intact_box(make, frozen, data, path):
    mine = make({"a": 1, "m": {"b": 1}}, frozen_box=True, box_dots=True, default_box=True)
    before = mine.to_dict()
    options = {"box_dots": True, "default_box": True, "box_intact_types": (Box,), "frozen_box": frozen}
    with pytest.raises(BoxError, match="Box is frozen"):
        make({**data(mine), path: 5}, **options)
    assert mine == before and hash(mine) == hash(make(mine, **mine_options(mine)))
    # Writing next to it is fine
    assert make({**data(mine), "new.x": 5, "new.y": 6}, **options).new == {"x": 5, "y": 6}


def mine_options(mine):
    return {name: mine._box_config[name] for name in ("frozen_box", "box_dots", "default_box")}


def test_a_path_changes_what_a_frozen_box_made_itself():
    """Although these Boxes are of a type in box_intact_types too"""
    options: dict[str, Any] = {"box_dots": True, "default_box": True, "box_intact_types": (Box,), "frozen_box": True}
    data = {"a": {"b": {"c": 1}}, "l": [{"x": {"y": 1}}], "a.b.d": 2, "l[0].x.z": 2, "n.x": 1, "n.y": 2}
    expected = {"a": {"b": {"c": 1, "d": 2}}, "l": ({"x": {"y": 1, "z": 2}},), "n": {"x": 1, "y": 2}}
    assert Box(data, **options) == expected
    # An operator writes to a copy
    mine = Box(a=1, frozen_box=True)
    for frozen in (True, False):
        options["frozen_box"] = frozen
        bx = Box(n=mine, l=[mine], **options)
        for result in (bx | {"n.x": 5, "l[0].x": 5}, bx + {"n.x": 5, "l[0].x": 5}):
            assert result.n == result.l[0] == {"a": 1, "x": 5}
        assert bx.n is bx.l[0] is mine == {"a": 1}
        assert pickle.loads(pickle.dumps(bx)) == bx


def test_a_path_still_changes_an_intact_box_that_is_not_frozen():
    mine = Box(a=1)
    Box({"n": mine, "n.x": 5}, box_dots=True, box_intact_types=(Box,))
    assert mine == {"a": 1, "x": 5}


def test_a_path_in_the_data_changes_a_copy_of_an_intact_dict_in_a_frozen_list():
    mine = OrderedDict(a=1)
    options: dict[str, Any] = {"box_dots": True, "box_intact_types": (OrderedDict,), "frozen_box": True}
    assert Box({"l": [mine], "l[0].a": 2}, **options).l == (OrderedDict(a=2),)
    assert mine == {"a": 1}


@pytest.mark.parametrize("frozen", [False, True])
def test_dict_after_a_dotted_key_through_a_list(frozen):
    for data, expected in (
        ({"a[0].b.c": 1, "a[0].b": {"d": 2}}, {"a": [{"b": {"c": 1, "d": 2}}]}),
        ({"x.a[1][0].b.c": 1, "x.a[1][0].b": {"d": 2}}, {"x": {"a": [None, [{"b": {"c": 1, "d": 2}}]]}}),
        ({"a": [{"b": {"c": 1}}], "a[0].b": {"d": 2}}, {"a": [{"b": {"d": 2}}]}),  # no dotted key wrote to b
    ):
        assert DDBox(data, frozen_box=frozen) == DDBox(expected, frozen_box=frozen)


def test_path_into_an_intact_list_of_a_new_box():
    rows = BoxList([1], box_dots=True)
    bx = Box({"rows": rows, "rows[0]": 2}, box_dots=True, box_intact_types=(list,))
    assert bx.rows is rows
    assert rows == [2]


@pytest.mark.parametrize("cls", [Box, ConfigBox, DDBox])
@pytest.mark.parametrize("frozen", [False, True])
def test_a_repeated_dotted_key_replaces_the_value(cls, frozen):
    options: dict[str, Any] = {"frozen_box": frozen, **DD}
    last = {"a": {"b": {"y": 2}}}
    assert cls([("a.b", {"x": 1}), ("a.b", {"y": 2})], **options).to_dict() == last
    assert cls({"a.b": {"x": 1}}, **{"a.b": {"y": 2}}, **options).to_dict() == last
    camel = cls({"aB.c": {"x": 1}, "a_b.c": {"y": 2}}, camel_killer_box=True, **options)
    assert camel.to_dict() == {"a_b": {"c": {"y": 2}}}
    # Only the value of the key itself, not what other keys wrote in it
    pairs: list[Any] = [("a.b.c", 1), ("a.b", {"x": 1}), ("a", {"d": 2})]
    assert cls(pairs, **options).to_dict() == {"a": {"b": {"c": 1, "x": 1}, "d": 2}}
    assert ConfigBox({"S.x": {"a": 1}, "s.X": {"b": 2}}, **options).to_dict() == {"S": {"X": {"b": 2}}}


@pytest.mark.parametrize("path", ["a[0][1]", "a[1][0].x", "b.c[0][1]"])
def test_operators_make_lists_for_a_list_path(path):
    b = DDBox(a=[None], b={"c": [None]})
    expected = b.copy()
    expected[path] = 5
    for combined in (b | {path: 5}, b + {path: 5}):
        assert combined == expected
        assert type(combined.a[-1] if path[0] == "a" else combined.b.c[0]) is BoxList
    assert b == {"a": [None], "b": {"c": [None]}}
    frozen = DDBox(b.to_dict(), frozen_box=True) | {path: 5}
    assert frozen == Box(expected.to_dict(), frozen_box=True)


@pytest.mark.parametrize("default_box", [False, True])
def test_operators_do_not_change_a_tuple_either(default_box):
    options: dict[str, Any] = {"modify_tuples_box": True, "box_dots": True, "default_box": default_box}
    b = Box(t=({"x": 1}, 2), **options)
    for path, error in (("t[1]", BoxTypeError), ("t[1].y", BoxTypeError), ("t[3]", TypeError), ("t[3].y", IndexError)):
        for write in (b.__or__, b.__add__, b.copy().__ior__, b.copy().update):
            with pytest.raises(error):
                write({path: 5})
    assert b | {"t[0].x": 5} == b + {"t[0].x": 5} == {"t": ({"x": 5}, 2)}
    assert b == {"t": ({"x": 1}, 2)}


@pytest.mark.parametrize("path", ["l[0].x", "l[1]", "l[0].m[0].x"])
def test_list_paths_of_a_frozen_box_with_intact_tuples(path):
    data: dict[str, Any] = {"l": [{"x": 1, "m": [{"x": 1}]}, 2]}
    options: dict[str, Any] = {"frozen_box": True, "box_dots": True, "box_intact_types": (tuple,)}
    frozen = Box(data, **options)
    expected = Box({**data, path: 5}, **options)
    assert frozen | {path: 5} == frozen + {path: 5} == expected
    assert frozen == Box(data, **options) != expected


@pytest.mark.parametrize("value", [None, 5, "text", b"text", (1, 2), {1}])
@pytest.mark.parametrize(
    "path", ["l[0].a", "l[0].a.b", "l[0][0]", "l[0][1].a", "n[0][0].a", "l[1].x.a", "l[0]" + ".x" * 600]
)
@pytest.mark.parametrize("frozen", [False, True])
def test_path_past_a_value_in_a_list_is_a_missing_key(value, path, frozen):
    data = {"l": [value, {"x": value}], "n": [[value]]}
    bx = Box(data, box_dots=True, frozen_box=frozen)
    for read in (bx.__getitem__, lambda key: getattr(bx, key), bx.copy().__getitem__):
        with pytest.raises(BoxKeyError):
            read(path)
    assert path not in bx and bx.get(path, "default") == "default"
    default = DDBox(data, frozen_box=frozen)
    assert default[path] == default.get(path) == getattr(default, path) == {}
    if not frozen:
        for remove in (bx.pop, bx.__delitem__, default.__delitem__):
            with pytest.raises(BoxKeyError):
                remove(path)
        assert default.pop(path) == {}
    assert bx == Box(data, frozen_box=frozen) and default == DDBox(data, frozen_box=frozen)
    with pytest.raises(BoxKeyError):
        BoxList([value], box_dots=True)["[0].a"]


def test_path_to_a_wrong_index_still_raises_the_same_errors():
    bx = Box({"l": [1]}, box_dots=True)
    for path, error in (("l.a", TypeError), ("l[x]", TypeError), ("l[1]", IndexError), ("l[1].a", IndexError)):
        for read in (bx.__getitem__, bx.__delitem__, bx.pop):
            with pytest.raises(error):
                read(path)


@pytest.mark.parametrize("value", [{1}, b"text", datetime.date(2024, 1, 2), (1,)])
def test_only_none_numbers_and_text_in_a_list_make_way_for_a_path(value):
    bx = DDBox(l=[value])
    with pytest.raises(BoxTypeError):
        bx["l[0].a"] = 1
    with pytest.raises(BoxTypeError):
        bx | {"l[0].a": 1}
    assert bx == {"l": [value]}
    for simple in (None, 1, 1.5, True, "text"):
        bx.l[0] = simple
        assert (
            bx | {"l[0].a": 1}
            == {"l": [{"a": 1}]}
            == DDBox({"l": [simple], "l[0].a": 1}, frozen_box=True).to_dict() | {"l": [{"a": 1}]}
        )


def test_operators_leave_the_items_of_a_tuple_alone_as_in_place_ones_do():
    bx = Box({"t": ({"x": 1}, 2)}, modify_tuples_box=True, box_dots=True, default_box=True)
    for other in ({"t[1]": 5}, {"t[5]": 5}, {"t[1].x": 5}):
        for operator in ("__or__", "__add__", "__ior__", "__iadd__"):
            with pytest.raises(BoxTypeError):
                getattr(bx, operator)(other)
    assert bx == {"t": ({"x": 1}, 2)}
    assert bx | {"t[0].x": 5} == bx + {"t[0]": {"x": 5}} == {"t": ({"x": 5}, 2)}
    assert Box(bx, frozen_box=True, box_dots=True) | {"t[1]": 5} == {"t": ({"x": 1}, 5)}
