"""Frozen Boxes, operators and copies: nothing but an explicit write changes a Box, and a copy equals its original."""

from __future__ import annotations

import copy
import pickle
import sys
import time
from collections import OrderedDict, deque, namedtuple
from functools import partial
from types import FunctionType
from typing import Any

import pytest

from box import Box, BoxError, BoxKeyError, BoxList, ConfigBox, DDBox
from box import converters as box_converters
from box.exceptions import BoxTypeError
from test.common import needs_recursion_error

Point = namedtuple("Point", "x y")


def pickle_copy(protocol, item):
    return pickle.loads(pickle.dumps(item, protocol))


COPIES = {
    "copy": copy.copy,
    "method": lambda item: item.copy(),
    "deepcopy": copy.deepcopy,
    **{f"pickle{protocol}": partial(pickle_copy, protocol) for protocol in range(pickle.HIGHEST_PROTOCOL + 1)},
}
each_copy = pytest.mark.parametrize("copier", COPIES.values(), ids=COPIES.keys())


class IntactBox(Box):
    pass


class IntactDict(dict):
    pass


class IntactList(list):
    pass


class NamedList(BoxList):
    note: list[str]


class DotsConfigBox(ConfigBox):
    _box_defaults = {"box_dots": True}


def add_one(value):
    return value + 1


class RecastBox(Box):
    _box_defaults = {"box_recast": {"n": add_one}}


class FrozenBox(Box):
    _box_defaults = {"frozen_box": True}


INTACT: dict[str, Any] = {"box_intact_types": (IntactBox, IntactDict, IntactList)}


def split(value):
    return value.split(",")


# ---- reading a frozen Box never changes it ----


@pytest.mark.parametrize("box_class", [Box, ConfigBox])
@pytest.mark.parametrize("default", [Box, list, int], ids=["Box", "list", "int"])
def test_frozen_default_is_returned_without_storing_it(box_class, default):
    frozen = box_class(
        {"a": {"b": 1}},
        frozen_box=True,
        default_box=True,
        default_box_create_on_get=True,
        default_box_attr=default,
        box_dots=True,
    )
    before = hash(frozen)
    for read in (
        lambda: frozen.missing,
        lambda: frozen["missing"],
        lambda: frozen.get("missing"),
        lambda: frozen["a.missing"],
        lambda: frozen["missing.path"],
        lambda: frozen.a.missing,
    ):
        assert read() == default()
    assert frozen == {"a": {"b": 1}}
    assert hash(frozen) == before


def test_frozen_box_and_box_list_freeze_the_tuples_made_by_box():
    source = Box({"t": ({"a": 1}, ({"b": 1},)), "l": []}, modify_tuples_box=True)
    source.l.append(source.t)
    frozen = Box(source, frozen_box=True)
    for tup in (frozen.t, frozen.l[0], BoxList([source.t], frozen_box=True)[0]):
        with pytest.raises(BoxError, match="frozen"):
            tup[0].a = 2
        with pytest.raises(BoxError, match="frozen"):
            tup[1][0].b = 2
    assert hash(frozen) == hash(Box(source, frozen_box=True))
    source.t[0].a = 3
    assert frozen.t[0].a == 1


# ---- operators never change their operands ----


@pytest.mark.parametrize("operator", ["add", "or"])
@pytest.mark.parametrize("box_class", [Box, ConfigBox])
@pytest.mark.parametrize("options", [{}, {"default_box": True}, INTACT], ids=["plain", "default_box", "intact"])
@pytest.mark.parametrize(
    "key",
    ["l[0]", "l[1].x", "l[2][0]", "l[2][1].y", "l[1]", "n.l[0]", "n.l[1].z", "b.x", "b.l[0]", "d.x", "b"]
    + ["n.missing.x", "missing.x", "l[9].x", "l[9]", "l[x]", "s.x"],
)
@pytest.mark.parametrize("value", [9, {"new": 9}], ids=["value", "dict"])
def test_operators_leave_the_operands_alone(box_class, operator, options, key, value):
    data = {
        "l": [1, {"x": 1}, [2, {"y": 1}]],
        "n": {"l": [1, {"z": 1}]},
        "b": IntactBox({"x": 1, "l": [1]}, box_dots=True),
        "d": IntactDict(x=1),
        "s": "text",
    }
    left = box_class(data, box_dots=True, **options)
    before = left.to_dict()
    try:
        result = left + {key: value} if operator == "add" else left | {key: value}
    except (BoxError, IndexError, TypeError):
        pass  # not every path can be written to, a missing one without default_box for example
    else:
        assert result != left
        assert "__force_unfrozen" not in result._box_config
    assert left.to_dict() == before


