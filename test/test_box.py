#!/usr/bin/env python
# -*- coding: utf-8 -*-
# Test files gathered from json.org and yaml.org
import copy
import json
import os
import pickle
import platform
import shutil
import warnings
from collections import OrderedDict
from collections.abc import Mapping
from io import StringIO
from multiprocessing import Queue
from pathlib import Path
from typing import Any

import pytest
from ruamel.yaml import YAML

from box import Box, BoxError, BoxKeyError, BoxList, ConfigBox, DDBox, SBox
from box.box import _camel_killer, _recursive_tuples  # type: ignore
from box.converters import BOX_PARAMETERS
from box.exceptions import BoxWarning
from test.common import (
    data_json_file,
    data_yaml_file,
    extended_test_dict,
    movie_data,
    test_dict,
    test_root,
    tmp_dir,
    tmp_json_file,
    tmp_msgpack_file,
    tmp_toon_file,
    tmp_yaml_file,
)


class _SubclassBox(Box):
    """Module-level Box subclass so its instances are picklable in tests."""


def mp_queue_test(q):
    bx = q.get()
    try:
        assert isinstance(bx, Box)
        assert bx.a == 4
    except AssertionError:
        q.put(False)
    else:
        q.put(True)


class TestBox:
    @pytest.fixture(autouse=True)
    def temp_dir_cleanup(self):
        shutil.rmtree(str(tmp_dir), ignore_errors=True)
        try:
            os.mkdir(str(tmp_dir))
        except OSError:
            pass
        yield
        shutil.rmtree(str(tmp_dir), ignore_errors=True)

    @pytest.mark.parametrize("removal", ["item", "attribute", "converted_attribute", "pop", "popitem"])
    def test_removed_key_releases_conversion_alias(self, removal):
        bx = Box({"a b": 1}, box_duplicates="error")
        if removal == "item":
            del bx["a b"]
        elif removal == "attribute":
            delattr(bx, "a b")
        elif removal == "converted_attribute":
            del bx.a_b
        elif removal == "pop":
            bx.pop("a b")
        else:
            bx.popitem()

        bx["a-b"] = 2
        assert bx.to_dict() == {"a-b": 2}
        assert bx.a_b == 2
        with pytest.raises(BoxError):
            bx["a b"] = 3

    def test_deleting_none_key_after_conversion_alias_owner(self):
        bx = Box({None: 1, "None": 2})
        del bx["None"]
        del bx[None]
        assert bx.to_dict() == {}

    def test_deleting_colliding_key_keeps_other_conversion_alias(self):
        bx = Box({"a b": 1, "a-b": 2})
        del bx["a b"]
        assert bx.a_b == 2

    def test_attribute_assignment_prefers_exact_key_over_conversion_alias(self):
        bx = Box({"user_id": 1, "user-id": 20})
        bx.user_id += 1
        assert bx.user_id == 2
        assert bx["user-id"] == 20

    def test_attribute_assignment_uses_alias_without_exact_key(self):
        bx = Box({"user-id": 1})
        bx.user_id += 1
        assert bx.to_dict() == {"user-id": 2}

    def test_safe_attrs(self):
        assert Box()._safe_attr("BAD!KEY!1") == "BAD_KEY_1"
        assert Box(camel_killer_box=True)._safe_attr("BAD!KEY!2") == "bad_key_2"
        assert Box()._safe_attr((5, 6, 7)) == "x5_6_7"
        assert Box()._safe_attr(356) == "x356"

    def test_safe_attrs_without_copying_config(self):
        class Config(dict):
            def copy(self):
                pytest.fail("Converting a key should not copy the Box configuration")

        bx = Box(box_safe_prefix="key_")
        bx._box_config = Config(bx._box_config)
        assert bx._safe_attr("remote-id") == "remote_id"
        assert bx._safe_attr(42) == "key_42"
        assert bx._safe_attr("3-D") == "key_3_D"
        assert bx._safe_attr("class") == "key_class"

    def test_camel_killer(self):
        assert _camel_killer("CamelCase") == "camel_case"
        assert _camel_killer("Terrible321KeyA") == "terrible321_key_a"
        bx = Box(camel_killer_box=True, conversion_box=False)

        bx.DeadCamel = 3
        assert bx["dead_camel"] == 3
        assert bx.dead_camel == 3

        bx["BigCamel"] = 4
        assert bx["big_camel"] == 4
        assert bx.big_camel == 4
        assert bx.BigCamel == 4

        bx1 = Box(camel_killer_box=True, conversion_box=True)
        bx1["BigCamel"] = 4
        bx1.DeadCamel = 3
        assert bx1["big_camel"] == 4
        assert bx1["dead_camel"] == 3
        assert bx1.big_camel == 4
        assert bx1.dead_camel == 3
        assert bx1.BigCamel == 4
        assert bx1["BigCamel"] == 4

        del bx1.DeadCamel
        assert "dead_camel" not in bx1
        del bx1["big_camel"]
        assert "big_camel" not in bx1
        assert len(bx1.keys()) == 0

    def test_camel_killer_delete_without_scanning(self):
        class NoIterationBox(Box):
            def __iter__(self):
                raise AssertionError("deleting a key should not iterate over unrelated keys")

        bx = NoIterationBox({"FirstKey": 1, "LastKey": 2}, camel_killer_box=True)
        del bx["LastKey"]
        assert "last_key" not in bx
        assert bx.first_key == 1
        with pytest.raises(BoxKeyError, match="MissingKey"):
            del bx["MissingKey"]

    def test_camel_killer_contains_get_pop_setdefault(self):
        # __getitem__ accepts the original CamelCase spelling, so the
        # membership-based dict methods must accept it too.
        bx = Box({"NewKey": 1}, camel_killer_box=True)
        assert list(bx.keys()) == ["new_key"]
        assert "NewKey" in bx
        assert "new_key" in bx
        assert "MissingKey" not in bx
        assert bx.get("NewKey") == 1
        assert bx.get("NewKey", 99) == 1
        assert bx.get("MissingKey", 99) == 99
        assert bx.setdefault("NewKey", 99) == 1
        assert bx == {"new_key": 1}
        assert bx.pop("NewKey") == 1
        assert bx == {}

        bx = Box({"NewKey": {"InnerKey": 1}}, camel_killer_box=True, box_dots=True)
        assert "NewKey.InnerKey" in bx
        assert "NewKey.MissingKey" not in bx
        assert bx.get("NewKey.InnerKey") == 1

    def test_recursive_tuples(self):
        out = _recursive_tuples(
            ({"test": "a"}, ({"second": "b"}, {"third": "c"}, ("fourth",))), Box, recreate_tuples=True
        )
        assert isinstance(out, tuple)
        assert isinstance(out[0], dict)
        assert out[0] == {"test": "a"}
        assert isinstance(out[1], tuple)
        assert isinstance(out[1][2], tuple)
        assert out[1][0] == {"second": "b"}

    def test_box(self):
        bx = Box(**test_dict)
        assert bx.key1 == test_dict["key1"]
        assert dict(getattr(bx, "Key 2")) == test_dict["Key 2"]
        setattr(bx, "TEST_KEY", "VALUE")
        assert bx.TEST_KEY == "VALUE"
        delattr(bx, "TEST_KEY")
        assert "TEST_KEY" not in bx.to_dict(), bx.to_dict()
        assert isinstance(bx["Key 2"].Key4, Box)
        assert "'key1': 'value1'" in str(bx)
        assert repr(bx).startswith("Box(")
        bx2 = Box([((3, 4), "A"), ("_box_config", "test")])
        assert bx2[(3, 4)] == "A"
        assert bx2["_box_config"] == "test"
        bx3 = Box(a=4, conversion_box=False)
        setattr(bx3, "key", 2)
        assert bx3.key == 2
        bx3.__setattr__("Test", 3)
        assert bx3.Test == 3

    def test_box_modify_at_depth(self):
        bx = Box(**test_dict)
        assert "key1" in bx
        assert "key2" not in bx
        bx["Key 2"].new_thing = "test"
        assert bx["Key 2"].new_thing == "test"
        bx["Key 2"].new_thing += "2"
        assert bx["Key 2"].new_thing == "test2"
        assert bx["Key 2"].to_dict()["new_thing"] == "test2"
        assert bx.to_dict()["Key 2"]["new_thing"] == "test2"
        bx.__setattr__("key1", 1)
        assert bx["key1"] == 1
        bx.__delattr__("key1")
        assert "key1" not in bx

    def test_error_box(self):
        bx = Box(**test_dict)
        with pytest.raises(AttributeError):
            getattr(bx, "hello")

    def test_box_from_dict(self):
        ns = Box({"k1": "v1", "k2": {"k3": "v2"}})
        assert ns.k2.k3 == "v2"

    def test_box_from_bad_dict(self):
        with pytest.raises(ValueError):
            Box('{"k1": "v1", "k2": {"k3": "v2"}}')

    def test_basic_box(self):
        a = Box(one=1, two=2, three=3)
        b = Box({"one": 1, "two": 2, "three": 3})
        c = Box((zip(["one", "two", "three"], [1, 2, 3])))
        d = Box(([("two", 2), ("one", 1), ("three", 3)]))
        e = Box(({"three": 3, "one": 1, "two": 2}))
        assert a == b == c == d == e

    def test_protected_box_methods(self):
        my_box = Box(a=3)
        with pytest.raises(AttributeError):
            my_box.to_dict = "test"  # ty: ignore[invalid-assignment]

        with pytest.raises(AttributeError):
            del my_box.to_json

    def test_bad_args(self):
        with pytest.raises(TypeError):
            Box("123", "432")

    def test_box_inits(self):
        a = Box({"data": 2, "count": 5})
        b = Box(data=2, count=5)
        c = Box({"data": 2, "count": 1}, count=5)
        d = Box([("data", 2), ("count", 5)])
        e = Box({"a": [{"item": 3}, {"item": []}]})
        assert e.a[1].item == []
        assert a == b == c == d

    def test_box_from_keys_protocol_object(self):
        # dict() and Box.update() read anything with keys() and item access as a mapping; so does Box()
        import sqlite3

        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute("create table t (name text, code text, n integer)")
        db.execute("insert into t values ('ab', 'cd', 3)")
        row = db.execute("select * from t").fetchone()
        assert not isinstance(row, Mapping)
        assert Box(row) == dict(row) == {"name": "ab", "code": "cd", "n": 3}
        assert Box(row).name == "ab"
        assert Box(row, extra=1) == {"name": "ab", "code": "cd", "n": 3, "extra": 1}

        # update() and merge_update() take the same objects, as dict.update does; iterating a Row yields
        # its values, so they must go by keys()
        updated = Box(extra=1)
        updated.update(row)
        assert updated == {"extra": 1, "name": "ab", "code": "cd", "n": 3}
        merged = Box(extra=1)
        merged.merge_update(row)
        assert merged == updated
        with pytest.raises(TypeError):  # as dict | row: the operator takes a dict only
            Box(extra=1) | row  # noqa: B018
        config = ConfigBox(extra=1)
        config.update(row)
        assert config == updated

        class KeysOnly:
            data = {"a": 1, "b": {"c": 2}}

            def keys(self):
                return self.data.keys()

            def __getitem__(self, key):
                return self.data[key]

        bx = Box(KeysOnly())
        assert bx == KeysOnly.data
        assert bx.b.c == 2

        class BadKeys(KeysOnly):
            def keys(self):
                return ["a", "missing"]

        with pytest.raises(KeyError):
            Box(BadKeys())

    def test_bad_inits(self):
        with pytest.raises(ValueError):
            Box("testing")

        with pytest.raises(ValueError):
            Box(22)

        with pytest.raises(TypeError):
            Box(22, 33)

    def test_create_subdicts(self):
        a = Box({"data": 2, "count": 5})
        a.brand_new = {"subdata": 1}
        assert a.brand_new.subdata == 1
        a.new_list = [{"sub_list_item": 1}]
        assert a.new_list[0].sub_list_item == 1
        assert isinstance(a.new_list, BoxList)
        a.new_list2 = [[{"sub_list_item": 2}]]
        assert a.new_list2[0][0].sub_list_item == 2
        b = a.to_dict()
        assert not isinstance(b["new_list"], BoxList)

    def test_to_json_basic(self):
        a = Box(test_dict)
        assert json.loads(a.to_json(indent=0)) == test_dict

        a.to_json(tmp_json_file)
        with open(tmp_json_file) as f:
            data = json.load(f)
            assert data == test_dict

    def test_to_yaml_basic(self):
        a = Box(test_dict)
        yaml = YAML(typ="safe")
        assert yaml.load(a.to_yaml()) == test_dict

    def test_to_yaml_file(self):
        a = Box(test_dict)
        a.to_yaml(tmp_yaml_file)
        with open(tmp_yaml_file) as f:
            yaml = YAML(typ="safe")
            data = yaml.load(f)
            assert data == test_dict

    def test_to_yaml_width(self):
        long_value = "a " * 80  # 160 character string
        a = Box({"key": long_value.strip()})
        narrow = a.to_yaml(width=40)
        wide = a.to_yaml(width=200)
        # With width=200, the value should fit on fewer lines than width=40
        assert len(wide.splitlines()) < len(narrow.splitlines())

    def test_dir(self):
        a = Box(test_dict, camel_killer_box=True)
        assert "key1" in dir(a)
        assert "not$allowed" not in dir(a)
        assert "key4" in a["key 2"]
        for item in ("to_yaml", "to_dict", "to_json"):
            assert item in dir(a)

        assert a.big_camel == "hi"
        assert "big_camel" in dir(a)

    def test_update(self):
        a = Box(test_dict)
        a.grand = 1000
        a.update({"key1": {"new": 5}, "Key 2": {"add_key": 6}, "lister": ["a"]})
        a.update([("asdf", "fdsa")])
        a.update(testkey=66)
        a.update({"items": {"test": "pme"}})
        a.update({"key1": {"gg": 4}})
        b = Box()
        b.update(item=1)
        b.update(E=1)
        b.update(__m=1)
        with pytest.raises(ValueError):
            b.update("test")

        assert a.grand == 1000
        assert a["grand"] == 1000
        assert isinstance(a["items"], Box)
        assert a["items"].test == "pme"
        assert a["Key 2"].add_key == 6
        assert isinstance(a.key1, Box)
        assert isinstance(a.lister, BoxList)
        assert a.asdf == "fdsa"
        assert a.testkey == 66
        assert a.key1.gg == 4
        assert "new" not in a.key1.keys()

    @pytest.mark.parametrize("source_type", [dict, list, iter])
    def test_update_source_and_keywords(self, source_type):
        pairs = [("mode", "source"), ("service", {"timeout": 10})]
        overrides = {"mode": "override", "workers": [{"id": 1}]}
        expected = {"keep": True}
        expected.update(source_type(pairs), **overrides)
        bx = Box(keep=True)

        assert bx.update(source_type(pairs), **overrides) is None

        assert bx.to_dict() == expected
        assert isinstance(bx.service, Box)
        assert bx.service.timeout == 10
        assert isinstance(bx.workers, BoxList)
        assert isinstance(bx.workers[0], Box)
        assert bx.workers[0].id == 1

    def test_update_empty_source_and_keywords(self):
        bx = Box(keep=True)

        assert bx.update({}, mode="override") is None

        assert bx.to_dict() == {"keep": True, "mode": "override"}

    @pytest.mark.parametrize("kwargs", [{}, {"mode": "override"}])
    def test_update_rejects_multiple_sources(self, kwargs):
        bx = Box(keep=True)

        with pytest.raises(TypeError, match="update expected at most 1 argument"):
            bx.update({"first": 1}, {"second": 2}, **kwargs)

        assert bx.to_dict() == {"keep": True}

    def test_update_source_and_keywords_frozen(self):
        bx = Box(keep=True, frozen_box=True)

        with pytest.raises(BoxError, match="Box is frozen"):
            bx.update({"first": 1}, mode="override")

        assert bx.to_dict() == {"keep": True}

    def test_merge_update(self):
        a = Box(test_dict)
        a.grand = 1000
        a.merge_update({"key1": {"new": 5}, "Key 2": {"add_key": 6}, "lister": ["a"]})
        a.merge_update([("asdf", "fdsa")])
        a.merge_update(testkey=66)
        a.merge_update({"items": {"test": "pme"}})
        a.merge_update({"key1": {"gg": 4}})
        b = Box()
        b.merge_update(item=1)
        b.merge_update(E=4)
        b.merge_update(__m=1)

        assert a.grand == 1000
        assert a["grand"] == 1000
        assert isinstance(a["items"], Box)
        assert a["items"].test == "pme"
        assert a.key1.new == 5
        assert a["Key 2"].add_key == 6
        assert isinstance(a.key1, Box)
        assert isinstance(a.lister, BoxList)
        assert a.asdf == "fdsa"
        assert a.testkey == 66
        assert a.key1.new == 5
        assert a.key1.gg == 4
        with pytest.raises(ValueError):
            b.merge_update("test")

    def test_auto_attr(self):
        a = Box(test_dict, default_box=True)
        assert isinstance(a.a.a.a.a, Box)
        a.b.b = 4
        assert a.b.b == 4

    def test_set_default_dict(self):
        a = Box(test_dict)
        new = a.setdefault("key3", {})
        new.yy = 8
        assert a.key3.yy == 8

    def test_set_default(self):
        a = Box(test_dict)

        new = a.setdefault("key3", {"item": 2})
        new_list = a.setdefault("lister", [{"gah": 7}])
        assert a.setdefault("key1", False) == "value1"

        assert new == Box(item=2)
        assert new_list == BoxList([{"gah": 7}])
        assert a.key3.item == 2
        assert a.lister[0].gah == 7

    def test_set_default_box_dots(self):
        a = Box(box_dots=True)
        a["x"] = {"y": 10}
        a.setdefault("x.y", 20)
        assert a["x.y"] == 10

        a["lists"] = [[[{"test": "here"}], {1, 2}], (4, 5)]
        assert a.keys(dotted=True) == ["lists[0][0][0].test", "lists[0][1]", "lists[1]", "x.y"]

        t = Box({"a": 1}, default_box=True, box_dots=True, default_box_none_transform=False)
        assert t.setdefault("b", [1, 2]) == [1, 2]
        assert t == Box(a=1, b=[1, 2])
        assert t.setdefault("c", [{"d": 2}]) == BoxList([{"d": 2}])

    def test_from_json_file(self):
        bx = Box.from_json(filename=data_json_file)
        assert isinstance(bx, Box)
        assert bx.widget.window.height == 500

    def test_from_yaml_invalid_bracket_key(self):
        key = r"^[^_^\d][\w]*$"
        yaml_string = f"'{key}': {{}}"
        with pytest.raises(BoxError) as error:
            Box.from_yaml(yaml_string, default_box=True, box_dots=True)
        assert "Invalid list index" in str(error.value)
        assert repr(key[1:]) in str(error.value)
        assert Box.from_yaml(yaml_string, default_box=True, box_dots=False).to_dict() == {key: {}}

    def test_from_yaml_file(self):
        bx = Box.from_yaml(filename=data_yaml_file)
        assert isinstance(bx, Box)
        assert bx.total == 4443.52

    def test_from_json(self):
        bx = Box.from_json(json.dumps(test_dict))
        assert isinstance(bx, Box)
        assert bx.key1 == "value1"

    def test_from_yaml(self):
        yaml = YAML(typ="safe")
        with StringIO() as sio:
            yaml.dump(test_dict, sio)
            data = sio.getvalue()
        bx = Box.from_yaml(data, conversion_box=False, default_box=True)
        assert isinstance(bx, Box)
        assert bx.key1 == "value1"
        assert bx.Key_2 == Box()

    def test_from_yaml_box_dots_dotted_key_before_non_dotted(self):
        """
        Test for issue #305: Dotted keys read from YAML are lost with box_dots / default_box
        when the dotted key appears before a non-dotted key with the same prefix.

        Previously a.b: c followed by a: {d: e} caused a.b to be lost.
        """
        # Create a temporary YAML file with dotted key before non-dotted key
        yaml_content = """a.b: c
a:
  d: e
"""
        yaml_file = Path(tmp_dir, "test_dotted_before.yml")
        yaml_file.write_text(yaml_content)

        # Test without box_dots/default_box - should preserve both keys as separate entries
        bx1 = Box.from_yaml(filename=yaml_file)
        assert "a.b" in bx1
        assert bx1["a.b"] == "c"
        assert "a" in bx1
        assert bx1["a"]["d"] == "e"

        # Test with box_dots=True and default_box=True
        # a.b should be merged into a, so a.b == "c" and a.d == "e"
        bx2 = Box.from_yaml(filename=yaml_file, box_dots=True, default_box=True)
        assert "a" in bx2
        assert bx2["a"]["d"] == "e"
        assert "b" in bx2["a"], "Bug #305: a.b key is lost when it appears before a: in YAML"
        assert bx2["a"]["b"] == "c"

        # Test reverse order (non-dotted before dotted) - this should work correctly
        yaml_content_reverse = """a:
  d: e
a.b: c
"""
        yaml_file_reverse = Path(tmp_dir, "test_dotted_after.yml")
        yaml_file_reverse.write_text(yaml_content_reverse)

        bx3 = Box.from_yaml(filename=yaml_file_reverse, box_dots=True, default_box=True)
        assert "a" in bx3
        assert bx3["a"]["d"] == "e"
        # In reverse order, the dotted key should be properly merged
        assert "b" in bx3["a"]
        assert bx3["a"]["b"] == "c"

    def test_from_yaml_builtin_scalars(self):
        bx = Box.from_yaml("Float: 0.1\nCount: 4\nFlag: true\n")
        assert type(bx.Float) is float
        assert type(bx.Count) is int
        assert type(bx.Flag) is bool
        dumped = bx.to_dict()
        assert type(dumped["Float"]) is float
        assert type(dumped["Count"]) is int
        assert dumped["Float"] == 0.1

    def test_bad_from_json(self):
        with pytest.raises(BoxError):
            Box.from_json()

        with pytest.raises(BoxError):
            Box.from_json(json_string="[1]")

    def test_bad_from_yaml(self):
        with pytest.raises(BoxError):
            Box.from_yaml()

        with pytest.raises(BoxError):
            Box.from_yaml("lol")

    def test_conversion_box(self):
        bx = Box(extended_test_dict, conversion_box=True)
        assert bx.Key_2.Key_3 == "Value 3"
        assert bx.x3 == "howdy"
        assert bx.xnot == "true"
        assert bx.x3_4 == "test"
        with pytest.raises(AttributeError):
            getattr(bx, "(3, 4)")

    def test_frozen(self):
        bx = Box(extended_test_dict, frozen_box=True)

        assert isinstance(bx.alist, tuple)
        assert bx.alist[0] == {"a": 1}
        with pytest.raises(BoxError):
            bx.new = 3

        with pytest.raises(BoxError):
            bx["new"] = 3

        with pytest.raises(BoxError):
            del bx["not"]

        with pytest.raises(BoxError):
            delattr(bx, "key1")

        with pytest.raises(TypeError):
            hash(bx)

        with pytest.raises(BoxError):
            bx.clear()

        with pytest.raises(BoxError):
            bx.pop("alist")

        with pytest.raises(BoxError):
            bx.popitem()

        with pytest.raises(BoxError):
            bx.popitem()

        with pytest.raises(BoxError):
            bx.update({"another_list": []})

        bx2 = Box(test_dict)
        with pytest.raises(TypeError):
            hash(bx2)

        bx3 = Box(test_dict, frozen_box=True)

        assert hash(bx3)

    def test_frozen_box_with_lists_is_serializable(self):
        # frozen_box stores lists as tuples of Boxes; to_dict must convert the
        # nested Boxes back to native dicts so serialization works. See #272.
        bx = Box({"a": [{"b": 123}, {"b": 222}], "c": [[{"d": 2}], [3, 4]]}, frozen_box=True)

        native = bx.to_dict()
        assert isinstance(native["a"], tuple)
        assert native["a"][0] == {"b": 123}
        assert not isinstance(native["a"][0], Box)
        assert not isinstance(native["c"][0][0], Box)

        # These used to raise RepresenterError / serialization errors.
        yaml = YAML(typ="safe")
        assert yaml.load(bx.to_yaml()) == {"a": [{"b": 123}, {"b": 222}], "c": [[{"d": 2}], [3, 4]]}
        assert json.loads(bx.to_json()) == {"a": [{"b": 123}, {"b": 222}], "c": [[{"d": 2}], [3, 4]]}

    def test_hashing(self):
        bx1 = Box(t=3, g=4, frozen_box=True)
        bx2 = Box(g=4, t=3, frozen_box=True)
        assert hash(bx1) == hash(bx2)

        bl1 = BoxList([1, 2, 3, 4], frozen_box=True)
        bl2 = BoxList([1, 2, 3, 4], frozen_box=True)
        bl3 = BoxList([2, 1, 3, 4], frozen_box=True)
        assert hash(bl2) == hash(bl1)
        assert hash(bl3) != hash(bl2)

        with pytest.raises(TypeError):
            hash(BoxList([1, 2, 3]))

    def test_config(self):
        bx = Box(extended_test_dict)
        assert bx["_box_config"] is True
        assert isinstance(bx._box_config, dict)
        with pytest.raises(BoxError):
            delattr(bx, "_box_config")
        bx._box_config

    def test_default_box(self):
        bx = Box(test_dict, default_box=True, default_box_attr={"hi": "there"})
        assert bx.key_88 == {"hi": "there"}
        assert bx["test"] == {"hi": "there"}

        bx2 = Box(test_dict, default_box=True, default_box_attr=Box)
        assert isinstance(bx2.key_77, Box)

        bx3 = Box(default_box=True, default_box_attr=3)
        assert bx3.hello == 3

        bx4 = Box(default_box=True, default_box_attr=None)
        assert bx4.who_is_there is None

        bx5 = Box(default_box=True, default_box_attr=[], default_box_create_on_get=True)
        assert isinstance(bx5.empty_list_please, list)
        assert len(bx5.empty_list_please) == 0
        bx5.empty_list_please.append(1)
        assert bx5.empty_list_please[0] == 1

        bx6 = Box(default_box=True, default_box_attr=[], default_box_create_on_get=True)
        my_list = bx6.get("new_list")
        my_list.append(5)
        assert bx6.get("new_list")[0] == 5

        bx7 = Box(default_box=True, default_box_attr=False)
        assert bx7.nothing is False

        bx8 = Box(default_box=True, default_box_attr=0)
        assert bx8.nothing == 0

        # Tests __get_default's `copy` clause
        s = {1, 2, 3}
        bx9 = Box(default_box=True, default_box_attr=s)
        assert isinstance(bx9.test, set)
        assert bx9.test == s
        assert id(bx9.test) != id(s)

        bx10 = Box({"from": "here"}, default_box=True)
        assert bx10.xfrom == "here"
        bx10.xfrom = 5
        assert bx10.xfrom == 5
        assert bx10 == {"from": 5}

    # Issue#59 https://github.com/cdgriffith/Box/issues/59 "Treat None values as non existing keys for default_box"
    def test_default_box_none_transforms(self):
        bx4 = Box({"noneValue": None, "inner": {"noneInner": None}}, default_box=True, default_box_attr="issue#59")
        assert bx4.noneValue == "issue#59"
        assert bx4.inner.noneInner == "issue#59"

        bx5 = Box(
            {"noneValue": None, "inner": {"noneInner": None}},
            default_box=True,
            default_box_none_transform=False,
            default_box_attr="attr",
        )
        assert bx5.noneValue is None
        assert bx5.absentKey == "attr"
        assert bx5.inner.noneInner is None

    def test_camel_killer_box(self):
        td = extended_test_dict.copy()
        td["CamelCase"] = "Item"
        td["321CamelCaseFever!"] = "Safe"

        kill_box = Box(td, camel_killer_box=True, conversion_box=False)
        assert kill_box.camel_case == "Item"
        assert kill_box["321CamelCaseFever!"] == "Safe"

        con_kill_box = Box(td, conversion_box=True, camel_killer_box=True)
        assert con_kill_box.camel_case == "Item"
        assert con_kill_box.x321_camel_case_fever == "Safe"

    def test_default_and_camel_killer_box(self):
        td = extended_test_dict.copy()
        td["CamelCase"] = "Item"
        killer_default_box = Box(td, camel_killer_box=True, default_box=True)
        assert killer_default_box.camel_case == "Item"
        assert killer_default_box.CamelCase == "Item"
        assert isinstance(killer_default_box.does_not_exist, Box)
        assert isinstance(killer_default_box["does_not_exist"], Box)

    @pytest.mark.parametrize("default_box", [False, True])
    @pytest.mark.parametrize("conversion_box", [False, True])
    def test_camel_killer_box_dotted_lookup(self, default_box, conversion_box):
        bx = Box(
            {"someKey": [{"innerKey": "value"}], "otherKey": {"innerKey": "value"}},
            camel_killer_box=True,
            box_dots=True,
            default_box=default_box,
            conversion_box=conversion_box,
        )

        for key in (
            "some_key[0].inner_key",
            "some_key[0].innerKey",
            "someKey[0].innerKey",
            "SomeKey[0].InnerKey",
            "other_key.inner_key",
            "otherKey.innerKey",
            "OtherKey.InnerKey",
        ):
            assert bx[key] == "value"
            assert bx.to_dict() == {"some_key": [{"inner_key": "value"}], "other_key": {"inner_key": "value"}}

    @pytest.mark.parametrize("default_box", [False, True])
    @pytest.mark.parametrize("conversion_box", [False, True])
    def test_camel_killer_box_dotted_write(self, default_box, conversion_box):
        bx = Box(
            {"someKey": [{"innerKey": 1}], "otherKey": {"innerKey": 1}},
            camel_killer_box=True,
            box_dots=True,
            default_box=default_box,
            conversion_box=conversion_box,
        )
        bx["someKey[0].innerKey"] = 2
        bx["OtherKey.InnerKey"] = 3
        bx.update({"otherKey.newKey": 4})
        assert bx.setdefault("otherKey.lastKey", 5) == 5
        assert bx.to_dict() == {
            "some_key": [{"inner_key": 2}],
            "other_key": {"inner_key": 3, "new_key": 4, "last_key": 5},
        }

    def test_camel_killer_box_dotted_write_missing_parent(self):
        bx = Box(camel_killer_box=True, box_dots=True)
        with pytest.raises(BoxKeyError):
            bx["someKey.innerKey"] = 1
        assert bx == {}

        bx = Box({"someKey.innerKey": 1}, camel_killer_box=True, box_dots=True, default_box=True)
        bx["listKey[0].innerKey"] = 2
        assert bx.to_dict() == {"some_key": {"inner_key": 1}, "list_key": [{"inner_key": 2}]}

    def test_camel_killer_box_default_box_stored_key(self):
        bx = Box(camel_killer_box=True, default_box=True)
        bx.someKey.innerKey = 1
        assert bx.to_dict() == {"some_key": {"inner_key": 1}}
        assert bx.some_key.inner_key == 1

        bx = Box(camel_killer_box=True, default_box=True, box_dots=True, default_box_create_on_get=True)
        assert bx.someKey is bx.some_key
        bx["otherKey.innerKey"]
        assert bx.to_dict() == {"some_key": {}, "other_key": {"inner_key": {}}}

    def test_camel_killer_box_keep_keys_dotted_write(self):
        bx = Box(camel_killer_box=True, camel_killer_box_keep_keys=True, box_dots=True, default_box=True)
        bx["someKey.innerKey"] = 1
        assert bx.to_dict() == {"someKey": {"innerKey": 1}}

    @pytest.mark.parametrize("camel_killer_box, box_dots", [(False, True), (True, False)])
    def test_camel_killer_box_dotted_lookup_disabled(self, camel_killer_box, box_dots):
        bx = Box({"some_key": {"inner_key": "value"}}, camel_killer_box=camel_killer_box, box_dots=box_dots)

        with pytest.raises(BoxKeyError):
            bx["someKey.innerKey"]
        assert bx.to_dict() == {"some_key": {"inner_key": "value"}}

    def test_camel_killer_box_dotted_lookup_exact_key(self):
        bx = Box({"someKey": {"innerKey": "converted"}}, camel_killer_box=True, box_dots=True)
        # Deliberately retain an unnormalized key to test exact-key lookup precedence.
        dict.__setitem__(bx, "someKey", Box({"innerKey": "exact"}, camel_killer_box=True, box_dots=True))

        assert bx["someKey.innerKey"] == "exact"
        assert bx["some_key.innerKey"] == "converted"

        bx.update({"someKey.innerKey": "literal"})
        assert bx["someKey.innerKey"] == "literal"

    def test_box_modify_tuples(self):
        bx = Box(extended_test_dict, modify_tuples_box=True)
        assert bx.tuples_galore[0].item == 3
        assert isinstance(bx.tuples_galore[0], Box)
        assert isinstance(bx.tuples_galore[1], tuple)

    def test_box_set_attribs(self):
        bx = Box(extended_test_dict, conversion_box=False, camel_killer_box=True)
        bx.camel_case = {"new": "item"}
        assert bx["CamelCase"] == Box(new="item")

        bx["CamelCase"] = 4
        assert bx.camel_case == 4

        bx2 = Box(extended_test_dict)
        bx2.Key_2 = 4

        assert bx2["Key 2"] == 4

    def test_functional_data(self):
        data = Box.from_json(filename=data_json_file, conversion_box=True, camel_killer_box=True, default_box=False)
        assert data.widget

        with pytest.raises(AttributeError):
            data._bad_value

        with pytest.raises(AttributeError):
            data.widget._bad_value

        base_config = data._Box__box_config()
        assert base_config.pop("box_namespace") == ()
        widget_config = data.widget._Box__box_config()
        assert widget_config.pop("box_namespace") == ("widget",)

        assert base_config == widget_config, "{} != {}".format(base_config, widget_config)

    def test_functional_spaceballs(self):
        my_box = Box(movie_data)

        my_box.movies.Spaceballs.Stars.append({"name": "Bill Pullman", "imdb": "nm0000597", "role": "Lone Starr"})
        assert my_box.movies.Spaceballs.Stars[-1].role == "Lone Starr"
        assert my_box.movies.Robin_Hood_Men_in_Tights.length == 104
        my_box.movies.Robin_Hood_Men_in_Tights.Stars.pop(0)
        assert my_box.movies.Robin_Hood_Men_in_Tights.Stars[0].name == "Richard Lewis"

    def test_circular_references(self):
        circular_dict = {}
        circular_dict["a"] = circular_dict
        bx = Box(circular_dict)
        assert bx.a == {}
        circular_dict_2 = bx.to_dict()
        assert str(circular_dict_2) == "{'a': {}}"

        bx2 = Box(circular_dict, k=circular_dict)
        assert bx2.k.a == bx2.a

        bx.to_json()

    def test_to_multiline(self):
        a = BoxList([Box(a=1), Box(b=2), Box(three=5)])

        a.to_json(tmp_json_file, multiline=True)
        count = 0
        with open(tmp_json_file) as f:
            for line in f:
                assert isinstance(json.loads(line), dict)
                count += 1
        assert count == 3

    def test_from_multiline(self):
        content = '{"a": 2}\n{"b": 3}\r\n \n'
        with open(tmp_json_file, "w") as f:
            f.write(content)

        a = BoxList.from_json(filename=tmp_json_file, multiline=True)
        assert a[1].b == 3

    def test_duplicate_errors(self):
        with pytest.raises(BoxError):
            Box({"?a": 1, "!a": 3}, box_duplicates="error")

        Box({"?a": 1, "!a": 3}, box_duplicates="ignore")

        with pytest.warns(UserWarning) as warning:
            Box({"?a": 1, "!a": 3}, box_duplicates="warn")
        assert str(warning[0].message).startswith("Duplicate")

        my_box = Box({"?a": 1}, box_duplicates="error")
        with pytest.raises(BoxError):
            my_box["^a"] = 3

    @pytest.mark.parametrize("policy", ["error", "warn"])
    @pytest.mark.parametrize("use_attribute", [False, True])
    def test_duplicate_checks_allow_reassigning_same_key(self, policy, use_attribute):
        my_box = Box({"a b": 1}, box_duplicates=policy)
        with warnings.catch_warnings():
            warnings.simplefilter("error", BoxWarning)
            if use_attribute:
                my_box.a_b = 2
            else:
                my_box["a b"] = 2
        assert my_box.to_dict() == {"a b": 2}
        assert my_box.a_b == 2
        if policy == "error":
            with pytest.raises(BoxError):
                my_box["a-b"] = 3
            assert my_box.to_dict() == {"a b": 2}
        else:
            with pytest.warns(BoxWarning):
                my_box["a-b"] = 3

    def test_copy(self):
        my_box = Box(movie_data, camel_killer_box=True)
        bb = my_box.copy()
        assert my_box == bb
        assert isinstance(bb, Box)
        assert bb._box_config["camel_killer_box"]

        aa = copy.deepcopy(my_box)
        assert my_box == aa
        assert isinstance(aa, Box)

        cc = my_box.__copy__()
        assert my_box == cc
        assert isinstance(cc, Box)
        assert cc._box_config["camel_killer_box"]

        dd = BoxList([my_box])
        assert dd == copy.copy(dd)
        assert isinstance(copy.copy(dd), BoxList)

    def test_custom_key_errors(self):
        my_box = Box()

        with pytest.raises(BoxKeyError):
            my_box.g

        with pytest.raises(AttributeError):
            my_box.g

        with pytest.raises(KeyError):
            my_box["g"]

        with pytest.raises(BoxKeyError):
            my_box["g"]

        with pytest.raises(BoxError):
            my_box["g"]

    def test_pickle(self):
        if platform.python_implementation() == "PyPy":
            pytest.skip("Pickling does not work correctly on PyPy")
        pic_file = os.path.join(tmp_dir, "test.p")
        pic2_file = os.path.join(tmp_dir, "test.p2")
        bb = Box(movie_data, conversion_box=False)
        pickle.dump(bb, open(pic_file, "wb"))
        loaded = pickle.load(open(pic_file, "rb"))
        assert bb == loaded
        assert loaded._box_config["conversion_box"] is False

        ll = [[Box({"a": "b"})], [[{"c": "g"}]]]
        bx = BoxList(ll)
        pickle.dump(bx, open(pic2_file, "wb"))
        loaded2 = pickle.load(open(pic2_file, "rb"))
        assert bx == loaded2
        loaded2.box_options = bx.box_options

    def test_pickle_preserves_subclass_on_nested_access(self):
        if platform.python_implementation() == "PyPy":
            pytest.skip("Pickling does not work correctly on PyPy")
        # Unpickling goes through __new__ + __setstate__ but not __init__, so
        # box_class must be set from cls in __new__ too. Otherwise nested boxes
        # created on access after unpickling fall back to the base Box (#308).
        b = _SubclassBox({"a": {"b": 1}})
        loaded = pickle.loads(pickle.dumps(b))
        assert isinstance(loaded, _SubclassBox)
        assert type(loaded.a) is _SubclassBox

    def test_pickle_default_box(self):
        if platform.python_implementation() == "PyPy":
            pytest.skip("Pickling does not work correctly on PyPy")
        bb = Box(default_box=True)
        loaded = pickle.loads(pickle.dumps(bb))
        assert bb == loaded

    def test_pickle_preserves_nested_box_dots(self):
        """Nested boxes must keep box_dots after pickle (#260)."""
        if platform.python_implementation() == "PyPy":
            pytest.skip("Pickling does not work correctly on PyPy")
        original = Box(
            {
                "l1": {
                    "time_range_selected_utc": {
                        "left": "2023-03-01 10:00:00",
                        "right": "2023-06-01 10:00:00",
                    }
                }
            },
            box_dots=True,
            conversion_box=False,
        )
        assert original["l1.time_range_selected_utc.right"] == "2023-06-01 10:00:00"

        loaded = pickle.loads(pickle.dumps(original))
        assert loaded._box_config["box_dots"] is True
        assert loaded.l1._box_config["box_dots"] is True
        assert loaded.l1.time_range_selected_utc._box_config["box_dots"] is True
        assert loaded["l1.time_range_selected_utc.right"] == "2023-06-01 10:00:00"
        assert loaded["l1.time_range_selected_utc.left"] == "2023-03-01 10:00:00"

        # Normal construction still reapplies parent options onto a nested Box
        inner = Box({"b": 1}, box_dots=False)
        outer = Box({"a": inner}, box_dots=True)
        assert outer.a._box_config["box_dots"] is True
        assert outer["a.b"] == 1

    def test_conversion_dup_only(self):
        with pytest.raises(BoxError):
            Box(movie_data, conversion_box=False, box_duplicates="error")

    def test_values(self):
        b = Box()
        b.foo = {}
        assert isinstance(list(b.values())[0], Box)
        c = Box()
        c.foohoo = []
        assert isinstance(list(c.values())[0], BoxList)
        d = Box(movie_data)
        assert len(movie_data["movies"].values()) == len(d.movies.values())

    def test_items(self):
        b = Box()
        b.foo = {}
        assert isinstance(list(b.items())[0][1], Box)
        c = Box()
        c.foohoo = []
        assert isinstance(list(c.items())[0][1], BoxList)
        d = Box(movie_data)
        assert len(movie_data["movies"].items()) == len(d.movies.items())
        e = Box(movie_data, box_dots=True)
        assert sorted(e.items(dotted=True), key=lambda x: x[0]) == sorted(
            [
                ("movies.Robin Hood: Men in Tights.Director", "Mel Brooks"),
                ("movies.Robin Hood: Men in Tights.Stars[0].imdb", "nm0000144"),
                ("movies.Robin Hood: Men in Tights.Stars[0].name", "Cary Elwes"),
                ("movies.Robin Hood: Men in Tights.Stars[0].role", "Robin Hood"),
                ("movies.Robin Hood: Men in Tights.Stars[1].imdb", "nm0507659"),
                ("movies.Robin Hood: Men in Tights.Stars[1].name", "Richard Lewis"),
                ("movies.Robin Hood: Men in Tights.Stars[1].role", "Prince John"),
                ("movies.Robin Hood: Men in Tights.Stars[2].imdb", "nm0715953"),
                ("movies.Robin Hood: Men in Tights.Stars[2].name", "Roger Rees"),
                ("movies.Robin Hood: Men in Tights.Stars[2].role", "Sheriff of Rottingham"),
                ("movies.Robin Hood: Men in Tights.Stars[3].imdb", "nm0001865"),
                ("movies.Robin Hood: Men in Tights.Stars[3].name", "Amy Yasbeck"),
                ("movies.Robin Hood: Men in Tights.Stars[3].role", "Marian"),
                ("movies.Robin Hood: Men in Tights.imdb_stars", 6.7),
                ("movies.Robin Hood: Men in Tights.length", 104),
                ("movies.Robin Hood: Men in Tights.rating", "PG-13"),
                ("movies.Spaceballs.Director", "Mel Brooks"),
                ("movies.Spaceballs.Stars[0].imdb", "nm0000316"),
                ("movies.Spaceballs.Stars[0].name", "Mel Brooks"),
                ("movies.Spaceballs.Stars[0].role", "President Skroob"),
                ("movies.Spaceballs.Stars[1].imdb", "nm0001006"),
                ("movies.Spaceballs.Stars[1].name", "John Candy"),
                ("movies.Spaceballs.Stars[1].role", "Barf"),
                ("movies.Spaceballs.Stars[2].imdb", "nm0001548"),
                ("movies.Spaceballs.Stars[2].name", "Rick Moranis"),
                ("movies.Spaceballs.Stars[2].role", "Dark Helmet"),
                ("movies.Spaceballs.imdb_stars", 7.1),
                ("movies.Spaceballs.length", 96),
                ("movies.Spaceballs.rating", "PG"),
            ],
            key=lambda x: x[0],
        )
        with pytest.raises(BoxError):
            Box(box_dots=False).items(dotted=True)

    def test_get(self):
        bx = Box()
        bx["c"] = {}
        assert bx.get("a") is None
        assert isinstance(bx.get("c"), Box)
        assert isinstance(bx.get("b", {}), Box)
        assert "a" in bx.get("a", Box(a=1, conversion_box=False))
        assert isinstance(bx.get("a", [1, 2]), BoxList)
        bx_dot = Box(a=Box(b=Box(c="me!")), box_dots=True)
        assert bx_dot.get("a.b.c") == "me!"
        assert bx_dot.get("def.not.in.the.box", 4) == 4

    def test_get_default_keeps_box_config(self):
        bx = Box(box_dots=True, default_box=True, camel_killer_box=True)
        default = bx.get("missing", {"a": {"b": 1}, "CamelCase": 2})
        assert default["a.b"] == 1
        assert default.camel_case == 2
        assert isinstance(default.not_there, Box)
        listed = bx.get("missing", [{"a": {"b": 1}}])
        assert isinstance(listed, BoxList)
        assert listed["[0].a.b"] == 1

        class MyBox(Box):
            pass

        assert type(MyBox().get("missing", {"a": 1})) is MyBox
        assert "missing" not in bx

    def test_contains(self):
        bx_dot = Box(a=Box(b=Box(c=Box())), box_dots=True)
        assert "a.b.c" in bx_dot
        assert "a.b.c.d" not in bx_dot

    def test_get_default_box(self):
        bx = Box(default_box=True)
        assert bx.get("test", 4) == 4
        assert isinstance(bx.get("a"), Box)
        assert bx.get("test", None) is None

    def test_inheritance_copy(self):
        class Box2(Box):
            pass

        class SBox2(SBox):
            pass

        class ConfigBox2(ConfigBox):
            pass

        b = Box2(a=1)
        c = b.copy()
        assert c == b
        assert isinstance(c, Box)
        c = b.__copy__()
        assert c == b
        assert isinstance(c, Box)

        d = SBox2(a=1)
        e = d.copy()
        assert e == d
        assert isinstance(e, SBox)
        e = d.__copy__()
        assert e == d
        assert isinstance(e, SBox)

        f = ConfigBox2(a=1)
        g = f.copy()
        assert g == f
        assert isinstance(g, ConfigBox)
        g = f.__copy__()
        assert g == f
        assert isinstance(g, ConfigBox)

    def test_inheritance(self):
        data = {
            "users": [
                {"users": [{"name": "B"}]},
            ],
        }

        class UsersBoxList(BoxList):
            def find_by_name(self, name):
                return next((i for i in self if i.name == name), None)

        db = Box(data, box_recast={"users": UsersBoxList}, box_intact_types=[UsersBoxList])

        assert isinstance(db.users, UsersBoxList)
        assert isinstance(db.users[0].users, UsersBoxList)

    def test_underscore_removal(self):
        from box import Box

        b = Box(_out="preserved", test_="safe")
        b.update({"out": "updated", "test": "unsafe"})
        assert b.out == "updated"
        assert b._out == "preserved"
        assert b.to_dict() == {"out": "updated", "test": "unsafe", "_out": "preserved", "test_": "safe"}
        assert b.test == "unsafe"
        assert b.test_ == "safe"

    def test_is_in(self):
        bx = Box()
        dbx = Box(default_box=True)
        assert "a" not in bx
        assert "a" not in dbx
        bx["b"] = 1
        dbx["b"] = {}
        assert "b" in bx
        assert "b" in dbx

    def test_through_queue(self):
        my_box = Box(a=4, c={"d": 3})
        queue = Queue()
        queue.put(my_box)
        assert queue.get()

    def test_update_with_integer(self):
        bx = Box()
        bx[1] = 4
        assert bx[1] == 4
        bx.update({1: 2})
        assert bx[1] == 2

    def test_get_box_config(self):
        bx = Box()
        bx_config = bx.__getattr__("_box_config")
        assert bx_config
        with pytest.raises(BoxKeyError):
            bx["_box_config"]

    def test_pop(self):
        bx = Box(a=4, c={"d": 3}, sub_box=Box(test=1))
        assert bx.pop("a") == 4
        with pytest.raises(BoxKeyError):
            bx.pop("b")
        assert bx.pop("a", None) is None
        assert bx.pop("a", True) is True
        with pytest.raises(BoxError):
            bx.pop(1, 2, 3)
        bx.pop("sub_box").pop("test")
        assert bx == {"c": {"d": 3}}
        assert bx.pop("c", True) is not True

    def test_pop_items(self):
        bx = Box(a=4, b=5)
        assert bx.popitem() == ("b", 5)
        assert bx.popitem() == ("a", 4)
        with pytest.raises(BoxKeyError):
            assert bx.popitem()

    def test_iter(self):
        bx = Box()
        bx.a = 1
        bx.c = 2
        assert list(bx.__iter__()) == ["a", "c"]

    def test_revered(self):
        bx = Box()
        bx.a = 1
        bx.c = 2
        assert list(reversed(bx)) == ["c", "a"]

    def test_clear(self):
        bx = Box()
        bx.a = 1
        bx.c = 4
        bx["g"] = 7
        bx.d = 2
        assert list(bx.keys()) == ["a", "c", "g", "d"]
        bx.clear()
        assert bx == {}
        assert not bx.keys()

    def test_bad_recursive(self):
        b = Box()
        bl = b.setdefault("l", [])
        bl.append(["foo"])
        assert bl == [["foo"]], bl

    def test_dots(self):
        b = Box(movie_data.copy(), box_dots=True)
        assert b["movies.Spaceballs.rating"] == "PG"
        b["movies.Spaceballs.rating"] = 4
        assert b["movies.Spaceballs.rating"] == 4
        del b["movies.Spaceballs.rating"]
        with pytest.raises(BoxKeyError):
            b["movies.Spaceballs.rating"]
        assert b["movies.Spaceballs.Stars[1].role"] == "Barf"
        b["movies.Spaceballs.Stars[1].role"] = "Testing"
        assert b["movies.Spaceballs.Stars[1].role"] == "Testing"
        assert b.movies.Spaceballs.Stars[1].role == "Testing"
        with pytest.raises(BoxError):
            b["."]
        with pytest.raises(BoxError):
            from box.box import _parse_box_dots  # ty: ignore[missing-module-member]

            _parse_box_dots({}, "-")

        with pytest.raises(KeyError):
            b["a.b"]
        with pytest.raises(BoxKeyError):
            b["a.b"]

        with pytest.raises(KeyError):
            del b["a.b"]
        with pytest.raises(BoxKeyError):
            del b["a.b"]

    def test_dots_exclusion(self):
        bx = Box.from_yaml(
            yaml_string="0.0.0.1: True",
            default_box=True,
            default_box_none_transform=False,
            box_dots=True,
            box_dots_exclude=r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+",
        )
        assert bx["0.0.0.1"] == True  # noqa: E712
        with pytest.raises(BoxKeyError):
            del bx["0"]

    def test_unicode(self):
        bx = Box()
        bx["\U0001f631"] = 4

        bx2 = Box(camel_killer_box=True)
        bx2["\U0001f631"] = 4

        assert bx == bx2 == {"😱": 4}

    def test_camel_killer_hashables(self):
        bx = Box(camel_killer_box=True)
        bx[(1, 2)] = 32
        assert bx == {(1, 2): 32}

    def test_intact_types_dict(self):
        from collections import OrderedDict

        bx = Box(a=OrderedDict([("y", 1), ("x", 2)]))
        assert isinstance(bx.a, Box)
        assert not isinstance(bx.a, OrderedDict)
        bx = Box(a=OrderedDict([("y", 1), ("x", 2)]), box_intact_types=[OrderedDict])
        assert isinstance(bx.a, OrderedDict)
        assert not isinstance(bx.a, Box)

    def test_delete_attributes(self):
        b = Box(notThief=1, sortaThief=0, reallyAThief=True, camel_killer_box=True)
        b["$OhNo!"] = 3
        c = Box(notThief=1, sortaThief=0, reallyAThief=True, camel_killer_box=True, conversion_box=False)
        del b.not_thief
        del b.oh_no
        del b.really_a_thief
        with pytest.raises(KeyError):
            del b.really_a_thief
        with pytest.raises(KeyError):
            del b.oh_no

        del c.not_thief
        del c.really_a_thief
        with pytest.raises(KeyError):
            del c.really_a_thief

    def test_add_boxes(self):
        b = Box(c=1, d={"sub": 1}, e=1)
        c = dict(d={"val": 2}, e=4)
        assert b + c == Box(c=1, d={"sub": 1, "val": 2}, e=4)
        with pytest.raises(BoxError):
            Box() + BoxList()  # ty: ignore[unsupported-operator]

    def test_add_frozen_boxes(self):
        b = Box(c=1, d={"sub": 1}, e=1, frozen_box=True)
        c = dict(d={"val": 2}, e=4)
        assert b + c == Box(c=1, d={"sub": 1, "val": 2}, e=4)

    def test_adding_frozen_boxes_result_in_frozen_box(self):
        a = Box({"one": 1}, frozen_box=True)
        b = Box({"two": 2}, frozen_box=True)
        c = a + b
        with pytest.raises(BoxError):
            c.three = 3

    def test_adding_nested_frozen_boxes_result_in_frozen_box(self):
        a = Box({"one": {"two": "1.2"}}, frozen_box=True)
        b = Box({"one": {"three": "1.3"}}, frozen_box=True)
        c = a + b
        with pytest.raises(BoxError):
            c.one.four = "1.4"

    def test_iadd_boxes(self):
        b = Box(c=1, d={"sub": 1}, e=1)
        c = dict(d={"val": 2}, e=4)
        b += c
        assert b == Box(c=1, d={"sub": 1, "val": 2}, e=4)
        with pytest.raises(BoxError):
            a = Box()
            a += BoxList()  # ty: ignore[unsupported-operator]

    def test_radd_boxes(self):
        a = dict(a=1)
        d = Box(e=2)
        d | a
        b = dict(c=1, d={"sub": 1}, e=1)
        c = Box(d={"val": 2}, e=4)
        assert (b + c) == Box(c=1, d={"sub": 1, "val": 2}, e=4)
        assert c + b == Box(c=1, d={"sub": 1, "val": 2}, e=1)
        assert isinstance(b | c, Box)
        with pytest.raises(BoxError):
            BoxList() + Box()  # ty: ignore[unsupported-operator]

    def test_or_boxes(self):
        b = Box(c=1, d={"sub": 1}, e=1)
        c = dict(d={"val": 2}, e=4)
        assert b | c == Box(c=1, d={"val": 2}, e=4)
        with pytest.raises(BoxError):
            Box() | BoxList()  # ty: ignore[unsupported-operator]

    def test_ior_boxes(self):
        b = Box(c=1, d={"sub": 1}, e=1)
        c = dict(d={"val": 2}, e=4)
        b |= c
        assert b == Box(c=1, d={"val": 2}, e=4)
        with pytest.raises(BoxError):
            a = Box()
            a |= BoxList()  # ty: ignore[unsupported-operator]

    def test_ror_boxes(self):
        b = dict(c=1, d={"sub": 1}, e=1)
        c = Box(d={"val": 2}, e=4)
        assert c.__ror__(b) == Box(c=1, d={"val": 2}, e=4)
        assert c | b == Box(c=1, d={"sub": 1}, e=1)
        assert isinstance(b | c, Box)
        with pytest.raises(BoxError):
            BoxList() | Box()  # ty: ignore[unsupported-operator]

    def test_type_recast(self):
        b = Box(id="6", box_recast={"id": int})
        assert isinstance(b.id, int)
        with pytest.raises(ValueError):
            b["sub_box"] = {"id": "bad_id"}

    def test_nontype_recast(self):
        class CustomError(ValueError):
            pass

        def cast_id(val) -> int:
            if val == "bad_id":
                raise CustomError()
            return int(val)

        b = Box(id="6", box_recast={"id": cast_id})
        assert isinstance(b.id, int)
        with pytest.raises(ValueError) as exc_info:
            b["sub_box"] = {"id": "bad_id"}
        assert isinstance(exc_info.value.__cause__, CustomError)

    def test_box_dots(self):
        b = Box(
            {"my_key": {"does stuff": {"to get to": "where I want"}}, "key.with.list": [[[{"test": "value"}]]]},
            box_dots=True,
            default_box=True,
        )
        for key in b.keys(dotted=True):
            b[key]

        c = Box(extended_test_dict.copy(), box_dots=True)
        for key in c.keys(dotted=True):
            c[key]

        assert b["my_key.does stuff.to get to"] == "where I want"
        b["my_key.does stuff.to get to"] = "test"
        assert b["my_key.does stuff.to get to"] == "test"
        del b["my_key.does stuff"]
        assert b["my_key"] == {}
        b[4] = 2
        assert b[4] == 2
        del b[4]
        assert b["key.with.list[0][0][0].test"] == "value"
        b["key.with.list[0][0][0].test"] = "new_value"
        assert b["key.with.list"][0][0][0]["test"] == "new_value"
        del b["key.with.list[0][0][0].test"]
        assert not b["key.with.list[0][0][0]"]
        del b["key.with.list[0][0]"]
        with pytest.raises(IndexError):
            b["key.with.list[0][0][0]"]
        del b["key.with.list[0]"]
        with pytest.raises(IndexError):
            b["key.with.list[0][0]"]

        d = Box()
        with pytest.raises(BoxError):
            d.keys(dotted=True)

    def test_toml(self):
        b = Box.from_toml(filename=Path(test_root, "data", "toml_file.tml"), default_box=True)
        assert b.database.server == "192.168.1.1"
        assert b.clients.hosts == ["alpha", "omega"]
        assert b.database.to_toml().startswith('server = "192.168.1.1"')
        assert b._box_config["default_box"] is True

    def test_parameter_pass_through(self):
        bx = Box.from_yaml(
            "uno: 2",
            box_dots=True,
            default_box=True,
            default_box_attr=None,
            default_box_none_transform=True,
            frozen_box=False,
            camel_killer_box=True,
            conversion_box=True,
            modify_tuples_box=True,
            box_safe_prefix="x",
            box_duplicates="warn",
            box_intact_types=(),
            box_recast=None,
        )
        assert bx.uno == 2

    def test_sub(self):
        difference = Box(extended_test_dict) - test_dict
        assert difference == {
            3: "howdy",
            "not": "true",
            (3, 4): "test",
            "_box_config": True,
            "CamelCase": "21",
            "321CamelCase": 321,
            False: "tree",
            "tuples_galore": ({"item": 3}, ({"item": 4}, 5)),
        }

    def test_sub_with_non_dict(self):
        with pytest.raises(BoxError):
            Box(extended_test_dict) - BoxList([1, 2, 3])  # ty: ignore[unsupported-operator]

    def test_sub_with_frozen_box(self):
        difference = Box(extended_test_dict, frozen_box=True) - test_dict
        assert difference == {
            3: "howdy",
            "not": "true",
            (3, 4): "test",
            "_box_config": True,
            "CamelCase": "21",
            "321CamelCase": 321,
            False: "tree",
            "tuples_galore": ({"item": 3}, ({"item": 4}, 5)),
        }

    def test_no_key_error_pop(self):
        box1 = Box(default_box=True)
        box1.pop("non_exist_key")
        assert box1 == {}

    def test_key_error_popitem(self):
        box1 = Box(default_box=True)
        with pytest.raises(BoxKeyError):
            box1.popitem()

    def test_msgpack_strings(self):
        box1 = Box(test_dict)
        packed = box1.to_msgpack()
        assert Box.from_msgpack(packed) == box1

    def test_msgpack_strings_no_strick_keys(self):
        box1 = Box(test_dict)
        box1[5] = 2
        packed = box1.to_msgpack()
        assert Box.from_msgpack(packed, strict_map_key=False) == box1

    def test_msgpack_files(self):
        box1 = Box(test_dict)
        box1.to_msgpack(filename=tmp_msgpack_file)
        assert Box.from_msgpack(filename=tmp_msgpack_file) == box1

    def test_msgpack_no_input(self):
        with pytest.raises(BoxError):
            Box.from_msgpack()

    def test_toon_strings(self):
        box1 = Box(test_dict)
        toon_str = box1.to_toon()
        assert Box.from_toon(toon_str) == box1

    def test_toon_files(self):
        box1 = Box(test_dict)
        box1.to_toon(filename=tmp_toon_file)
        assert Box.from_toon(filename=tmp_toon_file) == box1

    def test_toon_no_input(self):
        with pytest.raises(BoxError):
            Box.from_toon()

    def test_toon_from_toon_with_box_args(self):
        box1 = Box(test_dict)
        toon_str = box1.to_toon()
        box2 = Box.from_toon(toon_str, default_box=True)
        assert box2.nonexistent == Box()

    def test_value_view(self):
        a = Box()
        my_view = a.values()
        assert len(my_view) == 0
        a["test"] = "key_one"
        a.test2 = "key_two"
        assert len(my_view) == 2
        assert "key_one" in my_view
        assert "key_two" in my_view

    def test_key_view(self):
        a = Box()
        my_view = a.keys()
        assert len(my_view) == 0
        a["test"] = "key_one"
        a.test2 = "key_two"
        assert len(my_view) == 2
        assert "test" in my_view
        assert "test2" in my_view

    def test_item_view(self):
        a = Box()
        my_view = a.items()
        assert len(my_view) == 0
        a["test"] = "key_one"
        a.test2 = "key_two"
        assert len(my_view) == 2
        assert ("test", "key_one") in my_view
        assert ("test2", "key_two") in my_view

    def test_box_propagation(self):
        # Issue 150
        hash(Box({"x": Box({"y": 2})}, frozen_box=True))
        hash(Box({"x": [Box({"y": 2})]}, frozen_box=True))

    def test_box_safe_references(self):
        a = Box(c=5)
        b = Box(a=a)
        assert id(a) != id(b.a)

    def test_default_box_restricted_calls(self):
        a = Box(default_box=True, default_box_create_on_get=True)
        with pytest.raises(BoxKeyError):
            a._test_thing_
        assert len(list(a.keys())) == 0

        # Based on argparse.parse_args internal behavior, the following
        # creates the attribute in hasattr due to default_box=True, then
        # deletes it in delattr.
        if hasattr(a, "_unrecognized_args"):
            delattr(a, "_unrecognized_args")

        a._allowed_prefix
        a.allowed_postfix_
        assert len(list(a.keys())) == 2

    def test_default_dots(self):
        bx1 = Box(default_box=True, box_dots=True, default_box_create_on_get=True)
        bx1["a.a.a"]
        assert bx1 == {"a": {"a": {"a": {}}}}

        a = Box(default_box=True, box_dots=True, default_box_create_on_get=True)
        a["a."]
        a["a.."]
        assert a == {"a": {"": {"": {}}}}
        a["b.b"] = 3
        assert a == {"a": {"": {"": {}}}, "b": {"b": 3}}
        a.b.b = 4
        assert a == {"a": {"": {"": {}}}, "b": {"b": 4}}
        assert a["non.existent.key"] == {}

    def test_merge_list_options(self):
        a = Box()
        a.merge_update({"lister": ["a"]})
        a.merge_update({"lister": ["a", "b", "c"]}, box_merge_lists="extend")
        assert a.lister == ["a", "a", "b", "c"]
        a.merge_update({"lister": ["a", "b", "c"]}, box_merge_lists="unique")
        assert a.lister == ["a", "a", "b", "c"]
        a.merge_update({"lister": ["a", "d", "b", "c"]}, box_merge_lists="unique")
        assert a.lister == ["a", "a", "b", "c", "d"]
        a.merge_update({"key1": {"new": 5}, "Key 2": {"add_key": 6}, "lister": ["a"]})
        assert a.lister == ["a"]

        d1 = {"app": {"S3": {"S3Service": [{"bucket": "bucket001"}]}}}

        d2 = {"app": {"S3": {"S3Service": [{"expirationDate": "2099-10-25"}]}}}

        box1 = Box(d1)

        box1.merge_update(d2, box_merge_lists="extend")

        assert box1 == Box(
            {"app": {"S3": {"S3Service": [{"bucket": "bucket001"}, {"expirationDate": "2099-10-25"}]}}}
        ), box1

    def test_merge_list_merge_option(self):
        # Lists of dictionaries are merged element by element
        box1 = Box({"data": [{"foo": 1, "foobar": 20}, {"bar": 2}]})
        box1.merge_update({"data": [{"foo": 1, "baz": 10}]}, box_merge_lists="merge")
        assert box1 == Box({"data": [{"foo": 1, "foobar": 20, "baz": 10}, {"bar": 2}]}), box1

        # Extra incoming elements are appended, nested dictionaries recurse
        box2 = Box({"app": {"servers": [{"name": "web", "tags": {"a": 1}}]}})
        box2.merge_update({"app": {"servers": [{"tags": {"b": 2}}, {"name": "db"}]}}, box_merge_lists="merge")
        assert box2 == Box({"app": {"servers": [{"name": "web", "tags": {"a": 1, "b": 2}}, {"name": "db"}]}}), box2

        # Non-dict elements at a shared index are overwritten
        box3 = Box({"nums": [1, 2, 3]})
        box3.merge_update({"nums": [9, 8]}, box_merge_lists="merge")
        assert box3.nums == [9, 8, 3]

        # Falls back to assignment when the existing value is not a list
        box4 = Box({"data": 5})
        box4.merge_update({"data": [{"a": 1}]}, box_merge_lists="merge")
        assert box4 == Box({"data": [{"a": 1}]}), box4

    def test_box_from_empty_yaml(self):
        out = Box.from_yaml("---")
        assert out == Box()

        out2 = BoxList.from_yaml("---")
        assert out2 == BoxList()

        assert Box.from_yaml("") == Box()
        assert BoxList.from_yaml("") == BoxList()

        with pytest.raises(BoxError, match="requires a string or filename"):
            Box.from_yaml()

    def test_setdefault_simple(self):
        box = Box({"a": 1})
        box.setdefault("b", 2)
        box.setdefault("c", "test")
        box.setdefault("d", {"e": True})
        box.setdefault("f", [1, 2])

        assert box["b"] == 2
        assert box["c"] == "test"
        assert isinstance(box["d"], Box)
        assert box["d"]["e"] == True  # noqa: E712
        assert isinstance(box["f"], BoxList)
        assert box["f"][1] == 2

    def test_setdefault_dots(self):
        box = Box({"a": 1}, box_dots=True)
        box.setdefault("b", 2)
        box.c = {"d": 3}
        box.setdefault("c.e", "test")
        box.setdefault("d", {"e": True})
        box.setdefault("f", [1, 2])

        assert box.b == 2
        assert box.c.e == "test"
        assert isinstance(box["d"], Box)
        assert box.d.e == True  # noqa: E712
        assert isinstance(box["f"], BoxList)
        assert box.f[1] == 2

    def test_setdefault_dots_default(self):
        box = Box({"a": 1}, box_dots=True, default_box=True)
        box.b.c.d.setdefault("e", 2)
        box.c.setdefault("e", "test")
        box.d.e.setdefault("f", {"g": True})
        box.e.setdefault("f", [1, 2])

        assert box["b.c.d"].e == 2
        assert box.c.e == "test"
        assert isinstance(box["d.e.f"], Box)
        assert box.d.e["f.g"] is True
        assert isinstance(box["e.f"], BoxList)
        assert box.e.f[1] == 2

    def test_box_slice(self):
        data = Box(qwe=123, asd=234, q=1)
        assert data[:-1] == Box(qwe=123, asd=234)

    def test_box_kwargs_should_not_be_included(self):
        params: dict[str, Any] = {
            "default_box": True,
            "default_box_attr": True,
            "conversion_box": True,
            "frozen_box": True,
            "camel_killer_box": True,
            "box_safe_prefix": "x",
            "box_duplicates": "error",
            "default_box_none_transform": True,
            "box_dots": True,
            "modify_tuples_box": True,
            "box_intact_types": (),
            "box_recast": {"id": int},
        }

        bx = Box(**params)
        assert bx == Box()

        for param in params:
            assert param in BOX_PARAMETERS

    def test_box_greek(self):
        # WARNING μ is ord 956 whereas µ is ord 181 and will not work due to python NFKC normalization
        a = Box()
        a.σeq = 1
        a.µeq = 2
        assert a == Box({"σeq": 1, "μeq": 2})

    def test_box_default_not_create_on_get(self):
        box = Box(default_box=True, default_box_create_on_get=True)

        assert box.a.b.c == Box()

        assert box == Box(a=Box(b=Box(c=Box())))
        assert "c" in box.a.b

        box2 = Box(default_box=True, default_box_create_on_get=False)

        assert box2.a.b.c == Box()

        assert "c" not in box2.a.b

        assert box2 == Box()

        box2.foo.bar = 1
        assert box2.foo.bar == 1
        assert box2 == Box({"foo": {"bar": 1}})

        box3 = Box(default_box=True, default_box_create_on_get=False)
        box3.a.b.c = "nested"
        assert box3.a.b.c == "nested"
        assert box3["a"]["b"]["c"] == "nested"

    def test_box_property_support(self):
        class BoxWithProperty(Box):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)

            @property
            def field(self):
                return self._field

            @field.setter
            def field(self, value):
                self._field = value

            @field.deleter
            def field(self):
                """
                This is required to make `del box.field` work properly otherwise a `BoxKeyError` would be thrown.
                """
                del self._field

        box = BoxWithProperty()
        box.field = 5

        assert "field" not in box
        assert "_field" in box
        assert box.field == 5
        assert box._field == 5
        del box.field
        assert "_field" not in box

    def test_box_namespace(self):
        bx = Box(default_box=True)
        assert bx._box_config["box_namespace"] == ()
        bx.a.b.c = 5
        assert bx.a._box_config["box_namespace"] == ("a",)
        assert bx.a.b._box_config["box_namespace"] == ("a", "b")
        bx.x = {"y": {"z": 5}}
        assert bx.x._box_config["box_namespace"] == ("x",)
        assert bx.x.y._box_config["box_namespace"] == ("x", "y")
        bx[None][1][2] = 3
        assert bx[None][1]._box_config["box_namespace"] == (None, 1)

        for modified_box in [
            bx.a + bx.x,
            bx.a - bx.x,
            bx.a | bx.x,
        ]:
            assert modified_box._box_config["box_namespace"] == ()
            assert modified_box.b._box_config["box_namespace"] == ("b",)
            assert modified_box.y._box_config["box_namespace"] == ("y",)

        bx.modified = {}
        assert bx.modified._box_config["box_namespace"] == ("modified",)
        bx.modified += bx.a
        assert bx.modified.b._box_config["box_namespace"] == ("modified", "b")
        bx.modified |= bx.x
        assert bx.modified.y._box_config["box_namespace"] == ("modified", "y")
        bx.modified -= bx.a
        assert bx.modified._box_config["box_namespace"] == ("modified",)

        bx2 = Box(box_namespace=False)
        assert bx2._box_config["box_namespace"] is False
        bx2["x"] = {"y": {"z": 5}}
        assert bx2._box_config["box_namespace"] is False
        assert bx2["x"]._box_config["box_namespace"] is False

    def test_box_namespace_has_the_stored_keys(self):
        bx = Box(default_box=True, box_dots=True, camel_killer_box=True)
        bx.userInfo.homeAddress.city = "x"
        bx["appName.fullName"] = {}
        bx.update(Box(rowList=[{}]))
        assert bx.user_info.home_address._box_config["box_namespace"] == ("user_info", "home_address")
        assert bx.app_name.full_name._box_config["box_namespace"] == ("app_name", "full_name")
        assert bx.row_list[0]._box_config["box_namespace"] == ("row_list",)

    def test_union_frozen_box(self):
        my_box = Box(a=5, frozen_box=True)

        assert my_box | {"a": 1} == {"a": 1}
        assert {"a": 1} | my_box == {"a": 5}

    def test_default_box_callable(self):
        def func(box_instance, key):
            return DDBox(bi=str(box_instance), key=key)

        my_box = DDBox(default_box_attr=func)

        assert my_box.a == {"bi": "{}", "key": "a"}


