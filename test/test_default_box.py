#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""default_box and its options: default values, what creates keys, None values, copies and frozen boxes."""

import copy
import copyreg
import io
import pickle
from collections import OrderedDict
from types import MappingProxyType
from typing import Any

import pytest

from box import Box, BoxError, BoxKeyError, BoxList, ConfigBox, DDBox, StrictBox
from box.exceptions import BoxTypeError, BoxValueError


class CustomBox(Box):
    pass


class ArrayLike:
    """Compares element by element and has no truth value, like a NumPy array"""

    def __init__(self, *values):
        self.values = values

    def __eq__(self, other):
        return ArrayLike(*(value == other for value in self.values))

    def __bool__(self):
        raise ValueError("the truth value is ambiguous")

    def copy(self):
        return ArrayLike(*self.values)


# ---- Copies and None ----

COPIES = [
    lambda b: b.copy(),
    copy.copy,
    copy.deepcopy,
    lambda b: pickle.loads(pickle.dumps(b)),
    lambda b: b[:],
    lambda b: b | {},
    lambda b: b + {},
    lambda b: b - {},
    lambda b: {} | b,
    lambda b: {} + b,
    lambda b: type(b)(b, default_box=True),
]


@pytest.mark.parametrize("make_copy", COPIES)
@pytest.mark.parametrize("box_class", [Box, ConfigBox])
def test_copies_keep_explicit_none(box_class, make_copy):
    b = box_class(default_box=True)
    b.top = None
    b["nested"] = {}
    b.nested.inner = None
    b["rows"] = [{}]
    b.rows[0].cell = None

    expected = {"top": None, "nested": {"inner": None}, "rows": [{"cell": None}]}
    assert make_copy(b).to_dict() == expected
    assert b.to_dict() == expected


@pytest.mark.parametrize("make_copy", [lambda bl: bl.copy(), copy.deepcopy, lambda bl: bl + [], lambda bl: bl * 1])
def test_box_list_copies_keep_explicit_none(make_copy):
    bl = BoxList([{}], default_box=True)
    bl[0].cell = None
    assert make_copy(bl).to_list() == [{"cell": None}]


def test_none_from_plain_data_is_still_transformed():
    data = {"a": None, "b": {"c": None}}
    assert Box(data, default_box=True) == {"b": {}}
    assert Box(Box(data), default_box=True) == {"b": {}}
    assert Box(data, default_box=True, default_box_none_transform=False) == data


# ---- Pickle ----


class CamelBox(Box):
    _box_defaults = {"camel_killer_box": True}


class DottedConfigBox(ConfigBox):
    _box_defaults = {"box_dots": True, "default_box": True}


def add_one(value):
    return value + 1


class RecastBox(Box):
    _box_defaults = {"box_recast": {"n": add_one}}


PICKLED = [
    DDBox({"10.0.0.1": {"a.b": 1}}, box_dots_exclude=r"\d+\.\d+\.\d+\.\d+"),
    DDBox({"a.b": 1, "a[0]": 2}, box_dots=False),
    CamelBox({"fooBar": {"bazQux": 1}}, camel_killer_box=False),
    RecastBox(n=1),
    Box({"a": OrderedDict(x=1), "b": [OrderedDict(x=1)]}, box_intact_types=(OrderedDict,)),
    Box({"a": {"x": [1]}, "b": [{}]}, box_intact_types=(dict, list)),
    DottedConfigBox({"A": 1, "a.b": 2}, box_dots=False),
]


@pytest.mark.parametrize("protocol", range(pickle.HIGHEST_PROTOCOL + 1))
@pytest.mark.parametrize("b", PICKLED, ids=lambda b: type(b).__name__)
def test_pickle_restores_the_items_as_they_were(b, protocol):
    clone = pickle.loads(pickle.dumps(b, protocol))
    assert type(clone) is type(b)
    assert clone.to_dict() == b.to_dict()
    assert [type(value) for value in clone.values()] == [type(value) for value in b.values()]
    assert clone._box_config.keys() == b._box_config.keys() | {"__unpickling"}
    clone["later"] = {"x": 1}
    b_copy = b.copy()
    b_copy["later"] = {"x": 1}
    assert type(clone["later"]) is type(b_copy["later"])