def test_operator_copies_a_list_in_a_path_once():
    left = Box({"l": [{"x": 1}, {"x": 2}]}, box_dots=True)
    result = left | {"l[0].x": 8, "l[1].x": 9}
    assert result == {"l": [{"x": 8}, {"x": 9}]}
    assert left == {"l": [{"x": 1}, {"x": 2}]}


def test_adding_to_a_frozen_box_with_an_intact_box():
    frozen = Box({"n": IntactBox({"x": 1}, frozen_box=True)}, frozen_box=True, **INTACT)
    before = hash(frozen)
    result = frozen + {"n": {"y": 2}}
    assert result.n == {"x": 1, "y": 2} and type(result.n) is IntactBox
    assert frozen.n == {"x": 1} and hash(frozen) == before


# ---- a copy holds the same data as the original ----


@each_copy
@pytest.mark.parametrize("options", [{}, {"frozen_box": True}], ids=["mutable", "frozen"])
def test_copies_do_not_recast_again(copier, options):
    recast = {"tags": split}
    box = Box({"tags": "a,b", "n": {"tags": "c"}, "l": [{"tags": "d"}]}, box_recast=recast, **options)
    out = copier(box)
    assert out == box
    assert list(out.tags) == ["a", "b"] and list(out.n.tags) == ["c"] and list(out.l[0].tags) == ["d"]
    items = BoxList([{"tags": "a,b"}], box_recast=recast, **options)
    assert copier(items) == items


def test_recast_runs_once_for_nested_values():
    box = Box(box_recast={"tags": split})
    box.merge_update({"m": {"tags": "a,b"}})
    box.setdefault("s", {"tags": "a,b"})
    assert box == {"m": {"tags": ["a", "b"]}, "s": {"tags": ["a", "b"]}}
    assert box + {} == box | {} == box - {} == Box(q=box, box_recast={"tags": split}).q == box
    # values that were not recast by the same rules still are
    assert Box(Box({"tags": "a,b"}), box_recast={"tags": split}).tags == ["a", "b"]


@each_copy
@pytest.mark.parametrize("options", [{}, {"frozen_box": True}], ids=["mutable", "frozen"])
def test_copies_keep_intact_types(copier, options):
    data = {"d": OrderedDict(a=1), "l": [1], "b": IntactBox(x=1), "deep": {"d": {"a": 1}}}
    box = Box(data, box_intact_types=(dict, list), **options)
    out = copier(box)
    assert out == box
    assert [type(value) for value in out.values()] == [OrderedDict, list, IntactBox, dict]


@each_copy
def test_copies_of_a_class_with_changed_defaults(copier):
    for box in (
        DDBox({"a.b": 1}, box_dots=False),
        DDBox({"a.b": 1, "c": 1}, box_dots_exclude=r"a\.b"),
        DotsConfigBox({"A": 1, "a.b": 2}, box_dots_exclude=r"a\.b"),
        RecastBox(n=1),
        RecastBox(m={"n": 1}),
    ):
        out = copier(box)
        assert type(out) is type(box)
        assert out.to_dict() == box.to_dict()
        assert out._box_config["__safe_keys"] == box._box_config["__safe_keys"]


@pytest.mark.parametrize(
    "copier", [copy.deepcopy, lambda item: pickle.loads(pickle.dumps(item))], ids=["deepcopy", "pickle"]
)
def test_deep_copies_keep_shared_objects_shared(copier):
    box = Box({"n": {"l": [{"x": [1]}]}}, conversion_box=False)
    for shared in (box["n"], box["n"]["l"], box["n"]["l"][0]):
        first, second = copier((box, shared))
        assert any(second is value for value in (first["n"], first["n"]["l"], first["n"]["l"][0]))
    out = copy.deepcopy((BoxList([Point]), BoxList([box])))
    assert out[1][0] is not box
    assert BoxList([{"a": 1}]).__deepcopy__() == [{"a": 1}]


