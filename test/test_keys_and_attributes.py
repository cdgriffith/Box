#!/usr/bin/env python
# -*- coding: utf-8 -*-
# Construction, item and attribute access, and key conversion of Box
import base64
import copy
import enum
import pickle
import unicodedata
import zlib
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath
from typing import Any, Generic, TypeVar

import pytest

from box import Box, BoxError, BoxKeyError, BoxList, ConfigBox, StrictBox
from box.exceptions import BoxValueError, BoxWarning
from test.common import needs_recursion_error

T = TypeVar("T")


class RecastBox(Box):
    def describe(self):
        return "recast"


class RecastList(BoxList):
    pass


class GenericBox(Box, Generic[T]):
    pass


class Level(str, enum.Enum):
    LOW = "low"
    VERY_HIGH = "very-high"


class TestAttributeAssignment:
    @pytest.mark.parametrize("box_class", [Box, ConfigBox, StrictBox])
    @pytest.mark.parametrize(
        "key, attribute",
        [(8080, "x8080"), (None, "xNone"), (True, "xTrue"), (1.5, "x1_5"), (("a", "b"), "a_b"), (b"a b", "a_b")],
    )
    def test_alias_of_a_key_that_is_not_a_string(self, box_class, key, attribute):
        bx = box_class({key: 1})
        setattr(bx, attribute, 2)
        assert bx.to_dict() == {key: 2}
        assert getattr(bx, attribute) == 2
        delattr(bx, attribute)
        assert bx.to_dict() == {}

    @pytest.mark.parametrize("box_class", [Box, StrictBox])
    def test_property_setter_goes_before_an_alias(self, box_class):
        class User(box_class):
            @property
            def user_id(self):
                return self["uid"]

            @user_id.setter
            def user_id(self, value):
                self["uid"] = value

        user = User({"user-id": 1, "uid": 2})
        assert user.user_id == 2
        user.user_id = 3
        assert user.user_id == 3
        assert user.to_dict() == {"user-id": 1, "uid": 3}

    @pytest.mark.parametrize("frozen", [False, True])
    def test_generic_alias_does_not_add_a_key(self, frozen):
        bx = Box[str, int](a=1, frozen_box=frozen)  # ty: ignore[not-callable]
        assert bx.to_dict() == {"a": 1}
        assert bx.__orig_class__ == Box[str, int]
        assert bx.copy() == copy.deepcopy(bx) == pickle.loads(pickle.dumps(bx)) == {"a": 1}
        assert GenericBox[int]({"a": 1}).to_dict() == {"a": 1}

    def test_failing_property_is_not_a_missing_key(self):
        class Report(Box):
            @property
            def total(self):
                return object().amount  # ty: ignore[missing-attribute]

        with pytest.raises(BoxKeyError, match="amount"):
            Report(default_box=True).total
        # Names of the metaclass are not attributes of the Box
        assert Report(default_box=True).mro == {}


class TestKeywordNames:
    @pytest.mark.parametrize("box_class", [Box, ConfigBox, StrictBox])
    def test_self_and_cls_are_ordinary_keys(self, box_class):
        links = {"self": "https://example.com/1", "cls": 2}
        assert box_class(**links) == links
        assert box_class({"a": 1}, **links) == {"a": 1, **links}
        for method in ("update", "merge_update"):
            bx = box_class()
            getattr(bx, method)(**links)
            assert bx == links


def test_frozen_box_rejects_the_key_named_like_its_config():
    bx = Box(a=1, frozen_box=True)
    before = hash(bx)
    with pytest.raises(BoxError, match="frozen"):
        bx["_box_config"] = 5
    with pytest.raises(BoxError, match="frozen"):
        ConfigBox(a=1, frozen_box=True)["_box_config"] = 5
    assert hash(bx) == before
    assert bx == {"a": 1}