def test_pickles_of_earlier_versions_still_load():
    class OldPickler(pickle.Pickler):
        def reducer_override(self, obj):
            if isinstance(obj, Box):
                return copyreg.__newobj__, (type(obj),), obj.__getstate__(), None, iter(obj.items())  # ty: ignore[missing-attribute]
            return NotImplemented

    b = Box({"a": {"b": {"c": 1}}, "rows": [{"x": 1}]}, box_dots=True, default_box=True)
    buffer = io.BytesIO()
    OldPickler(buffer).dump(b)
    clone = pickle.loads(buffer.getvalue())
    assert clone == b
    assert clone["a.b.c"] == clone["rows[0].x"] == 1
    assert clone.a.b.missing == {}


def test_pickle_keeps_a_custom_reduce():
    class Custom(Box):
        def __reduce__(self):
            return Box, ({"replaced": True},)

    assert pickle.loads(pickle.dumps(Custom(a=1))) == {"replaced": True}


# ---- default_box_attr ----


def test_default_without_a_copy_method():
    default = range(3)
    assert Box(default_box=True, default_box_attr=default).missing is default


@pytest.mark.parametrize(
    "default", [{1: "one", (2, 3): "tuple"}, {"box_dots": 1, "self": 2}, {"a": None}, Box({"my key": {"a": 1}})]
)
def test_default_dict_with_any_keys(default):
    b = Box(default_box=True, default_box_attr=default)
    assert b.missing == default
    assert type(b.missing) is Box
    assert b.missing is not default


@pytest.mark.parametrize("create_on_get", [True, False])
def test_default_without_truth_value(create_on_get):
    default = ArrayLike(1, 2)
    b = Box({"rows": [1]}, default_box=True, default_box_attr=default, default_box_create_on_get=create_on_get)
    assert b.missing.values == (1, 2)
    assert b.missing is not default
    # BoxLists compare the options of both Boxes
    assert b.copy().rows == [1]
    other = Box(default_box=True, default_box_attr=ArrayLike(3))
    other.rows = b.rows
    assert other.rows == [1]


def test_default_honors_box_intact_types():
    class MyDict(dict):
        pass

    for default in (OrderedDict(a=1), MyDict(a=1), [1]):
        b = Box(default_box=True, default_box_attr=default, box_intact_types=(type(default),))
        assert type(b.missing) is type(default)
        assert b.missing == default
        assert b.missing is not default
    for default in (dict, list):
        assert type(Box(default_box=True, default_box_attr=default, box_intact_types=(default,)).missing) is default


@pytest.mark.parametrize("default", [float, tuple, frozenset])
def test_default_builtin_classes_on_every_python(default):
    # PyPy's signature for these has a required argument
    assert Box(default_box=True, default_box_attr=default).missing == default()


# ---- Nested defaults ----

NESTED_DEFAULT = {"stats": {"hits": 0, "deep": {"n": 0}}, "rows": [{"n": 0}, [{"n": 0}]]}


def test_assignment_into_a_nested_default_is_kept():
    b = Box(default_box=True, default_box_attr=NESTED_DEFAULT)
    b.one.stats.hits += 1
    b.two.stats.deep.n = 2
    b.three.rows[0].n = 3
    b.four.rows[1][0].n = 4
    assert b.one == {**NESTED_DEFAULT, "stats": {"hits": 1, "deep": {"n": 0}}}
    assert b.two.stats.deep.n == 2
    assert b.three.rows[0].n == 3
    assert b.four.rows[1][0].n == 4
    assert list(b) == ["one", "two", "three", "four"]
    assert NESTED_DEFAULT["stats"] == {"hits": 0, "deep": {"n": 0}}


def test_reading_a_nested_default_does_not_create_it():
    b = Box(default_box=True, default_box_attr=NESTED_DEFAULT)
    stats = b.one.stats
    assert stats.hits == stats.deep.n == 0
    assert b == {}
    for clone in (copy.copy(stats), copy.deepcopy(stats), pickle.loads(pickle.dumps(stats))):
        assert "__pending_parent" not in clone._box_config
        clone.hits = 1
    assert b == {}


def test_nested_default_removed_from_its_box_stays_detached():
    b = Box(default_box=True, default_box_attr=NESTED_DEFAULT)
    b.one.name = "one"
    stats = b.one.stats
    del b.one["stats"]
    stats.hits = 1
    assert b.to_dict() == {"one": {"rows": NESTED_DEFAULT["rows"], "name": "one"}}