def test_attributes_set_before_init_use_the_options():
    class Early(Box):
        def __init__(self, *args, **kwargs):
            self.tags = ["a"]
            super().__init__(*args, **kwargs)

    assert Early(b=1) == {"tags": ["a"], "b": 1}
    assert type(Early().tags) is BoxList
    assert Early(frozen_box=True).tags == ("a",)


# ---- box_intact_types and tuples ----


@pytest.mark.parametrize("options", [{"frozen_box": True}, {"modify_tuples_box": True}], ids=["frozen", "tuples"])
def test_intact_types_inside_lists_and_tuples(options):
    data = [IntactDict(a=1), IntactList([{"b": 1}]), {"c": IntactDict(d=1)}]
    for items in (Box({"v": data}, **INTACT, **options).v, Box({"v": tuple(data)}, **INTACT, **options).v):
        assert type(items[0]) is IntactDict and type(items[1]) is IntactList and type(items[2]["c"]) is IntactDict


@pytest.mark.parametrize("options", [{}, {"frozen_box": True}], ids=["mutable", "frozen"])
def test_modify_tuples_box_inside_a_box_list(options):
    box = Box({"l": [({"a": 1}, 2)]}, modify_tuples_box=True, **options)
    assert isinstance(box.l[0][0], Box) and box.l[0][0].a == 1
    frozen = Box({"l": BoxList([({"a": 1}, 2)])}, modify_tuples_box=True, frozen_box=True)
    with pytest.raises(BoxError, match="frozen"):
        frozen.l[0][0].a = 2
    assert type(BoxList([({"a": 1},)])[0][0]) is dict
    assert type(BoxList([({"a": 1},)], modify_tuples_box=True, box_intact_types=(tuple,))[0][0]) is dict


def test_to_dict_and_to_list_keep_tuple_types():
    now = time.gmtime(0)
    box = Box(p=Point(1, 2), t=now, q=Point(Box(a=1), 2), n=(Point(1, 2), {"a": 1}), plain=(1, (2,)))
    out = box.to_dict()
    assert out["p"].x == 1 and tuple(out["t"]) == tuple(now)
    if sys.implementation.name != "pypy" or isinstance(Box.to_dict, FunctionType):  # lost by PyPy's C API
        assert out["t"].tm_year == 1970
    assert type(out["q"]) is Point and type(out["q"].x) is dict
    assert type(out["n"]) is tuple and type(out["n"][0]) is Point
    assert out["plain"] == (1, (2,))
    assert "Point(x=1, y=2)" in str(box)
    rows = Box({"l": [{"a": 1}]}, frozen_box=True).l
    assert type(BoxList([rows, Point(1, 2)]).to_list()[0][0]) is dict


@pytest.mark.parametrize(
    "library",
    [
        pytest.param(
            name, marks=pytest.mark.skipif(not getattr(box_converters, f"{name}_available"), reason=f"needs {name}")
        )
        for name in ("ruamel", "pyyaml")
    ],
)
def test_yaml_writes_named_tuples_as_sequences(library, monkeypatch):
    monkeypatch.setattr(box_converters, "ruamel_available", library == "ruamel")
    monkeypatch.setattr(box_converters, "pyyaml_available", library == "pyyaml")
    box = Box(p=Point(1, (2, 3)), l=[Point(1, 2)], plain=(1, 2))
    expected = {"p": [1, [2, 3]], "l": [[1, 2]], "plain": [1, 2]}
    assert Box.from_yaml(box.to_yaml()) == expected
    assert BoxList.from_yaml(BoxList([box]).to_yaml()) == [expected]
    loop = BoxList([1])
    loop.append(loop)
    assert "- 1\n" in loop.to_yaml()


# ---- a copy gets its own lists, only a direct assignment shares one ----


class Rows(BoxList):
    """A list that has to be built with another argument, which Box can't know"""

    def __init__(self, iterable=None, *, title, **options):
        super().__init__(iterable, **options)
        self.title = title

    def copy(self):
        return Rows(self, title=self.title, **self.box_options)