class TestSafeKeys:
    @pytest.mark.parametrize("box_class", [Box, ConfigBox])
    @pytest.mark.parametrize(
        "keys", [["user-id", "user_id"], ["user-id", "user id"], ["user-id", "user id", "user!id"]]
    )
    @pytest.mark.parametrize("remove", ["item", "pop", "pop default", "popitem"])
    def test_deleting_a_key_returns_the_attribute_to_the_others(self, box_class, keys, remove):
        bx = box_class({key: i for i, key in enumerate(keys)})
        while len(bx) > 1:
            assert bx.user_id == len(bx) - 1
            if remove == "item":
                del bx[list(bx)[-1]]
            elif remove == "pop":
                bx.pop(list(bx)[-1])
            elif remove == "pop default":
                bx.pop(list(bx)[-1], None)
            else:
                bx.popitem()
        assert bx.user_id == 0
        bx.user_id = 5
        assert bx.to_dict() == {"user-id": 5}
        del bx.user_id
        assert not hasattr(bx, "user_id")
        assert bx._box_config["__safe_keys"] == {}

    def test_attribute_returns_every_time(self):
        bx = Box()
        for _ in range(2):  # the keys of an earlier round are forgotten
            bx["a-b"] = 1
            bx["a b"] = 2
            del bx["a b"]
            assert bx.a_b == 1
            del bx["a-b"]
            assert not hasattr(bx, "a_b")

    def test_config_box_attribute_returned_by_a_key_that_is_not_a_string(self):
        bx = ConfigBox({"1": "text", 1: "int"})
        assert bx.x1 == "int"
        assert not hasattr(bx, "X1")  # only str keys ignore case
        del bx[1]
        assert bx.X1 == "text"

    def test_last_written_key_keeps_the_attribute(self):
        bx = Box({"a-b": 1, "a b": 2, "a!b": 3})
        bx["a-b"] = 4
        assert bx.a_b == 4
        del bx["a b"]
        assert bx.a_b == 4
        del bx["a-b"]
        assert bx.a_b == 3
        bx["a b"] = 5
        bx.clear()
        bx["a!b"] = 6
        del bx["a!b"]
        assert not hasattr(bx, "a_b")

    def test_kept_camel_key_returns_the_attribute(self):
        bx = Box({"fooBar": 1, "foo_bar": 2}, camel_killer_box=True, camel_killer_box_keep_keys=True)
        del bx["foo_bar"]
        assert bx.foo_bar == 1

    def test_duplicates_are_still_noticed_after_a_delete(self):
        with pytest.warns(BoxWarning):
            bx = Box({"a-b": 1, "a b": 2}, box_duplicates="warn")
        del bx["a b"]
        with pytest.warns(BoxWarning, match="Duplicate"):
            bx["a b"] = 3

    def test_config_box_rejected_spelling_returns_the_attribute(self):
        bx = ConfigBox({"Max-Size": 1}, box_recast={"MAX-SIZE": int})
        with pytest.raises(BoxValueError):
            bx["MAX-SIZE"] = "x"
        assert bx.Max_Size == 1
        bx["MAX-SIZE"] = "2"
        assert bx.MAX_SIZE == 2

    @pytest.mark.parametrize("options", [{}, {"box_duplicates": "error"}])
    def test_rejected_value_does_not_take_the_attribute(self, options):
        bx = Box(box_dots=True, **options)
        with pytest.raises(BoxKeyError):
            bx["my-key"] = {"missing.parent": 1}
        bx["my key"] = 1
        if not options:
            with pytest.raises(BoxKeyError):
                bx["my-key"] = {"missing.parent": 1}
        assert bx.my_key == 1
        bx.my_key = 2
        assert bx.to_dict() == {"my key": 2}

    def test_unhashable_key_leaves_no_attribute(self):
        bx = Box()
        with pytest.raises(TypeError):
            bx[["a"]] = 1
        assert not hasattr(bx, bx._safe_attr(["a"]))

    def test_rejected_value_does_not_create_the_parent(self):
        bx = Box(default_box=True, box_recast={"port": int})
        with pytest.raises(TypeError):
            bx.server[["unhashable"]] = 1
        with pytest.raises(BoxError):
            bx.server["rules"] = {"a b": Box, "nested": {"port": "x"}}
        assert bx.to_dict() == {}

    def test_keys_set_before_init_have_attributes(self):
        class Settings(Box):
            def __init__(self, *args, **kwargs):
                self["max-retries"] = 3
                super().__init__(*args, **kwargs)

        settings = Settings({"time-out": 1})
        assert settings.to_dict() == {"max-retries": 3, "time-out": 1}
        assert settings.max_retries == 3
        assert settings.time_out == 1


