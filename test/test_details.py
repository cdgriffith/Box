#!/usr/bin/env python
# -*- coding: utf-8 -*-
import pickle
import sys
import types
from datetime import datetime
from enum import Enum

import pytest

from box import Box, BoxList, ConfigBox, DDBox, SBox, StrictBox
from box.exceptions import BoxError, BoxKeyError, BoxTypeError, BoxValueError
from test.common import needs_recursion_error


@pytest.mark.parametrize("value", [5, "text", None, (1, 2)])
def test_deleting_past_a_value_of_a_box_list(value):
    rows = BoxList([value, {"a": 1}], box_dots=True)
    with pytest.raises(BoxKeyError):
        del rows["[0].a"]
    del rows["[1].a"]
    assert rows == [value, {}]


def test_a_dict_that_contains_itself_is_cut_off():
    data: dict = {"a": 1}
    data["me"] = data
    data["b"] = 2
    assert Box(data) == {"a": 1, "me": {"a": 1}, "b": 2}


def test_files_that_cannot_be_opened(tmp_path):
    file = tmp_path / "file"
    file.write_text("{}")
    with pytest.raises(BoxError, match="Could not create file"):
        Box().to_json(filename=file / "below.json")
    with pytest.raises(BoxError, match="is not a file"):
        Box.from_toml(filename=tmp_path)


def test_a_box_without_its_config():
    box = Box(a=1)
    del box.__dict__["_box_config"]
    with pytest.raises(BoxError, match="_box_config key must exist"):
        box.b


# Found with changed operators, conditions and constants in box/*.py that no other test noticed


def test_ipython_without_a_session(monkeypatch):
    module = types.ModuleType("IPython")
    monkeypatch.setitem(sys.modules, "IPython", module)
    for session, expected in ((None, {}), (object(), None)):
        monkeypatch.setattr(module, "get_ipython", lambda session=session: session, raising=False)
        assert Box(default_box=True, default_box_create_on_get=True).shape == expected


def test_errors_keep_the_cause_without_a_chain_of_box_errors():
    with pytest.raises(BoxKeyError) as error:
        Box({"a": {"b": {}}}, box_dots=True)["a.b.c"]
    assert type(error.value.__cause__) is KeyError


def test_subtracting_a_box_that_finds_keys_by_its_own_rules():
    other = Box({"userName": 1}, camel_killer_box=True)
    assert ConfigBox({"userName": 1, "user_name": 2, "a": 3}) - other == {"a": 3}


def test_excluded_key_with_an_index_is_one_path():
    box = Box({"a[0]": {"b": 1}, "c": {"d": 2}}, box_dots=True, box_dots_exclude=r"a\[0\]")
    assert box.keys(dotted=True) == ["a[0]", "c.d"]


def test_wrong_index_in_a_missing_path_gives_the_default():
    default = {"rows": [1]}
    assert DDBox(default_box_attr=default)["user.rows[x]"] == default
    with pytest.raises(BoxTypeError):
        DDBox(default_box_attr=default, default_box_create_on_get=True)["user.rows[x]"]


def test_default_of_a_key_in_box_recast():
    box = Box(default_box=True, camel_killer_box=True, box_recast={"my_key": StrictBox})
    assert type(box.myKey) is type(box.my_key) is StrictBox
    # The class from box_recast takes the options of this Box, not its own, whether the key was missing or is assigned
    box = Box(default_box=True, box_class=StrictBox, box_recast={"a": DDBox})
    missing = box.a
    box.a = {}
    assert type(missing) is type(box.a) is DDBox
    assert missing._box_config["box_dots"] is box.a._box_config["box_dots"] is False


def test_attribute_goes_to_the_last_set_of_the_other_keys():
    box = Box({"a b": 1, "a-b": 2, "a.b": 3})
    box["a-b"] = 4
    box["a b"] = 5
    del box["a b"]
    assert box.a_b == 4


def test_attribute_of_an_enum_key_is_made_from_its_value():
    class Port(str, Enum):
        HTTP = "80"

    assert Box({Port.HTTP: "web"}).x80 == "web"


def test_comment_of_a_missing_key_that_is_no_string():
    with pytest.raises(BoxKeyError):
        Box(a=1, camel_killer_box=True).get_comment(5)


def test_config_box_recast_keys():
    options: dict = {"camel_killer_box": True, "box_recast": {"ID_NUM": int}}
    assert ConfigBox({"IdNum": "5", 7: "7"}, **options) == {"id_num": 5, 7: "7"}
    assert ConfigBox(a="1", A="2", box_recast={"A": int, "a": float}) == {"A": 2}


@pytest.mark.parametrize("cls", [Box, ConfigBox, SBox, DDBox, StrictBox])
def test_public_names_are_protected_and_listed(cls):
    for name in dir(cls):
        if not name.startswith("_"):
            assert dir(cls()).count(name) == 1
            with pytest.raises(BoxKeyError, match="protected"):
                setattr(cls(), name, 1)


def test_strict_box_does_not_take_camel_case_for_snake_case():
    box = StrictBox(my_key=1)
    with pytest.raises(BoxKeyError, match="Cannot create field"):
        box.myKey = 2
    assert box == {"my_key": 1}


def test_list_init_again_drops_all_comments():
    rows = BoxList([1])
    rows.set_comment(0, "one")
    rows.set_comment(None, "rows")
    rows.__init__([2])
    assert rows == [2] and rows.get_comment(0) is rows.get_comment() is None


