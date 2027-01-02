#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""BoxList against plain lists: copies, pickles, operators, intact types and tuples."""

import copy
import operator
import pickle
from collections import UserDict, UserList, namedtuple
from typing import Any

import pytest

from box import Box, BoxError, BoxList, DDBox
from box.box import BOX_OPTION_DEFAULTS  # ty: ignore[missing-module-member]
from box.exceptions import BoxKeyError, BoxTypeError


def _pickled(value, protocol=pickle.HIGHEST_PROTOCOL):
    return pickle.loads(pickle.dumps(value, protocol))


Point = namedtuple("Point", "x y")

DUPLICATORS = [pytest.param(_pickled, id="pickle"), pytest.param(copy.deepcopy, id="deepcopy")]


class TaggedBox(Box):
    _box_internal_attrs = ("tag",)


class NamedList(BoxList):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.source = None


class Node:
    def __init__(self, item):
        self.item = item


@pytest.mark.parametrize("duplicate", DUPLICATORS)
def test_duplicates_of_a_frozen_list_stay_frozen(duplicate):
    rows = BoxList([{"a": [1]}, [2]], frozen_box=True)
    copied = duplicate(rows)
    assert copied == rows and hash(copied) == hash(rows)
    with pytest.raises(BoxError, match="frozen"):
        copied[0].a = 2
    with pytest.raises(BoxError, match="frozen"):
        copied[1].append(2)


@pytest.mark.parametrize("duplicate", DUPLICATORS)
def test_duplicates_keep_references_to_items(duplicate):
    rows = BoxList([{"a": 1}, [2]])
    copied, first, second = duplicate((rows, rows[0], rows[1]))
    assert copied[0] is first and copied[1] is second
    assert first is not rows[0]

    rows[0].node = Node(rows[0])
    copied = duplicate(rows)
    assert copied[0].node.item is copied[0]


@pytest.mark.parametrize("duplicate", DUPLICATORS)
def test_duplicates_keep_internal_attributes_of_items(duplicate):
    rows = BoxList([{"a": 1}], box_class=TaggedBox)
    rows[0].tag = "first"
    assert duplicate(rows)[0].tag == "first"


@pytest.mark.parametrize("duplicate", DUPLICATORS)
def test_duplicates_of_a_list_holding_itself(duplicate):
    rows = BoxList([1])
    rows.append(rows)
    copied = duplicate(rows)
    assert copied[1] is copied and copied is not rows


def test_deepcopy_uses_an_empty_memo():
    shared = Node(None)
    copied, other = copy.deepcopy((BoxList([shared]), shared))
    assert copied[0] is other
    memo = {}
    assert BoxList([shared]).__deepcopy__(memo)[0] is memo[id(shared)]


@pytest.mark.parametrize(
    "duplicate",
    [*(pytest.param(lambda v, p=p: _pickled(v, p), id=f"pickle_p{p}") for p in range(pickle.HIGHEST_PROTOCOL + 1))]
    + [pytest.param(copy.copy, id="copy.copy"), pytest.param(lambda v: v.copy(), id="copy")]
    + [pytest.param(copy.deepcopy, id="deepcopy")],
)
def test_duplicates_keep_attributes_of_a_subclass(duplicate):
    rows = NamedList([{"a": 1}], box_dots=True)
    rows.source = ["a.yml"]
    rows.set_comment(0, "first")
    copied = duplicate(rows)
    assert type(copied) is NamedList and copied == rows
    assert copied.source == ["a.yml"]
    assert copied["[0].a"] == 1
    assert copied.get_comment(0) == {"eol": "first"}
    copied.append(2)
    assert len(rows) == 1


def test_deepcopy_copies_attributes_deeply():
    rows = NamedList([1])
    rows.source = ["a.yml"]
    assert copy.deepcopy(rows).source is not rows.source