class TestSafeNames:
    @pytest.mark.parametrize("key", ["\u00b5m", "e\u0301t\u00e9", "\ufb01n", "\uff21\uff22", "10 \u00b5m", "\u203fa b"])
    @pytest.mark.parametrize("keep_keys", [False, True])
    def test_names_are_what_python_looks_up(self, key, keep_keys):
        bx = Box({key: 1}, camel_killer_box=keep_keys, camel_killer_box_keep_keys=keep_keys)
        name = bx._safe_attr(key)
        assert name.isidentifier()
        assert name == unicodedata.normalize("NFKC", name)
        assert {key, name} & set(dir(bx))
        namespace = {"bx": bx}
        assert eval(f"bx.{name}", namespace) == 1
        exec(f"bx.{name} = 2", namespace)
        assert bx.to_dict() == {key: 2}

    def test_attribute_typed_with_the_same_characters_as_the_key(self):
        bx = Box({"\u00b5": 1, "caf\u0065\u0301": 2})
        assert eval("(bx.\u00b5, bx.caf\u0065\u0301)", {"bx": bx}) == (1, 2)

    def test_string_enum_keys_use_their_value(self):
        bx = Box({Level.LOW: 1, Level.VERY_HIGH: 2})
        assert bx.low == 1
        assert bx.very_high == 2
        bx["very-high"] = 3
        assert bx.very_high == 3
        cameled = Box({"low": 0, Level.LOW: 1, Level.VERY_HIGH: 2}, camel_killer_box=True)
        assert cameled.to_dict() == {"low": 1, "very-high": 2}

    def test_dir_lists_only_names_that_work(self):
        key = PurePosixPath("folder")
        assert "folder" in dir(Box({key: 1}))
        assert Box({key: 1}).folder == 1
        assert "folder" not in dir(Box({key: 1}, conversion_box=False))


class TestRecast:
    def test_camel_killer_recasts_the_key_it_stores(self):
        bx = Box({"IdNum": "5"}, camel_killer_box=True, box_recast={"id_num": int, "RawName": str.upper})
        assert bx == bx.copy() == {"id_num": 5}
        bx["IdNum"] = "6"
        assert bx.id_num == 6
        bx["RawName"] = "x"
        assert bx.raw_name == "X"

    @pytest.mark.parametrize("frozen", [False, True])
    def test_recast_to_a_subclass_keeps_it(self, frozen):
        bx = Box(
            {"user": {"name": "a", "sub": {}}, "rows": [{"b": 1}]},
            box_recast={"user": RecastBox, "rows": RecastList},
            frozen_box=frozen,
        )
        for each in (bx, bx.copy(), copy.deepcopy(bx), bx | {"c": 1}, bx + {"user": {"d": 1}}):
            assert type(each.user) is RecastBox
            assert each.user.describe() == "recast"
            assert type(each.rows) is RecastList
            assert type(each.user.sub) is Box
            assert each.user.sub._box_config["box_namespace"] == ("user", "sub")
            assert each.user._box_config["frozen_box"] is frozen
        if frozen:
            with pytest.raises(BoxError):
                bx.rows.append(1)


