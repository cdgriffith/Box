#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ConfigBox, SBox, DDBox, StrictBox and user subclasses of Box."""

import copy
import functools

import pytest

from box import Box, BoxError, BoxKeyError, ConfigBox, DDBox, SBox, StrictBox
from box.exceptions import BoxTypeError


class Dots(Box):
    _box_defaults = {"box_dots": True}


class Camel(Box):
    _box_defaults = {"camel_killer_box": True}


# ---- ConfigBox ----


@pytest.mark.parametrize("path", ["name.x", "items[9]", "items[0].x", "items[x]", "nope.x"])
def test_config_box_helpers_use_the_default_for_any_missing_path(path):
    config = ConfigBox({"name": "app", "items": [1]}, box_dots=True)
    assert config.get(path, 5) == 5
    assert config.int(path, 5) == config.getint(path, 5) == 5
    assert config.float(path, 1.5) == 1.5
    assert config.bool(path, True) is True
    assert config.list(path, ["a"]) == ["a"]


def test_config_box_helpers_do_not_convert_methods():
    config = ConfigBox({"items": "1,2"})
    assert config.list("items") == ["1", "2"]
    for helper in (config.bool, config.int, config.float, config.list):
        with pytest.raises(BoxKeyError):
            helper("update")
    assert ConfigBox(default_box=True).bool("update") is False


def test_config_box_helpers_still_convert_properties():
    class Config(ConfigBox):
        @property
        def port(self):
            return "80"

    assert Config().int("port") == 80


@pytest.mark.parametrize("key", [42, (1, 2), None])
def test_config_box_helpers_with_a_key_that_is_not_a_str(key):
    assert ConfigBox({key: "5"}).int(key) == 5
    with pytest.raises(BoxKeyError):
        ConfigBox().int(key)
    assert ConfigBox().int(key, 7) == 7
    for default in (None, 7):
        with pytest.raises(BoxTypeError):
            ConfigBox().int([], default)


@pytest.mark.parametrize(
    "value, expected",
    [
        ("cam[0], cam[1]", ["cam[0]", "cam[1]"]),
        ("[cam[0], cam[1]]", ["cam[0]", "cam[1]"]),
        ("[::1]:80, [::2]", ["[::1]:80", "[::2]"]),
        ("[a], [b]", ["[a]", "[b]"]),
        ("[1, 2]", ["1", "2"]),
        (" [[1, 2]] ", ["1", "2"]),
        ("a], b", ["a]", "b"]),
        ("[[]]", []),
    ],
)
def test_config_box_list_keeps_the_brackets_of_items(value, expected):
    assert ConfigBox(hosts=value).list("hosts") == expected


def test_config_box_update_does_not_rebuild_the_index_for_every_key(monkeypatch):
    calls = []
    original = ConfigBox._ci_index  # ty: ignore[missing-attribute]

    def counting(self):
        before = self._box_config.get("__ci_index")
        index = original(self)
        calls.append(index is not before)
        return index

    monkeypatch.setattr(ConfigBox, "_ci_index", counting)
    config = ConfigBox()
    config.update({f"key_{number}": number for number in range(100)})
    assert sum(calls) <= 1


def test_attribute_assignment_changes_the_key_attribute_access_reads():
    config = ConfigBox({"USER_ID": 1, "user-id": 20})
    assert config.user_id == 1
    config.user_id = 5
    assert config.to_dict() == {"user-id": 20, "user_id": 5}

    dotted = Box({"a": {"b": 1}, "a-b": 20}, box_dots=True)
    assert getattr(dotted, "a.b") == 1
    setattr(dotted, "a.b", 5)
    assert dotted.to_dict() == {"a": {"b": 5}, "a-b": 20}


def test_config_box_subtracts_a_box_like_a_dict():
    config = ConfigBox({"Host": 1, "Server": {"Port": 2, "user": 3}})
    other = {"host": 0, "server": {"PORT": 0}}
    assert config - other == config - Box(other) == config - ConfigBox(other) == {"Server": {"user": 3}}


def test_config_box_list_path_ignores_case_with_box_dots_exclude():
    config = ConfigBox({"Items": [1, 2]}, box_dots=True, box_dots_exclude=r"I")
    assert config["Items[1]"] == config["items[1]"] == 2
    assert "ITEMS[1]" in config


