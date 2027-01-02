#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""What copies, slices and results of operators hold for subclasses whose __init__ or attributes can get in the way"""

import copy
import gc
import pickle
import weakref
from collections import defaultdict, namedtuple
from functools import cached_property
from typing import Any

import pytest

from box import Box, BoxError, BoxList, ConfigBox, DDBox
from box.exceptions import BoxValueError

RESULTS: list[Any] = [
    Box.copy,
    copy.copy,
    copy.deepcopy,
    lambda bx: bx | {},
    lambda bx: bx + {},
    lambda bx: {} | bx,
    lambda bx: {} + bx,
    lambda bx: bx - {},
    lambda bx: bx[:],
]
#: Without ``{} | bx`` and ``{} + bx``, where the nested Boxes come from the right side and are made by their class
COPIES = [make for i, make in enumerate(RESULTS) if i not in (5, 6)]


def results(bx):
    return [make(bx) for make in RESULTS]


class NameDefault(Box):
    def __init__(self, *args, name="none", **options):
        super().__init__(*args, **options)
        self.name = name


class Merged(Box):
    def __init__(self, data=(), **options):
        super().__init__({"port": 80, "debug": False, **dict(data)}, **options)


class Cents(Box):
    def __init__(self, data=(), **options):
        super().__init__({key: value * 100 for key, value in dict(data).items()}, **options)


class Counted(Box):
    _box_defaults = {"box_recast": {"n": lambda value: value + 1}}

    def __init__(self, data=(), **options):
        super().__init__(dict(data), **options)
        object.__setattr__(self, "size", len(self))


@pytest.mark.parametrize("bx", [NameDefault(a=1, name="app"), Merged(port=1), Cents({"a": 1}), Counted({"n": 1})])
def test_results_hold_the_items_whatever_init_makes_of_them(bx):
    for result in results(bx):
        assert type(result) is type(bx) and result == bx and list(result) == list(bx)
    assert bx | {"x": 1} == bx + {"x": 1} == {**bx, "x": 1}
    assert list({"x": 1} | bx) == list({"x": 1} + bx) == ["x", *bx]


def test_a_copy_has_no_default_that_was_deleted():
    bx = Merged(a=1)
    del bx["port"]
    for result in (*results(bx), {"a": 1} | bx):
        assert result == {"debug": False, "a": 1}


def test_copies_keep_what_init_computed():
    assert Counted({"n": 1, "b": 2}).copy().size == 2


@pytest.mark.parametrize("frozen", [False, True])
def test_deep_copy_of_a_class_that_is_only_initialized_once(frozen):
    class Settings(Box):
        only = None
        loaded = False

        def __new__(cls, *args, **options):
            if cls.only is None:
                cls.only = super().__new__(cls, *args, **options)
            return cls.only

        def __init__(self, *args, **options):
            if not Settings.loaded:
                Settings.loaded = True
                super().__init__(*args, box_class=Box, **options)

    settings, mine = Settings({"a": {"b": 1}}, frozen_box=frozen, default_box=True), Box(c=1)
    for result in (*results(settings), copy.deepcopy(settings)):
        assert result == settings and result is not settings
        if frozen:
            with pytest.raises(BoxError, match="frozen"):
                result.mine = mine
        else:
            result.mine = mine
            assert result.mine is not mine and result.mine.missing == {}


class Node(Box):
    _box_defaults = {"box_class": Box}

    def __init__(self, other, **data):
        super().__init__(**data)
        object.__setattr__(self, "other", other)


def test_boxes_in_attributes_are_not_copied():
    left = Node(None, name="left", width=1)
    right = Node(left, name="right", width=2)
    object.__setattr__(left, "other", right)
    made = [make(left) for make in RESULTS if make is not copy.deepcopy]
    for result in (*made, left - {"width": 1}, left[:1], {"height": 3} | left):
        assert type(result) is Node and result.name == "left" and result.other is right


def test_deep_copy_also_copies_the_boxes_in_attributes():
    left = Node(None, name="left")
    object.__setattr__(left, "other", Node(left, name="right"))
    result = copy.deepcopy(left)
    assert result.other.name == "right" and result.other is not left.other
    assert result.other.other is result


class Rows(BoxList):
    source: str

    @cached_property
    def total(self):
        return sum(row.amount for row in self)


