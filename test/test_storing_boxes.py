#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""How a Box that is stored shares its BoxLists must not show: not in a subclass, the original or another thread"""

import gc
import pickle
import sys
import threading
import weakref
from collections import UserDict

import pytest

from box import Box, BoxList, ConfigBox
from box.converters import BOX_PARAMETERS


class Proxy:
    """Like a LocalProxy of werkzeug or an ObjectProxy of wrapt: what its object has, its class has not"""

    def __init__(self, wrapped):
        self.__dict__["wrapped"] = wrapped

    def __getattr__(self, name):
        return getattr(self.wrapped, name)

    def __getitem__(self, key):
        return self.wrapped[key]


@pytest.mark.parametrize("method", ["update", "merge_update"])
def test_update_from_a_proxy(method):
    source = Box(a=1, rows=[1])
    for proxy in (weakref.proxy(source), Proxy(source), Proxy({"a": 1, "rows": [1]})):
        box = Box()
        getattr(box, method)(proxy)
        assert box == {"a": 1, "rows": [1]} and box.rows is not source.rows


@pytest.mark.parametrize("cls", [Box, ConfigBox])
def test_keys_added_while_a_class_with_its_own_getitem_is_read(cls):
    class Growing(cls):
        """Adds a key as another thread can do between two lookups"""

        def __getitem__(self, item, _ignore_default=False):
            dict.__setitem__(self, len(self), 0)
            return super().__getitem__(item, _ignore_default=_ignore_default)

    assert Growing(a=1, b=2).to_dict() == {"a": 1, "b": 2}
    for method in ("update", "merge_update"):
        box = Box()
        getattr(box, method)(Growing(a=1, b=2))
        assert box == {"a": 1, "b": 2}


@pytest.mark.skipif(sys.implementation.name == "pypy", reason="threads can switch anywhere")
def test_keys_added_while_a_box_is_stored_at_a_path():
    source, box, done = Box({str(i): i for i in range(300)}), Box(n={}, l=[], box_dots=True), threading.Event()

    def add_and_remove_keys():
        while not done.is_set():
            for i in range(100):
                dict.__setitem__(source, f"new{i}", i)
            for i in range(100):
                dict.__delitem__(source, f"new{i}")

    interval, thread = sys.getswitchinterval(), threading.Thread(target=add_and_remove_keys)
    sys.setswitchinterval(1e-6)
    thread.start()
    try:
        for _ in range(50):
            box.update({"n.x": source})
            box.merge_update({"l": [source]}, box_merge_lists="merge")
    finally:
        done.set()
        thread.join()
        sys.setswitchinterval(interval)
    assert box.n.x["299"] == box.l[0]["299"] == 299


class Split(Box):
    """Takes the keywords that are no options as data"""

    def __init__(self, *args, **kwargs):
        options = {name: kwargs.pop(name) for name in list(kwargs) if name in BOX_PARAMETERS}
        super().__init__(*args, **options)
        for key, value in kwargs.items():
            self[key.lower()] = value


class Prepared(Box):
    """Changes its data first, and appends and assigns other Boxes meanwhile"""

    def __init__(self, data=(), **options):
        other = Box(box=Box(rows=[1]))
        other.again = other.box
        BoxList().append(other)
        super().__init__({"rows": [], **dict(data)}, **options)


class AsKeywords(Box):
    def __init__(self, data=(), **options):
        super().__init__(**dict(data), **options)


class NothingPassedOn(Box):
    def __new__(cls, *args, **kwargs):
        return super().__new__(cls)


def make(*args, **kwargs):
    assert set(BOX_PARAMETERS).issuperset(kwargs)
    return Box(*args, **kwargs)


@pytest.mark.parametrize("box_class", [Split, Prepared, AsKeywords, NothingPassedOn, make])
def test_stored_boxes_share_their_lists_in_any_class(box_class):
    cls = Box if box_class is make else box_class
    source = cls({"rows": [1], "n": {"rows": []}}, box_class=box_class)
    target = cls({"rows": []}, box_class=box_class)
    target.a = source
    target.rows.append(source)
    recast = Box(box_class=box_class, box_recast={"a": cls})
    recast.a = cls({"rows": [1]}, box_class=box_class, box_recast={"a": cls})
    source.rows.append(2)
    source.n.rows.append(3)
    expected = {"rows": [1, 2], "n": {"rows": [3]}}
    assert target == {"a": expected, "rows": [expected]}
    assert target.copy().a.rows is not source.rows and Box(source).rows is not source.rows
    assert recast.a == {"rows": [1]}


def test_class_that_cannot_store_a_box_leaves_nothing_behind():
    class Refuses(Box):
        def __init__(self, *args, **kwargs):
            if args and "no" in args[0]:
                raise ValueError("no")
            super().__init__(*args, **kwargs)

    source = Refuses(rows=[1])
    source.no = 1
    for store in (Refuses().setdefault, lambda key, value: BoxList(box_class=Refuses).append(value)):
        with pytest.raises(ValueError, match="no"):
            store("a", source)
    assert Box(source).rows is not source.rows


