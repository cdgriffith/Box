#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""What box_class takes, and the options the nested Boxes get from it"""

import copy
import pickle
from collections import OrderedDict
from typing import Any

import pytest

from box import Box, BoxKeyError, BoxList, ConfigBox, DDBox, StrictBox
from box.converters import BOX_PARAMETERS
from box.exceptions import BoxTypeError


@pytest.mark.parametrize("box_class", [dict, OrderedDict, BoxList, list, int])
def test_other_classes_are_rejected(box_class):
    class Nested(Box):
        _box_defaults = {"box_class": box_class}

    for create in (
        lambda: Box(a={"b": 1}, box_class=box_class),
        lambda: ConfigBox(box_class=box_class),
        lambda: Box.from_json("{}", box_class=box_class),
        lambda: BoxList([{"b": 1}], box_class=box_class),
        lambda: BoxList(box_class=box_class),
        Nested,
    ):
        with pytest.raises(BoxTypeError, match=r"box_intact_types=\(dict,\)"):
            create()


def test_functions_and_none_still_work():
    def nested(*args, **options):
        return StrictBox(*args, **options)

    bx = Box(a={"b": {}}, rows=[{}], box_class=nested)  # ty: ignore[invalid-argument-type]
    assert type(bx.a) is type(bx.a.b) is type(bx.rows[0]) is type(bx.copy().a) is StrictBox
    assert type(ConfigBox(a={}, box_class=None).a) is ConfigBox


class Plain(Box):
    _box_defaults = {"box_dots": False, "box_safe_prefix": "p"}


class Camel(Box):
    _box_defaults = {"camel_killer_box": True}


class Inner(Box):
    _box_defaults = {"default_box": True, "box_safe_prefix": "inner"}


class Middle(Box):
    _box_defaults = {"box_class": Inner, "box_dots": True}


class Outer(Box):
    _box_defaults = {"box_class": Middle}


class Tagged(Box):
    pass


def options_of(bx):
    """The options that differ from those of a Box"""
    return {k: v for k, v in bx._box_config.items() if k in OPTIONS and v != OPTIONS[k]}


OPTIONS: dict[str, Any] = {
    "default_box": False,
    "box_dots": False,
    "box_safe_prefix": "x",
    "frozen_box": False,
    "camel_killer_box": False,
}
DATA: dict[str, Any] = {"a": {"b": {"c": 1}}, "rows": [{"b": {"c": 1}}, [{"b": {"c": 1}}]], "t": ({"b": {"c": 1}},)}


def nested_boxes(bx) -> list[Any]:
    return [bx.a, bx.a.b, bx.rows[0], bx.rows[0].b, bx.rows[1][0], bx.rows[1][0].b, bx.t[0], bx.t[0].b]


COPIES = [
    lambda bx: bx,
    lambda bx: bx.copy(),
    lambda bx: bx.copy().copy(),
    copy.copy,
    copy.deepcopy,
    lambda bx: pickle.loads(pickle.dumps(bx)),
    lambda bx: pickle.loads(pickle.dumps(bx, 2)).copy(),
    lambda bx: bx | {},
    lambda bx: bx + {},
    lambda bx: bx | DATA,
    lambda bx: bx + DATA,
]