def test_cached_properties_of_a_box_list_are_computed_again():
    rows = Rows([{"amount": 1}, {"amount": 2}])
    rows.source = "file"
    assert rows.total == 3
    assert rows[:1].total == rows[::2].total == 1
    assert (rows + [{"amount": 3}]).total == (rows * 2).total == 6
    copies: list[Any] = [rows.copy(), copy.deepcopy(rows), pickle.loads(pickle.dumps(rows)), DDBox(rows=rows).rows]
    for result in copies:
        result.append({"amount": 4})
        assert type(result) is Rows and result.total == 7 and result.source == "file"
    assert rows.total == 3


class Percent(BoxList):
    def __init__(self, values=(), **options):
        super().__init__([value * 100 for value in values], **options)


def test_results_of_a_box_list_whose_init_changes_the_items():
    rows = Percent([1, 2])
    for result in (rows + [], rows * 1, rows.copy(), rows[:], copy.deepcopy(rows), pickle.loads(pickle.dumps(rows))):
        assert type(result) is Percent and result == rows == [100, 200]
    assert rows + [3] == [100, 200, 3] and rows * 2 == [100, 200, 100, 200]


def test_slices_and_differences_have_a_cached_property_of_their_items():
    class Order(Box):
        @cached_property
        def total(self):
            return sum(self.values())

    order = Order(tea=1, cake=2)
    assert order.total == 3
    made: list[Any] = [order[:], order[:1], order - {"tea": 1}, order.copy(), order | {"tea": 5}]
    assert [result.total for result in made] == [3, 1, 2, 3, 7]


@pytest.mark.parametrize("copied", [Box.copy, copy.deepcopy, lambda bx: bx | {}, lambda bx: bx[:], lambda bx: bx - {}])
def test_an_init_that_copies_the_box(copied):
    calls = []

    class Config(Box):
        def __init__(self, *args, **options):
            calls.append(1)
            super().__init__(*args, **options)
            object.__setattr__(self, "original", copied(self))

    config = Config({"a": {"b": {"c": 1}}})
    config.a.b.c = 2
    assert config.original == {"a": {"b": {"c": 1}}} and config.copy() == config
    assert len(calls) < 200
    assert "__in_init" not in str(vars(config))


def test_init_of_a_copy_finds_no_default_for_a_missing_key():
    class Config(Box):
        _box_defaults = {"default_box": True}

        def __init__(self, data=(), **options):
            object.__setattr__(self, "source", (data or {}).get("source"))
            super().__init__(data, **options)

    config = Config({"a": None, "b": {}})
    config.c = None
    for result in results(config):
        assert result == config and result.source is None and result.missing == {}


def test_difference_has_the_keys_that_only_the_class_has():
    class Order(Box):
        def __iter__(self):
            return iter([*self.keys(), "total"])

        def __getitem__(self, item, _ignore_default=False):
            return sum(self.values()) if item == "total" else super().__getitem__(item, _ignore_default=_ignore_default)

    assert Order(tea=1, cake=2) - {"tea": 1} == {"cake": 2, "total": 3}


@pytest.mark.parametrize("options", [{}, {"box_class": Box}])
def test_init_that_changes_what_is_in_its_data(options):
    """It gets its own Boxes and lists, so neither the original nor the result changes"""

    class App(Box):
        def __init__(self, data=(), **kwargs):
            data = data or {}
            if "db" in data:
                data["db"].setdefault("port", 5432)
                data["rows"][0].append("seen")
            super().__init__(data, **{**kwargs, **options})

    app = App({"db": {"host": "h"}, "rows": [["a"]], "x": 1})
    app.rows[0].set_comment(0, "first")
    assert app - {"db": {"port": 0}, "x": 0} == {"db": {"host": "h"}, "rows": [["a", "seen"]]}
    del app.db.port
    before = app.to_dict()
    for result in (*results(app), app[:2], app | {"y": 1}):
        assert app == before and result.db == {"host": "h"}
        assert result.rows == [["a", "seen"]] and result.rows[0].get_comment(0) == {"eol": "first"}


class Config(Box):
    """The usual ways of a class to keep something, and to change what it is given"""

    def __init__(self, data=None, *, path=None, **options):
        data = {key: value * 100 if type(value) is int else value for key, value in (data or {}).items()}
        options["default_box"] = True
        super().__init__({"port": 80, **data}, **options)
        object.__setattr__(self, "path", path)
        object.__setattr__(self, "log", [])
        object.__setattr__(self, "seen", {"port"})
        object.__setattr__(self, "by_id", {row.id: row for row in self.get("rows", []) if isinstance(row, Box)})
        object.__setattr__(self, "save", self._save)
        object.__setattr__(self, "handlers", {"save": self._save})
        object.__setattr__(self, "root", self)

    def _save(self):
        self["saved"] = True


