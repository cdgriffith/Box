#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Copies, slices and operators of subclasses that have their own __init__, __new__ or items()"""

import copy
import functools
import pickle
from typing import Any

import pytest

from box import Box, BoxList, ConfigBox, DDBox, SBox
from test.common import needs_recursion_error


def split(value):
    return value.split(",")


def results(bx):
    return [bx.copy(), copy.copy(bx), copy.deepcopy(bx), bx | {}, bx + {}, {} | bx, {} + bx, bx - {}, bx[:]]


@pytest.mark.parametrize("box_class", [Box, SBox, ConfigBox])
def test_operators_of_a_class_with_a_default_box_class(box_class):
    class Config(DDBox):
        _box_defaults = {"box_class": box_class}

    bx = Config({"a": 1, "n": {"x": 1, "y": 2}})
    for each in (*results(bx), bx - {"b": 1}):
        assert type(each) is Config and type(each.n) is box_class
        assert each == bx
    assert bx - {"a": 1, "n": {"x": 1}} == {"n": {"y": 2}}
    assert bx[:1] == {"a": 1}
    assert {"n": 0, "b": 1} | bx == {"b": 1} + bx == {"b": 1, **bx}


def singleton_by_new():
    class Settings(Box):
        instance = None

        def __new__(cls, *args, **kwargs):
            if cls.instance is None:
                cls.instance = super().__new__(cls, *args, **kwargs)
            return cls.instance

        def __init__(self, *args, **kwargs):
            super().__init__(*args, box_class=Box, **kwargs)

    return Settings


def singleton_without_init():
    class Settings(Box):
        _box_defaults = {"box_class": Box}
        instance = None

        def __new__(cls, *args, **kwargs):
            if cls.instance is None:
                cls.instance = super().__new__(cls, *args, **kwargs)
            return cls.instance

    return Settings


def singleton_by_metaclass():
    class Singleton(type):
        instance = None

        def __call__(cls, *args, **kwargs):
            if cls.instance is None:
                cls.instance = super().__call__(*args, **kwargs)
            return cls.instance

    class Settings(Box, metaclass=Singleton):
        _box_defaults = {"box_class": Box}

    return Settings


@pytest.mark.parametrize("make", [singleton_by_new, singleton_without_init, singleton_by_metaclass])
class TestSingletons:
    DATA = {"debug": 1, "my-key": 2, "db": {"port": 1}, "rows": [{"a": 1}]}

    def test_calling_the_class_again_keeps_the_items(self, make):
        cls = make()
        settings = cls(self.DATA)
        db, rows = settings.db, settings.rows
        assert cls() is settings
        db.port = 2
        rows[0].a = 2
        assert cls().db is db
        assert settings == {"debug": 1, "my-key": 2, "db": {"port": 2}, "rows": [{"a": 2}]}
        assert cls().my_key == 2

    def test_calling_the_class_again_with_other_options_keeps_the_items(self, make):
        cls = make()
        settings = cls({"price": 1, "db": {}}, default_box=True, box_recast={"price": lambda value: value * 2})
        db = settings.db
        for options in ({}, {"box_recast": {"price": lambda value: value * 2}}, {"default_box_attr": {}}):
            assert cls(**options).db is db
        assert settings.price == 2

    def test_operators_leave_it_alone(self, make):
        settings = make()(self.DATA)
        assert settings - {"debug": 1, "my-key": 1, "rows": 1} == {"db": {"port": 1}}
        assert settings[:1] == {"debug": 1}
        for each in ({"x": 1, "debug": 0} | settings, {"x": 1} + settings):
            assert each == {"x": 1, **self.DATA}
            assert type(each) is type(settings)
        for each in (settings | {"x": 1}, settings + {"x": 1}):
            assert each == {**self.DATA, "x": 1} and type(each) is type(settings)
        for each in (settings.copy(), copy.copy(settings), copy.deepcopy(settings)):
            each.db.port = each.rows[0].a = 5
        assert settings == self.DATA
        settings -= {"debug": 1}
        assert list(settings) == ["my-key", "db", "rows"]

    def test_a_frozen_one_does_not_change(self, make):
        settings = make()({"a": {"b": 1}}, frozen_box=True)
        before = hash(settings)
        assert settings | {"c": 2} == settings + {"c": 2} == {"a": {"b": 1}, "c": 2}
        assert hash(settings) == before and settings == {"a": {"b": 1}}