@pytest.mark.parametrize("create_on_get", [True, False])
@pytest.mark.parametrize("default", [None, 0, [], {"fallback": True}])
def test_pop_explicit_default_without_autovivification(create_on_get, default):
    calls = []

    def factory():
        calls.append(None)
        return "generated"

    value = Box(default_box=True, default_box_attr=factory, default_box_create_on_get=create_on_get)
    assert value.pop("missing", default) is default
    assert value == {}
    assert calls == []
    value.present = 1
    assert value.pop("present", default) == 1
    assert value == {}


def test_pop_explicit_default_dotted_path():
    value = Box({"nested": {}}, default_box=True, box_dots=True)
    default = object()
    assert value.pop("nested.missing", default) is default
    assert value.to_dict() == {"nested": {}}


def test_pop_explicit_default_camel_case_key():
    value = Box({"actualKey": 1}, default_box=True, camel_killer_box=True)
    assert value.pop("actualKey", None) == 1
    assert value == {}


@pytest.mark.parametrize("path", ["items[0].missing", "items[1][0].missing"])
def test_pop_explicit_default_dotted_list_path(path):
    value = Box({"items": [{}, [{}]]}, default_box=True, box_dots=True)
    default = object()
    assert value.pop(path, default) is default
    assert value.to_dict() == {"items": [{}, [{}]]}