def config():
    bx = Config({"debug": 1, "db": {"n": 1}, "rows": [{"id": "x"}, [{"id": "y"}]]}, path="app.yml")
    bx.log.append("made")
    del bx["port"], bx.db["port"], bx.rows[0]["port"]
    object.__setattr__(bx.db, "path", "db.yml")
    object.__setattr__(bx.rows[0], "path", "row.yml")
    return bx


@pytest.mark.parametrize("make", COPIES)
def test_copies_have_the_attributes_and_items_of_the_original_on_every_level(make):
    bx = config()
    before = bx.to_dict()
    result = make(bx)
    assert result == bx and result.missing == result.db.missing == result.rows[0].missing == {"port": 80}
    assert [type(each) for each in (result, result.db, result.rows[0], result.rows[1][0])] == [Config] * 4
    assert [each.path for each in (result, result.db, result.rows[0], result.rows[1][0])] == [
        "app.yml",
        "db.yml",
        "row.yml",
        None,
    ]
    assert result.log == ["made"] and result.root is result and result.by_id["x"] is result.rows[0]
    result.log.append("changed")
    result.seen.add("changed")
    result.by_id["x"].id = "z"
    result.__dict__["save"]()
    result.handlers["save"]()
    result.db.__dict__["save"]()
    assert result.saved is result.db.saved is True
    assert bx == before and bx.log == ["made"] and bx.seen == {"port"}


def test_results_keep_the_class_of_a_nested_box():
    class Database(Box):
        pass

    class App(Box):
        def __setitem__(self, key, value):
            if key == "db":
                return dict.__setitem__(self, key, Database(value, default_box=True))
            super().__setitem__(key, value)

    for bx in (App(db={"host": "h"}), Box(db={"host": "h"}, box_recast={"db": Database})):
        for result in results(bx):
            assert type(result.db) is Database and result.db.host == "h"
    made = Box(default_box=True, default_box_attr=lambda: DDBox(a={"b": 1}))
    made.x.y = 1
    for result in [make(made) for make in COPIES]:
        assert type(result.x) is DDBox and result.x["a.b"] == 1


@pytest.mark.parametrize("make", COPIES)
def test_setitem_is_not_called_for_the_items_of_a_copy(make):
    class Doubled(Box):
        def __setitem__(self, key, value):
            if self.__dict__.get("closed"):
                raise TypeError("closed")
            super().__setitem__(key, value * 2)

    bx = Doubled(a=1)
    assert make(bx) == {"a": 2}
    if make in COPIES[:3]:
        bx.__dict__["closed"] = True
        assert make(bx) == {"a": 2}


@pytest.mark.parametrize("make", COPIES)
def test_listed_attributes_of_a_nested_box_are_not_shared(make):
    class Cached(Box):
        _box_internal_attrs = ("cache",)

        def __init__(self, *args, **options):
            super().__init__(*args, **options)
            self.cache = {}

    bx = Cached(db={"host": "h"}, rows=[{"a": 1}])
    bx.cache["size"] = bx.db.cache["size"] = bx.rows[0].cache["size"] = 1
    result = make(bx)
    assert result.cache == result.db.cache == result.rows[0].cache == {"size": 1}
    result.db.cache["size"] = result.rows[0].cache["size"] = 2
    assert bx.db.cache == bx.rows[0].cache == {"size": 1}
    assert (result.cache is bx.cache) == (make is not copy.deepcopy)


def test_subtraction_and_results_of_a_dict_do_not_write_to_listed_attributes():
    class Logged(Box):
        _box_internal_attrs = ("changes",)

        def __init__(self, *args, **options):
            self.changes = []
            super().__init__(*args, **options)

        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            self.changes.append(key)

    bx = Logged(a=1, b=2)
    made: list[Any] = [bx - {"a": 1}, {"c": 3} | bx, {"c": 3} + bx]
    for result in made:
        assert bx.changes == ["a", "b"]
        assert result.changes[:2] == ["a", "b"]