@pytest.mark.parametrize("types", [[dict], {dict}, (dict,), dict, iter([dict])], ids=lambda t: type(t).__name__)
def test_intact_types_can_be_any_iterable(types):
    value = {"a": 1}
    rows = BoxList([value, [value]], box_intact_types=types)
    assert rows[0] is value and rows[1][0] is value
    rows.append(value)
    assert rows[2] is value


@pytest.mark.parametrize("frozen", [False, True])
@pytest.mark.parametrize("through_box", [False, True])
def test_intact_items_are_not_frozen_or_unfrozen(frozen, through_box):
    options: dict[str, Any] = {"frozen_box": not frozen, "box_intact_types": (Box, BoxList)}
    holder = Box({"rows": BoxList(**options)}, **options).rows if through_box else BoxList(**options)
    item, items = Box({"a": 1}, frozen_box=frozen), BoxList([1], frozen_box=frozen)
    result: Any = holder + [item, items]
    assert result[0] is item and result[1] is items
    if frozen:
        with pytest.raises(BoxError, match="frozen"):
            item.a = 2
        with pytest.raises(BoxError, match="frozen"):
            items.append(2)
        assert hash(item) == hash(Box({"a": 1}, frozen_box=True))
    else:
        item.a = 2
        items.append(2)
        assert result.to_list() == [{"a": 2}, [1, 2]]


@pytest.mark.parametrize("frozen", [False, True])
def test_modify_tuples_reaches_tuples_in_lists(frozen):
    options: dict[str, Any] = {"modify_tuples_box": True, "box_dots": True, "frozen_box": frozen}
    bx = Box({"rows": [({"a": 1}, ({"b": 2},))]}, **options)
    rows = BoxList([({"a": 1}, ({"b": 2},))], **options)
    assert bx.rows[0][0].a == rows[0][0].a == 1
    assert bx["rows[0][1][0].b"] == rows["[0][1][0].b"] == 2
    if frozen:
        assert hash(bx) and hash(rows)
    else:
        bx.rows.append(({"c": 3},))
        assert bx.rows[1][0].c == 3
    assert type(rows.to_list()[0][0]) is dict


def test_lists_in_modified_tuples_stay_lists():
    bx = Box({"t": ([1, {"a": 2}],)}, modify_tuples_box=True)
    assert type(bx.t[0]) is BoxList
    bx.t[0].append({"b": 3})
    assert bx.t[0][2].b == 3
    assert bx.to_dict() == {"t": ([1, {"a": 2}, {"b": 3}],)}
    frozen = Box({"t": ([1, {"a": 2}],)}, modify_tuples_box=True, frozen_box=True)
    assert isinstance(frozen.t[0], tuple) and hash(frozen)


def test_to_list_converts_boxes_in_tuples():
    pair = namedtuple("pair", "key value")
    source = Box(a={"x": 1}, b=[2])
    rows = BoxList([*source.items(), pair("c", Box(y=(Box(z=3),)))])
    plain = rows.to_list()
    assert plain == [("a", {"x": 1}), ("b", [2]), ("c", {"y": ({"z": 3},)})]
    assert type(plain[0][1]) is dict and type(plain[1][1]) is list
    assert BoxList.from_yaml(rows.to_yaml()).to_list() == [["a", {"x": 1}], ["b", [2]], ["c", {"y": [{"z": 3}]}]]
    frozen = Box({"l": [{"a": 1}], "n": [1]}, frozen_box=True)
    plain = BoxList([frozen.l, frozen.n]).to_list()
    assert type(plain[0][0]) is dict and type(plain[1]) is tuple


@pytest.mark.parametrize("make", [dict, UserDict], ids=["dict", "UserDict"])
def test_default_dotted_assignment_keeps_an_intact_mapping(make):
    value = make(a=1)
    rows = BoxList([value], box_dots=True, default_box=True, box_intact_types=(dict,))
    rows["[0].b"] = 2
    assert rows[0] is value
    assert dict(value) == {"a": 1, "b": 2}


def test_default_dotted_assignment_keeps_an_intact_list():
    value = [1, 2, 3]
    rows = BoxList([value], box_dots=True, default_box=True, box_intact_types=(list,))
    with pytest.raises(TypeError, match="list indices"):
        rows["[0][0]"] = 9
    assert rows[0] is value and value == [1, 2, 3]