@pytest.mark.parametrize("value", ["text", b"text", (1, 2), 5, None])
@pytest.mark.parametrize("path", ["key.missing", "key[0]", "key[0].missing", "rows[0].missing"])
def test_pop_explicit_default_dotted_path_past_a_plain_value(path, value):
    data = {"key": value, "rows": [value]}
    box = Box(data, box_dots=True)
    default = object()
    assert box.get(path, default) is default
    assert box.pop(path, default) is default
    assert box.to_dict() == data


class _InternalBox(Box):
    _box_internal_attrs = ("source_path", "_cache")

    def __init__(self, *args, source_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.source_path = source_path
        self._cache = {}


class _InternalConfigBox(ConfigBox):
    _box_internal_attrs = ("meta",)


class _InternalSBox(SBox):
    _box_internal_attrs = ("meta",)


def _make_internal():
    c = _InternalBox({"name": "app", "db": {"host": "x"}}, source_path="/etc/app.yml")
    c._cache["hits"] = 1
    c.normal = "data"
    return c


class TestInternalAttrs:
    def test_not_in_data(self):
        c = _make_internal()
        assert c.source_path == "/etc/app.yml"
        assert c.to_dict() == {"name": "app", "db": {"host": "x"}, "normal": "data"}
        assert "source_path" not in c and "_cache" not in c
        assert list(c) == ["name", "db", "normal"]
        assert list(c.keys()) == ["name", "db", "normal"]
        assert len(c) == 3
        assert c == {"name": "app", "db": {"host": "x"}, "normal": "data"}
        assert c.__dict__["source_path"] == "/etc/app.yml"

    def test_exports(self):
        c = _make_internal()
        assert "source_path" not in c.to_json() and "_cache" not in c.to_json()
        assert "source_path" not in c.to_yaml()
        assert "source_path" not in c.to_toml()
        assert "source_path" not in str(c) and "source_path" not in repr(c)
        assert b"source_path" not in c.to_msgpack()
        assert _InternalBox.from_json(c.to_json()).to_dict() == c.to_dict()

    def test_copy_variants(self):
        c = _make_internal()
        for name, clone in [
            ("copy", copy.copy(c)),
            ("deepcopy", copy.deepcopy(c)),
            (".copy()", c.copy()),
            ("pickle", pickle.loads(pickle.dumps(c))),
        ]:
            assert type(clone) is _InternalBox, name
            assert clone.source_path == "/etc/app.yml", name
            assert clone._cache == {"hits": 1}, name
            assert clone.to_dict() == c.to_dict(), name
        assert copy.copy(c)._cache is c._cache
        assert c.copy()._cache is c._cache
        assert copy.deepcopy(c)._cache is not c._cache
        assert type(pickle.loads(pickle.dumps(c)).db) is _InternalBox

    def test_deepcopy_memo(self):
        shared = {"x": 1}
        c = _InternalBox(a=1)
        c._cache = {"one": shared, "two": shared}
        d = copy.deepcopy(c)
        assert d._cache["one"] is d._cache["two"]
        assert d._cache["one"] is not shared
        o2 = copy.deepcopy([c, c])
        assert o2[0] is o2[1]
        assert o2[0]._cache["one"] is o2[0]._cache["two"]

    def test_deepcopy_self_reference_in_internal(self):
        c = _InternalBox(a=1)
        c._cache = {"owner": c}
        d = copy.deepcopy(c)
        assert d._cache["owner"] is d

    def test_copy_does_not_share_assignment(self):
        c = _make_internal()
        d = c.copy()
        d.source_path = "other"
        assert c.source_path == "/etc/app.yml"

    def test_unset_internal_is_not_copied(self):
        class Plain(Box):
            _box_internal_attrs = ("source_path",)

        c = Plain(a=1)
        c.source_path = 1
        del c.source_path
        assert "source_path" not in c.copy().__dict__
        assert "source_path" not in copy.deepcopy(c).__dict__

    def test_delete(self):
        c = _make_internal()
        del c.source_path
        assert not hasattr(c, "source_path")
        with pytest.raises(AttributeError):
            del c.source_path
        assert c.to_dict()["name"] == "app"

    def test_frozen(self):
        f = _InternalBox({"a": 1}, frozen_box=True)
        f._cache["x"] = 1
        f.source_path = "ok"
        assert f.source_path == "ok"
        del f.source_path
        with pytest.raises(BoxError):
            f.a = 2
        with pytest.raises(BoxError):
            del f.a
        assert hash(f) == hash(_InternalBox({"a": 1}, frozen_box=True))
        g = f.copy()
        assert g._cache == {"x": 1}
        with pytest.raises(BoxError):
            g.a = 3
        h = copy.deepcopy(f)
        with pytest.raises(BoxError):
            h.a = 3
        h.source_path = "still ok"

    def test_nested_fresh_internals(self):
        c = _make_internal()
        assert type(c.db) is _InternalBox
        assert c.db.source_path is None
        assert c.db._cache == {}
        c.db._cache["k"] = 1
        assert c._cache == {"hits": 1}
        c.new = {"deep": {"x": 1}}
        assert type(c.new.deep) is _InternalBox and c.new.deep._cache == {}  # ty: ignore[missing-attribute]

    def test_name_collision(self):
        c = _InternalBox({"source_path": "data-value"}, source_path="attr-value")
        assert c.source_path == "attr-value"
        assert c["source_path"] == "data-value"
        assert c.to_dict() == {"source_path": "data-value"}
        assert "source_path" in c

    def test_item_assignment_is_data(self):
        c = _InternalBox()
        c["source_path"] = 5
        assert c.to_dict() == {"source_path": 5}
        assert c.source_path is None

    def test_internal_checked_before_protected_keys(self):
        class Weird(Box):
            _box_internal_attrs = ("items",)

        w = Weird(a=1)
        w.items = "mine"  # ty: ignore[invalid-assignment]
        assert w.__dict__["items"] == "mine"
        assert w.to_dict() == {"a": 1}
        del w.items

    def test_no_internals_unaffected(self):
        assert Box._box_internal_attrs == ()
        b = Box(a=1)
        b.source_path = 3
        assert b.to_dict() == {"a": 1, "source_path": 3}
        assert "source_path" not in b.__dict__
        del b.source_path
        assert "source_path" not in b
        assert type(copy.copy(b)) is Box and type(copy.deepcopy(b)) is Box

    def test_equality_and_hash_ignore_internals(self):
        a = _InternalBox({"a": 1}, frozen_box=True, source_path="one")
        b = _InternalBox({"a": 1}, frozen_box=True, source_path="two")
        assert a == b and hash(a) == hash(b)

    def test_box_options_preserved_on_copy(self):
        c = _InternalBox({"a-b": 1}, camel_killer_box=True, box_dots=True, source_path="p")
        d = c.copy()
        assert d._box_config["box_dots"] is True
        assert d.source_path == "p"
        assert copy.deepcopy(c)._box_config["camel_killer_box"] is True

    def test_configbox_subclass(self):
        c = _InternalConfigBox({"key": "1"})
        c.meta = {"m": 1}
        assert c.to_dict() == {"key": "1"}
        for clone in (c.copy(), copy.copy(c), copy.deepcopy(c), pickle.loads(pickle.dumps(c))):
            assert type(clone) is _InternalConfigBox
            assert clone.meta == {"m": 1}
            assert clone.int("key") == 1
        assert copy.copy(c).meta is c.meta
        assert copy.deepcopy(c).meta is not c.meta

    def test_sbox_subclass(self):
        c = _InternalSBox({"a": 1})
        c.meta = [1]
        assert c.to_dict() == {"a": 1}
        for clone in (c.copy(), copy.copy(c), copy.deepcopy(c), pickle.loads(pickle.dumps(c))):
            assert type(clone) is _InternalSBox
            assert clone.meta == [1]


def test_copy_preserves_subclass():
    class Sub(Box):
        pass

    s = Sub({"a": {"b": 1}}, default_box=True)
    assert type(s.copy()) is Sub
    assert type(copy.copy(s)) is Sub
    assert type(copy.deepcopy(s)) is Sub
    assert s.copy()._box_config["default_box"] is True
    assert type(Box(a=1).copy()) is Box


def test_copy_preserves_configbox_sbox_ddbox_types():
    for cls in (ConfigBox, SBox, DDBox):
        b = cls({"a": 1})
        assert type(b.copy()) is cls
        assert type(copy.copy(b)) is cls
        assert type(copy.deepcopy(b)) is cls
        assert b.copy() == b


def test_popitem_is_lifo_like_dict():
    for cls in (Box, ConfigBox, SBox):
        bx = cls(a=1, b=2, c=3)
        ref = {"a": 1, "b": 2, "c": 3}
        while ref:
            assert bx.popitem() == ref.popitem()
        with pytest.raises(BoxKeyError):
            bx.popitem()


def test_popitem_lifo_nested_value_and_reinsert():
    bx = Box(a=1, b={"x": 1}, c=3)
    del bx["a"]
    bx["a"] = 9  # re-inserted keys move to the end
    assert bx.popitem() == ("a", 9)
    assert bx.popitem() == ("c", 3)
    key, value = bx.popitem()
    assert key == "b" and isinstance(value, Box)


def test_popitem_frozen_and_alias_cleanup():
    with pytest.raises(BoxError):
        Box(a=1, frozen_box=True).popitem()
    bx = Box({"a b": 1, "c": 2})
    assert bx.popitem() == ("c", 2)
    assert not hasattr(bx, "c")
    assert bx.a_b == 1


def test_merge_lists_merge_nested_lists_of_lists():
    bx = Box({"m": [[{"a": 1}, 2], [3]]})
    bx.merge_update({"m": [[{"b": 2}, 9, 10], [4], [5]]}, box_merge_lists="merge")
    assert bx.to_dict() == {"m": [[{"a": 1, "b": 2}, 9, 10], [4], [5]]}
    assert isinstance(bx.m[0][0], Box) and isinstance(bx.m[2], BoxList)


def test_merge_lists_merge_list_vs_dict_and_scalar_replace():
    bx = Box({"m": [{"a": 1}, [1], 5]})
    bx.merge_update({"m": [[1, 2], {"b": 1}, {"c": 1}]}, box_merge_lists="merge")
    assert bx.to_dict() == {"m": [[1, 2], {"b": 1}, {"c": 1}]}


def test_merge_lists_merge_with_plain_list_and_boxlist_values():
    bx = Box({"m": [{"a": 1}]})
    bx.merge_update({"m": BoxList([{"b": 2}])}, box_merge_lists="merge")
    bx.merge_update({"m": ({"c": 3},)}, box_merge_lists="merge")  # tuple is not a list: replaced
    assert bx.m == ({"c": 3},)
    bx2 = Box({"m": [{"a": 1}]})
    bx2.merge_update(m=[{"b": 2}], box_merge_lists="merge")
    assert bx2.to_dict() == {"m": [{"a": 1, "b": 2}]}


def test_merge_lists_merge_empty_lists():
    bx = Box({"m": [{"a": 1}]})
    bx.merge_update({"m": []}, box_merge_lists="merge")
    assert bx.to_dict() == {"m": [{"a": 1}]}
    bx.merge_update({"new": [{"x": 1}]}, box_merge_lists="merge")
    assert bx.to_dict() == {"m": [{"a": 1}], "new": [{"x": 1}]}


def test_merge_lists_merge_frozen():
    bx = Box({"m": [{"a": 1}]}, frozen_box=True)
    with pytest.raises(BoxError):
        bx.merge_update({"m": [{"b": 2}]}, box_merge_lists="merge")
    with pytest.raises(BoxError):
        bx.merge_update({"m": [{"a": 1}, {"b": 2}]}, box_merge_lists="merge")
    assert bx.to_dict() == {"m": ({"a": 1},)}  # frozen boxes store lists as tuples


@pytest.mark.parametrize("bad", ["Merge", "replace", True, 1, ""])
def test_merge_lists_invalid_value(bad):
    from box.exceptions import BoxValueError

    bx = Box({"m": [1]})
    with pytest.raises(BoxValueError):
        bx.merge_update({"m": [2]}, box_merge_lists=bad)
    assert bx.to_dict() == {"m": [1]}


def test_merge_lists_valid_values_still_work():
    for mode, expected in (("extend", [1, 1]), ("unique", [1]), (None, [1]), (False, [1])):
        bx = Box({"m": [1]})
        bx.merge_update({"m": [1]}, box_merge_lists=mode)
        assert bx.m == expected, mode


def test_merge_lists_merge_deep_dict_in_list_in_dict():
    bx = Box({"a": {"l": [{"b": {"l2": [{"x": 1}]}}]}})
    bx.merge_update({"a": {"l": [{"b": {"l2": [{"y": 2}, {"z": 3}]}}]}}, box_merge_lists="merge")
    assert bx.to_dict() == {"a": {"l": [{"b": {"l2": [{"x": 1, "y": 2}, {"z": 3}]}}]}}


def test_merge_lists_merge_intact_dict_type():
    class MyDict(dict):
        pass

    bx = Box({"m": [MyDict(a=1)]}, box_intact_types=(MyDict,))
    bx.merge_update({"m": [{"b": 2}]}, box_merge_lists="merge")
    assert bx.m[0] == {"b": 2}


def _no_create_box(**kwargs):
    return Box(default_box=True, default_box_create_on_get=False, **kwargs)


class TestCreateOnSetWithoutCreateOnGet:
    def test_issue_274(self):
        b = _no_create_box()
        assert b.foo.bar == Box()
        assert b == {}
        b.foo.bar = 1
        assert b.to_dict() == {"foo": {"bar": 1}}

    def test_reads_never_create(self):
        b = _no_create_box()
        b.x.y.z
        b["a"]["b"]
        assert b == {}

    def test_deep_assignment_and_item_forms(self):
        b = _no_create_box()
        b.a.b.c.d = 1
        b["e"]["f"] = 2
        b.g.h.update({"i": 3})
        b.j.k.setdefault("l", 4)
        b.m.merge_update({"n": 5})
        assert b.to_dict() == {
            "a": {"b": {"c": {"d": 1}}},
            "e": {"f": 2},
            "g": {"h": {"i": 3}},
            "j": {"k": {"l": 4}},
            "m": {"n": 5},
        }

    def test_failed_operations_do_not_create(self):
        b = _no_create_box()
        del b.x.nothing  # a missing attribute of a default_box looks present, deleting it is a no-op
        with pytest.raises(BoxKeyError):
            b.x.items = 1  # protected key
        b.x.update({})
        assert b == {}

    def test_children_do_not_leak_bookkeeping(self):
        b = _no_create_box()
        child = b.x
        assert "__pending_parent" in child._box_config
        assert child.to_dict() == {} and repr(child) == "Box({})"
        for clone in (copy.copy(child), copy.deepcopy(child), pickle.loads(pickle.dumps(child))):
            assert "__pending_parent" not in clone._box_config
            clone.z = 1
            assert b == {}
        # box options handed to new children never include internal "__" keys
        child.sub.q = 1
        assert child.to_dict() == {"sub": {"q": 1}}
        assert not any(k.startswith("__pending") for k in child.sub._box_config["box_namespace"] if isinstance(k, str))
        # pickling a flushed child does not drag the old parent reference along
        assert "__pending_parent" not in pickle.loads(pickle.dumps(b.x))._box_config

    def test_pickled_child_does_not_pickle_parent(self):
        b = _no_create_box()
        b.big = list(range(5000))
        child = b.x
        assert len(pickle.dumps(child)) < 2000

    def test_stale_child_does_not_clobber_scalar(self):
        b = _no_create_box()
        c = b.x
        b.x = 5
        c.y = 1
        assert b.to_dict() == {"x": 5}

    def test_stale_child_does_not_clobber_dict(self):
        b = _no_create_box()
        c = b.x
        b.x = {"q": 1}
        c.y = 1
        assert b.to_dict() == {"x": {"q": 1}}
        assert c.to_dict() == {"y": 1}

    def test_two_children_first_write_wins(self):
        b = _no_create_box()
        c1, c2 = b.x, b.x
        c1.a = 1
        c2.b = 2  # stale: x already exists, detached child is not merged
        assert b.to_dict() == {"x": {"a": 1}}

    def test_real_child_deleted_stays_detached(self):
        b = _no_create_box()
        b.x.y = 1
        c = b.x  # a real, stored child
        del b["x"]
        c.z = 2
        assert b.to_dict() == {}

    def test_ephemeral_chain_with_stale_ancestor(self):
        b = _no_create_box()
        deep = b.a.b
        b.a = {"keep": 1}
        deep.c = 1
        assert b.to_dict() == {"a": {"keep": 1}}

    def test_frozen_is_never_mutated(self):
        f = _no_create_box(frozen_box=True)
        child = f.x
        with pytest.raises(BoxError):
            child.y = 1
        with pytest.raises(BoxError):
            child["y"] = 1
        with pytest.raises(BoxError):
            child.update(y=1)
        assert f == {}

    def test_box_dots(self):
        b = _no_create_box(box_dots=True)
        b["a.b.c"] = 1
        b.d.e = 2
        assert b.to_dict() == {"a": {"b": {"c": 1}}, "d": {"e": 2}}
        # dotted lookups stay ephemeral, writing to one creates the path and never a literal dotted key
        c = b["z.y"]
        assert b.to_dict() == {"a": {"b": {"c": 1}}, "d": {"e": 2}}
        c.k = 1
        assert "z.y" not in b.keys()
        assert b.to_dict() == {"a": {"b": {"c": 1}}, "d": {"e": 2}, "z": {"y": {"k": 1}}}

    def test_conversion_box_alias_registered(self):
        b = _no_create_box()
        b["my key"].v = 1
        assert b.to_dict() == {"my key": {"v": 1}}
        assert b.my_key.v == 1

    def test_inside_boxlist(self):
        b = _no_create_box(items_list=[{}])
        b.items_list[0].x.y = 1
        assert b.to_dict() == {"items_list": [{"x": {"y": 1}}]}

    def test_default_box_attr_dict(self):
        b = _no_create_box(default_box_attr={"d": 1})
        b.x.d = 2
        assert b.to_dict() == {"x": {"d": 2}}

    def test_subclass_keeps_type(self):
        class Sub(Box):
            pass

        b = Sub(default_box=True, default_box_create_on_get=False)
        b.x.y = 1
        assert type(b.x) is Sub

    def test_create_on_get_true_stores_on_lookup(self):
        b = Box(default_box=True, default_box_create_on_get=True)
        b.a.b
        assert b.to_dict() == {"a": {"b": {}}}
        assert "__pending_parent" not in b.a._box_config

    def test_create_on_get_is_off_by_default(self):
        b = Box(default_box=True)
        assert b._box_config["default_box_create_on_get"] is False
        assert b.a.b == Box()
        assert b.to_dict() == {}
        b.a.b = 1
        assert b.to_dict() == {"a": {"b": 1}}

    def test_ipython_style_probing_does_not_add_keys(self):
        # IPython / Spyder look up attributes such as size and compute on objects (#262)
        b = Box(default_box=True)
        for name in ("size", "compute", "shape", "_repr_html_"):
            hasattr(b, name)
        assert b.to_dict() == {}

    def test_in_place_change_of_default_value_is_not_kept(self):
        # Documented trade off of the default: store the value first, or use default_box_create_on_get=True
        b = Box(default_box=True, default_box_attr=[])
        b.tags.append(1)
        assert b.to_dict() == {}
        b.tags = b.tags + [1]
        assert b.to_dict() == {"tags": [1]}

    def test_list_default_keeps_its_items(self):
        default = [1, {"a": 2}]
        b = Box(default_box=True, default_box_attr=default)
        assert b.tags == [1, {"a": 2}]
        assert isinstance(b.tags, BoxList)
        assert isinstance(b.tags[1], Box)
        b.tags.append(3)
        assert b.tags == [1, {"a": 2}]
        assert default == [1, {"a": 2}]

    def test_pop_and_delattr_of_missing_key(self):
        b = Box(default_box=True)
        assert b.pop("missing") == Box()
        assert hasattr(b, "_unrecognized_args")  # what argparse.parse_args does with a namespace
        delattr(b, "_unrecognized_args")
        assert b.to_dict() == {}
        with pytest.raises(KeyError):
            Box().pop("missing")
        with pytest.raises(AttributeError):
            delattr(Box(), "missing")

    def test_argparse_namespace(self):
        import argparse

        parser = argparse.ArgumentParser()
        parser.add_argument("--name", default="x")
        args = parser.parse_args(["--name", "y"], namespace=Box(default_box=True))
        assert args.to_dict() == {"name": "y"}

    def test_no_default_box_unchanged(self):
        with pytest.raises(BoxKeyError):
            Box().x.y = 1


class TestRuamelScalarConversion:
    """from_yaml returns builtin numbers and bools without disturbing strings (#264, PR #321)."""

    def test_anchored_boolean_stays_bool(self):
        bx = Box.from_yaml("a: &x true\nb: *x\nc: false\n")
        assert bx.a is True and bx.b is True and bx.c is False

    def test_anchored_boolean_round_trips_as_bool(self):
        assert Box.from_yaml("a: &x true\nb: *x\n").to_yaml() == "a: true\nb: true\n"
        assert Box.from_yaml("a: &x true\n").to_json() == '{"a": true}'

    def test_multiline_string_dump_unchanged(self):
        bx = Box.from_yaml("lit: |\n  line1\n  line2\n")
        assert bx.to_yaml() == "lit: |\n  line1\n  line2\n"

    def test_preserve_quotes_attr_still_effective(self):
        bx = Box.from_yaml("a: 'x'\n", ruamel_attrs={"preserve_quotes": True})
        assert bx.to_yaml() == "a: 'x'\n"

    def test_numbers_become_builtin(self):
        bx = Box.from_yaml("f: 1.10\ni: 0x1F\nu: 1_000\no: 0o17\nb: 0b101\n")
        assert [type(v) for v in bx.values()] == [float, int, int, int, int]

    def test_keys_are_builtin(self):
        bx = Box.from_yaml("1.5: a\n", conversion_box=False)
        assert [type(k) for k in bx.keys()] == [float]

    def test_pyyaml_backend_unaffected(self, monkeypatch):
        import box.converters as cv

        if not cv.pyyaml_available:
            pytest.skip("PyYAML is not installed")
        monkeypatch.setattr(cv, "ruamel_available", False)
        bx = Box.from_yaml("a: 1.10\nb: true\n")
        assert bx.to_dict() == {"a": 1.1, "b": True}


@pytest.mark.parametrize(
    "value, options",
    [
        ([OrderedDict(x=1)], {"frozen_box": True}),
        ([[OrderedDict(x=1)]], {"frozen_box": True}),
        ((OrderedDict(x=1),), {"modify_tuples_box": True}),
    ],
)
def test_box_intact_types_inside_recreated_sequences(value, options):
    item = Box(a=value, box_intact_types=(OrderedDict,), **options).a[0]
    if isinstance(value[0], list):
        item = item[0]
    assert type(item) is OrderedDict