def test_config_box_rewrites_a_literal_dotted_key():
    # "Db" is no container, so the dotted key is stored as it is
    config = ConfigBox({"Db": 1}, box_dots=True)
    config["db.host"] = "a"
    config["db.host"] = "b"
    config.set_comment("db.host", "note")
    config["DB.HOST"] = "c"
    assert config.to_dict() == {"Db": 1, "Db.HOST": "c"}
    assert config.get_comment("db.host") == {"eol": "note"}


def test_config_box_default_does_not_add_a_key_in_another_case():
    config = ConfigBox({"Server": "text"}, box_dots=True, default_box=True, default_box_create_on_get=True)
    assert config.get("server.port") == {}
    assert config.to_dict() == {"Server": "text"}


def test_config_box_merges_keys_that_are_not_str():
    config = ConfigBox({1: {"A": 1}, b"Raw": 1})
    config.merge_update({1: {"a": 2}, b"raw": 2})
    assert config.to_dict() == {1: {"a": 2}, b"Raw": 1, b"raw": 2}


# ---- Subclasses ----


def test_box_defaults_of_every_base_are_inherited():
    class DotsConfig(ConfigBox, DDBox):
        pass

    class Both(Dots, Camel):
        _box_defaults = {"frozen_box": True}

    class Mixin:
        _box_defaults = {"default_box": True}

    class Mixed(Mixin, Dots):
        pass

    config = DotsConfig({"Server.Port": 80})
    assert config.server.port == 80
    assert Both({"someKey": 1}) == {"some_key": 1}
    with pytest.raises(BoxError, match="frozen"):
        Both().a = 1
    mixed = Mixed()
    mixed["a.b"] = 1
    assert mixed.to_dict() == {"a": {"b": 1}}

    class Broken:
        _box_defaults = {"default_bax": True}

    with pytest.raises(BoxError, match="default_bax"):
        type("Child", (Broken, Box), {})


@pytest.mark.parametrize("outer, inner", [(Box, SBox), (StrictBox, Box), (DDBox, ConfigBox)])
def test_default_box_uses_box_class(outer, inner):
    box = outer({"known": {}}, default_box=True, box_class=inner)
    assert type(box["missing"]) is type(box["known"]) is inner
    assert box["known"].a.b == box["missing"].a.b == {}
    box["missing"].a.b = 1
    assert box.to_dict() == {"known": {}, "missing": {"a": {"b": 1}}}
    assert type(Box(default_box=True, default_box_attr=SBox).missing) is SBox


class Port:
    """Validates and stores the value under another key. Its __get__ fails on the class with an AttributeError"""

    def __get__(self, obj, cls=None):
        return obj.get("_port", "unset")

    def __set__(self, obj, value):
        obj["_port"] = int(value)

    def __delete__(self, obj):
        del obj["_port"]


class WriteOnly:
    def __set__(self, obj, value):
        obj["written"] = value


class Lazy:
    """A cached_property of another library"""

    def __init__(self, function):
        self.function = function

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, obj, cls=None):
        return obj.__dict__.setdefault(self.name, self.function(obj))


class CachedProperty(property):
    """As in werkzeug, a property that has its own __set__ and __delete__"""

    def __set__(self, obj, value):
        obj.__dict__["stored"] = value

    def __delete__(self, obj):
        del obj.__dict__["stored"]


class DescriptorMixin:
    port = Port()
    write_only = WriteOnly()
    debug = False
    Nested = dict

    @functools.cached_property
    def total(self):
        return self.a * 10  # ty: ignore[missing-attribute]

    lazy = Lazy(lambda self: self.a + 1)
    stored = CachedProperty(lambda self: self.__dict__.get("stored", "nothing"))

    @property
    def read_only(self):
        return "fixed"

    def method(self):
        return "method"

    partial = functools.partialmethod(method)
    class_method = classmethod(lambda cls: cls)