def test_intact_box_in_a_default_is_not_linked():
    shared = Box(x=1)
    b = Box(default_box=True, default_box_attr={"shared": shared}, box_intact_types=(CustomBox, Box))
    assert b.missing["shared"] is shared
    b = Box(default_box=True, default_box_attr={"shared": CustomBox(x=1)}, box_intact_types=(CustomBox,))
    b.missing.shared.x = 2
    assert b == {}
    rows = BoxList()
    b = Box(default_box=True, default_box_attr={"rows": rows}, box_intact_types=(BoxList,))
    assert b.missing["rows"] is rows


def test_strict_box_does_not_attach_a_nested_default():
    s = StrictBox(default_box=True, default_box_attr={"stats": {"hits": 0}})
    with pytest.raises(BoxKeyError, match="Cannot create field"):
        s.one.stats.hits = 1
    assert s == {}
    stats = s["one"].stats
    s["one"]["stats"]["hits"] = 2
    s.one.stats.hits = 3
    assert s == {"one": {"stats": {"hits": 3}}}
    # the other default was never attached, its key has a value by now
    with pytest.raises(BoxKeyError):
        StrictBox(default_box=True).x.y = 1
    stats["hits"] = 9
    assert s == {"one": {"stats": {"hits": 3}}}


# ---- create_on_get ----


@pytest.mark.parametrize("path", ["x.y", "x[0]", "x.y.z", "x[1].y"])
@pytest.mark.parametrize("lookup", [Box.__getitem__, Box.get])
def test_create_on_get_returns_the_stored_default_of_a_path(path, lookup):
    b = Box(default_box=True, default_box_create_on_get=True, box_dots=True)
    default = lookup(b, path)
    default.changed = True
    assert b[path] is default
    assert b[path] == {"changed": True}


# ---- pop ----


def test_popped_default_is_detached():
    b = Box(default_box=True)
    popped = b.pop("missing")
    popped.x = 1
    assert b == {}


def test_pop_of_a_missing_path_does_not_create_its_parents():
    b = Box(default_box=True, default_box_create_on_get=True, box_dots=True)
    assert b.pop("x.y") == {}
    assert b == {}
    assert b.pop("x") == {}
    assert b == {}


def test_pop_path_into_an_intact_dict_removes_it():
    b = Box({"a": {"b": 1}}, box_dots=True, box_intact_types=(dict,))
    assert b.pop("a.b") == 1
    assert b == {"a": {}}


# ---- Attaching a default to its parent ----


@pytest.mark.parametrize("box_class", [Box, ConfigBox])
def test_assigning_through_a_missing_key_checks_duplicates(box_class):
    b = box_class({"my sec": 1}, default_box=True, box_duplicates="error")
    child = b["my-sec"]
    for _ in range(2):  # a refused child is not silently detached either
        with pytest.raises(BoxError, match="Duplicate conversion attributes exist"):
            child.x = 1
    assert child == {}
    assert b == {"my sec": 1}
    assert b.my_sec == 1
    b.other.x = 1
    assert b.other == {"x": 1}


# ---- Internal attributes ----


class InternalBox(Box):
    _box_internal_attrs = ("_cache",)


@pytest.mark.parametrize("create_on_get", [True, False])
def test_unset_internal_attribute_is_not_defaulted(create_on_get):
    b = InternalBox(default_box=True, default_box_create_on_get=create_on_get)
    assert not hasattr(b, "_cache")
    with pytest.raises(AttributeError):
        b._cache.hits = 1
    assert b == {}
    b._cache = {}
    assert b._cache == {}
    del b._cache
    assert not hasattr(b, "_cache")
    assert b.missing == {}


def test_added_empty_box_list_is_shared_and_takes_the_options():
    b = Box(default_box=True)
    rows = b["rows"] = BoxList()
    assert b.rows is rows
    rows.append({"a": 1})
    assert b.rows[0].missing == {}


# ---- Frozen ----


@pytest.mark.parametrize(
    "data, expected",
    [
        ({"a[0]": 1}, {"a": (1,)}),
        ({"a[0].b": 1, "a[1].c": {"d": 2}}, {"a": ({"b": 1}, {"c": {"d": 2}})}),
        ({"a.b[0].c": 1}, {"a": {"b": ({"c": 1},)}}),
    ],
)
def test_frozen_box_is_built_from_list_paths(data, expected):
    options: dict[str, Any] = {"frozen_box": True, "default_box": True, "box_dots": True}
    empty = Box(**options)
    for b in (Box(data, **options), empty | data, empty + data, data | empty):
        assert b.to_dict() == expected
        assert isinstance(hash(b), int)
        with pytest.raises(BoxError, match="frozen"):
            b["new"] = 2
    assert empty == {}