@pytest.mark.parametrize("library", ["ruamel", "pyyaml"])
def test_to_yaml_with_a_representer_of_the_user(library, monkeypatch):
    def represent_day(representer, value):
        return representer.represent_scalar("tag:yaml.org,2002:timestamp", f"{value:%Y-%m-%d %H:%M:%S}")

    options: dict
    if library == "ruamel":
        representer = pytest.importorskip("ruamel.yaml.representer")

        class Representer(representer.RoundTripRepresenter):
            pass

        Representer.add_representer(datetime, represent_day)
        options = {"ruamel_attrs": {"Representer": Representer}}
    else:
        yaml = pytest.importorskip("yaml", exc_type=ImportError)
        monkeypatch.setattr("box.converters.ruamel_available", False)

        class Dumper(yaml.SafeDumper):
            pass

        Dumper.add_representer(datetime, represent_day)
        options = {"Dumper": Dumper}
    day = Box(day=datetime(2024, 1, 2))
    assert day.to_yaml(**options) == "day: 2024-01-02 00:00:00\n"
    assert day.to_yaml() == "day: 2024-01-02T00:00:00\n"


def test_ruamel_attrs_of_the_representer():
    pytest.importorskip("ruamel.yaml")
    assert Box(a={"b": 1}).to_yaml(ruamel_attrs={"default_flow_style": True}) == "{a: {b: 1}}\n"


def test_copies_of_a_recast_box_are_not_shared():
    box = Box(n={"x": 1}, rows=[{"x": 1}], box_recast={"n": lambda value: value, "rows": lambda value: value})
    for result in (box.copy(), box | {}, box - {}, box[:], Box(box)):
        result.n.x = result.rows[0].x = 2
    assert box == {"n": {"x": 1}, "rows": [{"x": 1}]}


def test_to_dict_reads_with_the_getitem_of_a_subclass():
    class Secrets(Box):
        def __getitem__(self, item, _ignore_default=False):
            return f"{super().__getitem__(item, _ignore_default)}!"

    assert Secrets(a="b").to_dict() == {"a": "b!"}


def test_config_box_with_camel_killer_merges_keys_that_are_no_strings():
    config = ConfigBox({"userName": 1}, camel_killer_box=True)
    config.merge_update({5: 1, "USERNAME": 2})
    assert config == {"user_name": 1, 5: 1, "username": 2}


def test_rejected_list_leaves_the_key_of_a_config_box_as_it_is():
    def at_most_one(items):
        if len(items) > 1:
            raise ValueError("too many")
        return items

    config = ConfigBox({"rows": [1]}, box_recast={"rows": at_most_one})
    with pytest.raises(BoxValueError):
        config["ROWS"] = [1, 2]
    assert config.to_dict() == {"rows": [1]}


@pytest.mark.parametrize("make", [lambda: BoxList([(1, 2)], box_dots=True), lambda: Box(rows=[(1, 2)], box_dots=True)])
def test_error_of_a_path_that_cannot_be_set_names_the_item(make):
    data = make()
    with pytest.raises(BoxTypeError, match=r"Cannot set 'x' in the tuple at \[0\]$"):
        data["[0].x" if isinstance(data, BoxList) else "rows[0].x"] = 1


def test_frozen_containers_refuse_changes_that_change_nothing():
    for change in (
        lambda: BoxList([1], frozen_box=True).extend([]),
        lambda: Box(a=1, frozen_box=True).pop("missing", None),
        lambda: Box(a=1, frozen_box=True).update({}),
    ):
        with pytest.raises(BoxError, match="frozen"):
            change()


def test_boxes_put_in_an_unpickled_box_get_its_options():
    box = pickle.loads(pickle.dumps(Box(a=1, box_dots=True)))
    box.nested = Box(x={"y": 1})
    assert box["nested.x.y"] == 1


def test_a_list_goes_into_its_own_copy():
    box = Box(rows=[1])
    rows = BoxList([1])
    for original, result in ((box.rows, box.copy().rows), (rows, rows.copy()), (rows, BoxList(rows))):
        result.append(original)
        assert result == [1, [1]]


def test_stored_default_of_a_path_is_the_one_in_the_box():
    box = DDBox(default_box_create_on_get=True, default_box_attr=lambda: Box(n=1))
    box["a.b"].x = 2
    assert box == {"a": {"b": {"n": 1, "x": 2}}}


def test_merge_update_keeps_the_boxes_of_a_list():
    box = Box(rows=[{"a": 1}], box_dots=True)
    row = box.rows[0]
    box.merge_update({"rows[0]": {"b": 2}})
    assert box.rows[0] is row == {"a": 1, "b": 2}


def test_empty_text_removes_a_document_comment():
    for data in (Box(a=1), BoxList([1])):
        data.set_comment(None, "about", "end")
        data.set_comment(None, "", "end")
        assert data.get_comment() is None


@needs_recursion_error
@pytest.mark.parametrize("default_box", [False, True])
def test_path_through_a_box_that_contains_itself_under_an_empty_key(default_box):
    """The path "[0]" starts with the key "" and goes on as "[0]" there, without end"""
    box = Box(box_dots=True, default_box=default_box)
    box[""] = {}
    dict.__setitem__(box, "", box)
    # Near the limit PyPy can raise "TypeError: couldn't record exception context for exception 'RecursionError'"
    errors = (RecursionError, TypeError) if sys.implementation.name == "pypy" else RecursionError
    for read in (lambda: "[0]" in box, lambda: box["[0]"], lambda: box.get("[0]"), lambda: box.pop("[0]")):
        with pytest.raises(errors) as caught:
            read()
        assert "RecursionError" in repr(caught.value)