@pytest.mark.parametrize("make_copy", COPIES)
@pytest.mark.parametrize(
    "outer, options, nested",
    [
        (Box, {"box_class": DDBox}, {"default_box": True, "box_dots": True}),
        (Box, {"box_class": DDBox, "box_dots": False}, {"default_box": True}),
        (Box, {"box_class": DDBox, "default_box": False, "box_dots": False}, {}),
        (Box, {"box_class": DDBox, "frozen_box": True}, {"default_box": True, "box_dots": True, "frozen_box": True}),
        (
            Box,
            {"box_class": DDBox, "box_safe_prefix": "y"},
            {"default_box": True, "box_dots": True, "box_safe_prefix": "y"},
        ),
        (ConfigBox, {"box_class": Camel}, {"camel_killer_box": True}),
        (DDBox, {"box_class": Plain}, {"default_box": True, "box_safe_prefix": "p"}),
        (
            DDBox,
            {"box_class": Plain, "box_dots": True},
            {"default_box": True, "box_dots": True, "box_safe_prefix": "p"},
        ),
        (DDBox, {"box_class": Box}, {"default_box": True, "box_dots": True}),
        (DDBox, {"box_class": Tagged, "default_box": False}, {"box_dots": True}),
        (Tagged, {}, {}),
    ],
)
def test_defaults_of_box_class_apply_unless_passed(outer, options, nested, make_copy):
    bx = make_copy(outer(DATA, modify_tuples_box=True, **options))
    assert bx == outer(DATA, modify_tuples_box=True, **options)
    own = {**outer._box_defaults, **{k: v for k, v in options.items() if k != "box_class"}}
    assert options_of(bx) == {k: v for k, v in own.items() if v != OPTIONS[k]}
    for box in nested_boxes(bx):
        assert type(box) is options.get("box_class", outer)
        assert options_of(box) == nested
    if options.get("frozen_box"):
        return
    # What is added later as well, also to the copies
    bx.new = DATA
    bx.rows.append({"b": {"c": 1}})
    bx.update({"more": DATA})
    bx.merge_update({"merged": DATA})
    later = [bx.new, bx.more, bx.merged, bx.rows[-1], bx.rows[-1].b, bx.setdefault("default", {}), bx.get("no", {})]
    for box in [*later, *nested_boxes(bx.new), *nested_boxes(bx.more), *nested_boxes(bx.merged)]:
        assert type(box) is options.get("box_class", outer)
        assert options_of(box) == nested


def test_paths_and_defaults():
    bx = Box(a={"b": {"c": 1}}, box_class=DDBox)
    assert bx.a["b.c"] == 1
    bx.a["x.y"] = 2
    bx.a.p.q = 3
    assert bx == {"a": {"b": {"c": 1}, "x": {"y": 2}, "p": {"q": 3}}}
    with pytest.raises(BoxKeyError):
        bx["a.b"]  # the outer Box itself is not a DDBox
    # missing values, created by a path or a lookup
    bx = Box(default_box=True, box_class=Camel)
    bx.new.NewKey = 1
    assert bx.new == {"new_key": 1}
    bx = DDBox(box_class=Plain)
    bx["a.b"] = 1
    bx["rows[1].b"] = 1
    for box in (bx.a, bx.rows[1], bx.copy().rows[1], bx.missing):
        assert type(box) is Plain
        assert options_of(box) == {"default_box": True, "box_safe_prefix": "p"}
    assert bx["rows[1].b"] == 1  # the list belongs to the outer Box
    bx = DDBox(default_box_attr={"d": {}}, box_class=Plain)
    assert options_of(bx.x.d) == {"default_box": True, "box_safe_prefix": "p"}


def test_lists_of_a_frozen_box():
    bx = Box(rows=[{"b": {}}], box_class=DDBox, frozen_box=True, box_dots=True, default_box=True) | {"rows[0].c": 1}
    assert bx == {"rows": ({"b": {}, "c": 1},)}
    assert options_of(bx.rows[0]) == {"default_box": True, "box_dots": True, "frozen_box": True}


@pytest.mark.parametrize("make_copy", COPIES)
def test_class_defaults_that_name_another_box_class(make_copy):
    bx = make_copy(Outer(DATA, modify_tuples_box=True))
    bx.new = DATA
    for box in (bx.a, bx.rows[0], bx.rows[1][0], bx.t[0], bx.new):
        assert type(box) is Middle
        assert options_of(box) == {"box_dots": True}
    for box in (bx.a.b, bx.rows[0].b, bx.rows[1][0].b, bx.t[0].b, *nested_boxes(bx.new)):
        assert type(box) is Inner
        assert options_of(box) == {"box_dots": True, "default_box": True, "box_safe_prefix": "inner"}


@pytest.mark.parametrize("frozen", [False, True])
@pytest.mark.parametrize("make_copy", COPIES)
def test_a_passed_box_class_goes_before_the_one_of_the_nested_class(make_copy, frozen):
    bx = make_copy(Box(DATA, box_class=Middle, modify_tuples_box=True, frozen_box=frozen))
    assert {type(box) for box in nested_boxes(bx)} == {Middle}


def test_frozen_by_the_defaults_of_box_class():
    class Frozen(Box):
        _box_defaults = {"frozen_box": True}

    bx = Box(a={"b": {}}, rows=[{}], box_class=Frozen)
    for each in (bx, bx.copy(), bx | {"z": 1}, bx + {"z": 1}):
        each.x = {}
        each.rows.append({})
        for box in (each.a, each.a.b, each.x, *each.rows):
            assert box._box_config["frozen_box"]