def test_frozen_box_union_with_a_list_path_freezes_the_items():
    source = Box({"a": BoxList([{"x": 1}])}, frozen_box=True, box_dots=True)
    source_hash = hash(source)
    result = source | {"a[0].y": 2}
    assert result == {"a": [{"x": 1, "y": 2}]}
    with pytest.raises(BoxError, match="frozen"):
        result.a[0].z = 3
    assert source == {"a": [{"x": 1}]}
    assert hash(source) == source_hash


class TestDefaultFunctionResults:
    def test_dict_becomes_a_box(self):
        b = Box(default_box=True, default_box_attr=lambda: {"a": 1, "n": {"m": 0}, "none": None, 2: 3, "box_dots": 4})
        for value in (b.x, b["x"], b.get("x"), b.pop("x")):
            assert type(value) is Box
            assert value.to_dict() == {"a": 1, "n": {"m": 0}, "none": None, 2: 3, "box_dots": 4}
        assert b.x.a == 1
        assert b == {}
        b.x.n.m += 1
        assert b.x.n.m == 1
        assert list(b) == ["x"]

    def test_list_becomes_a_box_list_with_the_options(self):
        b = Box(default_box=True, box_dots=True, default_box_attr=lambda: [{"a": {"b": 1}}])
        assert type(b.x) is BoxList
        assert b.x["[0].a.b"] == 1

    def test_stored_by_lookups(self):
        b = ConfigBox(default_box=True, default_box_create_on_get=True, default_box_attr=lambda key: {"name": key})
        assert b.x is b.x
        assert type(b["x"]) is ConfigBox
        assert b == {"x": {"name": "x"}}

    def test_frozen(self):
        b = Box(default_box=True, frozen_box=True, default_box_attr=lambda: {"l": [1]})
        assert b.x.l == (1,)
        with pytest.raises(BoxError, match="frozen"):
            b.x.l = 2

    def test_intact_types_and_boxes_stay_as_they_are(self):
        shared: dict = {"a": 1}
        rows = BoxList([1])
        assert Box(default_box=True, default_box_attr=lambda: shared, box_intact_types=(dict,)).x is shared
        assert Box(default_box=True, default_box_attr=lambda: rows).x is rows
        other = ConfigBox(a=1)
        assert Box(default_box=True, default_box_attr=lambda: other).x is other