def test_init_again_does_not_recast():
    options: dict[str, Any] = {"box_recast": {"price": lambda value: value * 2}}
    bx = Box({"price": 1}, **options)
    bx.__init__(**options)
    bx.__init__({"b": 1}, **options)
    assert bx == {"price": 2, "b": 1}


def test_items_set_before_init_are_converted_once():
    class Order(Box):
        _box_defaults = {"box_recast": {"tags": lambda text: text.split(",")}}

        def __init__(self, *args, **kwargs):
            self.tags = "a,b"
            self["unitPrice"] = 1
            super().__init__(*args, camel_killer_box=True, box_class=Box, **kwargs)

    assert Order({"newTax": 2}) == {"tags": ["a", "b"], "unit_price": 1, "new_tax": 2}
    assert Order(box_recast={"unitPrice": lambda value: value * 2}) == {"tags": "a,b", "unit_price": 2}


@pytest.mark.parametrize("copied", [lambda data: data.copy(), copy.copy, copy.deepcopy, dict, lambda data: data])
@pytest.mark.parametrize("frozen", [False, True])
def test_init_that_copies_or_changes_its_data(copied, frozen):
    class Config(Box):
        _box_internal_attrs = ("source",)

        def __init__(self, data=None, **kwargs):
            data = copied(data) if data else {}
            source = data.pop("source", None)
            data.setdefault("port", 80)
            super().__init__(data, **kwargs)
            self.source = source

    bx = Config({"a": 1, "source": "file", "n": {"x": 1}}, frozen_box=frozen, box_class=Box)
    data = {"a": 1, "port": 80, "n": {"x": 1}}
    for each in results(bx):
        assert each == bx == data
        assert type(each) is Config
    assert bx.copy().source == copy.deepcopy(bx).source == (bx | {}).source == (bx - {}).source == "file"
    if not frozen:
        bx["source"] = "key"
        assert bx.copy() == bx[:] == {**data, "source": "key"}
        bx.other = Config({"b": 1})
        assert bx == {**data, "source": "key", "other": {"b": 1, "port": 80}}


def test_result_without_init_has_its_own_attributes():
    class Report(Box):
        def __init__(self, path, *args, **kwargs):
            object.__setattr__(self, "path", path)
            object.__setattr__(self, "changes", [])
            super().__init__(*args, box_class=Box, **kwargs)

        def __setitem__(self, key, value):
            self.changes.append(key)
            super().__setitem__(key, value)

        @functools.cached_property
        def total(self):
            return sum(self.values())

    report = Report("/tmp", a=1, b=2)
    assert report.total == 3
    left, right = report - {"a": 1}, {"c": 3} | report
    assert type(right) is Report
    assert (left.path, left.total, report[:1].total, right.total) == ("/tmp", 2, 1, 6)
    assert report.changes == ["a", "b"]
    assert report.total == 3


class NeedsPath(Box):
    """Takes another first argument"""

    def __init__(self, path, *args, **kwargs):
        super().__init__(*args, **kwargs)
        object.__setattr__(self, "path", path)


class NameFirst(Box):
    def __init__(self, name, **kwargs):
        super().__init__(**kwargs)
        self.name = name
        object.__setattr__(self, "path", "/tmp")


class SetsOptions(Box):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, box_class=Box, **kwargs)
        object.__setattr__(self, "path", "/tmp")


class TakesNothing(Box):
    def __init__(self):
        super().__init__({"a": 1, "n": {"b": 2}}, box_class=Box)
        object.__setattr__(self, "path", "/tmp")


class NewNeedsPath(Box):
    _box_defaults = {"box_class": Box}

    def __new__(cls, path, *args, **kwargs):
        new = super().__new__(cls, *args, **kwargs)
        object.__setattr__(new, "path", path)
        return new

    def __init__(self, path, *args, **kwargs):
        super().__init__(*args, **kwargs)