def filled(method):
    def fill(source):
        target = type(source)(n={"l": [0]})
        getattr(target, method)(source)
        return target

    return fill


UNSHARED = {
    "copy": copy.copy,
    "method": lambda bx: bx.copy(),
    "Box": lambda bx: Box(bx),
    "ConfigBox": lambda bx: ConfigBox(bx),
    "options": lambda bx: Box(bx, default_box=True),
    "dict": lambda bx: type(bx)(dict(bx)),
    "pairs": lambda bx: type(bx)(list(bx.items())),
    "kwargs": lambda bx: type(bx)(**bx),
    "nested": lambda bx: type(bx)(inner=bx).inner,
    "in a list": lambda bx: BoxList([bx])[0],
    "slice": lambda bx: bx[:],
    "or": lambda bx: bx | {"x": 1},
    "ror": lambda bx: {"x": 1} | bx,
    "or Box": lambda bx: type(bx)(x=1) | bx,
    "add": lambda bx: bx + {"x": 1},
    "radd": lambda bx: {"x": 1} + bx,
    "sub": lambda bx: bx - {"x": 1},
    "unfrozen": lambda bx: type(bx)(type(bx)(bx, frozen_box=True)),
    "update": filled("update"),
    "merge_update": filled("merge_update"),
    "ior": filled("__ior__"),
    "iadd": filled("__iadd__"),
}


@pytest.mark.parametrize("box_class", [Box, ConfigBox, DDBox])
@pytest.mark.parametrize("fill", UNSHARED.values(), ids=UNSHARED.keys())
def test_lists_are_copied_with_their_box(box_class, fill):
    data = {"l": [1, [2], {"x": 1}], "n": {"l": [1]}}
    bx = box_class(data)
    bx.l.set_comment(0, "one")
    lists, namespace = (bx.l, bx.n.l), bx.n.l.box_options["box_namespace"]
    out = fill(bx)
    assert out.l == data["l"] and out.n.l == [1]
    assert out.l.get_comment(0) == {"eol": "one"}
    out.l.append(3)
    out.l[1].append(3)
    out.l[2].x = 3
    out.l.set_comment(0, "changed")
    out.n.l.append(3)
    assert bx == data
    assert (bx.l, bx.n.l) == lists and bx.l is lists[0] and bx.n.l is lists[1]
    assert bx.l.get_comment(0) == {"eol": "one"}
    assert bx.n.l.box_options["box_namespace"] == namespace == ("n", "l")


@pytest.mark.parametrize("frozen", [False, True])
def test_lists_under_a_dotted_path_are_copied(frozen):
    options: dict[str, Any] = {"box_dots": True, "default_box": True, "frozen_box": frozen}
    rows = BoxList([1], box_dots=True, default_box=True)
    update = Box(n={"m": 1}, box_dots=True, default_box=True)
    update.update({"n.l": rows, "new.l": rows})
    merged = Box(n={"m": 1}, **options) + {"n.l": rows, "new.l": rows}
    for bx in (Box({"n.l": rows, "n": {"m": 1}, "new.l": rows}, **options), update, merged):
        assert bx["n.l"] is not rows and bx["new.l"] is not rows
    rows.append(2)
    assert update.n.l == update.new.l == [1]


def test_a_dict_merged_into_dotted_keys_is_copied():
    other = Box(l=[1])
    bx = Box([("a.x", 1), ("a", other)], box_dots=True, default_box=True)
    bx.a.l.append(2)
    assert other.l == [1]


@pytest.mark.parametrize("box_class", [Box, ConfigBox, DDBox])
def test_direct_assignment_shares_a_box_list(box_class):
    for assign in (box_class.__setitem__, box_class.__setattr__, box_class.setdefault):
        bx, rows = box_class({"n": {}}, box_dots=True), BoxList()
        for target, key in ((bx, "rows"), (bx.n, "rows"), (bx, "n.more")):
            assign(target, key, rows)
            assert target[key] is rows
        rows.append({"a": {"b": 1}})
        assert bx["n.rows[0].a.b"] == 1
        # It stays the same list when the Box is updated with itself
        bx.update(bx)
        bx |= bx
        bx.merge_update(rows=bx.rows)
        bx.rows += [2]
        assert bx.rows is rows and len(rows) == 2