def test_class_that_only_reads_its_items_differently():
    class Shouting(Box):
        def __getitem__(self, item, _ignore_default=False):
            value = super().__getitem__(item, _ignore_default=_ignore_default)
            return value.upper() if isinstance(value, str) else value

    bx = Shouting(a="x")
    for result in (*[make(bx) for make in COPIES], Shouting(bx)):
        assert dict.__getitem__(result, "a") == "x" and result["a"] == "X"


def test_copies_of_boxes_that_contain_themselves():
    """As copy.deepcopy() does it: what refers to the Box refers to the copy there"""
    bx = Box(a={"b": 1}, rows=[{"c": 1}], box_intact_types=(set,))
    dict.__setitem__(bx.a, "up", bx)
    bx.rows.append(bx.rows)
    for make in COPIES:
        result = make(bx)
        assert result.rows[1] is result.rows is not bx.rows and result.rows[0] is not bx.rows[0]
        assert result.a.b == 1 and (make is COPIES[-2] or result.a.up is result)


@pytest.mark.parametrize("make", COPIES)
@pytest.mark.parametrize("namespace", [False, ("top",)])
def test_namespace_of_what_is_in_a_copy(make, namespace):
    bx = Box(a={"b": {}}, rows=[{"c": {}}, [{}]], box_namespace=namespace)
    result = make(bx)
    top = result._box_config["box_namespace"]
    assert top is False if namespace is False else top in ((), namespace)
    found = [result.a, result.a.b, result.rows[0], result.rows[0].c, result.rows[1][0]]
    names = [("a",), ("a", "b"), ("rows",), ("rows", "c"), ("rows",)]
    for each, name in zip(found, names):
        assert each._box_config["box_namespace"] == (namespace is not False and (*top, *name))


def test_attributes_of_a_list():
    class Listing(BoxList):
        def __init__(self, client, rows=(), **options):
            super().__init__(rows, **options)
            self.client = client
            self.seen = {"first": self[0]} if rows else {}
            self.whole = self

    client = object()
    rows = Listing(client, [{"a": 1}, {"a": 2}])
    for result in (rows.copy(), rows[:], rows + [3], rows * 2, Box(rows=rows).rows, DDBox(rows=rows).rows):
        assert type(result) is Listing and result.client is client
        result.seen["new"] = 1
    assert list(rows.seen) == ["first"]
    assert rows.copy().whole is not rows and rows[:].whole is not rows
    copied = rows.copy()
    assert copied.seen["first"] is copied[0] is not rows[0]


def test_the_helper_of_a_box_as_cached_property():
    """What README says for an object that belongs to one Box"""

    class Api:
        def __init__(self, owner):
            self.owner = owner

    class WithApi(Box):
        @cached_property
        def api(self):
            return Api(self)

    bx = WithApi(a=1)
    assert bx.api is bx.api and bx.api.owner is bx
    for result in results(bx):
        assert result.api.owner is result


def test_subtraction_does_not_store_the_other_side():
    """What the class writes its changes to, such as a file, is an attribute. It held only the subtracted keys then"""

    class File:
        written: Any = None

    class SavesItself(Box):
        def __init__(self, data, file=None, **options):
            super().__init__(data, box_class=Box, **options)
            object.__setattr__(self, "file", file)

        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            if self.__dict__.get("file"):
                self.file.written = self.to_dict()

    file = File()
    bx: Any = SavesItself({"host": "h", "password": "p", "newKey": 1}, file, camel_killer_box=True)
    for other in ({"password": 0, "newKey": 0}, Box(password=0, newKey=0), {"password": 0, "new_key": 0}):
        result = bx - other
        assert type(result) is SavesItself and result == {"host": "h"}
    bx -= {"password": 0}
    assert bx == {"host": "h", "new_key": 1} and file.written is None
    dotted = SavesItself({"HOST": {"a": 1, "b": 1}}, file, box_dots=True)
    assert dotted - {"HOST.a": 0} == {"HOST": {"b": 1}} and dotted - {"host": 0} == dotted
    assert file.written is None