class OtherNew(Box):
    path = "/tmp"

    def __new__(cls, *args, **kwargs):
        return dict.__new__(cls)


DATA = {"a": 1, "n": {"b": 2}}


@pytest.mark.parametrize(
    "bx",
    [
        NeedsPath("/tmp", DATA, box_class=Box),
        NeedsPath("/tmp", {"a": 1}),
        # Stores the data as a key of its own, and in that one again
        pytest.param(NameFirst("x", a=1), marks=needs_recursion_error),
        SetsOptions(DATA),
        TakesNothing(),
        NewNeedsPath("/tmp", DATA),
        OtherNew(DATA),
    ],
)
def test_results_of_a_class_that_takes_other_arguments(bx):
    for each in results(bx):
        assert type(each) is type(bx) and each.path == "/tmp"
        assert each == bx and list(each) == list(bx)
    assert bx | {"x": 1} == {"x": 1} | bx == {"x": 1} + bx == {**bx, "x": 1}


def test_copy_of_a_default_whose_init_changes_its_data():
    class Config(Box):
        def __init__(self, data=None, **kwargs):
            data = {} if data is None else data
            data["loaded"] = True
            super().__init__(data, **kwargs)

    bx = Config({"a": 1}, default_box=True)
    assert bx.missing.copy() == {"loaded": True}
    assert bx == {"a": 1, "loaded": True}


def test_copies_hold_what_items_leaves_out():
    class Public(Box):
        def items(self):  # ty: ignore[incompatible-method-override]
            return [(key, value) for key, value in super().items() if not key.startswith("_")]

    bx = Public({"a": 1, "_b": 2, "n": {"c": 3, "_d": 4}, "rows": [{"_e": 5}]})
    data = {"a": 1, "_b": 2, "n": {"c": 3, "_d": 4}, "rows": [{"_e": 5}]}
    for each in results(bx):
        assert each.to_dict() == data
    assert Box(bx) == {"a": 1, "n": {"c": 3}, "rows": [{}]}


def test_failed_subtraction_restores_the_stored_values():
    class Expanded(Box):
        def __getitem__(self, item, _ignore_default=False):
            value = super().__getitem__(item, _ignore_default=_ignore_default)
            return value.replace("~", "/root") if isinstance(value, str) else value

        def __delitem__(self, key):
            if key == "b":
                raise ValueError("b stays")
            super().__delitem__(key)

    bx = Expanded(a="~/a", b="~/b")
    with pytest.raises(ValueError):
        bx -= {"a": 1, "b": 1}
    assert list(bx.values()) == ["~/a", "~/b"]