def test_init_again_keeps_the_attributes():
    bx = Box({"a b": {"c": 1}})
    bx.__init__({"d e": 2}, box_dots=True)
    assert bx == {"a b": {"c": 1}, "d e": 2}
    assert bx.a_b.c == 1
    assert bx["a b.c"] == 1


def test_camel_killer_is_stable():
    bx = Box({"a_ _b": 1}, camel_killer_box=True)
    assert bx == bx.copy() == {"a_b": 1}


class TestSeparators:
    """camel_killer_box and keys that are not made of letters alone, such as HTTP headers"""

    @pytest.mark.parametrize(
        "key, stored, attribute",
        [
            ("Content-Type", "content-type", "content_type"),
            ("X-API-Key", "x-api-key", "x_api_key"),
            ("ETag", "e_tag", "e_tag"),
            ("Sec-WebSocket-Key", "sec-web_socket-key", "sec_web_socket_key"),
            ("aws:RequestTag/Owner", "aws:request_tag/owner", "aws_request_tag_owner"),
            ("Foo.Bar", "foo.bar", "foo_bar"),
            ("@Type", "@type", "type"),
            ("Foo\u2013Bar", "foo\u2013bar", "foo_bar"),
            ("Tab\tKey", "tab\tkey", "tab_key"),
        ],
    )
    def test_no_underscore_after_a_separator(self, key, stored, attribute):
        bx = Box({key: 1}, camel_killer_box=True)
        assert bx == bx.copy() == pickle.loads(pickle.dumps(bx)) == {stored: 1}
        assert bx[key] == bx[stored] == bx.get(key) == getattr(bx, attribute) == 1
        assert key in bx
        bx[key] = 2
        setattr(bx, attribute, bx[key] + 1)
        bx.update({key: bx[key] + 1})
        assert bx == {stored: 4}
        assert bx.pop(key) == 4

        kept = Box({key: 1}, camel_killer_box=True, camel_killer_box_keep_keys=True)
        assert kept == {key: 1}
        assert getattr(kept, attribute) == 1

    @pytest.mark.parametrize(
        "key, stored",
        [
            ("New Key", "new_key"),
            ("New  Key", "new_key"),
            ("foo_Bar", "foo_bar"),
            ("V2Beta1", "v2_beta1"),
            ("Terrible321KeyA", "terrible321_key_a"),
            ("ALL-CAPS", "all-caps"),
            ("foo-_Bar", "foo-_bar"),
            ("naïveName", "naïve_name"),
            ("Cafe\u0301Name", "cafe\u0301_name"),
            ("名前Name", "名前_name"),
        ],
    )
    def test_other_keys_convert_as_before(self, key, stored):
        bx = Box({key: 1}, camel_killer_box=True)
        assert bx == bx.copy() == {stored: 1}

    def test_box_dots_path_and_literal_key(self):
        headers = Box({"Headers": {"Content-Type": "json"}}, camel_killer_box=True, box_dots=True)
        assert headers["Headers.Content-Type"] == headers["headers.content-type"] == "json"
        headers["Headers.Content-Type"] = "text"
        assert headers == {"headers": {"content-type": "text"}}
        literal = Box({"V1.Name": 1}, camel_killer_box=True, box_dots=True, box_dots_exclude="V1")
        assert literal == literal.copy() == {"v1.name": 1}
        assert literal["V1.Name"] == literal.v1_name == 1