class TestWriteThroughMissingPath:
    """box["a.b"].c = 1 creates the path like box["a"]["b"].c = 1 does, and looking it up adds nothing"""

    @pytest.mark.parametrize("create", [False, True])
    @pytest.mark.parametrize("cls", [Box, DDBox, ConfigBox])
    def test_same_as_chained(self, cls, create):
        options: dict[str, Any] = {"default_box": True, "box_dots": True, "default_box_create_on_get": create}
        dotted, chained = cls(a={"x": 1}, **options), cls(a={"x": 1}, **options)
        for path in ("a.b", "n.b", "m.b.c.d", "5.x", ".e"):
            child = dotted[path]
            assert create or dotted == chained
            child.v = 1
            other = chained
            for key in path.split("."):
                other = other[key]
            other.v = 1
            assert dotted == chained
            assert dotted[path] is child and type(child) is cls
            assert child._box_config["box_namespace"] == other._box_config["box_namespace"] == tuple(path.split("."))
        assert list(dotted) == ["a", "n", "m", "5", ""]

    def test_every_lookup_and_write(self):
        b = DDBox()
        b.get("a.b").c = 1
        getattr(b, "d.e")["f"] = 2
        b["g.h"].update(i=3)
        b["j.k"].merge_update(l=4)
        b["m.n"].setdefault("o", 5)
        b["p.q"]["r.s"] = 6
        b["t.u"]["v.w"].x.y = 7
        b["z.z"] |= {"z": 8}
        assert b == {
            "a": {"b": {"c": 1}},
            "d": {"e": {"f": 2}},
            "g": {"h": {"i": 3}},
            "j": {"k": {"l": 4}},
            "m": {"n": {"o": 5}},
            "p": {"q": {"r": {"s": 6}}},
            "t": {"u": {"v": {"w": {"x": {"y": 7}}}}},
            "z": {"z": {"z": 8}},
        }
        b.pop("new.path").x = 1
        b["new.path"].update({})
        assert "new" not in b

    @pytest.mark.parametrize("create", [False, True])
    def test_lists(self, create):
        for path, expected in {
            "a[0]": {"a": [{"v": 1}]},
            "a[0].b": {"a": [{"b": {"v": 1}}]},
            "a.b[2][1].c.d": {"a": {"b": [None, None, [None, {"c": {"d": {"v": 1}}}]]}},
            "a[0].": {"a": [{"": {"v": 1}}]},
            "a[1].b[0].c": {"a": [None, {"b": [{"c": {"v": 1}}]}]},
        }.items():
            b = DDBox(default_box_create_on_get=create)
            child = b[path]
            assert create or b == {}
            child.v = 1
            assert b == expected == DDBox({f"{path}.v": 1})
            assert b[path] is child
            b[f"{path}.w"] = 2
            assert child == {"v": 1, "w": 2}
        listed = DDBox(l=[{}])
        listed["l[0].a.b"].c = 1
        assert listed == {"l": [{"a": {"b": {"c": 1}}}]}

    @pytest.mark.parametrize("create", [False, True])
    @pytest.mark.parametrize("read", [Box.get, getattr, Box.__getitem__])
    def test_get_and_attributes_below_existing_keys(self, read, create):
        data: dict[str, Any] = {"a": {"b": {}}, "l": [[{"x": {}}]], "n": 5, "r": [1], "t": ({},), "": {}}
        b = DDBox(data, default_box_create_on_get=create)
        for path in ("a.k", "a.b.k.m", "a.k2[1]", "l[0][0].k", "l[0][0].x.k.m", "[2].k"):
            child = read(b, path)
            assert create or b == data
            child.v = 1
            assert b[path] is child
            b = DDBox(data, default_box_create_on_get=create)
        read(b, "n.k").v = 1
        for path in ("l[0][7].k", "l[0][0][0].k", "r[0].k", "r[0][0].k", "l[7]", "l[x]", "l[x].k", "l.k"):
            assert b.get(path) == {} and b == data
        loop = DDBox()
        dict.__setitem__(loop, "me", loop)
        loop.get("me.me.k").v = 1
        assert loop.k.v == 1
        other = DDBox(a=Box(), box_intact_types=(Box,))
        assert other.get("a.b") == {}
        other.get("a.b").c = 1
        assert other == {"a": {}}

    def test_wrong_index_fails_on_the_write(self):
        b = DDBox()
        for path in ("a[x].b", "a[-1]", "a[0][", "a[0].[]"):
            child = b[path]
            assert child == {}
            with pytest.raises(BoxTypeError, match="Invalid list index"):
                child.x = 1
            assert child == b == {}
        with pytest.raises((MemoryError, OverflowError)):
            b[f"a[{'9' * 5000}].b"].x = 1
        assert b == {}

    def test_keys_are_stored_like_those_of_assignments(self):
        camel = DDBox(camel_killer_box=True)
        camel["SomeKey.innerKey"].lastKey = 1
        assert camel == {"some_key": {"inner_key": {"last_key": 1}}}
        kept = DDBox(camel_killer_box=True, camel_killer_box_keep_keys=True)
        kept["SomeKey.innerKey"].lastKey = 1
        assert kept == {"SomeKey": {"innerKey": {"lastKey": 1}}}
        assert kept.some_key.inner_key.last_key == 1
        ints = DDBox({1: {2: {}}})
        ints["1.2.3.4"].x = 5
        assert ints == {1: {2: {"3": {"4": {"x": 5}}}}}
        exclude = DDBox(box_dots_exclude=r"v\d")
        exclude["a.v1.0"].x = 1
        exclude["v1.0"].x = 1
        assert exclude == {"a": {"v1.0": {"x": 1}}, "v1.0": {"x": 1}}
        config = ConfigBox(default_box=True, box_dots=True, A={})
        config["a.b"].c = 1
        config["N.b"].c = 1
        assert config["n.B"].C == 1
        assert config == {"A": {"b": {"c": 1}}, "N": {"b": {"c": 1}}}
        recast = DDBox(box_recast={"c": int, "a": lambda value: value})
        recast["a.b"].c = "1"
        assert recast == {"a": {"b": {"c": 1}}}
        with pytest.raises(BoxValueError):
            recast["n.b"].c = "x"
        assert "n" not in recast

    def test_values_stored_since_are_kept(self):
        for value in (5, {"keep": 1}, [1], None):
            b = DDBox()
            child, indexed = b["a.b"], b["a[0].b"]
            b["a"] = value
            child.c = indexed.c = 1
            assert b == {"a": value}
            assert child == {"c": 1}
        b = DDBox()
        first, second = b["a.b"], b["a.b"]
        first.x = 1
        second.y = 2
        assert b == {"a": {"b": {"x": 1}}}
        b = DDBox(a=5)
        b["a.b"].c = 1  # a number holds nothing, there is no place for it
        assert b == {"a": 5}

    @pytest.mark.parametrize("create", [False, True])
    def test_default_dict(self, create):
        default = {"port": 1, "stats": {"hits": 0}, "rows": [{"n": 0}], 7: {}}
        options: dict[str, Any] = {"default_box_attr": default, "default_box_create_on_get": create}
        for path in ("a.b", "a.stats", "a.stats.new", "a.b.stats", "a.7"):
            dotted, chained = DDBox(**options), DDBox(**options)
            child = dotted[path]
            assert create or dotted == {}
            other = chained
            for key in path.split("."):
                other = other[7 if key == "7" else key]
            assert child == other
            child.x = other.x = 1
            assert dotted == chained
            assert dotted[path] is child
        b = DDBox(**options)
        assert b["a.stats.hits"] == 0
        assert b["c.rows[0].n"] == 0
        assert list(b) == (["a", "c"] if create else [])
        b["user.stats"].hits += 1
        assert b.user.stats.hits == 1
        # Lookups of the default itself never fail
        b = DDBox(**options)
        for path in ("a.rows[5]", "a.rows.x", "a.port.x"):
            assert b[path] == b.get(path) == default
        if create:
            for path in ("new.rows[x]", "new.stats.new[x]"):
                with pytest.raises(BoxTypeError, match="Invalid list index"):
                    b[path]
        b["l[1].k"].x = 1
        assert b.l == [None, {**default, "k": {**default, "x": 1}}]

    def test_default_functions(self):
        calls = []

        def function(key):
            calls.append(key)
            return {"name": key}

        b = DDBox(default_box_attr=function)
        child = b["a.b"]
        assert child == {"name": "a.b"}
        assert b == {} and calls == ["a.b"]
        child.x = 1
        assert b == {"a": {"b": {"name": "a.b", "x": 1}}}
        for other in (ConfigBox, lambda: Box(default_box=True)):
            b = DDBox(default_box_attr=other)
            b["a[0].b"].x = 1
            assert b == {"a": [{"b": {"x": 1}}]}
        for plain in (0, list, lambda: "text", None):
            b = DDBox(default_box_attr=plain)
            assert b["a.b"] == b.x
            assert b == {}
        intact = DDBox(default_box_attr=dict, box_intact_types=(dict,))
        assert type(intact["a.b"]) is dict

    def test_frozen_and_strict(self):
        frozen = DDBox(frozen_box=True, default_box_create_on_get=True)
        with pytest.raises(BoxError, match="frozen"):
            frozen["a.b"].c = 1
        with pytest.raises(BoxError, match="frozen"):
            DDBox(frozen_box=True, default_box_attr=ConfigBox)["a[0].b"].c = 1
        strict = StrictBox(default_box=True, box_dots=True, default_box_attr={"c": 0})
        with pytest.raises(BoxKeyError):
            strict["a.b"].c = 1
        assert strict == frozen == {}
        strict["a.b"]["c"] = 1
        assert strict == {"a": {"c": 0, "b": {"c": 1}}}

    def test_copies_are_not_linked(self):
        b = DDBox()
        child = b["a[0].b"]
        for clone in (child.copy(), copy.deepcopy(child), pickle.loads(pickle.dumps(child))):
            assert "__pending_parent" not in clone._box_config
            clone.x = 1
        assert b == {}

    def test_path_with_too_many_parts(self):
        b = DDBox()
        child = b[".".join("a" * 5000)]
        assert child == b == {}
        with pytest.raises(BoxTypeError, match="Too many parts"):
            child.x = 1
        assert b == {}