class WithDefaults(Box):
    """Sets keys and an internal attribute of its own"""

    _box_internal_attrs = ("source",)

    def __init__(self, *args, source=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.source = source
        self.setdefault("port", 80)


class NeedsHost(Box):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "host" not in self:
            raise ValueError("host is missing")


class SetsEarly(Box):
    def __init__(self, *args, **kwargs):
        self["tags"] = "a,b"
        super().__init__(*args, **kwargs)


def test_keys_set_before_init_are_recast_once():
    bx = SetsEarly(box_recast={"tags": split})
    for result in (bx, bx.copy(), bx[:], bx - {}):
        assert result == {"tags": ["a", "b"]}


@pytest.mark.parametrize("frozen", [False, True])
def test_slices_of_a_class_whose_init_sets_things(frozen):
    bx = WithDefaults({"a": 1, "port": 99, "b": 2}, source="file", frozen_box=frozen)
    for result in (bx[:], copy.deepcopy(bx), bx - {}):
        assert list(result.items()) == [("a", 1), ("port", 99), ("b", 2)]
    assert list(bx[::-1]) == ["b", "port", "a"]
    assert bx[:1] == {"a": 1} and bx[1:][:1] == {"port": 99} and bx[:0] == {}
    for result in (bx[:], bx[:1], bx - {}, bx | {}, copy.deepcopy(bx)):
        assert type(result) is WithDefaults and result.source == "file"


def test_deleted_default_does_not_come_back():
    bx = WithDefaults({"a": 1, "p ort": 2})
    del bx["port"]
    for result in (bx[:], copy.deepcopy(bx), bx - {}):
        assert result == {"a": 1, "p ort": 2}
    bx = WithDefaults({"po-rt": 1, "po rt": 2})
    bx.po_rt = 3
    del bx["port"], bx["po rt"]
    assert bx[:].po_rt == copy.deepcopy(bx).po_rt == 1


def test_config_box_whose_init_sets_keys():
    class Defaults(ConfigBox):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.setdefault("port", 80)
            self.set_comment("port", "from init")

    bx = Defaults({"Host": "a", "PORT": 1})
    bx.del_comment("port")
    for result in (bx[:], copy.deepcopy(bx), bx - {}):
        assert result.HOST == "a" and list(result) == ["Host", "PORT"] and result.get_comment("port") is None


def test_class_whose_init_needs_a_key():
    bx = NeedsHost({"port": 1, "host": "a", "n": {"host": "b"}})
    for result in (bx[:], copy.deepcopy(bx), bx - {}, {} | bx, {"port": 2} + bx):
        assert type(result) is NeedsHost and result == bx
    assert bx[:1] == {"port": 1} and bx - {"host": 1} == {"port": 1, "n": {"host": "b"}}


class Settings(Box):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setdefault("timeout", 10)
        self.set_comment("timeout", "seconds")


class User(ConfigBox):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "name" not in self:
            raise ValueError("a user needs a name")


def test_copies_of_a_class_whose_init_sets_keys():
    bx = Settings(a=1, b=2)
    for result in (bx[:], copy.deepcopy(bx), bx - {}, pickle.loads(pickle.dumps(bx))):
        assert list(result.items()) == [("a", 1), ("b", 2), ("timeout", 10)]
    assert bx[:1] == {"a": 1}
    del bx["timeout"]
    for result in (bx[:], copy.deepcopy(bx), bx - {}, pickle.loads(pickle.dumps(bx))):
        assert result == bx == {"a": 1, "b": 2} and type(result) is Settings
        result["timeout"] = 1
        assert result.get_comment("timeout") is None


def test_copies_of_a_class_whose_init_needs_a_key():
    bx = User(name="n", Id=1, box_class=Box)
    for result in (bx[:], copy.deepcopy(bx), bx - {"x": 1}):
        assert result == bx and type(result) is User and result.ID == 1
    assert bx[1:] == bx - {"NAME": 1} == {"Id": 1}


def test_copies_of_a_class_that_copies_its_data_are_converted_once():
    class Config(Box):
        def __init__(self, data=(), **kwargs):
            data = data.copy() if data else {}
            data["seen"] = True
            super().__init__(data, **kwargs)

    options: dict[str, Any] = {"box_recast": {"tags": split}, "box_intact_types": (Box,)}
    bx = Config({"tags": "a,b"}, **options)
    bx.set_comment("tags", "names")
    bx.me = bx
    for result in (bx.copy(), bx | {}):
        assert result.tags == ["a", "b"] and result.me is result and result.get_comment("tags") == {"eol": "names"}


def test_init_again_with_other_options_keeps_the_items():
    bx = Box({"userName": {"a": 1}})
    same = bx.userName
    bx.__init__()  # type: ignore[misc]
    bx.__init__(camel_killer_box=True)  # type: ignore[misc]
    assert bx == {"userName": {"a": 1}} and bx.userName is same


def test_new_that_returns_a_finished_box():
    """Neither a shared nor a finished Box takes the result of an operator"""

    class ByName(Box):
        known: dict = {}

        def __new__(cls, *args, **kwargs):
            return cls.known.setdefault("one", super().__new__(cls, *args, **kwargs))

    one = ByName(a=1)
    other = Box.__new__(ByName)
    Box.__init__(other, {"b": 1, "c": 2})
    assert other - {"b": 1} == {"c": 2} and one == {"a": 1}


@pytest.mark.parametrize("method", ["update", "merge_update"])
@pytest.mark.parametrize("box_class", [Box, ConfigBox])
def test_update_in_setitem_while_a_box_is_copied(box_class, method):
    class Derived(box_class):
        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            if key == "name":
                getattr(self, method)({"label": f"<{value}>"})

    bx = Derived(name="x", tags="a,b", box_recast={"tags": split})
    expected = {"name": "x", "label": "<x>", "tags": ["a", "b"]}
    assert bx == bx.copy() == bx[:] == expected
    other = Derived(box_recast={"tags": split})
    getattr(other, method)(bx)
    assert other == expected


class TakesNoOptions(DDBox):
    """A singleton as it is often written, its __new__ and __init__ have no arguments"""

    instance = None

    def __new__(cls):
        if cls.instance is None:
            cls.instance = super().__new__(cls)
        return cls.instance

    def __init__(self):
        super().__init__({"a": 1, "n": {"x": 1}}, box_class=Box, box_intact_types=(tuple,))


def test_operators_and_pickle_of_a_class_whose_new_takes_no_options():
    bx = TakesNoOptions()
    data = {"a": 1, "n": {"x": 1}}
    for result in ({"b": 1} | bx, {"b": 1} + bx):
        assert type(result) is TakesNoOptions and result == {"b": 1, **data}
    assert bx - {"a": 1} == {"n": {"x": 1}} and bx[:1] == {"a": 1}
    assert copy.deepcopy(bx) == pickle.loads(pickle.dumps(bx)) == bx == data
    bx -= {"a": 1}
    assert TakesNoOptions.instance == {"n": {"x": 1}}


class Encoded(Box):
    """Changes the values it stores, and undoes that when they are read"""

    def __setitem__(self, key, value):
        super().__setitem__(key, value.encode().hex() if isinstance(value, str) else value)

    def __getitem__(self, item, *args, **kwargs):
        value = super().__getitem__(item, *args, **kwargs)
        return bytes.fromhex(value).decode() if isinstance(value, str) else value


class EncodedWithInit(Encoded):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)


