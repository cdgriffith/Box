#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Found with changed operators, conditions and constants in box/*.py that no other test noticed."""

import copy
import pickle
from functools import cached_property
from typing import Any

import pytest

import box.converters as converters
from box import Box, BoxList

needs_ruamel = pytest.mark.skipif(not converters.ruamel_available, reason="comments need ruamel.yaml")
RESULTS = {
    "copy": lambda box: box.copy(),
    "copy.copy": copy.copy,
    "deepcopy": copy.deepcopy,
    "slice": lambda box: box[:],
    "box | dict": lambda box: box | {"z": 1},
    "box + dict": lambda box: box + {"z": 1},
    "box - dict": lambda box: box - {"z": 1},
    "{} | box": lambda box: {} | box,
    "{} + box": lambda box: {} + box,
    "dict | box": lambda box: {"z": 1} | box,
    "dict + box": lambda box: {"z": 1} + box,
}


class View:
    def __init__(self, box):
        self.box = box


class WithView(Box):
    """Has something that belongs to this one Box. Made in __init__, copies would take it over from the original"""

    made_by_init: View

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        object.__setattr__(self, "made_by_init", View(self))

    @cached_property
    def view(self):
        return View(self)


class Single(Box):
    """Always the same Box, with an __init__ of its own"""

    instance = None

    def __new__(cls, *args, **kwargs):
        cls.instance = cls.instance or super().__new__(cls, *args, **kwargs)
        return cls.instance

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)


@pytest.mark.parametrize("name", RESULTS)
@pytest.mark.parametrize("data", [{}, {"a": 1}])
def test_cached_property_of_copies_and_results_is_their_own(name, data):
    original = WithView(data)
    assert original.view.box is original
    result = RESULTS[name](original)
    assert result.view.box is result
    assert original.view.box is original
    assert result.made_by_init.box is (result if name == "deepcopy" else original)


@pytest.mark.parametrize("name", RESULTS)
def test_results_have_the_attributes_that_new_sets(name):
    class WithLog(Box):
        def __new__(cls, *args, **kwargs):
            box = super().__new__(cls, *args, **kwargs)
            object.__setattr__(box, "log", [])
            return box

    box = WithLog(a=1)
    result = RESULTS[name](box)
    assert result.log == [] and result.log is not box.log


@pytest.mark.parametrize("data", [{}, {"a": 1}])
def test_result_of_dict_and_box_has_the_internal_attributes_of_the_box(data):
    class Config(Box):
        _box_internal_attrs = ("source_path",)

        def __init__(self, *args, source_path=None, **kwargs):
            super().__init__(*args, **kwargs)
            self.source_path = source_path

    config = Config(data, source_path="app.yml")
    assert config.copy().source_path == "app.yml"
    results: list[Any] = [{} | config, {"z": 1} | config]
    assert [result.source_path for result in results] == ["app.yml", "app.yml"]


@pytest.mark.parametrize("name", RESULTS)
def test_results_of_a_class_with_one_instance_and_its_own_init(name, monkeypatch):
    monkeypatch.setattr(Single, "instance", None)
    box = Single(a=1)
    result = RESULTS[name](box)
    assert type(result) is Single and result is not box
    assert result.a == 1
    assert box == {"a": 1}


def test_calling_a_class_with_one_instance_again_keeps_shared_attributes(monkeypatch):
    monkeypatch.setattr(Single, "instance", None)
    box = Single({"a b": 1, "a-b": 2})
    assert Single() is box
    del box["a-b"]
    assert box.a_b == 1


def double(value):
    return value * 2


class Priced(Box):
    _box_defaults = {"frozen_box": True, "box_recast": {"price": double}}

    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, *args, **kwargs)


def test_pickle_of_a_class_whose_new_takes_options():
    box = Priced(price=1)
    assert pickle.loads(pickle.dumps(box)) == box == {"price": 2}


def test_mapping_is_read_by_its_own_keys():
    class Public(Box):
        def keys(self, dotted=False):
            return [key for key in super().keys(dotted) if not key.startswith("_")]

    public = Public(a=1, _b=2)
    box = Box()
    box.update(public)
    assert public.to_dict() == box == {"a": 1}


def test_lists_given_to_an_assigned_box_later_are_copied():
    root, child, rows = Box(rows=[]), Box(a=1), BoxList([1])
    root.child = child
    root.rows.append(child)
    for box in (root.child, root.rows[0]):
        box.update({"rows": rows})
        box.rows.append(2)
    assert rows == [1]


def test_keywords_of_merge_update_are_recast_after_a_box():
    options: dict = {"box_recast": {"price": int}}
    box = Box(**options)
    box.merge_update(Box(a=1, **options), price="5")
    assert box == {"a": 1, "price": 5}


def test_path_into_an_intact_list_of_a_frozen_box_changes_a_copy():
    mine = BoxList([1, 2])
    box = Box({"rows": mine, "rows[0]": 5}, box_dots=True, frozen_box=True, box_intact_types=(BoxList,))
    assert box.rows == [5, 2]
    assert mine == [1, 2]
    assert box.rows.box_options is not mine.box_options


@pytest.mark.parametrize("make", [copy.copy, copy.deepcopy, lambda rows: rows[:], lambda rows: rows + []])
def test_copies_of_a_list_have_their_own_options(make):
    class Rows(BoxList):
        def __init__(self, path, *args, **kwargs):
            super().__init__(*args, **kwargs)

    for rows in (BoxList([1]), Rows("path", [1])):
        make(rows).box_options["box_dots"] = True
        assert "box_dots" not in rows.box_options


@needs_ruamel
@pytest.mark.parametrize("text", ["a: |\n  text\n  # no comment\n", "a: 1\nb: >\n  text\n\n  # no comment\n"])
def test_last_lines_of_a_text_are_no_comment(text):
    box = Box.from_yaml(text)
    assert box.get_comment() is box.get_comment("a") is None
    assert box.to_yaml() == text


@needs_ruamel
def test_comment_at_the_start_is_not_repeated_in_a_list_with_a_tag():
    rows = BoxList.from_yaml("# start\n- !Tag\n\n  - a\n")
    assert rows.get_comment() == {"start": "start"}
    assert rows.get_comment(0) is rows[0].get_comment(0) is None


@needs_ruamel
def test_comments_of_documents_whose_text_or_keys_are_not_there():
    assert BoxList.from_yaml(b"-\n- [1, 2]\n") == [None, [1, 2]]
    box = Box.from_yaml("a.b:\n  c:\n    d: 1  # one\ne: 2  # two\n", box_dots=True, default_box=True)
    assert box == {"a": {"b": {"c": {"d": 1}}}, "e": 2}
    assert box.get_comment("e") == {"eol": "two"}