@pytest.mark.parametrize("listed", [(), ("saved",)])
def test_subtraction_does_not_save_the_right_side(listed):
    """It is read by a Box of the same class, which is not the one that the attributes of this one belong to"""

    class Saving(Box):
        _box_internal_attrs = listed
        _box_defaults = {"camel_killer_box": True}

        def __init__(self, *args, saved=None, **options):
            object.__setattr__(self, "saved", None)
            super().__init__(*args, **options)
            object.__setattr__(self, "saved", saved)

        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            if self.saved is not None:
                self.saved.write(dict(self))

    class File:
        content = None

        def write(self, content):
            self.content = content

    file = File()
    bx = Saving({"aB": 1, "b": 2, "n": {"cD": 1, "e": 2}}, saved=file)
    other = {"aB": None, "x": 1, "n": {"cD": 1}}
    assert bx - other == bx - Box(other) == {"b": 2, "n": {"e": 2}}
    bx -= other
    assert bx == {"b": 2, "n": {"e": 2}} and file.content is None


@pytest.mark.parametrize("base, name", [(Box, "name"), (ConfigBox, "name"), (ConfigBox, "NAME")])
def test_subtraction_of_values_that_the_class_rejects(base, name):
    class Record(base):
        def __setitem__(self, key, value):
            if key.lower() == "name" and not isinstance(value, str):
                raise ValueError("name must be a str")
            super().__setitem__(key, value)

    record = Record(id=1, name="a")
    assert record - {name: None} == record - Box({name: 5}) == {"id": 1}
    record = Record({"userId": 1, "name": "a"}, camel_killer_box=True)
    assert record - {name: None, "userId": 0} == {}


def test_subtraction_from_a_class_that_changes_or_indexes_its_keys():
    class LowerCase(Box):
        def __init__(self, *args, path=None, **options):
            super().__init__(*args, **options)
            object.__setattr__(self, "path", path)

        def __setitem__(self, key, value):
            super().__setitem__(key.lower(), value)

    class Indexed(Box):
        def __init__(self, *args, **options):
            object.__setattr__(self, "names", set())
            super().__init__(*args, **options)

        def __contains__(self, item):
            return item in self.names

        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            self.__dict__.get("names", set()).add(key)

    data = {"host": 1, "port": 2, "db": {"user": 1, "name": 2}}
    assert LowerCase(data, path="app.yml") - {"HOST": 0} == {"port": 2, "db": {"user": 1, "name": 2}}
    for cls in (LowerCase, Indexed):
        assert cls(data) - {"host": 0} == {"port": 2, "db": {"user": 1, "name": 2}}
        assert cls(data) - {"db": {"user": 0}} == {"host": 1, "port": 2, "db": {"name": 2}}


@pytest.mark.parametrize("base", [Box, ConfigBox])
@pytest.mark.parametrize("name", ["__getitem__", "get", "__contains__"])
@pytest.mark.parametrize("stores", [False, True])
def test_subtraction_from_a_class_that_reads_with_an_attribute(base, name, stores):
    """The Box that `other` is read by has no attributes, so this class can't look up a key in it"""

    class Reading(base):
        def __init__(self, *args, **options):
            object.__setattr__(self, "names", set())
            super().__init__(*args, **options)

    def read(self, key, *args, **kwargs):
        found = getattr(base, name)(self, key, *args, **kwargs)
        if name != "__contains__" or not found:
            self.names.add(key)
        return found

    setattr(Reading, name, read)
    if stores:
        setattr(Reading, "__setitem__", lambda self, key, value: base.__setitem__(self, key, value))
    box = Reading({"a": {"b": 0, "c": 2}, "d": 0, "e": 5}, box_dots=True)
    other = {"a": {"b": 0}, "d": 0}
    assert box - other == box - Box(other) == box - Reading(other) == {"a": {"c": 2}, "e": 5}
    box -= other
    assert box == {"a": {"c": 2}, "e": 5}


@pytest.mark.parametrize("make", RESULTS)
def test_copy_while_another_thread_updates_the_box(make):
    """update() puts a mark in the options for a while. Here it is done when a copy reads them"""

    class Name(str):
        def __getitem__(self, index):
            bx._box_config["__copied"] = {}
            return super().__getitem__(index)

        def __eq__(self, other):
            bx.__dict__.setdefault("added", 1)
            return super().__eq__(other)

        __hash__ = str.__hash__

    bx = Box(a=1)
    bx._box_config[Name("mine")] = 1
    bx.__dict__[Name("other")] = 2
    assert make(bx) == {"a": 1}


@pytest.mark.parametrize("make", [Box.copy, copy.deepcopy, lambda bx: bx | {}])
def test_copy_while_another_thread_adds_a_key(make):
    class Key(str):
        def __hash__(self):
            dict.__setitem__(bx, "added", 1)
            return super().__hash__()

        __eq__ = str.__eq__

    bx = Box(b=2)
    dict.__setitem__(bx, Key("a"), 1)
    dict.__delitem__(bx, "added")
    assert {"b": 2, "a": 1}.items() <= make(bx).items()