@pytest.mark.parametrize("cls", [Encoded, EncodedWithInit])
def test_copies_of_a_class_that_changes_values_back_and_forth(cls):
    bx = cls(name="ann", n={"name": "bob"})
    assert list(bx.values())[0] == "616e6e"
    for result in (*results(bx), cls(bx), cls(inner=bx).inner, cls(inner=bx).copy().inner):
        assert type(result) is cls and result == bx
        assert result.name == "ann" and result.n.name == "bob"


@pytest.mark.parametrize("box_class", [Box, ConfigBox])
def test_copies_of_a_class_that_only_changes_what_is_read(box_class):
    class Upper(box_class):
        def __getitem__(self, item, *args, **kwargs):
            value = super().__getitem__(item, *args, **kwargs)
            return value.upper() if isinstance(value, str) else value

    bx = Upper(name="ann", n={"name": "bob"})
    assert bx.copy().name == "ANN"
    assert list(bx.copy().values()) == ["ann", {"name": "bob"}]


def test_nested_boxes_keep_the_arguments_of_a_partial_box_class():
    class Item(Box):
        def __init__(self, *args, client=None, **kwargs):
            super().__init__(*args, **kwargs)
            object.__setattr__(self, "client", client)

    options: dict[str, Any] = {"box_class": functools.partial(Item, client="client")}
    bx = Box({"a": {"b": {"c": 1}}, "rows": [{}]}, **options)
    for result in results(bx):
        assert result == bx
        assert result.a.client == result.a.b.client == result.rows[0].client == "client"
    for result in (copy.deepcopy(bx.a), bx.a - {}, bx.a[:], {} | bx.a, {} + bx.a):
        assert type(result) is Item and result == bx.a and result.client == "client"

    class Other(Box):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)

    other = Other({"a": {}}, **options)
    assert type(copy.deepcopy(other)) is type(other - {}) is Other


