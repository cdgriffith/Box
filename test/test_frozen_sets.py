#!/usr/bin/env python
# -*- coding: utf-8 -*-
import pickle
from collections import namedtuple

import pytest

from box import Box, BoxList, ConfigBox

Point = namedtuple("Point", "x y")


class TupleSubclass(tuple):
    pass


@pytest.fixture(params=["ruamel", "pyyaml"])
def yaml_library(request, monkeypatch):
    if request.param == "ruamel":
        pytest.importorskip("ruamel.yaml")
    else:
        pytest.importorskip("yaml", exc_type=ImportError)
        monkeypatch.setattr("box.converters.ruamel_available", False)
    return request.param


@pytest.mark.parametrize("modify_tuples", [False, True])
@pytest.mark.parametrize("box_class", [Box, ConfigBox])
def test_sets_in_tuples_are_frozen(box_class, modify_tuples):
    data = {"plain": ({1}, (bytearray(b"a"), 2)), "named": Point({3}, 4), "rows": [({5},)]}
    frozen = box_class(data, frozen_box=True, modify_tuples_box=modify_tuples)
    assert frozen.plain == (frozenset({1}), (b"a", 2))
    assert type(frozen.plain[0]) is frozenset and type(frozen.plain[1][0]) is bytes
    assert type(frozen.named[0]) is frozenset and type(frozen.rows[0][0]) is frozenset
    assert hash(frozen) == hash(box_class(data, frozen_box=True, modify_tuples_box=modify_tuples))
    assert data["plain"] == ({1}, (bytearray(b"a"), 2)) and type(data["plain"][0]) is set


def test_named_tuples_keep_their_type_and_others_are_untouched():
    plain = (1, "a")
    other = TupleSubclass([{1}])
    frozen = Box(point=Point({1}, 2), plain=plain, other=other, frozen_box=True)
    assert frozen.point == Point(frozenset({1}), 2) and type(frozen.point) is Point
    assert frozen.plain == plain and frozen.other == other and type(frozen.other) is TupleSubclass


def test_intact_types_inside_tuples_stay():
    frozen = Box(a=({1}, bytearray(b"x")), frozen_box=True, box_intact_types=(set,))
    assert type(frozen.a[0]) is set and frozen.a[1] == b"x" and type(frozen.a[1]) is bytes


def test_every_way_into_a_frozen_box():
    frozen = Box({"a": {1}}, frozen_box=True)
    for result in (frozen | {"b": {2}}, frozen + {"b": {2}}, Box([("b", {2})], frozen_box=True)):
        assert type(result.b) is frozenset and isinstance(hash(result), int)
    assert type(pickle.loads(pickle.dumps(frozen)).a) is frozenset
    assert type(BoxList([{"a": {1}}], frozen_box=True)[0].a) is frozenset


def test_sets_write_the_same_yaml_when_frozen(yaml_library):
    data = {"s": {1}, "rows": [{2}], "b": bytearray(b"ab")}
    frozen = Box(data, frozen_box=True)
    text = frozen.to_yaml()
    assert text == Box(s={1}, rows=[{2}], b=b"ab").to_yaml()
    assert "!!set" in text and "!!python" not in text
    loaded = Box.from_yaml(text)
    assert set(loaded.s) == {1} and set(loaded.rows[0]) == {2} and loaded.b == b"ab"
    assert Box.from_yaml(text, frozen_box=True) == frozen
    assert type(Box.from_yaml(text, frozen_box=True).s) is frozenset


@pytest.mark.parametrize("typ", ["rt", "safe", "unsafe"])
def test_ruamel_types_write_frozensets_as_sets(typ):
    pytest.importorskip("ruamel.yaml")
    assert Box(a=frozenset({1})).to_yaml(ruamel_typ=typ) == Box(a={1}).to_yaml(ruamel_typ=typ)


def test_user_frozenset_representers_are_kept(monkeypatch):
    yaml = pytest.importorskip("yaml", exc_type=ImportError)
    monkeypatch.setattr("box.converters.ruamel_available", False)
    monkeypatch.setattr(yaml.Dumper, "yaml_representers", dict(yaml.Dumper.yaml_representers))
    yaml.add_representer(frozenset, lambda dumper, data: dumper.represent_str("custom"))
    assert Box(a=frozenset({1})).to_yaml() == "a: custom\n"


@pytest.mark.parametrize("name", ["SafeDumper", "Dumper"])
def test_dumper_of_the_user(name, monkeypatch):
    """One passed to to_yaml, for example to indent lists, writes the same types as the default one"""
    yaml = pytest.importorskip("yaml", exc_type=ImportError)
    monkeypatch.setattr("box.converters.ruamel_available", False)
    dumper = getattr(yaml, name)
    assert Box(a={1}, frozen_box=True).to_yaml(Dumper=dumper) == "a: !!set\n  1: null\n"
    assert Box(a=Point(1, 2)).to_yaml(Dumper=dumper) == Box(a=(1, 2)).to_yaml(Dumper=dumper)