def test_slice_while_another_thread_deletes_a_key():
    class Key(str):
        def __hash__(self):
            dict.pop(bx, "gone", None)
            return super().__hash__()

        __eq__ = str.__eq__

    bx = Box(b=2)
    dict.__setitem__(bx, Key("a"), 1)
    dict.__setitem__(bx, "gone", 3)
    assert bx[:] == {"b": 2, "a": 1, "gone": 3}


def test_frozen_box_does_not_keep_the_boxes_of_results():
    class Track(Box):
        pass

    frozen = Box(a=Track(x=1), frozen_box=True, box_intact_types=(Track,))
    kept = [weakref.ref((frozen | {"b": Track(y=1)}).b) for _ in range(3)]
    copied = copy.deepcopy(frozen)
    kept.append(weakref.ref(frozen.a))
    del frozen
    for _ in range(5):  # PyPy takes some rounds when Box is compiled
        gc.collect()
    assert [ref() for ref in kept] == [None] * 4 and copied.a.x == 1


@pytest.mark.parametrize("make", [make for make in RESULTS if make is not RESULTS[7]])
def test_cached_property_of_another_package(make):
    """Of Django for example. It has the same way to work, but isn't a functools.cached_property"""

    class lazy:
        def __init__(self, function):
            self.function = function

        def __get__(self, obj, owner=None):
            value = obj.__dict__[self.function.__name__] = self.function(obj)
            return value

    class Order(Box):
        @lazy
        def total(self):
            return sum(self.values())

        @property
        def note(self):
            return self.__dict__["note"]

    order = Order(tea=1, cake=2)
    order.__dict__["note"] = "fragile"
    assert order.total == 3 and "total" in order.__dict__
    result = make(order)
    assert "total" not in result.__dict__ and result.total == 3 and result.note == "fragile"
    assert (order | {"tea": 5}).total == 7 and order[:1].total == 1 and (order - {"tea": 1}).total == 2


class Tree(Box):
    def __init__(self, *args, **options):
        object.__setattr__(self, "listeners", defaultdict(list))
        object.__setattr__(self, "found", [{"self": self}, {1}])
        super().__init__(*args, **options)

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        child = dict.get(self, key)
        if isinstance(child, Tree):
            object.__setattr__(child, "parent", weakref.ref(self, print))
            object.__setattr__(child, "listeners", self.listeners)


@pytest.mark.parametrize("make", COPIES)
def test_what_is_in_the_attributes_of_a_copy(make):
    tree = Tree(a={"b": {"x": 1}})
    tree.listeners["x"].append("first")
    tree.found.extend([tree.found, {tree.copy}])
    result = make(tree)
    assert result.a.parent() is result and result.a.b.parent() is result.a
    assert result.a.parent.__callback__ is print
    assert result.listeners is result.a.listeners
    result.listeners["x"].append("second")
    result.found[1].add(2)
    assert tree.listeners == {"x": ["first"]} and tree.found[1] == {1}
    assert result.found[0]["self"] is result and result.found[2] is result.found


@pytest.mark.parametrize("make", [make for make in RESULTS if make is not copy.deepcopy])
def test_immutable_dict_as_attribute(make):
    """Such as a frozendict, or the ImmutableDict of Werkzeug. A dict or list in it can't be replaced by its copy"""

    class Immutable(dict):
        def __setitem__(self, key, value):
            raise TypeError("immutable")

        def __copy__(self):
            return self

    class Config(Box):
        _box_internal_attrs = ("defaults",)

        def __init__(self, *args, **options):
            object.__setattr__(self, "defaults", Immutable(hosts=["a"]))
            super().__init__(*args, **options)

    result = make(Config(a={"b": 1}))
    assert result.defaults == result.a.defaults == {"hosts": ["a"]}


def test_what_an_attribute_has_from_elsewhere_stays_the_same():
    class Linked(Box):
        pass

    other, rows, bx = Box(a=1), BoxList([1]), Linked(a={"b": 1})
    bx.__dict__.update(root=bx, other=other, rows=rows, seen=[other, rows], link=weakref.ref(other))
    for result in results(bx):
        assert result.root is result
    for result in [make(bx) for make in RESULTS if make is not copy.deepcopy]:
        assert result.other is other and result.rows is rows and result.link() is other
        assert result.seen[0] is other and result.seen[1] is rows and result.seen is not bx.seen