@pytest.mark.parametrize("options", [{}, {"box_dots": True}, {"frozen_box": True}, {"box_class": ConfigBox}])
def test_a_copied_list_keeps_its_class_and_attributes(options):
    rows = Rows([{"a": 1}], title="first")
    for bx in (Box(rows=rows, **options), Box({"rows": rows}, **options).copy(), Box(**options) | {"rows": rows}):
        assert type(bx.rows) is Rows and bx.rows is not rows
        assert bx.rows.title == "first" and bx.rows == rows
        assert type(bx.rows[0]) is options.get("box_class", Box)
    # And in a write through a path, which operators make to a copy
    bx = Box(rows=rows, box_dots=True)
    out = bx | {"rows[0].a": 2}
    assert type(out.rows) is Rows and out.rows.title == "first"
    assert (out.rows[0].a, bx.rows[0].a) == (2, 1)


def test_intact_lists_are_shared_by_copies():
    rows = BoxList([1])
    bx = Box(rows=rows, box_intact_types=(BoxList,))
    for out in (bx, bx.copy(), bx[:], bx | {}, bx - {}, Box(bx, box_intact_types=(BoxList,))):
        assert out.rows is rows


def test_a_list_that_contains_itself_is_copied():
    rows = BoxList([1])
    rows.append(rows)
    bx = Box(rows=rows)
    assert bx.rows is not rows and bx.rows[1] is bx.rows


@needs_recursion_error
def test_a_box_added_to_its_own_list_shares_that_list():
    bx = Box(rows=[])
    bx.rows.append(bx)
    assert bx.rows[0] is not bx and bx.rows[0].rows is bx.rows and len(bx.rows) == 1
    with pytest.raises(RecursionError):
        bx.to_dict()


@pytest.mark.parametrize(
    "options", [{"box_dots": True}, {"default_box": True}, {"camel_killer_box": True}, {"default_box_attr": 5}]
)
def test_a_list_without_options_gets_those_of_the_box(options: dict[str, Any]):
    options = {"box_dots": True, **options}
    plain, rows = Box(**options), Box(**options)
    plain.l, given = [{"aB": {"b": 1}}], BoxList([{"aB": {"b": 1}}])
    rows.l = given
    assert rows.l is not given and rows == plain
    for bx in (rows, Box(l=given, **options), Box(**options) | {"l": given}):
        assert bx["l[0].aB.b"] == 1
        assert bx.l.box_options == plain.l.box_options
        assert bx.l[0].aB._box_config["default_box"] is options.get("default_box", False)
    assert set(given.box_options) == {"box_class"}


def test_which_lists_are_shared():
    class Sub(Box):
        pass

    def shared(rows, bx):
        bx.rows = rows
        return bx.rows is rows

    # Nothing to convert
    assert shared(BoxList(), DDBox()) and shared(BoxList(), Sub()) and shared(BoxList([1]), Box())
    assert shared(BoxList([1], default_box=False), Box()) and shared(BoxList([1], box_dots=True), Box(box_dots=True))
    assert shared(BoxList([1], default_box=True), Box(default_box=True, default_box_attr=Box))
    # Other options, or made for another Box that uses it
    assert not shared(BoxList([1]), DDBox()) and not shared(BoxList([1]), Sub())
    assert not shared(BoxList(box_dots=False), DDBox()) and not shared(Box(rows=[]).rows, DDBox())
    assert not shared(BoxList([1], default_box=True), Box(default_box=True, default_box_attr=5))
    # An empty list only needs options that don't contradict
    assert shared(BoxList(box_dots=True), DDBox()) and shared(BoxList(default_box=True), DDBox(frozen_box=False))


def test_a_list_in_a_default_is_not_shared_between_keys():
    default = {"l": BoxList([1])}
    bx = DDBox(default_box_attr=default, default_box_create_on_get=True)
    bx.x.l.append(2)
    assert bx.y.l == default["l"] == [1]


# ---- nothing in a Box that isn't frozen is frozen ----