@pytest.mark.parametrize("box_class", [Box, ConfigBox, StrictBox, DDBox])
class TestDescriptors:
    def make(self, box_class, **options):
        class Described(DescriptorMixin, box_class):
            __slots__ = ("slot",)

        class Child(Described):
            pass

        return Child({"a": 1}, **options)

    def test_data_descriptor(self, box_class):
        bx = self.make(box_class)
        bx.port = "80"
        assert bx == {"a": 1, "_port": 80}
        assert bx.port == 80
        with pytest.raises(ValueError):
            bx.port = "http"
        del bx.port
        assert bx == {"a": 1}
        assert bx.port == "unset"
        bx.write_only = 3
        assert bx == {"a": 1, "written": 3}

    @pytest.mark.parametrize("name, value", [("total", 10), ("lazy", 2), ("stored", "nothing")])
    def test_cached_properties(self, box_class, name, value):
        bx = self.make(box_class)
        assert getattr(bx, name) == value
        setattr(bx, name, 7)
        assert getattr(bx, name) == 7
        delattr(bx, name)
        assert getattr(bx, name) == value
        assert bx == {"a": 1}

    def test_cleared_cached_property_is_computed_again(self, box_class):
        bx = self.make(box_class)
        assert bx.total == 10
        bx.a = 5
        del bx.total
        assert bx.total == 50
        assert bx.copy().total == copy.deepcopy(bx).total == 50

    def test_deleting_what_is_not_cached(self, box_class):
        bx = self.make(box_class, default_box=False)
        with pytest.raises(BoxKeyError):
            del bx.total
        bx["total"] = 1
        del bx.total
        assert bx == {"a": 1}

    def test_other_names_stay_keys(self, box_class):
        names = ["debug", "Nested", "read_only", "method", "partial", "class_method", "slot"]
        bx = self.make(box_class)
        bx.update(dict.fromkeys(names))  # a StrictBox takes no new ones
        before = {name: getattr(bx, name) for name in names if name not in ("partial", "slot")}
        for name in names:
            setattr(bx, name, 1)
            assert bx[name] == 1
        assert {name: getattr(bx, name) for name in before} == before
        assert bx.partial() == "method"
        assert bx.slot == 1
        for name in names:
            delattr(bx, name)
        assert bx == {"a": 1}

    def test_frozen(self, box_class):
        bx = self.make(box_class, frozen_box=True)
        assert bx.total == 10
        for name in ("port", "total", "lazy", "stored"):
            with pytest.raises(BoxError, match="frozen"):
                setattr(bx, name, 1)
            with pytest.raises(BoxError, match="frozen"):
                delattr(bx, name)
        assert bx == {"a": 1}


def test_class_of_a_box_can_be_changed():
    bx = Box(a=1)
    bx.__class__ = ConfigBox
    assert type(bx) is ConfigBox
    assert bx == {"a": 1}
    assert bx.A == 1


class TestInternalAttributes:
    def test_a_string_is_one_name(self):
        class Typo(Box):
            _box_internal_attrs = "source_path"

        bx = Typo()
        bx.path = 1
        bx.s = 2
        bx.source_path = 3
        assert bx == bx.copy() == {"path": 1, "s": 2}
        assert bx.copy().source_path == 3
        assert Typo._box_internal_attrs == ("source_path",)

    @pytest.mark.parametrize("kind", [tuple, list, set, frozenset])
    def test_names_of_all_parents_count(self, kind):
        class Mixin:
            _box_internal_attrs = "mixed"

        class Document(Box):
            _box_internal_attrs = kind(["source_path"])

        class Author(Box):
            _box_internal_attrs = ("author", "name")

        class Report(Mixin, Document, Author):
            pass

        class Annual(Report):
            _box_internal_attrs = kind(["year", "author"])

        class Same(Document):
            _box_internal_attrs = kind([*Document._box_internal_attrs, "more"])

        class Nothing(Document):
            _box_internal_attrs = None

        assert type(Same._box_internal_attrs) is type(Annual._box_internal_attrs) is kind
        assert set(Same._box_internal_attrs) == {"source_path", "more"}
        assert set(Nothing._box_internal_attrs) == {"source_path"}
        assert set(Report._box_internal_attrs) == {"mixed", "source_path", "author", "name"}
        annual = Annual(a=1)
        names = {"mixed", "source_path", "author", "name", "year"}
        assert set(annual._box_internal_attrs) == names
        for name in names:
            setattr(annual, name, name)
        for each in (annual, annual.copy(), copy.deepcopy(annual)):
            assert each == {"a": 1}
            assert {getattr(each, name) for name in names} == names
        assert Box._box_internal_attrs == ()

    def test_strict_box(self):
        class Strict(StrictBox):
            _box_internal_attrs = ("one",)

        class Child(Strict):
            _box_internal_attrs = ("two",)

        bx = Child()
        bx.one = bx.two = 1
        assert bx == {}