class TestTrailingUnderscore:
    """Characters dropped at the end of a key leave no underscore in its attribute"""

    @pytest.mark.parametrize(
        "key, attribute",
        [
            ("[DEFAULT]", "DEFAULT"),
            ("DEFAULT]", "DEFAULT"),
            (" Name ", "Name"),
            ("(a b) ", "a_b"),
            ("<<b>>", "b"),
            ("$a-_-", "a__"),
            (" a_ ", "a_"),
            ("a_", "a_"),
            ("(1)", "x_1"),
            ("(class)", "xclass"),
            (" ", "x"),
        ],
    )
    def test_attribute(self, key, attribute):
        bx = Box({key: 1})
        assert attribute in dir(bx)
        setattr(bx, attribute, 2)
        assert bx == {key: 2}
        assert getattr(bx.copy(), attribute) == 2
        delattr(bx, attribute)
        assert bx == {}

    def test_pickles_of_box_8(self):
        """Made with Box 8: {"[DEFAULT]": 1, "DEFAULT": 2, "a b": 3}, ConfigBox({"(Max)": 1})"""
        text = (
            "eNpdUtuO0zAQ7W132y697b3dW1lgabj0H7i+FPoEkiWELDdxOtGmSSdOUIoUCV5Q/NdMnAVEHyzZZ86cmTOeHzV7EaZTOu3XdLBi"
            "/cTqhLUqlcqXt+/ev/r84dNXrM2qbI+QewDrsxqr01uMF9iY1ZMMd9g+vTnJcDsMXG+JuxnulTqc25EUsXSwmZc0roQr+Z3cKGxl"
            "2J6w5j9xjvtQgzrUywp8gQ+gkZg8R7oi8eOiCnY06/8PcRHHEXahwkZbgSAMJI8jESg3jFbYy9lwi1E2yMOAL2WMfc3aRHCj8LsM"
            "TLVBWc0WK+nzO8/3ZWTwA22KbeNkTa5Lf4eadQtGGHyTkfLCUu8oZwNCV6HjuRseJ2tfKhM41qxHgULDzGgdSddL8YRVCU3x1IgV"
            "UYdyPJuaVnjGdgn0lkEYSRyaRguGF8TCjnm8WRNnZBlLBR5JW6gYz+dm6kYrjBVe6L+ZxZvL1PYTR+Ll3HyimZIvlMIrmnDnHgnI"
            "uFoLW+K1laiFWaXy/ws37TfmavZqTHv1kO1Q3uSjSC28mVVVho+A1uTxBJo50CI8YQ2KU5jjLdwo6Gjowhh6OfQ1DDQcaDjUcJTD"
            "sYYTOIUzGMLIgvM5XGi4nMMVka9Lo7RzHk3AkSk+zXBSFl4VhS1SNs4NxZcBPqPtbv0Biqnj8wxfmF5WRS8v4VaRuV84nf4GyMz0"
            "yA=="
        )
        bx, config = pickle.loads(zlib.decompress(base64.b64decode(text)))
        assert (bx.DEFAULT, bx["[DEFAULT]"], bx.a_b) == (2, 1, 3)
        del bx["DEFAULT"]
        assert bx.DEFAULT == 1
        del bx.DEFAULT
        assert bx == {"a b": 3}
        assert "DEFAULT" not in dir(bx)
        assert config.max == config.MAX == 1
        assert not hasattr(config, "MAX_")