def unfrozen_list(frozen):
    rows = BoxList()
    rows.append(frozen.l)
    return rows[0]


def assigned(frozen):
    bx = Box()
    bx.l = frozen.l
    return bx.l


@pytest.mark.parametrize("modify", [False, True])
@pytest.mark.parametrize(
    "unfreeze",
    [
        lambda frozen: Box(frozen).l,
        lambda frozen: Box(n=frozen).n.l,
        lambda frozen: BoxList([frozen])[0].l,
        lambda frozen: (Box() | frozen).l,
        lambda frozen: (Box() + frozen).l,
        lambda frozen: Box(frozen, frozen_box=False, modify_tuples_box=True).l,
        unfrozen_list,
        assigned,
    ],
)
def test_lists_of_a_frozen_box_are_unfrozen(unfreeze, modify):
    data = {"l": [{"x": 1, "n": {"y": 1}}, [{"z": [1]}], {1}]}
    frozen = Box(data, frozen_box=True, modify_tuples_box=modify)
    frozen.l._comment_store()[0] = {"eol": "first"}  # as from_yaml does
    rows = unfreeze(frozen)
    assert isinstance(rows, tuple) and rows == frozen.l
    assert rows.get_comment(0) == {"eol": "first"}
    rows[0].x = rows[0].n.y = 2
    rows[1][0].z = 3
    assert rows == ({"x": 2, "n": {"y": 2}}, ({"z": 3},), {1})
    assert frozen == Box(data, frozen_box=True) and hash(frozen) == hash(Box(data, frozen_box=True))


def test_copies_do_not_share_the_boxes_in_tuples():
    """Also when modify_tuples_box, which made them Boxes, is off in the copy"""
    bx = Box(t=({"a": 1}, [1]), modify_tuples_box=True)
    for out in (bx.copy(), Box(bx), Box() | bx):
        out.t[0].a = 2
        out.t[1].append(2)
    assert bx == {"t": ({"a": 1}, [1])}
    before = bx.t
    bx.update(bx)
    bx.copied = Box(bx)
    bx.copied.t = bx.copied.t
    assert Box(bx).copied.t == before


def test_which_tuples_are_shared():
    frozen = Box(l=[{"a": {"b": 1}}], t=({"a": 1},), frozen_box=True)
    # Nothing can change in them
    for out in (frozen.copy(), frozen[:], frozen - {}, Box(frozen, frozen_box=True)):
        assert out.l is frozen.l and out == frozen
    # Other options, as with a BoxList
    assert Box(frozen, frozen_box=True, box_dots=True)["l[0].a.b"] == 1
    # A tuple that Box didn't make is left alone without modify_tuples_box
    assert Box(frozen).t is frozen.t
    bx = Box(frozen)
    rows = bx.l
    bx.l = bx.l
    assert bx.l is rows


def test_a_list_in_a_modified_tuple_keeps_its_class():
    bx = Box(t=(Rows([{"a": 1}], title="first"),), modify_tuples_box=True)
    assert type(bx.t[0]) is Rows and bx.t[0].title == "first"


# ---- modify_tuples_box keeps namedtuples ----


@pytest.mark.parametrize("frozen", [False, True])
def test_modify_tuples_keeps_namedtuples(frozen):
    options: dict[str, Any] = {"modify_tuples_box": True, "frozen_box": frozen, "box_dots": True}
    point = Point({"a": 1}, [({"b": 1},)])
    data = {"p": point, "l": [point], "t": (point,), "n": Point(point, {1})}
    bx = Box(data, **options)
    later = Box(**options) | {"p": point}
    for converted in (bx.p, bx.l[0], bx.t[0], bx.n.x, BoxList([point], **options)[0], later.p):
        assert type(converted) is Point and type(converted.x) is Box
        assert converted.x.a == converted.y[0][0].b == 1
        assert type(converted.y) is not list
        if frozen:
            with pytest.raises(BoxError, match="frozen"):
                converted.x.a = 2
            assert isinstance(hash(converted), int)
        else:
            converted.x.a = 2
            assert converted.x.a == 2
    assert point == Point({"a": 1}, [({"b": 1},)])
    assert type(bx.to_dict()["p"]) is Point and type(bx.to_dict()["p"].x) is dict
    assert type(BoxList([point], **options).to_list()[0].x) is dict
    assert type(bx.n.y) is (frozenset if frozen else set)
    assert bx.copy() == bx and pickle.loads(pickle.dumps(bx)) == bx == copy.deepcopy(bx)
    assert "p" in bx.keys(dotted=True)
    with pytest.raises(BoxKeyError):
        bx["p[0]"]