def test_listed_attributes_stay_the_same_also_what_is_in_them():
    class Listed(Box):
        _box_internal_attrs = ("cache", "save", "up")

        def save_it(self):
            return self

    bx = Listed(a=1)
    bx.cache, bx.save, bx.up = {"rows": [1]}, bx.save_it, weakref.ref(bx)
    result = bx.copy()
    assert result.cache is bx.cache and result.save() is result and result.up() is result


@pytest.mark.parametrize("keys", ["ab", "ba"])
def test_an_intact_value_that_is_an_attribute_too_is_still_shared(keys):
    rows = [1]
    bx = Box({key: {} if key == "a" else rows for key in keys}, box_intact_types=(list,))
    object.__setattr__(bx.a, "rows", rows)
    result = bx.copy()
    assert result.b is rows and result.a.__dict__["rows"] == rows and result.a.__dict__["rows"] is not rows
    result = copy.deepcopy(bx)
    assert result.b is result.a.__dict__["rows"] and result.b == rows and result.b is not rows


@pytest.mark.parametrize("make", COPIES)
def test_attribute_that_stands_for_several_keys(make):
    bx = Box({"max-size": 1, "max size": 2, "min-size": 3, "min size": 4})
    bx["max-size"] = 5
    del bx["min size"]
    result = make(bx)
    assert bx.max_size == result.max_size == 5 and result.min_size == 3
    del result["max-size"]
    assert result.max_size == 2 and bx[1:].max_size == 2


P = namedtuple("P", "x y")


def test_boxes_in_the_tuples_of_a_copy():
    inner = Box(a=1)
    plain = Box(t=(inner, 1), p=P(inner, 1))
    frozen = Box(rows=[1, {"a": 1}], frozen_box=True)
    frozen.rows._comment_store()[0] = {"eol": "first"}  # as from_yaml() does
    thawed = Box(frozen)
    named = Box(p=P({"a": [1]}, 1), q=P(1, 2), modify_tuples_box=True)
    assert plain.copy().t is plain.t and plain.copy().p is plain.p
    assert frozen.copy().rows is frozen.rows
    for make in COPIES:
        result = make(thawed)
        assert type(result.rows) is type(frozen.rows) and result.rows[1] is not thawed.rows[1]
        assert result.rows.get_comment(0) == {"eol": "first"}
        result = make(named)
        result.p.x.a.append(2)
        assert type(result.p) is P and result.q == P(1, 2) and named.p.x.a == [1]


def test_repeated_items_are_their_own():
    for row in ({"a": [1]}, [{"a": [1]}], P({"a": [1]}, 1)):
        rows = BoxList([row, 1], modify_tuples_box=True)
        twice = rows * 2
        rows *= 2
        for result in (rows, twice):
            assert result == [row, 1, row, 1] and result[0] is not result[2]
            (result[2] if isinstance(row, dict) else result[2][0]).a.append(2)
            assert result[0] == row
    assert twice.box_options is not rows.box_options
    rows.set_comment(None, "about these rows")
    assert ([0] + BoxList([1]) + rows)[0] == 0 and (BoxList([0]) + rows).get_comment() is None


def test_copy_of_a_nested_list_has_its_own_place():
    """The errors of box_recast name the place of a value"""
    bx = Box(a={"rows": [[{}]]}, box_recast={"port": int})
    for make, path in ((Box.copy, "rows.port"), (copy.deepcopy, "a.rows.port")):
        rows = make(bx.a).rows
        rows.append({})
        for item in (rows[1], rows[0][0]):
            with pytest.raises(BoxValueError, match=f"for key '{path}'"):
                item.port = "x"
    assert Box(rows=bx.a.rows).rows.box_org_ref is None


def test_copies_of_a_config_box_do_not_recast_again():
    recasts = {"port": lambda value: value * 2}
    config = ConfigBox({"PORT": 1}, box_recast=recasts)
    for make in RESULTS:
        result = make(config)
        assert result.PORT == 2 and ConfigBox(result, box_recast=recasts).PORT == 2


def test_deepcopy_can_be_called_without_a_memo():
    for original in (Box(a=[1]), BoxList([[1]])):
        result = original.__deepcopy__()
        assert result == original and result is not original
