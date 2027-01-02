#!/usr/bin/env python
# -*- coding: utf-8 -*-

from typing import Any

import pytest

from box import Box, BoxKeyError, ConfigBox
from box.exceptions import BoxValueError
from test.common import test_dict


class TestConfigBox:
    def test_config_box(self):
        g = {
            "b0": "no",
            "b1": "yes",
            "b2": "True",
            "b3": "false",
            "b4": True,
            "i0": "34",
            "f0": "5.5",
            "f1": "3.333",
            "l0": "4,5,6,7,8",
            "l1": "[2 3 4 5 6]",
        }

        cns = ConfigBox(bb=g)
        assert cns.bb.list("l1", spliter=" ") == ["2", "3", "4", "5", "6"]
        assert cns.bb.list("l0", mod=lambda x: int(x)) == [4, 5, 6, 7, 8]
        assert not cns.bb.bool("b0")
        assert cns.bb.bool("b1")
        assert cns.bb.bool("b2")
        assert not cns.bb.bool("b3")
        assert cns.bb.int("i0") == 34
        assert cns.bb.float("f0") == 5.5
        assert cns.bb.float("f1") == 3.333
        assert cns.bb.getboolean("b4"), cns.bb.getboolean("b4")
        assert cns.bb.getfloat("f0") == 5.5
        assert cns.bb.getint("i0") == 34
        assert cns.bb.getint("Hello!", 5) == 5
        assert cns.bb.getfloat("Wooo", 4.4) == 4.4
        assert cns.bb.getboolean("huh", True) is True
        assert cns.bb.list("Waaaa", [1]) == [1]
        assert repr(cns).startswith("ConfigBox(")

    def test_dir(self):
        b = ConfigBox(test_dict)

        for item in ("to_yaml", "to_dict", "to_json", "int", "list", "float"):
            assert item in dir(b)

    def test_config_default(self):
        bx4 = Box(default_box=True, default_box_attr=ConfigBox)
        assert isinstance(bx4.bbbbb, ConfigBox)

    def test_transform_defaults_with_default_box(self):
        # #392 an explicit default wins over default_box for a missing key
        option_sets: list[dict[str, Any]] = [
            {"default_box": True},
            {"default_box": True, "default_box_attr": None},
            {"default_box": True, "default_box_create_on_get": True},
            {"default_box": True, "conversion_box": False},
        ]
        for options in option_sets:
            cns = ConfigBox({"name": "x"}, **options)
            assert cns.bool("debug", True) is True
            assert cns.int("port", 8080) == 8080
            assert cns.float("ratio", 1.5) == 1.5
            assert cns.list("hosts", ["a"]) == ["a"]
            assert cns.getboolean("verbose", True) is True
            assert cns.getint("workers", 4) == 4
            assert cns.getfloat("timeout", 2.5) == 2.5
            assert cns.to_dict() == {"name": "x"}

    def test_transform_defaults_with_default_box_existing_keys(self):
        # #392 a default does not hide keys that attribute access finds
        cns = ConfigBox(
            {"Debug": "no", "my key": "7", "a": {"b": "1.5"}, "camelCase": "x,y"},
            default_box=True,
            box_dots=True,
            camel_killer_box=True,
        )
        assert cns.bool("debug", True) is False
        assert cns.int("my_key", 1) == 7
        assert cns.float("a.b", 0.1) == 1.5
        assert cns.list("camel_case", ["z"]) == ["x", "y"]
        assert cns.int("a.missing", 3) == 3


def test_merge_with_camel_killer_box_stores_the_converted_key():
    box = ConfigBox({"Host": 1, "MyKey": 2}, camel_killer_box=True)

    assert (box + {"HOST": 9, "MY_KEY": 8}).to_dict() == {"host": 9, "my_key": 8}

    box.merge_update({"HOST": 9, "MY_KEY": 8})
    assert box.to_dict() == {"host": 9, "my_key": 8}


@pytest.mark.parametrize("write", ["merge_update", "update", "__ior__"])
def test_camel_killer_box_keeps_the_comment_of_a_replaced_key(write):
    box = ConfigBox({"Host": 1}, camel_killer_box=True)
    box.set_comment("host", "note")

    getattr(box, write)({"HOST": 9})
    assert box.to_dict() == {"host": 9}
    assert box.get_comment("host") == {"eol": "note"}

    box["HOST"] = 10
    assert box.get_comment("host") == {"eol": "note"}


def test_camel_killer_box_rejected_value_keeps_the_comment():
    box = ConfigBox({"Port": 1}, camel_killer_box=True, box_recast={"PORT": int})
    box.set_comment("port", "note")

    with pytest.raises(ValueError):
        box["PORT"] = "x"
    assert box.to_dict() == {"port": 1}
    assert box.get_comment("port") == {"eol": "note"}


def test_list_accepts_an_existing_list_or_tuple():
    # A config loaded from YAML/JSON already holds a list, not a string to split.
    cns = ConfigBox({"hosts": ["a", "b"], "ports": ("80", "443"), "empty": []})
    assert cns.list("hosts") == ["a", "b"]
    assert cns.list("ports", mod=int) == [80, 443]
    assert cns.list("empty") == []

    # The result is a copy, mutating it does not change the box.
    hosts = cns.list("hosts")
    hosts.append("c")
    assert cns.hosts == ["a", "b"]


@pytest.mark.parametrize("value", ["", "[]", " [ ] "])
def test_list_of_an_empty_string_is_empty(value):
    assert ConfigBox({"hosts": value}).list("hosts") == []


@pytest.mark.parametrize("value", [1, 1.5, True, None, {"a": 1}])
def test_list_rejects_a_non_list_scalar(value):
    from box.exceptions import BoxTypeError

    with pytest.raises(BoxTypeError):
        ConfigBox({"hosts": value}).list("hosts")


@pytest.mark.parametrize("options", [{}, {"default_box": True}, {"box_dots": True}])
@pytest.mark.parametrize("name", ["int", "float", "bool", "list", "getint", "getfloat", "getboolean"])
def test_none_as_a_default(name, options):
    box = ConfigBox({"port": "1", "n": {}}, **options)
    method = getattr(box, name)
    assert method("missing", None) is method("missing", default=None) is method("n.missing", None) is None
    assert method("PORT", None) == method("port")
    if not options.get("default_box"):
        with pytest.raises(BoxKeyError):
            method("missing")


def test_bool_of_unknown_text():
    box = ConfigBox(typo="flase", word="disabled", number="0.0")
    for key in box:
        for method in (box.bool, box.getboolean):
            with pytest.raises(BoxValueError, match="Not a boolean"):
                method(key)
            with pytest.raises(ValueError):  # the default is for missing keys
                method(key, True)


def test_bool_of_known_text_and_other_values():
    true = ConfigBox(dict(enumerate(["y", "yes", "t", "True", " ON ", "1", 2, [0]])))
    assert all(true.bool(key) is True for key in true)
    false = ConfigBox(dict(enumerate(["n", "no", "f", "FALSE", "off", " 0", "", "  ", 0, None, []])))
    assert all(false.bool(key) is False for key in false)