def test_lists_are_not_shared_with_other_options():
    source = Box(rows=[{"a": 1}], box_class=Camel)
    target = Camel(rows=source.rows, camel_killer_box=False)
    explicit = Box(rows=source.rows, box_class=Camel, camel_killer_box=False)
    for box, key in ((source, "foo_bar"), (target, "fooBar"), (explicit, "fooBar")):
        box.rows.append({"fooBar": 1})
        assert list(box.rows[-1]) == [key]


def test_options_of_recast_boxes_stay():
    bx = Box(a={"b": {"c": 1}}, box_class=DDBox, box_recast={"a": Plain})
    assert type(bx.a) is Plain
    assert options_of(bx.a) == {}
    assert type(bx.a.b) is DDBox
    assert bx.a.b.missing == {}


@pytest.mark.parametrize("box_class", [ConfigBox, DDBox])
def test_defaults_with_another_box_class_hold_no_options(box_class):
    bx = Box(default_box=True, box_dots=True, box_class=box_class)
    bx["a.b"].c = 1
    bx["l[1].d"].e = 2
    assert bx == {"a": {"b": {"c": 1}}, "l": [None, {"d": {"e": 2}}]}
    assert type(bx.a) is type(bx.a.b) is box_class
    bx = Box(default_box=True, default_box_attr=lambda: {"hits": {"x": 0}}, box_class=box_class)
    bx.user.hits.x += 1
    assert bx == {"user": {"hits": {"x": 1}}} and type(bx.user) is box_class
    assert bx.get("other") == {"hits": {"x": 0}}


class Rows(BoxList):
    def add(self, **row):
        list.append(self, self.box_options["box_class"](row, **self.box_options))


@pytest.mark.parametrize("box_class", [ConfigBox, DDBox])
def test_box_options_hold_no_data(box_class):
    """With another box_class they also say which options nobody passed, which became a key of the Box"""
    bx = Box(rows=Rows([{"a": 1}]), box_class=box_class)
    bx.rows.add(b=2)
    assert bx.rows == [{"a": 1}, {"b": 2}] and type(bx.rows[1]) is box_class
    assert bx.rows[1]._box_config["box_dots"] is (box_class is DDBox)
    assert Box({"c": 3}, **bx.rows.box_options) == {"c": 3}


@pytest.mark.parametrize("protocol", range(pickle.HIGHEST_PROTOCOL + 1))
def test_pickled_lists_only_have_options_of_box(protocol):
    """Box 8 puts everything else in box_options into the Boxes of the list"""
    rows = Box(rows=[{"a": 1}], box_class=DDBox).rows
    assert set(rows.__reduce_ex__(protocol)[2]["box_options"]) == set(BOX_PARAMETERS)
    again = pickle.loads(pickle.dumps(rows, protocol))
    assert again.box_options == rows.box_options and again.__dict__.keys() == rows.__dict__.keys()
    again.append({"b.c": 2})
    assert again == [{"a": 1}, {"b": {"c": 2}}]


class Nested(Box):
    pass


@pytest.mark.parametrize("box_class", [Nested, ConfigBox, DDBox])
@pytest.mark.parametrize("lookup", [Box.__getitem__, Box.get, getattr])
def test_missing_path_with_another_box_class(box_class, lookup):
    for path in ("a.b", "a.b.c", "a[0].b", "x.a.b"):
        b = Box(x={}, default_box=True, box_dots=True, box_class=box_class)
        expected = b.copy()
        expected[f"{path}.key"] = 1
        child = lookup(b, path)
        assert b == {"x": {}} and type(child) is box_class
        child.key = 1
        assert b == expected
        assert b[path] is child
        assert child._box_config["box_class"] is box_class


def test_missing_path_has_the_same_classes_as_the_chained_form():
    class Inner(Box):
        pass

    class Middle(Box):
        _box_defaults = {"box_class": Inner}

    class Outer(Box):
        _box_defaults = {"box_class": Middle}

    path = Outer(default_box=True, box_dots=True)
    path["a.b"].c = 1
    chained = Outer(default_box=True, box_dots=True)
    chained["a"]["b"].c = 1
    for bx in (path, chained):
        assert (type(bx.a), type(bx.a.b)) == (Middle, Inner)