def test_documented_limits_of_defaults():
    # None values are only left out of dicts
    assert Box({"a": None, "n": {"a": None}}, default_box=True) == {"n": {}}
    assert Box(a=None, default_box=True) == {"a": None}
    b = Box(default_box=True)
    b.a = None
    assert b.a is None
    # A function has to return a new Box each time, writing to a shared one adds it
    shared = Box(db={"port": 1})
    b = Box(default_box=True, default_box_attr=lambda key: shared[key])
    assert b.db.port == 1
    shared.db.port = 2
    assert b == {"db": {"port": 2}}
    # Sets and other objects inside a default are shared, a function makes new ones
    b = Box(default_box=True, default_box_attr={"tags": set()}, default_box_create_on_get=True)
    b.one.tags.add("x")
    assert b.two.tags == {"x"}
    b = Box(default_box=True, default_box_attr=lambda: {"tags": set()}, default_box_create_on_get=True)
    b.one.tags.add("x")
    assert b.two.tags == set()


def test_documented_limits_of_list_paths():
    b = DDBox(rows=[])
    assert b.get("rows[0]") == {}
    for read in (b.__getitem__, b.pop):
        with pytest.raises(IndexError):
            read("rows[0]")
    b["rows[3]"] = 1  # gaps are filled
    assert b.rows == [None, None, None, 1]
    with pytest.raises(BoxTypeError, match="Invalid list index"):
        b["rows[-1]"]
    b.set_comment("rows[-1]", "last")
    assert b.get_comment("rows[3]") == {"eol": "last"}