def test_options_that_a_class_keeps_share_no_lists_later():
    """What tells a copy to share its lists must not count again for the Boxes that the class makes with its options"""

    class Keeping(Box):
        def __init__(self, *args, **options):
            super().__init__(*args, **options)
            object.__setattr__(self, "options", options)

    box, source = Keeping(), Keeping(rows=[1])
    box.a = source
    assert box.a.rows is source.rows
    assert Keeping(source, **box.a.options).rows is not source.rows
    namespace = box.a.options["box_namespace"]
    assert namespace == ("a",) and type(pickle.loads(pickle.dumps(namespace))) is tuple


def test_class_that_does_not_pass_on_its_options_shares_lists():
    class Fixed(Box):
        def __init__(self, data=(), **options):
            super().__init__(data, box_dots=True)

    source, rows = Fixed({"rows": [1]}), BoxList(box_class=Fixed)
    rows.append(source)
    assert rows[0].rows is source.rows and Fixed(source).rows is not source.rows


@pytest.mark.parametrize("namespace", [False, ("top",)])
def test_stored_boxes_keep_the_box_namespace(namespace):
    box = Box(box_namespace=namespace)
    box.a = Box(rows=[1], n={})
    assert type(box.a._box_config["box_namespace"]) is type(box.a.n._box_config["box_namespace"]) is type(namespace)
    assert box.a.n._box_config["box_namespace"] == (namespace and ("top", "a", "n"))


def test_items_that_a_class_adds_without_the_new_of_box():
    class Prefilled(Box):
        _box_defaults = {"box_class": Box}

        def __new__(cls, *args, **options):
            new = dict.__new__(cls)
            dict.update(new, {"a b": {"c": 1}})
            return new

    assert Prefilled(d=2) == {"a b": {"c": 1}, "d": 2} and Prefilled().a_b.c == 1


class Mine(dict):
    pass


@pytest.mark.parametrize("container", [UserDict, Mine])
@pytest.mark.parametrize(
    "store",
    [
        lambda box, data: box.update(data),
        lambda box, data: box.merge_update(data),
        lambda box, data: box.__ior__(data),
        lambda box, data: box | data,
    ],
)
def test_box_at_a_path_in_another_container_stays_the_same(container, store):
    """What isn't a Box or BoxList keeps what it is given, so that must not be a stand-in for the Box"""
    source = Box({"a-b": 1}, rows=[1])
    box = Box(n=container(), box_dots=True, box_intact_types=(Mine,))
    stored = (store(box, {"n.x": source}) or box).n["x"]
    assert stored is source
    assert not [name for name in pickle.loads(pickle.dumps(stored))._box_config if "share" in name]


def test_box_at_a_path_through_a_list_or_tuple_stays_the_same():
    source, rows = Box(rows=[1]), BoxList([UserDict()], box_dots=True)
    box = Box(rows=rows, pair=({"n": UserDict()},), box_dots=True, modify_tuples_box=True)
    box.update({"rows[0].x": source, "pair[0].n.x": source, "pair[0].y": source})
    assert box.rows[0]["x"] is box.pair[0].n["x"] is source
    assert box.pair[0].y == source and box.pair[0].y.rows is not source.rows


def test_box_at_a_path_that_only_the_nested_box_keeps_stays_the_same():
    class Cache(Box):
        _box_defaults = {"box_intact_types": (Box,), "box_dots": True}

    source = Box(rows=[1])
    box = Box(cache=Cache(rows=[0]), box_dots=True, box_intact_types=(Cache,))
    box.update({"cache.x": source, "cache.rows[0]": source})
    assert box.cache.x is box.cache.rows[0] is source
    frozen = Box(cache={"rows": [0]}, box_class=Cache, box_dots=True, frozen_box=True)
    assert (frozen | {"cache.rows[0]": source}).cache.rows[0] is source


def test_frozen_boxes_keep_no_box_that_an_operator_replaced():
    """In state = state | {...} every Box that box_intact_types ever kept stayed in memory"""
    state = Box(now=Box(n=0), frozen_box=True, box_intact_types=(Box,))
    old = weakref.ref(state.now)
    state = state | {"now": Box(n=1)}
    for _ in range(5):  # PyPy takes some rounds when Box is compiled
        gc.collect()
    assert old() is None and state.now.n == 1


def test_update_of_a_path_calls_setitem_once():
    class Counted(Box):
        calls = 0

        def __setitem__(self, key, value):
            Counted.calls += 1
            super().__setitem__(key, value)

    box, source = Counted(n=UserDict(), box_dots=True), Box(rows=[1])
    Counted.calls = 0
    box.update({"n.x": source})
    assert Counted.calls == 1


@pytest.mark.parametrize("name", ["__share_lists", "__unset"])
@pytest.mark.parametrize("value", [1, {"a": 1}])
def test_internal_names_are_keys_like_others(name, value):
    rows = BoxList([1])
    box = Box(rows=rows, **{name: value})
    assert box == {"rows": [1], name: value} and box.rows is not rows


def test_extending_merge_keeps_comments_and_copies_boxes():
    source, incoming = Box(rows=[1]), BoxList([0])
    incoming.append(source)
    incoming.set_comment(1, "second")
    box = Box(rows=[5])
    box.merge_update({"rows": incoming}, box_merge_lists="extend")
    assert box == {"rows": [5, 0, {"rows": [1]}]} and box.rows[2].rows is not source.rows
    assert box.rows.get_comment(2) == {"eol": "second"} and box.rows.get_comment(1) is None