def test_namedtuples_without_anything_to_convert():
    point, dicts = Point(1, (2, "x")), Point({"a": 1}, 2)
    bx = Box(p=point, l=[point], modify_tuples_box=True)
    assert bx.p.x == bx.l[0].x == 1 and type(bx.p) is Point
    assert Box(p=Point(1, 2), modify_tuples_box=True).p == Point(1, 2)
    simple = Point(1, 2)
    assert Box(p=simple, modify_tuples_box=True).p is simple
    assert BoxList([simple], modify_tuples_box=True)[0] is simple
    # Left alone without the option, or as an intact type
    assert Box(p=dicts).p is dicts and BoxList([dicts])[0] is dicts
    options: dict[str, Any] = {"modify_tuples_box": True, "box_intact_types": (Point,)}
    assert Box(p=dicts, **options).p is dicts and BoxList([dicts], **options)[0] is dicts


@pytest.mark.parametrize("frozen", [False, True])
def test_copies_do_not_share_the_boxes_in_namedtuples(frozen):
    source = Box(p=Point({"a": 1}, 2), t=(Point({"a": 1}, 2),), modify_tuples_box=True)
    source.l = BoxList([Point({"a": 1}, 2), (Point({"a": 1}, 2),)], modify_tuples_box=True)
    bx = Box(source, frozen_box=frozen, modify_tuples_box=True)
    for out in (Box(bx), Box() | bx, Box() + bx, Box(n=bx).n):
        for point in (out.p, out.t[0], out.l[0], out.l[1][0]):
            point.x.a = 2
    assert bx.p.x.a == bx.t[0].x.a == bx.l[0].x.a == bx.l[1][0].x.a == 1


class Row(tuple):
    """No namedtuple, and no plain tuple"""


def test_other_tuple_subclasses_stay_as_they_were():
    row = Row([{"a": 1}])
    assert Box(r=row).r is row and BoxList([row], modify_tuples_box=True)[0] is row
    assert Box(r=row, modify_tuples_box=True).r[0].a == 1


# ---- the lists of a frozen Box read like a BoxList ----


def test_numpy_style_index_in_a_frozen_box():
    data = {"l": [[1, 2], [[3], {"x": 4}]]}
    options: dict[str, Any] = {"box_dots": True}
    modified = Box(l=BoxList([([1, 2],)], modify_tuples_box=True), t=([1, 2],), modify_tuples_box=True)
    assert modified.t[0, 1] == modified.l[0, 0, 1] == 2
    for bx in (Box(data, **options), Box(data, frozen_box=True, **options)):
        assert bx.l[0, 1] == 2 and bx.l[1, 0, 0] == 3 and bx.l[1, 1].x == 4
        assert bx.l[()] is bx.l and bx.l[0, slice(1, None)][0] == 2
        with pytest.raises(BoxTypeError, match="numpy-style indexing on int"):
            bx.l[0, 1, 0]
        with pytest.raises(IndexError):
            bx.l[0, 5]


@pytest.mark.parametrize("key", [slice(None), slice(1, None), slice(None, None, -1), slice(-2, 9, 2), slice(2, 1)])
def test_slices_in_a_frozen_box(key):
    bx = Box.from_yaml("# top\nl:\n- 1 # one\n- 2\n- {x: 3} # three\n", box_dots=True)
    bx.l.set_comment(None, "start")
    frozen, expected = Box({"l": list(bx.l)}, frozen_box=True, box_dots=True), bx.l[key]
    bx.l._comment_copy_to(frozen.l)
    result = frozen.l[key]
    assert isinstance(result, tuple) and list(result) == expected
    for index in range(len(result)):
        assert result.get_comment(index) == expected.get_comment(index)
    assert result.get_comment(None) == {"start": "start"}
    assert [index for index, item in enumerate(result) if isinstance(item, Box) and result[f"[{index}].x"] == 3] == [
        index for index, item in enumerate(expected) if isinstance(item, Box)
    ]
    assert hash(result) == hash(tuple(result)) and result == frozen.l[key]