class Reflected:
    def __radd__(self, other):
        return ("radd", list(other))

    def __rmul__(self, other):
        return ("rmul", list(other))


class Declines:
    def __radd__(self, other):
        return NotImplemented


def test_operators_ask_the_other_operand_like_list():
    assert BoxList([1]) + UserList([2]) == [1] + UserList([2]) == UserList([1, 2])
    assert BoxList([1]) + Reflected() == [1] + Reflected()
    assert BoxList([1]) * Reflected() == [1] * Reflected()


@pytest.mark.parametrize("other", [5, None, "x", (1,), Declines(), Box(a=1)], ids=lambda o: type(o).__name__)
def test_operators_still_raise_box_type_error(other):
    with pytest.raises(BoxTypeError, match="BoxList can only be added to another list"):
        BoxList([1]) + other
    if other != 5:
        with pytest.raises(BoxTypeError, match="BoxList can only be multiplied by an integer"):
            BoxList([1]) * other


@pytest.mark.parametrize("frozen", [False, True])
def test_intact_boxes_keep_their_options_in_lists(frozen):
    """A list leaves them alone, as a Box does with a direct value"""
    mine, rows = Box({"a": {"b": 1}}, box_dots=True), BoxList([{"a": 1}])
    options: dict[str, Any] = {"default_box": True, "box_intact_types": (Box, BoxList), "frozen_box": frozen}
    before = dict(mine._box_config), dict(rows.box_options)
    bx = Box(value=mine, l=[mine, [mine], rows], **options)
    made = BoxList([mine, rows], box_dots_exclude="a", **options)
    if not frozen:
        bx.l.append(mine)
        bx.l += [rows]
        bx.l[1:1] = [mine]
    for copied in (bx, bx.copy(), bx | {}, Box(bx, **options)):
        assert copied.l[0] is mine and rows in copied.l
    assert made.copy()[0] is mine and (made + [mine])[2] is mine and (made * 2)[2] is mine
    assert (mine._box_config, rows.box_options) == before
    assert mine["a.b"] == 1
    with pytest.raises(BoxKeyError):
        mine.typo


