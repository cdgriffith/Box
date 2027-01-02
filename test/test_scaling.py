#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Work that grew with the square of the data"""

import random
import re
from itertools import product

import pytest

from box import Box, ConfigBox
from box.box import _camel_killer  # ty: ignore[missing-module-member]
from box.exceptions import BoxKeyError


def test_camel_killer_key_with_many_spaces():
    """Took a minute, and "a_ _b" became "a__b", which a copy renamed again"""
    key = "aB" + " " * 100_000 + "c"
    assert list(Box({key: 1}, camel_killer_box=True)) == ["a_b" + " " * 100_000 + "c"]
    for characters in product(" _aB", repeat=6):
        key = "".join(characters)
        words = re.sub("([a-z0-9])([A-Z])", r"\1_\2", re.sub("(.)([A-Z][a-z]+)", r"\1_\2", key))
        assert _camel_killer(key) == re.sub("(?: *_)+", "_", words.lower())


def test_camel_killer_delete_by_original_spelling():
    bx = Box({"HostName": 1, "PortNumber": 2, 3: 4}, camel_killer_box=True)
    del bx["PortNumber"]
    assert bx.pop("HostName") == 1
    assert bx == {3: 4}
    with pytest.raises(BoxKeyError):
        del bx["HostName"]


def test_popitem_order():
    bx = Box({"a": 1, "b c": 2, "d": 3}, conversion_box=True)
    bx.set_comment("d", "note")
    assert [bx.popitem(), bx.popitem()] == [("d", 3), ("b c", 2)]
    bx["d"] = 4
    assert bx.get_comment("d") is None
    assert bx.popitem() == ("d", 4)
    assert bx.popitem() == ("a", 1)
    with pytest.raises(BoxKeyError, match="Empty box"):
        bx.popitem()


def safe_keys(config_box):
    return config_box._box_config["__safe_keys"]


@pytest.mark.parametrize("options", [{}, {"camel_killer_box": True}, {"camel_killer_box_keep_keys": True}])
def test_config_box_index_follows_every_write(options):
    """The index is extended with the new keys, it must be the same as a new one after every change"""
    rng = random.Random(1)
    names = [f"{word} {number}" for word in ("Host", "HOST", "myKey", "MyKey") for number in range(4)]
    for _ in range(40):
        cb = ConfigBox(default_box=True, box_dots=True, **options)
        for _ in range(40):
            name = rng.choice(names)
            action = rng.randrange(7)
            if action == 0:
                cb[name] = 1
            elif action == 1 and isinstance(cb.get(name, {}), Box):
                cb[f"{name}.x"] = 1
            elif action == 2:
                child = getattr(cb, name.replace(" ", "_"))
                if isinstance(child, Box):
                    child.x = 1
            elif action == 3:
                cb.pop(name, None)
            elif action == 4 and cb:
                cb.popitem()
            elif action == 5:
                cb.merge_update({name: {"y": 1}})
            else:
                cb.update({name: 2, name.upper(): 3})
            expected = ConfigBox(dict(cb), **options)
            assert cb == expected
            assert cb._ci_index() == {key.lower(): key for key in cb}
            for other in names:
                assert (other.swapcase() in cb) == (other.swapcase() in expected)
                attribute = other.swapcase().replace(" ", "_")
                found = [attribute in bx or bx._safe_lookup(attribute) in safe_keys(bx) for bx in (cb, expected)]
                assert found[0] == found[1]


def test_config_box_keeps_the_index_of_its_attributes():
    """Every deletion dropped it, the next new attribute read all keys again"""
    cb = ConfigBox({"max-retries": 1, "other": 2})
    assert cb.MAX_RETRIES == 1
    index = cb._box_config["__ci_safe"]
    cb["max retries"] = 3
    assert cb.MAX_RETRIES == 3
    del cb["max retries"]
    assert cb.MAX_RETRIES == 1
    del cb["max-retries"]
    assert not hasattr(cb, "MAX_RETRIES")
    cb["MAX-retries"] = 4
    assert cb.max_RETRIES == 4
    assert cb._box_config["__ci_safe"] is index
    assert index == {"other": ["other"], "max_retries": ["MAX_retries"]}


def test_config_box_attribute_taken_over_by_a_number():
    """Only str keys ignore case, whether the attribute was used before or not"""
    cb = ConfigBox({"1": "text"})
    assert cb.X1 == "text"
    cb[1] = "int"
    assert cb.x1 == "int"
    assert not hasattr(cb, "X1") and not hasattr(cb.copy(), "X1")
    del cb[1]
    assert cb.X1 == "text"


def test_config_box_index_with_keys_of_both_cases():
    """Only possible by going around ConfigBox, deleting one must not hide the other"""
    cb = ConfigBox(name=1)
    assert "NAME" in cb
    dict.__setitem__(cb, "Name", 2)
    assert cb["NAME"] == 2
    del cb["name"]
    assert cb["NAME"] == 2
