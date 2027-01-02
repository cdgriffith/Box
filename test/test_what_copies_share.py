"""What copies, operators and loaded files share with the objects they come from, and what they keep in memory"""

import gc
import sys
import weakref
from collections import UserDict

import pytest

from box import Box, BoxList, ConfigBox

refcounted = pytest.mark.skipif(sys.implementation.name == "pypy", reason="PyPy has no reference counts")


@pytest.fixture
def no_gc():
    gc.collect()
    gc.disable()
    yield
    gc.enable()


@refcounted
@pytest.mark.parametrize("how", [None, "extend", "unique", "merge"])
def test_merged_box_is_freed_at_once(no_gc, how):
    box = Box(a={"x": 1}, rows=[{"x": 1}, [1]])
    nested, rows = weakref.ref(box.a), weakref.ref(box.rows)
    box.merge_update({"a": {"y": 1}, "rows": [{"y": 1}, [2], 3]}, box_merge_lists=how)
    result = weakref.ref(box + {"a": {"z": 1}})
    del box
    assert (nested(), rows(), result()) == (None, None, None)


@refcounted
def test_box_from_yaml_is_freed_at_once(no_gc):
    comments = pytest.importorskip("ruamel.yaml.comments")
    for cls, text in (
        (Box, "a: {x: 1}  # one\nb:\n- c: 2  # two\n"),
        (Box, "{a: [1, {b: 2}], c: {d: [3]}}"),
        (BoxList, "- a  # one\n- {b: 2}\n"),
    ):
        loaded = weakref.ref(cls.from_yaml(text))
        assert loaded() is None
    assert not [x for x in gc.get_objects() if type(x) in (comments.CommentedMap, comments.CommentedSeq)]


@pytest.mark.parametrize("options", [{}, {"frozen_box": True}])
def test_operators_do_not_write_into_other_mappings(options):
    settings = UserDict(port=1)
    box = Box(settings=settings, box_dots=True, **options)
    for result in (box | {"settings.port": 2, "settings.host": "a"}, box + {"settings.port": 2, "settings.host": "a"}):
        assert result.settings == {"port": 2, "host": "a"}
    assert settings == {"port": 1} and box.settings is settings


def test_frozen_operand_does_not_keep_values_of_results():
    first = Box(a=1, frozen_box=True)
    box = Box(rows=[{"first": first}], frozen_box=True, box_dots=True, box_intact_types=(Box,))
    before = len(box.rows[0]._box_config["__kept"])
    for number in range(3):
        assert (box | {"rows[0].other": Box(a=number, frozen_box=True)}).rows[0].other.a == number
    assert len(box.rows[0]._box_config["__kept"]) == before


@pytest.mark.parametrize("cls", [Box, ConfigBox])
def test_deleted_keys_with_the_same_attribute_leave_nothing(cls):
    box = cls()
    for number in range(3):
        box[f"k-{number}"], box[f"k_{number}"] = 1, 2
        del box[f"k_{number}"]
        assert getattr(box, f"k_{number}") == 1
        del box[f"k-{number}"]
    assert not box._box_config["__safe_shared"] and not box._box_config["__safe_keys"]


def test_copy_of_a_default_does_not_create_the_key():
    class Marked(Box):
        def __init__(self, data=(), **options):
            data = data if isinstance(data, dict) else dict(data)
            data["marked"] = True
            super().__init__(data, **options)

    box = Marked(default_box=True)
    assert [box.missing.copy(), box.missing | {}, box.missing + {}] == [{"marked": True}] * 3
    assert box == {"marked": True}


@pytest.mark.parametrize("options", [{}, {"frozen_box": True}])
def test_operators_do_not_write_into_lists_in_an_intact_list(options):
    rows = BoxList([[1], {"x": [1]}], box_dots=True)
    box = Box(rows=rows, box_dots=True, box_intact_types=(list,), **options)
    for result in (box | {"rows[0][0]": 2, "rows[1].x[0]": 2}, box + {"rows[0][0]": 2, "rows[1].x[0]": 2}):
        assert result.rows == [[2], {"x": [2]}]
        assert result.rows.box_options == rows.box_options
    assert box.rows is rows and rows == [[1], {"x": [1]}]