def test_properties_without_the_init_subclass_of_box():
    class Plugin(Box):
        known: list = []

        def __init_subclass__(cls):
            cls.known.append(cls.__name__)  # no super().__init_subclass__()

    class Example(Plugin):
        @property
        def level(self):
            return self["_level"]

        @level.setter
        def level(self, value):
            self["_level"] = value.lower()

        @level.deleter
        def level(self):
            del self["_level"]

    bx = Example(a=1)
    bx.level = "DEBUG"
    assert bx == {"a": 1, "_level": "debug"}
    del bx.level
    assert bx == {"a": 1}


def test_names_in_slots_have_a_default():
    class Slots(Box):
        __slots__ = ("x",)

    bx = Slots(default_box=True)
    bx.x.y = 1
    assert bx == {"x": {"y": 1}}


@pytest.mark.parametrize("cls", [Box, SBox, DDBox, ConfigBox, StrictBox])
def test_class_can_be_assigned(cls):
    class Sub(cls):
        pass

    bx = cls(a=1)
    bx.__class__ = Sub
    assert type(bx) is Sub and bx == {"a": 1}


def test_pop_with_a_getitem_that_takes_only_the_key():
    class Upper(Box):
        def __getitem__(self, item):  # ty: ignore[incompatible-method-override]
            value = super().__getitem__(item)
            return value.upper() if isinstance(value, str) else value

    bx = Upper(a="a", b="b", c="c", d={})
    assert bx.pop("a") == "A"
    assert bx.pop("b", None) == "B"
    assert bx.popitem() == ("d", {})
    assert bx.pop("x", 1) == 1
    with pytest.raises(BoxKeyError):
        bx.pop("x")
    assert Upper(default_box=True).pop("x") == {}
    assert bx == {"c": "c"}


def test_new_that_does_not_call_the_one_of_box():
    class Plain(Box):
        def __new__(cls, *args, **kwargs):
            return dict.__new__(cls)

    assert Plain({"a": {"b": 1}}, c=2).to_dict() == {"a": {"b": 1}, "c": 2}
    assert Plain(frozen_box=True)._box_config["frozen_box"]


def test_operators_with_a_new_that_does_not_call_the_one_of_box():
    class Plain(ConfigBox):
        def __new__(cls, *args, **kwargs):
            return dict.__new__(cls)

    bx = Plain(a={"b": 1}, c=2)
    for result in (bx[:1], bx - {"c": 2}, copy.deepcopy(bx) - {"c": 2}, {"a": {"b": 1}} | bx - {"c": 2}):
        assert type(result) is Plain
        assert result == {"a": {"b": 1}}
    with pytest.raises(BoxError, match="_box_config key must exist"):  # no endless recursion
        Plain.__new__(Plain)["a"]


def test_dotted_path_starts_with_a_key_that_only_the_class_has():
    class Layered(Box):
        defaults = Box(db={"host": "localhost"})

        def keys(self, dotted=False):
            return [*super().keys(dotted), *self.defaults]

        def __getitem__(self, item, _ignore_default=False):
            if item in self.defaults and not dict.__contains__(self, item):
                return self.defaults[item]
            return super().__getitem__(item, _ignore_default)

    bx = Layered(a=1, box_dots=True)
    assert bx["db.host"] == "localhost"
    bx["db.host"] = "example.org"
    assert bx.db.host == "example.org"
    assert dict.keys(bx) == {"a"}


def test_keys_added_while_the_box_is_read():
    """As another thread can do it, a nested Box adds one here. The items are taken at once, as dict.copy() does. A copy
    doesn't call the class of a nested Box"""
    configs = []

    class Section(Box):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            for config in configs:
                config["made"] = 1

        def to_dict(self):
            for config in configs:
                config["exported"] = 1
            return super().to_dict()

    config = Box({"a": {"x": 1}, "b": 2}, box_class=Section)
    configs.append(config)
    assert config.copy() == config == {"a": {"x": 1}, "b": 2}
    assert Box(config, box_class=Section) == {"a": {"x": 1}, "b": 2}
    assert config.to_dict() == {"a": {"x": 1}, "b": 2, "made": 1}
    assert config.exported == 1