class Guarded(Box):
    """Only takes attributes until it is complete"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        object.__setattr__(self, "complete", True)

    def __setattr__(self, key, value):
        if self.__dict__.get("complete"):
            raise AttributeError(key)
        super().__setattr__(key, value)


class AttributesAreItems(Box):
    def __setattr__(self, key, value):
        self[key] = value


@pytest.mark.parametrize("cls", [Guarded, AttributesAreItems])
def test_pickle_of_a_class_with_its_own_setattr(cls):
    bx = pickle.loads(pickle.dumps(cls({"a": {"b": 1}})))
    assert type(bx) is type(bx.a) is cls
    assert bx == {"a": {"b": 1}}


def test_copying_a_default_adds_nothing_when_init_changes_its_data():
    class Marked(Box):
        def __init__(self, data=None, **options):
            if data is not None:
                data["copied"] = True
            super().__init__(data or {}, **options)

    box = Marked(default_box=True)
    assert box.missing.copy() == box.missing == box == {}


class PathFirst(Box):
    _box_internal_attrs = ("path",)

    def __init__(self, path, data=(), **options):
        super().__init__(data, **options)
        self.path = path


class PathOnly(Box):
    def __init__(self, path=None, **data):
        super().__init__(**data)
        self.path = path


class Keywords(Box):
    def __init__(self, *, name="none", **data):
        super().__init__(**data)
        self.name = name


@pytest.mark.parametrize(
    "make",
    [
        lambda: PathFirst("app.yaml", {"a": 1, "b": {}}, box_class=Box),
        lambda: PathFirst("app.yaml", {"a": 1}),
        pytest.param(lambda: PathOnly("app.yaml", a=1), marks=needs_recursion_error),
        lambda: Keywords(name="app", a=1),
    ],
)
def test_copies_of_a_class_whose_init_does_not_take_the_data_first(make):
    settings = make()
    for result in (settings.copy(), copy.copy(settings), settings | {}, settings + {}, settings - {}, settings[:]):
        assert type(result) is type(settings) and result == settings and result is not settings
    assert settings | {"a": 2} == settings + {"a": 2} == {**settings, "a": 2}
    assert {"c": 3} | settings == {"c": 3} + settings == {"c": 3, **settings}


def test_operators_do_not_change_a_class_with_one_instance():
    class Settings(Box):
        only = None

        def __new__(cls, *args, **kwargs):
            if cls.only is None:
                cls.only = super().__new__(cls, *args, **kwargs)
            return cls.only

    settings = Settings(debug=1)
    assert settings | {"debug": 2} == settings + {"debug": 2} == {"debug": 2}
    assert settings.copy() == settings == {"debug": 1}
    assert settings.copy() is not settings and Settings() is settings


def test_a_box_that_is_called_again_keeps_its_comments_and_attributes():
    class Settings(Box):
        only = None

        def __new__(cls, *args, **kwargs):
            if cls.only is None:
                cls.only = super().__new__(cls, *args, **kwargs)
            return cls.only

    settings = Settings({"user-id": 1, "user_id": 2})
    settings["user-id"] = 3
    settings.set_comment("user-id", "set last")
    settings.set_comment(None, "Settings")
    assert settings["user_id"] == 2
    del settings["user_id"]
    settings["user id"] = 4
    settings["user-id"] = 5
    assert settings.user_id == 5
    assert Settings() is settings
    assert settings.user_id == 5
    assert settings.get_comment("user-id") == {"eol": "set last"}
    assert settings.get_comment() == {"start": "Settings"}


class Rows(BoxList):
    def __init__(self, path, items=(), **options):
        super().__init__(items, **options)
        self.path = path


class WithTotal(BoxList):
    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.append("total")


def test_slices_and_deep_copies_of_a_box_list_with_its_own_init():
    rows = Rows("rows.csv", [{"a": 1}, {"b": 2}])
    rows.set_comment(1, "second")
    part = rows[1:]
    assert type(part) is Rows and part == [{"b": 2}] and part[0] is rows[1]
    assert part.get_comment(0) == {"eol": "second"}
    deep = copy.deepcopy(rows)
    assert type(deep) is Rows and deep == rows and deep.path == "rows.csv" and deep[0] is not rows[0]

    total = WithTotal([1])
    assert total[:] == total.copy() == copy.deepcopy(total) == [1, "total"]
