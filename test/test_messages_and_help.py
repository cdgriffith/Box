#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""What somebody meets who tries Box for the first time: error messages, dir() and help()."""

import inspect

import pytest

from box import Box, BoxError, BoxKeyError, BoxList, ConfigBox, box_from_string


def test_missing_parent_of_a_path_says_what_to_do():
    for write in (
        lambda: Box({"10.0.0.1": "db"}, box_dots=True),
        lambda: Box(box_dots=True).update({"10.0.0.1": "db"}),
        lambda: Box.from_yaml("10.0.0.1: db", box_dots=True),
    ):
        with pytest.raises(BoxKeyError, match="There is no '10' to store '10.0.0.1' in.*default_box.*box_dots_exclude"):
            write()


def test_messages_are_quoted_once():
    class Person(Box):
        @property
        def full_name(self):
            return f"{self.first} {self.last}"

    person = Person(first="Ada")
    with pytest.raises(BoxKeyError) as error:
        person.full_name
    assert error.value.args == ("'Person' object has no attribute 'last'",)
    with pytest.raises(BoxKeyError) as error:
        del person.nickname
    with pytest.raises(BoxKeyError) as item_error:
        del person["nickname"]
    assert error.value.args == item_error.value.args == ("'nickname'",)


def test_messages_name_the_argument_to_use():
    with pytest.raises(BoxError, match="no key 'toml'.*key_name"):
        BoxList.from_toml("rows = [1]")
    with pytest.raises(BoxError, match="Unsupported string_type of ini. Please use either csv"):
        box_from_string("a", string_type="ini")
    with pytest.raises(BoxError, match="same dictionary structure.*fieldnames"):
        BoxList([{"a": 1}, {"b": 2}]).to_csv()


def test_dir_of_a_config_box_has_every_name_once():
    names = dir(ConfigBox(HOST="localhost"))
    assert len(names) == len(set(names))
    assert {"HOST", "bool", "int", "float", "list", "getboolean", "getint", "getfloat"} <= set(names)


def test_methods_of_a_box_list_have_their_own_docstrings():
    """help() shows the one of list.copy otherwise, which promises a shallow copy"""
    assert "copies of its Boxes" in (inspect.getdoc(BoxList.copy) or "")
    assert inspect.getdoc(BoxList.to_list)