class TestRecastErrors:
    @staticmethod
    def fail(value):
        raise KeyError(value)

    @staticmethod
    def reject(value):
        raise BoxValueError("not today")

    @pytest.mark.parametrize(
        "recast, value, cause",
        [
            (int, None, TypeError),
            (int, "abc", ValueError),
            (int, float("inf"), OverflowError),
            (Decimal, "abc", InvalidOperation),
            (str.lower, 1, TypeError),
            (fail, 1, KeyError),
            (reject, 1, BoxValueError),
            (RecastBox, [1], TypeError),
            (RecastList, 1, TypeError),
        ],
    )
    def test_every_error_is_a_box_value_error(self, recast, value, cause):
        options: dict[str, Any] = {"box_recast": {"a": recast}}
        bx = Box(b={}, **options)
        for write in (
            lambda: Box(a=value, **options),
            lambda: Box({"b": {"a": value}}, **options),
            lambda: Box([("a", value)], **options),
            lambda: bx.update(a=value),
            lambda: bx.merge_update({"b": {"a": value}}),
            lambda: bx.setdefault("a", value),
            lambda: bx | {"a": value},
            lambda: bx + {"a": value},
            lambda: bx.__setitem__("a", value),
            lambda: setattr(bx.b, "a", value),
        ):
            with pytest.raises(BoxValueError, match="Cannot convert") as error:
                write()
            assert type(error.value.__cause__) is cause
        assert bx == {"b": {}}

    @pytest.mark.parametrize(
        "data, options, key",
        [
            ({"port": "five"}, {}, "port"),
            ({"db": {"main": {"port": "five"}}}, {}, "db.main.port"),
            ({"servers": [{"port": "five"}]}, {}, "servers.port"),
            ({"db": {"port": "five"}}, {"box_namespace": False}, "port"),
        ],
    )
    def test_error_names_the_key(self, data, options, key):
        with pytest.raises(BoxValueError) as error:
            Box(data, box_recast={"port": int}, **options)
        assert str(error.value) == f"Cannot convert five to <class 'int'> for key {key!r}"

    @needs_recursion_error
    def test_data_that_is_nested_too_deep_stays_a_recursion_error(self):
        nested: dict[str, Any] = {}
        nested["a"] = {"b": nested}
        with pytest.raises(RecursionError):
            Box(nested, box_recast={"a": RecastBox})


class TestDuplicates:
    @pytest.mark.parametrize("value", ["Warn", "raise", "", None, False, 1, ["warn"]])
    def test_unknown_values_are_rejected(self, value):
        class Checked(Box):
            _box_defaults = {"box_duplicates": value}

        for create in (
            lambda: Box(box_duplicates=value),
            lambda: Box({}, box_duplicates=value, conversion_box=False),
            lambda: BoxList([{}], box_duplicates=value),
            lambda: Box.from_json("{}", box_duplicates=value),
            Checked,
        ):
            with pytest.raises(BoxValueError, match='"ignore", "warn" or "error"'):
                create()

    @pytest.mark.parametrize("value", ["warn", "warning"])
    def test_known_values(self, value):
        with pytest.warns(BoxWarning):
            Box({"a b": 1, "a-b": 2}, box_duplicates=value)

    SAME = {"fooBar": 1, "foo_bar": 2}

    @pytest.mark.parametrize("box_class", [Box, ConfigBox, StrictBox])
    @pytest.mark.parametrize("keep_keys", [False, True])
    def test_camel_killer_keys_that_become_one(self, box_class, keep_keys):
        class Checked(box_class):
            _box_defaults = {
                "camel_killer_box": True,
                "camel_killer_box_keep_keys": keep_keys,
                "box_duplicates": "error",
                "box_dots": True,
                "default_box": True,
            }

        same, pairs = self.SAME, list(self.SAME.items())
        for create in (
            lambda: Checked(same),
            lambda: Checked(pairs),
            lambda: Checked({"fooBar": 1}, foo_bar=2),
            lambda: Checked(**same),
            lambda: Checked({"a": same}),
            lambda: Checked({"a": [same]}),
            lambda: Checked({"a.x": 1, "a": same}),
            lambda: Checked(Box(same)),
            lambda: Checked.fromkeys(same, 1),
            lambda: Checked.from_json('{"fooBar": 1, "foo_bar": 2}'),
            lambda: Checked({"a": 1}, frozen_box=True) | same,
            lambda: Checked({"a": 1}) + same,
            lambda: same | Checked(),
            lambda: Checked().update(same),
            lambda: Checked().update(pairs),
            lambda: Checked().update({"fooBar": 1}, foo_bar=2),
            lambda: Checked().merge_update(same),
            lambda: Checked().merge_update(pairs),
            lambda: Checked().merge_update({"fooBar": {"a": 1}, "foo_bar": {"b": 1}}),
            lambda: Checked({"a": {"b": 1}}).merge_update({"a": same}),
            lambda: Checked().setdefault("a", same),
            lambda: Checked().__setitem__("a", same),
        ):
            with pytest.raises(BoxError, match=r"Duplicate .*'foo_bar\(foo_bar\)', 'fooBar\(foo_bar\)'"):
                create()

    def test_camel_killer_warning_and_default(self):
        with pytest.warns(BoxWarning, match="fooBar") as warned:
            assert Box(self.SAME, camel_killer_box=True, box_duplicates="warn") == {"foo_bar": 2}
        assert len(warned) == 1
        assert Box(self.SAME, camel_killer_box=True) == {"foo_bar": 2}

    def test_camel_killer_writes_that_are_no_duplicates(self):
        options: dict[str, Any] = {"camel_killer_box": True, "box_duplicates": "error"}
        bx = Box([("fooBar", 1), ("fooBar", 2), (5, 1)], **options)
        bx["foo_bar"] = 3
        bx["FooBar"] = 4
        bx.update(fooBar=5)
        bx.update(foo_bar=6)
        bx.merge_update(fooBar=7)
        assert bx == bx.copy() == copy.deepcopy(bx) == pickle.loads(pickle.dumps(bx)) == {"foo_bar": 7, 5: 1}
        assert bx - self.SAME == {5: 1}
        # left out, so nothing is lost
        assert Box({"fooBar": None, "foo_bar": 2}, default_box=True, **options) == {"foo_bar": 2}
        # the same key to a ConfigBox
        assert ConfigBox({"Host": 1, "HOST": 2}, **options) == {"host": 2}

    def test_camel_killer_box_dots_paths(self):
        options: dict[str, Any] = {
            "camel_killer_box": True,
            "box_duplicates": "error",
            "box_dots": True,
            "default_box": True,
        }
        with pytest.raises(BoxError, match="a.foo_bar"):
            Box({"a.fooBar": 1, "a.foo_bar": 2}, **options)
        with pytest.raises(BoxError, match="foo_bar"):
            Box(**options).update({"a[0].fooBar": 1, "a[0].foo_bar": 2})
        for nested in ({}, Box(), Box(foo_bar=0)):  # not renamed in there
            intact = Box({"a": nested, "a.fooBar": 1, "a.foo_bar": 2}, box_intact_types=(dict,), **options)
            assert intact == {"a": {"fooBar": 1, "foo_bar": 2}}