def test_duplicate_of_a_key_in_a_default_attaches_nothing():
    bx = Box(default_box=True, default_box_attr={"my-key": 1}, box_duplicates="error")
    with pytest.raises(BoxError, match="Duplicate"):
        bx.a["my_key"].x = 1
    assert bx == {}
    bx.a.other.x = 1
    assert bx == {"a": {"my-key": 1, "other": {"my-key": 1, "x": 1}}}


@pytest.mark.parametrize("options", [{}, {"box_dots": True}])
def test_default_function_that_returns_the_box_itself(options):
    bx = Box(default_box=True, default_box_attr=lambda box_instance: box_instance, **options)
    assert bx.a is bx.a.b is bx["c.d"] is bx
    bx.e = 1
    assert bx == {"e": 1}


@pytest.mark.parametrize("box_class", [Box, ConfigBox])
def test_reading_a_missing_path_does_not_recast_the_default(box_class):
    options: dict[str, Any] = {"default_box": True, "default_box_create_on_get": True, "box_dots": True}
    b = box_class(box_recast={"port": int}, **options)
    default = b["server.port"]
    assert default == {} and b.server.port is default
    assert b.get("other.port") == {} and hasattr(b, "third.port")
    assert b == {name: {"port": {}} for name in ("server", "other", "third")}
    b["server.port"] = "80"
    assert b.server.port == 80


def test_other_defaults_of_a_missing_path_are_stored():
    b = DDBox(a=5, default_box_create_on_get=True, default_box_attr=list)
    b["x.y"].append(1)
    b["a.b"].append(1)  # a number holds nothing, there is no place for it
    assert b == {"a": 5, "x": {"y": [1]}}


COUNTERS = {"stats": {"hits": 0, "misses": 0}}


@pytest.mark.parametrize("create", [False, True])
def test_pop_of_a_missing_path_gives_the_default_of_a_lookup(create):
    def mk(**data):
        return DDBox(data, default_box_attr=COUNTERS, default_box_create_on_get=create)

    for path in ("user", "user.stats", "user.stats.hits", "user.x", "here.stats.hits", "user.stats.x"):
        b = mk(here={})
        popped = b.pop(path)
        assert popped == mk(here={})[path]
        assert b == {"here": {}}
        if isinstance(popped, Box):
            popped.new = popped.stats.hits = 1  # not linked
            assert b == {"here": {}}

    # The Box that the path ends in gives the default, as it does for box["a.b"]
    b = DDBox(a={}, default_box_attr=lambda key: key, default_box_create_on_get=create)
    assert b.pop("a.b") == "b" and b == {"a": {}}
    inner = Box(default_box=True, default_box_attr=5)
    assert DDBox(a=inner, box_intact_types=(Box,)).pop("a.b") == 5
    assert Box(a=inner, box_intact_types=(Box,), box_dots=True).pop("a.b") == 5
    with pytest.raises(BoxKeyError):
        Box(a=inner, box_intact_types=(Box,), box_dots=True).pop("b.a")


def test_pop_ignores_missing_like_dict():
    class Missing(Box):
        def __missing__(self, key):
            return "missing"

    b = Missing()
    assert b["a"] == "missing"
    with pytest.raises(BoxKeyError):
        b.pop("a")


@pytest.mark.parametrize("create", [False, True])
def test_a_path_past_a_mapping_in_the_default_is_missing(create):
    section = MappingProxyType({"q": 1})
    options: dict[str, Any] = {
        "default_box_attr": {"s": section},
        "default_box_create_on_get": create,
        "box_dots": True,
        "default_box": True,
    }
    assert Box(**options)["u.s.q"] == 1
    assert Box(**options).get("u.s.zz").s is section
    assert Box(**options)["u.s.zz"].s is section


