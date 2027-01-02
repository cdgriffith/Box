#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""A Box that is assigned or appended goes on sharing its BoxLists with the one that was assigned, other copies don't"""

import copy
from typing import Any

import pytest

from box import Box, BoxList, ConfigBox, DDBox


def lists(value):
    """The ids of all BoxLists in it"""
    found = {id(value)} if isinstance(value, BoxList) else set()
    for item in value if isinstance(value, BoxList) else value.values() if isinstance(value, Box) else ():
        found |= lists(item)
    return found


def setitem(container, key, value):
    container[key] = value
    return container


def call(container, method, *args, **kwargs):
    getattr(container, method)(*args, **kwargs)
    return container


def test_tree_of_boxes_that_are_appended_to_each_other():
    nodes = {number: Box(id=number, children=[]) for number in range(5)}
    for number in range(1, 5):
        nodes[(number - 1) // 2].children.append(nodes[number])
    two, three, four = ({"id": number, "children": []} for number in (2, 3, 4))
    assert nodes[0] == {"id": 0, "children": [{"id": 1, "children": [three, four]}, two]}


ASSIGNED = {
    "item": lambda box: setitem(Box(), "a", box),
    "attribute": lambda box: call(Box(), "__setattr__", "a", box),
    "setdefault": lambda box: call(Box(), "setdefault", "a", box),
    "recast": lambda box: setitem(Box(box_recast={"a": Box}), "a", box),
    "path": lambda box: setitem(Box(a={}, box_dots=True), "a.b", box),
    "append": lambda box: call(BoxList(), "append", box),
    "insert": lambda box: call(BoxList([1]), "insert", 0, box),
    "extend": lambda box: call(BoxList(), "extend", [box]),
    "+=": lambda box: BoxList().__iadd__([box]),
    "list item": lambda box: setitem(BoxList([1]), 0, box),
    "slice": lambda box: setitem(BoxList([1]), slice(0, 1), [box]),
}


@pytest.mark.parametrize("name", ASSIGNED)
def test_assigned_box_shares_its_lists(name):
    options: dict[str, Any] = {"recast": {"box_recast": {"a": Box}}, "path": {"box_dots": True}}.get(name, {})
    box = Box(rows=[1], n={"m": {"rows": [{"x": []}]}}, **options)
    stored = ASSIGNED[name](box)
    assert lists(box) <= lists(stored) and len(lists(box)) == 3
    box.n.m.rows[0].x.append(5)
    assert str(box) in str(stored)
    # Nothing is left behind: copies of both have their own lists, and only the lists are shared
    for copied in (stored.copy(), copy.deepcopy(stored), box.copy()):
        assert not lists(copied) & lists(box)
    box.new = 1
    box.n.new = 1
    assert "new" not in str(stored)


@pytest.mark.parametrize("cls", [DDBox, ConfigBox])
def test_lists_with_other_options_are_copied(cls):
    box = Box(rows=[{"a": 1}])
    stored = setitem(cls(), "a", box)
    assert type(stored.a.rows[0]) is cls and not lists(stored) & lists(box)


COPIED = {
    "copy": lambda box: box.copy(),
    "Box": lambda box: Box(box),
    "keyword": lambda box: Box(a=box),
    "in a dict": lambda box: setitem(Box(), "a", {"b": box}),
    "in a list": lambda box: setitem(Box(), "a", [box]),
    "BoxList": lambda box: BoxList([box]),
    "list +": lambda box: BoxList() + [box],
    "list *=": lambda box: BoxList([box]).__imul__(2),
    "|": lambda box: Box() | {"a": box},
    "+": lambda box: Box() + {"a": box},
    "dict |": lambda box: {"a": box} | Box(),
    "|=": lambda box: Box().__ior__({"a": box}),
    "+=": lambda box: Box().__iadd__({"a": box}),
    "-": lambda box: box - {},
    "update": lambda box: call(Box(), "update", {"a": box}, b=box),
    "update pairs": lambda box: call(Box(), "update", [("a", box)]),
    "update path": lambda box: call(Box(a={}, l=[{}], box_dots=True), "update", {"a.b": box, "l[0].b": box}),
    "merge": lambda box: call(Box(), "merge_update", {"a": box}, b=box),
    "merge pairs": lambda box: call(Box(), "merge_update", [("a", box)]),
    "extend": lambda box: call(Box(a=[1]), "merge_update", {"a": [box]}, box_merge_lists="extend"),
    "unique": lambda box: call(Box(a=[1]), "merge_update", {"a": [box]}, box_merge_lists="unique"),
    "merge lists": lambda box: call(Box(a=[1]), "merge_update", {"a": [box, box]}, box_merge_lists="merge"),
}


@pytest.mark.parametrize("options", [{}, {"box_dots": True}])
@pytest.mark.parametrize("name", COPIED)
def test_copies_have_their_own_lists(name, options):
    box = Box(rows=[1], n={"m": {"rows": [{"x": []}]}}, **options)
    result = COPIED[name](box)
    assert lists(result) and not lists(result) & lists(box)
    assert str(box["rows"]) in str(result)


def test_update_in_the_setitem_of_a_class_does_not_end_the_copying():
    class Logged(Box):
        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            if key == "first":
                self.update(second=1)

    box = Box(rows=[1])
    logged = Logged()
    logged.update({"first": 1, "a": box, "b": {"c": box}})
    assert not lists(logged) & lists(box)


@pytest.mark.parametrize("how", ["extend", "unique", "merge"])
def test_merged_list_items_are_stored_once(how):
    """A class can change what it stores, doing that twice would change it again"""

    class Counted(Box):
        def __setitem__(self, key, value):
            super().__setitem__(key, value + 1 if type(value) is int else value)

    item = Counted(n=1, rows=[])
    for data in ({"rows": [{"n": 1}]}, {"rows": [item]}, {"rows": BoxList([{"n": 1}])}):
        result = Counted(rows=[])
        result.merge_update(data, box_merge_lists=how)
        assert result.rows[0].n == Counted(rows=data["rows"]).rows[0].n
        assert not lists(result) & lists(item)


def test_intact_boxes_stay_the_same_object_in_an_update():
    box, target = Box(a=1), Box(n={}, rows=[1], box_dots=True, box_intact_types=(Box,))
    target.update({"n.a": box})
    target.merge_update({"rows": [box]}, box_merge_lists="extend")
    target.merge_update({"rows": [box]}, box_merge_lists="merge")
    assert target.n.a is target.rows[0] is target.rows[1] is box


def test_box_in_itself_is_updated_through_a_path():
    box = Box(rows=[1])
    dict.__setitem__(box, "me", box)
    target = Box(n={}, box_dots=True)
    target.update({"n.a": box})
    assert target.n.a == {"rows": [1], "me": {"rows": [1]}} and target.n.a.rows is not box.rows