@pytest.mark.parametrize("options", [{}, {"modify_tuples_box": True, "default_box": True}])
def test_only_slices_share_items(options):
    data = [{"n": 0}, [{"n": 0}], ({"n": 0},), None]
    rows = BoxList(data, **options)
    assert all(new is old for new, old in zip(rows[:], rows))
    repeated = BoxList(data, **options)
    first = list(repeated)
    repeated *= 3
    assert repeated == rows * 3 == 3 * rows and len(repeated) == 12
    assert all(new is old for new, old in zip(repeated, first))
    for result in (rows.copy(), rows + [], rows * 1, rows * 2, repeated):
        start = len(result) - 4
        result[start].n = result[start + 1][0].n = 5
        if options:
            result[start + 2][0].n = 5
        assert rows == data and (result[:start] == data * (start // 4))


def test_repeating_keeps_intact_items_and_itself():
    mine = Box(a=1)
    rows = BoxList([mine, 1], box_intact_types=(Box,))
    rows.append(rows)
    rows *= 2
    assert rows[3] is mine and rows[5] is rows
    assert len(rows) == 6


class Rows(BoxList):
    pass


@pytest.mark.parametrize("frozen", [False, True])
def test_operators_keep_the_class(frozen):
    rows = Rows([[1]], frozen_box=frozen, box_dots=True)
    for result in (rows.copy(), rows[:], rows + [[2]], rows + BoxList([[2]]), rows * 2, 2 * rows):
        assert type(result) is Rows and type(result[-1]) is Rows
        assert result.box_options == rows.box_options
    assert type(BoxList([1]) + rows) is BoxList


class NameFirst(BoxList):
    """Takes the items as its name"""

    def __init__(self, name, items=(), **options):
        super().__init__(items, **options)
        self.name = name


class NameNeeded(BoxList):
    """Can't be made from items and options alone"""

    def __init__(self, items, name):
        super().__init__(items, box_dots=True)
        self.name = name


class WithTotal(BoxList):
    def __init__(self, items=(), **options):
        super().__init__(items, **options)
        self.total = len(self)


@pytest.mark.parametrize("rows", [NameFirst("x", [1, {"a": 1}], box_dots=True), NameNeeded([1, {"a": 1}], "x")])
def test_results_of_a_class_with_another_init(rows):
    rows.set_comment(0, "one")
    for result in (rows + [3], rows + BoxList([3]), rows * 2, 2 * rows, rows.copy()):
        assert type(result) is type(rows) and result.name == "x" and result.box_options == rows.box_options
        assert result.get_comment(0) == {"eol": "one"}
    assert rows + [3] == [1, {"a": 1}, 3] and rows * 2 == [1, {"a": 1}] * 2 and rows.copy() == rows and rows * 0 == []
    assert (rows + [{"b": 2}])[2].b == 2 and rows.copy()[1] is not rows[1]


class EndsWithTotal(BoxList):
    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.append("total")


class NewNeedsName(BoxList):
    def __new__(cls, name, *args, **options):
        return super().__new__(cls, *args, **options)

    def __init__(self, name, *args, **options):
        super().__init__(*args, **options)
        self.name = name


@pytest.mark.parametrize(
    "rows",
    [
        NameFirst("x", [1, {"a": 1}]),
        NameNeeded([1, {"a": 1}], "x"),
        EndsWithTotal([1, {"a": 1}]),
        NewNeedsName("x", [1, {"a": 1}]),
    ],
)
def test_slices_and_copies_do_not_call_another_init(rows):
    for result in (rows[:], copy.deepcopy(rows), rows.copy(), rows + [], rows * 1, Box(r=rows).r, DDBox(r=rows).r):
        assert type(result) is type(rows) and result == rows and vars(result).get("name") == vars(rows).get("name")
    assert rows[:1] == [1] and rows[:0] == [] and rows[1:][0] is rows[1]


def test_an_attribute_made_by_init_is_taken_over():
    rows = WithTotal([1, 2])
    assert (rows + [3]).total == (rows * 2).total == rows[:1].total == rows.copy().total == 2


def test_adding_a_box_list_to_a_plain_list():
    """It stays the same plain list. With an __radd__ in BoxList, += would give the name a new BoxList instead"""
    plain = same = [1]
    plain += Rows([2])
    assert plain is same and type(plain) is list and plain == [1, 2]
    assert type([0] + Rows([1])) is list


def test_options_of_old_pickles_are_dropped():
    bx, rows = Box(a={"b": [1]}), BoxList([{"a": 1}])
    for old in (bx, bx.a):
        old._box_config["box_it_up"] = True
        del old._box_config["box_namespace"]
    rows.box_options["box_it_up"] = False
    for old in (_pickled(bx), _pickled(bx).copy(), _pickled(Box(a={"b": rows})).a):
        assert "box_it_up" not in str(old) and "box_it_up" not in old._box_config
        old.new = [{"c": 1}]
        assert old.new == [{"c": 1}]
    assert _pickled(rows).copy() == rows


def test_unknown_options():
    for make in (BoxList, Rows, BoxList([1]).__init__):
        with pytest.raises(BoxTypeError, match="Unknown BoxList options: box_dot, frozen_bx"):
            make([{"a": 1}], frozen_bx=True, box_dots=True, box_dot=True)
    assert BoxList([{"a": 1}], **{name: default for name, default in BOX_OPTION_DEFAULTS.items() if default}) == [
        {"a": 1}
    ]


@pytest.mark.parametrize("key", [0, -2, "[0]"])
def test_in_place_operators_keep_the_item_of_a_list(key):
    rows = BoxList([{"a": 1}, [1]], box_dots=True)
    row, numbers = rows
    rows[key] |= {"b": 2}
    rows[key] += {"c": 3}
    rows[key] -= {"a": 1}
    rows[1] += [2]
    rows[1] *= 2
    row.d = 4
    numbers.append(3)
    assert rows == [{"b": 2, "c": 3, "d": 4}, [1, 2, 1, 2, 3]]
    assert rows[0] is row and rows[1] is numbers


def test_other_assignments_to_a_list_still_copy():
    rows = BoxList([{"a": 1}, {"a": 2}])
    first = rows[0]
    rows[1] = first
    assert rows[1] == first and rows[1] is not first and rows[0] is first
    for index in (2, -3):
        with pytest.raises(IndexError):
            rows[index] = first
    with pytest.raises(TypeError):
        rows["a"] = first
    frozen = BoxList([{"a": 1}], frozen_box=True)
    with pytest.raises(BoxError):
        frozen[0] = frozen[0]


@pytest.mark.parametrize("frozen", [False, True])
def test_lists_do_not_share_the_boxes_in_namedtuples(frozen):
    source = BoxList([Point({"a": 1}, 2), [Point({"a": 1}, 2)]], modify_tuples_box=True, frozen_box=frozen)

    def assigned():
        rows = BoxList()
        rows[:] = source
        return rows

    def merged(how, existing):
        bx = Box(l=existing)
        bx.merge_update({"l": source}, box_merge_lists=how)
        return bx.l

    results = [
        BoxList() + source,
        operator.iadd(BoxList(), source),
        assigned(),
        merged("extend", []),
        merged("unique", []),
        merged("merge", []),
        merged("merge", [1, [2]]),
    ]
    for rows in results:
        rows[0].x.a = rows[1][0].x.a = 5
        assert type(rows[0]) is Point and rows == [Point({"a": 5}, 2), [Point({"a": 5}, 2)]]
    assert source == [Point({"a": 1}, 2), [Point({"a": 1}, 2)]]


def test_pickle_keeps_an_attribute_named_items():
    rows = BoxList([1, 2])
    rows.__dict__["items"] = "mine"
    for out in (pickle.loads(pickle.dumps(rows)), copy.copy(rows), copy.deepcopy(rows)):
        assert out == [1, 2] and out.__dict__["items"] == "mine" and out.__dict__.keys() == rows.__dict__.keys()


def test_augmented_assignment_of_a_list_path():
    b = Box(a={"rows": [{"x": 1}]}, box_dots=True)
    row = b.a.rows[0]
    b["a.rows[0]"] |= {"y": 2}
    assert b.a.rows[0] is row == {"x": 1, "y": 2}


def test_a_list_made_with_the_same_box_dots_exclude_is_shared():
    options: dict[str, Any] = {"box_dots": True, "box_dots_exclude": "v1"}
    bx, rows = Box(**options), BoxList(**options)
    bx.rows = rows
    rows.append({"v1.0": 1})
    assert bx.rows is rows and bx["rows[0].v1.0"] == 1
    bx.other = other = BoxList([1], box_dots=True, box_dots_exclude="v2")
    assert bx.other is not other


class FixedOptions(BoxList):
    """Takes no other options"""

    title: str | None = None

    def __init__(self, items=(), box_class=Box):
        super().__init__(items, box_class)


def test_lists_in_a_copied_list_keep_their_attributes():
    rows = FixedOptions([[1], {"n": [2]}])
    rows[0].title = "first"
    bx = Box(rows=rows)
    for copied in (bx.rows, bx.copy().rows, (bx | {}).rows, Box(bx, frozen_box=True).rows):
        assert type(copied[0]) is FixedOptions and copied[0] is not rows[0] and copied[0].title == "first"
        assert copied == rows
    plain = BoxList([[1]])
    plain[0].title = "first"
    for copied in (plain.copy(), plain + [], plain * 2):
        assert copied[0].title == "first" and copied[0] is not plain[0]
    copied[0].append({"x": 1})
    assert copied[0].box_options is not copied.box_options and plain == [[1]] == copied[1:]