class Database(Box):
    pass


@pytest.mark.parametrize("options", [{}, {"frozen_box": True}])
def test_a_box_that_default_box_creates_is_of_the_class_in_box_recast(options):
    def new(data=()):
        recast = {"db": Database, "n": int}
        return DDBox(data, box_recast=recast, **options)

    both = {"x": 1, "y": 2}
    for data, expected in (
        ({"db.x": 1}, {"x": 1}),
        ({"db.x": 1, "db": {"y": 2}}, both),
        ({"db": {"y": 2}, "db.x": 1}, both),
        ({"s.db.x": 1, "s.db": Box(y=2)}, both),
        ({"s": {"db.x": 1, "db": {"y": 2}}}, both),
    ):
        bx = new(data)
        for result in (bx, bx.copy()):
            nested = result.get("s", result).db
            assert type(nested) is Database and nested == expected
    bx = new()
    assert type(bx.db) is type(bx["s.db"]) is type(bx.get("db", {})) is Database and type(bx.s) is DDBox
    if not options:
        bx.db.x = 1
        bx["s.db"].x = 1
        bx["db2[0].x"] = 1
        assert type(bx.db) is type(bx.s.db) is Database
    lists = new({"rows[0].db.x": 1, "db[0].x": 1})
    assert type(lists["rows[0].db"]) is Database and type(lists["db[0]"]) is DDBox


class TestPathsStartWithTheDefaults:
    """The parents that a box_dots path creates have the items of a dict as default_box_attr, as in the chained form"""

    default = {"stats": {"hits": 0, "miss": 0}}

    @pytest.mark.parametrize("path", ["user.stats.hits", "rows[1].stats.hits", "rows[0][1].stats.hits", "stats.hits"])
    def test_same_as_the_chained_form(self, path):
        b = DDBox(default_box_attr=self.default)
        b[path] = 5
        other = DDBox(default_box_attr=self.default) | {path: 5}
        frozen = DDBox(default_box_attr=self.default, frozen_box=True) | {path: 5}
        merged = DDBox(default_box_attr=self.default) + {path: 5}
        parent = path[: -len(".stats.hits")]
        expected = {"hits": 5, "miss": 0}
        if not parent:  # "stats" is the missing key here
            expected = {"stats": {"hits": 0, "miss": 0}, "hits": 5}
        for result in (b, other, frozen, merged):
            assert result[path.rsplit(".", 1)[0]] == expected
        assert self.default == {"stats": {"hits": 0, "miss": 0}}

    def test_counters(self):
        b = DDBox(default_box_attr=self.default)
        b["a.stats.hits"] += 1
        b["a.stats.miss"] += 1
        b["b.stats.miss"] += 1
        assert b == {"a": {"stats": {"hits": 1, "miss": 1}}, "b": {"stats": {"hits": 0, "miss": 1}}}

    def test_a_list_with_these_options(self):
        items = BoxList(box_dots=True, default_box=True, default_box_attr=self.default)
        items["[1].stats.hits"] = 5
        assert items == [None, {"stats": {"hits": 5, "miss": 0}}]

    def test_not_for_the_data_of_a_new_box(self):
        b = DDBox({"user.stats.hits": 5, "rows[0].stats.hits": 5}, default_box_attr=self.default)
        assert b == {"user": {"stats": {"hits": 5}}, "rows": [{"stats": {"hits": 5}}]}
        for intact_types in ((), (list,)):
            b = DDBox({"rows[0].n": 1, "rows[1].n": 2}, default_box_attr=self.default, box_intact_types=intact_types)
            assert b == {"rows": [{"n": 1}, {"n": 2}]}

    @pytest.mark.parametrize("path", ["home.404", "home.x.404", "rows[0].404", "rows[0].x.404"])
    def test_int_keys_of_the_default(self, path):
        default = {200: 0, 404: 0}
        b = DDBox(default_box_attr=default)
        b[path] += 1
        b[path] += 1
        frozen = DDBox(default_box_attr=default, frozen_box=True) | {path: 2}
        for result in (b, frozen):
            assert result[path[: -len(".404")]] == {200: 0, 404: 2}

    def test_not_for_a_dict_that_stays_one(self):
        b = DDBox(default_box_attr=self.default, box_intact_types=(dict,))
        b["user.stats.hits"] = 5
        assert b == {"user": {"stats": {"hits": 5}}}