def test_a_plain_slice_of_a_frozen_list():
    frozen = Box(l=[1, 2], frozen_box=True)
    assert frozen.l[1:] == (2,) and frozen.l[1:].__dict__ == {}
    with pytest.raises(TypeError):
        frozen.l["a"]


def test_frozen_lists_and_box_lists_are_not_equal():
    """As documented: a list becomes a tuple, a BoxList stays a BoxList"""
    one, two = Box(l=[1], frozen_box=True), Box(Box(l=[1]), frozen_box=True)
    assert type(two.l) is BoxList and one.l == (1,)
    assert one != two


def test_copies_leave_intact_namedtuples_alone():
    """modify_tuples_box did not convert them, so there is nothing to copy"""
    point, row = Point({"a": 1}, 2), ({"a": 1},)
    options: dict[str, Any] = {"modify_tuples_box": True, "box_intact_types": (tuple,)}
    bx = Box(p=point, l=[point, row], **options)
    for out in (Box(bx), Box() | bx, Box(l=bx.l, p=point)):
        assert out.p is out.l[0] is point and out.l[1] is row


def test_copies_keep_the_namespace_turned_off():
    bx = Box({"a": {"b": {}}}, box_namespace=False)
    results: list[Any] = [bx.copy(), copy.deepcopy(bx), bx | {}, bx + {}, bx - {}, {} | bx, bx[:]]
    for result in results:
        assert result.a.b._box_config["box_namespace"] is False
    assert Box({"a": {"b": {}}}).a.copy().b._box_config["box_namespace"] == ("b",)


def test_config_box_keeps_what_is_changed_in_place_in_any_case():
    bx = ConfigBox({"tags": "a,b", "nested": {"x": 1}, "rows": [1]}, box_recast={"tags": split})
    tags, nested, rows = bx.tags, bx.nested, bx.rows
    bx.TAGS += ["c"]
    bx["NESTED"] |= {"y": 2}
    bx.Nested += {"z": 3}
    bx.update({"ROWS": bx.rows})
    bx.merge_update(Rows=bx.rows)
    assert bx.tags is tags and bx.nested is nested and bx.rows is rows
    assert list(bx.items()) == [("TAGS", ["a", "b", "c"]), ("Nested", {"x": 1, "y": 2, "z": 3}), ("Rows", [1])]
    # Another value replaces it, and a rejected one doesn't rename the key
    bx["NESTED"] = Box(nested)
    assert bx.nested is not nested
    with pytest.raises(BoxError):
        bx["tags"] = 5
    assert "TAGS" in dict(bx)


@pytest.mark.parametrize("kind", [set, deque, list])
def test_recast_value_of_another_type_changed_in_place(kind):
    options: dict[str, Any] = {"box_recast": {"tags": lambda value: kind(split(value))}, "box_intact_types": (kind,)}
    bx = Box(tags="a,b", **options)
    tags = bx.tags
    if kind is set:
        bx.tags |= {"c"}
    else:
        bx.tags += ["c"]
    assert bx.tags is tags and sorted(tags) == ["a", "b", "c"]
    bx.tags = "d"
    assert bx.tags == kind("d")


def test_modify_tuples_keeps_other_tuple_types_without_boxes():
    now = time.gmtime(0)
    for frozen in (False, True):
        bx = Box(t=now, l=[now], n=(now,), modify_tuples_box=True, frozen_box=frozen)
        assert bx.t is bx.l[0] is bx.n[0] is now
        assert bx.to_dict()["t"].tm_year == 1970


def test_tuple_subclasses_without_dicts_stay_what_they_are():
    moment = time.gmtime(0)
    bx = Box(a=moment, b=(moment, {"c": 1}), modify_tuples_box=True)
    assert bx.a is bx.b[0] is moment
    assert bx.b[1].c == 1

    class Pair(tuple):
        pass

    assert Box(a=Pair([{"b": 1}]), modify_tuples_box=True).a[0].b == 1