class Missing:
    """Like pandas.NA, a comparison with anything gives an object without a truth value"""

    def __eq__(self, other):
        return self

    __ne__ = __eq__

    def __hash__(self):
        return 1

    def __bool__(self):
        raise TypeError("boolean value of NA is ambiguous")

    def __repr__(self):
        return "<NA>"


@pytest.mark.parametrize("key", [Missing(), float("nan")])
def test_keys_that_are_not_equal_to_themselves(key):
    bx = Box({key: 1, "NA": 2, "nan": 3})
    assert bx[key] == 1
    bx[key] = 4
    assert bx.pop(key) == 4
    assert bx == {"NA": 2, "nan": 3}
    assert (bx.NA, bx.nan) == (2, 3)
    with pytest.raises(BoxKeyError):
        bx[key]
    assert Box({key: 1}, box_duplicates="error") | {key: 2} == {key: 2}
    for create in (False, True):
        assert Box(default_box=True, default_box_create_on_get=create)[key] == {}


@pytest.mark.parametrize("cls", [Box, ConfigBox])
@pytest.mark.parametrize("key, attribute", [("user[_id]", "user__id"), ("aB-_cD", "a_b__c_d")])
def test_keep_keys_finds_attributes_with_two_underscores(cls, key, attribute):
    bx = cls({key: 1}, camel_killer_box=True, camel_killer_box_keep_keys=True)
    assert attribute in dir(bx)
    assert getattr(bx, attribute) == 1
    setattr(bx, attribute, 2)
    assert bx == {key: 2}
    delattr(bx, attribute)
    with pytest.raises(BoxKeyError):
        getattr(bx, attribute)
