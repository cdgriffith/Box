#!/usr/bin/env python
# -*- coding: utf-8 -*-
import subprocess
import sys

import pytest

from box import Box, BoxError, BoxList, ConfigBox, DDBox, box_from_string
from box.converters import ruamel_available

needs_ruamel = pytest.mark.skipif(not ruamel_available, reason="ruamel.yaml is not installed")


class TestBoxRecastError:
    @pytest.mark.parametrize(
        "value, name", [({"password": "S3CRET"}, "dict"), (["S3CRET"], "list"), ("S3CRET" * 20, "str")]
    )
    def test_leaves_out_containers_and_long_text(self, value, name):
        with pytest.raises(ValueError, match=f"Cannot convert a {name} to <class 'int'>") as error:
            Box({"db": value}, box_recast={"db": int})
        assert "S3CRET" not in str(error.value)
        assert isinstance(error.value.__cause__, (TypeError, ValueError))

    def test_names_any_other_value(self):
        with pytest.raises(ValueError, match="Cannot convert abc to <class 'int'>"):
            Box({"port": "abc"}, box_recast={"port": int})

    def test_deep_list_does_not_end_the_process(self):
        script = (
            "import threading\n"
            "from box import Box\n"
            "def load():\n"
            "    try:\n"
            "        Box.from_json('{\"a\": ' + '[' * 9000 + ']' * 9000 + '}', box_recast={'a': int})\n"
            "    except (ValueError, RecursionError):\n"
            "        print('raised')\n"
            "threading.stack_size(2 * 1024 * 1024)\n"
            "thread = threading.Thread(target=load)\n"
            "thread.start()\n"
            "thread.join()\n"
        )
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)
        assert (result.returncode, result.stdout.strip()) == (0, "raised"), result.stderr


@needs_ruamel
@pytest.mark.parametrize("limit", ["", ", max_alias_items=None"])
def test_deep_yaml_with_the_safe_loader_does_not_end_the_process(limit):
    """It did with ruamel.yaml.clib, which ruamel.yaml installs along with it before 0.19"""
    script = (
        "from box import Box\n"
        "try:\n"
        f"    Box.from_yaml('a: ' + '[' * 50000 + ']' * 50000, ruamel_typ='safe'{limit})\n"
        "except RecursionError:\n"
        "    print('raised')\n"
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)
    assert (result.returncode, result.stdout.strip()) == (0, "raised"), result.stderr


def test_aliases_share_a_long_number():
    box = Box.from_yaml(f"a: &a 0x{'f' * 3000}\nb: [*a, *a]\n*a : 1\n")
    assert type(box.a) is int
    assert box.a == int("f" * 3000, 16)
    assert box.a is box.b[0] is box.b[1]
    assert box[box.a] == 1


@needs_ruamel
def test_comments_below_a_key_that_is_a_mapping():

    from ruamel.yaml.comments import CommentedKeyMap

    def hashed(comments):
        original, calls = CommentedKeyMap.__hash__, []
        CommentedKeyMap.__hash__ = lambda self: calls.append(1) or original(self)
        try:
            box = Box.from_yaml("? {a: 1}\n:\n" + "".join(f"  k{i}: 1 # c{i}\n" for i in range(comments)))
        finally:
            CommentedKeyMap.__hash__ = original
        nested = next(iter(box.values()))
        assert [nested.get_comment(f"k{i}") for i in range(comments)] == [{"eol": f"c{i}"} for i in range(comments)]
        return len(calls)

    assert hashed(3) == hashed(30)


@pytest.mark.parametrize("text", ["? [1, {b: 1}]\n: 2", "a: !!omap [b: 1, b: 2]", "? {a: [1]}\n: 2"])
def test_keys_that_cannot_be_loaded(text):
    with pytest.raises(BoxError, match="File is not YAML as expected"):
        box_from_string(text, "yaml")
    if ruamel_available:
        for container in (Box, BoxList):
            with pytest.raises(ValueError, match="Invalid value in the YAML document"):
                container.from_yaml(text)


NESTED_KEYS = {
    "flow": "{" * 24 + "a" + "}" * 24,
    "block": "? " * 50 + "a",
    "aliases": "k0: &k0 {x: 1}\n" + "".join(f"k{i}: &k{i} {{*k{i - 1} : 1}}\n" for i in range(1, 30)),
    "merged": "k0: &k0 {x: 1}\n" + "".join(f"k{i}: &k{i} {{<<: {{*k{i - 1} : 1}}}}\n" for i in range(1, 30)),
}


@pytest.mark.parametrize("name", NESTED_KEYS)
def test_mappings_as_keys_of_each_other_end_early(name):
    """ruamel.yaml takes three times as long for each of them"""
    with pytest.raises(BoxError):
        box_from_string(NESTED_KEYS[name], "yaml")


@needs_ruamel
def test_a_few_mappings_as_keys_load():
    assert str(Box.from_yaml("{{{a: 1}: 2}: 3}", max_alias_items=10)).endswith(": 3}")
    with pytest.raises(BoxError, match="mappings as keys in the YAML document add more than 9 items"):
        Box.from_yaml("{{{a: 1}: 2}: 3}", max_alias_items=9)


class OwnArray(Box):
    def __array__(self):
        return "of the class"


@pytest.mark.parametrize("box_class", [Box, ConfigBox, DDBox, OwnArray])
@pytest.mark.parametrize("options", [{}, {"frozen_box": True}, {"default_box": True}, {"box_dots": True}])
@pytest.mark.parametrize("name", ["__array__", "__array_interface__", "__array_struct__", "__cuda_array_interface__"])
def test_data_is_no_array_for_numpy(name, options, box_class):
    """NumPy and GPU libraries reserve these attributes for their own use"""
    box = box_class({name: {"version": 3}}, **options)
    if box_class is OwnArray and name == "__array__":
        assert box.__array__() == "of the class"
    else:
        assert not hasattr(box, name)
    assert name in box and box[name].version == box.to_dict()[name]["version"] == 3
