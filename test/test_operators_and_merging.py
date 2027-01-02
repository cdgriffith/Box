"""dict methods and operators: operands stay as they were, and equal operations give equal results."""

import copy
from collections import ChainMap, UserDict
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

import pytest

from box import Box, BoxError, BoxList, ConfigBox, DDBox, StrictBox
from box.exceptions import BoxTypeError


class IntactDict(dict):
    pass


class IntactList(list):
    pass


class IntactBox(Box):
    pass


class Sub(Box):
    _box_internal_attrs = ("source",)


class FrozenSub(Box):
    _box_defaults = {"frozen_box": True}


class ReflectedBox(Box):
    def __ror__(self, other):
        return super().__ror__(other)

    def __radd__(self, other):
        return super().__radd__(other)


def split(value):
    return value.split(",")


class TestOperandsStayAsTheyWere:
    @pytest.mark.parametrize("box_class", [Box, ConfigBox])
    @pytest.mark.parametrize("reflected", [False, True])
    @pytest.mark.parametrize("operator", ["|", "+"])
    def test_box_dots_path_through_a_list(self, operator, reflected, box_class):
        data = {"rows": [{"x": 1, "deep": [[{"y": 1}]]}, 5], "nested": {"rows": [1]}}
        original = box_class(data, box_dots=True)
        original.set_comment("rows[1]", "five")
        rows = original.rows
        incoming = {"rows[0].x": 2, "rows[0].deep[0][0].y": 2, "rows[1]": 6, "nested.rows[0]": 2}
        if reflected:
            # Only reached for a Box on the left when the class on the right overrides it. The paths are
            # literal keys in a Box without box_dots
            incoming = ReflectedBox(incoming)
        result = original | incoming if operator == "|" else original + incoming

        assert result == {"rows": [{"x": 2, "deep": [[{"y": 2}]]}, 6], "nested": {"rows": [2]}}
        assert type(result) is box_class and type(result.rows[0]) is box_class
        assert result.rows.get_comment(1) == {"eol": "five"}
        assert original == data
        assert original.rows is rows

    def test_frozen_operand(self):
        frozen = Box({"rows": [{"x": 1, "my-key": 1}, {"x": 1}]}, frozen_box=True, box_dots=True)
        before = hash(frozen)
        result = frozen + {"rows[0]": {"x": 2}}

        assert result.rows[0] == {"x": 2, "my-key": 1} and result.rows[0].my_key == 1
        assert frozen.to_dict() == {"rows": ({"x": 1, "my-key": 1}, {"x": 1})}
        assert hash(frozen) == before
        with pytest.raises(BoxError, match="frozen"):
            result.rows[0].x = 3

    def test_list_that_holds_itself(self):
        original = Box({"rows": [1]}, box_dots=True)
        original.rows.append(original.rows)
        result = original | {"rows[0]": 2}
        assert result.rows[0] == 2
        assert original.rows[0] == 1 and original.rows[1] is original.rows


class TestMergeUpdate:
    @pytest.mark.parametrize("box_class", [Box, ConfigBox])
    def test_box_recast_runs_once(self, box_class):
        bx = box_class({"old": {"rows": [{}]}}, box_recast={"tags": split})
        incoming = {"tags": "a,b"}
        bx.merge_update({"old": {"rows": [incoming, incoming], **incoming}}, box_merge_lists="merge")
        bx.merge_update({"new": {"n": incoming, "rows": [incoming]}, "old": {"n": incoming}})
        bx.merge_update({"new": {"rows": [{"tags": "c"}]}}, box_merge_lists="extend")
        bx.merge_update({"new": {"rows": [{"tags": "c"}, {"tags": "d"}]}}, box_merge_lists="unique")
        assert bx.setdefault("default", incoming) == {"tags": ["a", "b"]}

        boxed = {"tags": ["a", "b"]}
        assert bx == {
            "old": {"rows": [boxed, boxed], "n": boxed, **boxed},
            "new": {"n": boxed, "rows": [boxed, {"tags": ["c"]}, {"tags": ["d"]}]},
            "default": boxed,
        }

    def test_box_recast_gets_the_incoming_value(self):
        for value in ({}, []):
            bx = Box(box_recast={"kind": type})
            bx.merge_update(kind=value)
            assert bx.kind is type(value)
            assert Box(box_recast={"kind": type}).setdefault("kind", value) is type(value)

    @pytest.mark.parametrize("box_class", [Box, ConfigBox])
    def test_nested_box_dots_paths_use_the_existing_box(self, box_class):
        bx = box_class({"a": {"b": {"c": 1, "d": 1}}, "rows": [{"b": {"c": 1}}]}, box_dots=True)
        assert bx + {"a": {"b.c": 2}} == {"a": {"b": {"c": 2, "d": 1}}, "rows": [{"b": {"c": 1}}]}
        bx.merge_update({"a": {"b.c": 2}, "rows": [{"b.c": 2}]}, box_merge_lists="merge")
        assert bx == {"a": {"b": {"c": 2, "d": 1}}, "rows": [{"b": {"c": 2}}]}

    def test_order_stays_when_the_key_has_another_spelling(self):
        bx = ConfigBox({"a": {"x": 1}, "b": 1}, camel_killer_box=True)
        assert list(bx + {"A": {"y": 2}}) == ["a", "b"]
        assert bx + {"A": {"y": 2}} == {"a": {"x": 1, "y": 2}, "b": 1}

    def test_a_box_nested_in_itself(self):
        bx = Box({"n": {"n": {"q": 2, "z": 1}, "q": 1}})
        expected = bx + bx.n.copy()
        bx.merge_update(bx.n)
        assert bx == expected == {"n": {"n": {"q": 2, "z": 1}, "q": 2, "z": 1}, "q": 1}

    def test_nested_none_is_left_out_with_default_box(self):
        bx = Box({"a": {"x": 1}, "rows": [{"x": 1}]}, default_box=True)
        bx.merge_update({"a": {"x": None}, "rows": [{"x": None}]}, box_merge_lists="merge")
        assert bx == {"a": {"x": 1}, "rows": [{"x": 1}]}
        bx = Box({"a": {"x": 1}}, default_box=True, default_box_none_transform=False)
        bx.merge_update({"a": {"x": None}})
        assert bx == {"a": {"x": None}}

    def test_intact_items_replace_like_intact_values(self):
        bx = Box({"v": {"a": 1}, "rows": [{"a": 1}, [1]]}, box_intact_types=(IntactDict, IntactList))
        bx.merge_update({"v": IntactDict(b=1), "rows": [IntactDict(b=1), IntactList([2])]}, box_merge_lists="merge")
        assert type(bx.v) is type(bx.rows[0]) is IntactDict and type(bx.rows[1]) is IntactList
        assert bx == {"v": {"b": 1}, "rows": [{"b": 1}, [2]]}

    @pytest.mark.parametrize("merge, size", [("extend", 3), ("unique", 2), ("merge", 2)])
    def test_items_added_to_an_intact_list_are_converted(self, merge, size):
        bx = Box({"rows": IntactList([{"a": 1}])}, box_intact_types=(IntactList,))
        bx.merge_update({"rows": [{"a": 1}, {"b": 1}]}, box_merge_lists=merge)
        assert type(bx.rows) is IntactList and len(bx.rows) == size
        assert type(bx.rows[-1]) is Box

    def test_lists_are_not_shared_with_the_incoming_box(self):
        source = Box({"rows": [{"a": 1}]})
        bx = Box()
        bx.merge_update(source)
        bx.rows[0].a = 2
        bx.rows.append(1)
        assert source == {"rows": [{"a": 1}]}


class TestFrozen:
    def test_merge_update_is_refused_like_update(self):
        intact = IntactList([1])
        bx = Box({"rows": intact}, frozen_box=True, box_intact_types=(IntactList,))
        for source in ({"rows": [2]}, {}):
            with pytest.raises(BoxError, match="Box is frozen"):
                bx.update(source)
            with pytest.raises(BoxError, match="Box is frozen"):
                bx.merge_update(source, box_merge_lists="extend")
        with pytest.raises(BoxError, match="Box is frozen"):
            bx += {}
        assert intact == [1]

    def test_every_operator_stores_a_list_as_a_tuple(self):
        frozen = Box({"a": 1}, frozen_box=True)
        expected = Box({"a": 1, "rows": [{"x": 1}]}, frozen_box=True)
        incoming = {"rows": [{"x": 1}]}
        for result in (frozen | incoming, frozen + incoming, incoming | frozen, incoming + frozen):
            assert isinstance(result, Box)
            assert isinstance(result.rows, tuple)
            assert result == expected and hash(result) == hash(expected)

    def test_fromkeys_of_a_class_frozen_by_default(self):
        bx = FrozenSub.fromkeys(["a", "b"], {"x": 1})
        assert type(bx) is FrozenSub and bx == {"a": {"x": 1}, "b": {"x": 1}}
        with pytest.raises(BoxError, match="frozen"):
            bx.c = 1
        assert isinstance(hash(bx), int)
        assert Box.fromkeys("ab") == {"a": None, "b": None}


class TestSubtraction:
    @pytest.mark.parametrize(
        "options, other",
        [
            ({"default_box": True}, {"my key": None}),
            ({"box_recast": {"my key": int}}, {"my key": None}),
            ({"box_duplicates": "error"}, {"my key": 1, "my_key": 1}),
        ],
    )
    def test_only_the_keys_of_the_right_side_count(self, options, other):
        bx = Box({"my key": 1, "n": {"my key": 1, "z": 1}}, **options)
        assert bx - {**other, "n": other} == {"n": {"z": 1}}

    def test_keeps_comments_and_internal_attributes_like_the_other_operators(self):
        bx = Sub({"a": 1, "n": {"x": 1, "y": 1}, "gone": 1})
        bx.source = "file"
        for key in bx:
            bx.set_comment(key, key)
        bx.n.set_comment("x", "x")
        for result in (bx - {"gone": 1, "n": {"y": 1}}, bx | {}, bx + {}):
            assert result.get_comment("a") == {"eol": "a"} and result.get_comment("n") == {"eol": "n"}
            assert result.n.get_comment("x") == {"eol": "x"}
            assert result.source == "file"

    def test_wrong_type_is_a_type_error(self):
        with pytest.raises(BoxTypeError):
            Box() - 5  # ty: ignore[unsupported-operator]
        with pytest.raises(BoxTypeError):
            Box(a=1).pop("a", 1, 2)


def test_merging_a_default_box_keeps_its_none_values():
    source = Box({"a": {"b": 1}}, default_box=True)
    source.none = source.a.none = None
    merged = Box(a={"none": 1}, default_box=True)
    merged.merge_update(source)
    assert merged == {"a": {"b": 1, "none": None}, "none": None}


class TestRejectedValues:
    def test_alias_stays_with_its_key(self):
        bx = Box({"my-key": 1}, box_recast={"id": int})
        with pytest.raises(BoxError):
            bx["my key"] = {"id": "x"}
        with pytest.raises(TypeError):
            bx[["my-key"]] = 1
        assert bx.my_key == 1
        bx.my_key = 2
        assert bx == {"my-key": 2}

    def test_no_duplicate_of_a_key_that_was_never_stored(self):
        bx = Box(box_recast={"id": int}, box_duplicates="error")
        with pytest.raises(BoxError):
            bx["my key"] = {"id": "x"}
        bx["my_key"] = 1
        assert bx == {"my_key": 1}

    def test_no_empty_parents(self):
        bx = Box(default_box=True, box_dots=True, box_recast={"id": int})
        with pytest.raises(BoxError):
            bx.a.b = {"id": "x"}
        for key in ("a.id", "a.b.id", "a[0].id"):
            with pytest.raises(BoxError):
                bx[key] = "x"
            assert bx == {} and "a" not in bx._box_config["__safe_keys"]
        bx["a[1].id"] = "1"
        assert bx == {"a": [None, {"id": 1}]} and isinstance(bx.a, BoxList)


@pytest.mark.parametrize("box_class", [Box, ConfigBox])
def test_inplace_operators_keep_a_nested_box(box_class):
    bx = box_class({"n": {"x": 1}})
    nested = bx.n
    bx.n |= {"y": 1}
    bx["n"] += {"z": 1}
    bx.n = bx.n
    bx |= bx
    bx.update(bx)
    assert bx.n is nested
    nested.late = 1
    assert bx == {"n": {"x": 1, "y": 1, "z": 1, "late": 1}}
    other = box_class(n=nested)
    assert other.n is not nested


class TestMergeUpdateArguments:
    @pytest.mark.parametrize("box_class", [Box, ConfigBox])
    def test_a_mapping_and_keywords_together(self, box_class):
        bx = box_class(n={"x": 1}, l=[1])
        bx.merge_update({"n": {"y": 2}, "a": 1}, n={"z": 3}, a=2, l=[2], box_merge_lists="extend")
        assert bx == {"n": {"x": 1, "y": 2, "z": 3}, "l": [1, 2], "a": 2}
        bx.merge_update([("b", 1)], c=2)
        bx.merge_update(None, d=3)
        assert (bx.b, bx.c, bx.d) == (1, 2, 3)

    def test_two_mappings_are_rejected_before_anything_is_merged(self):
        bx = Box(a=1)
        with pytest.raises(BoxTypeError, match="expected at most 1 argument, got 2"):
            bx.merge_update({"b": 1}, {"c": 2}, d=3)
        assert bx == {"a": 1}


class OnlyMapping(Mapping):
    """A mapping without operators of its own"""

    def __init__(self, data):
        self.data = data

    def __getitem__(self, key):
        return self.data[key]

    def __iter__(self):
        return iter(self.data)

    def __len__(self):
        return len(self.data)


@pytest.mark.parametrize("mapping", [MappingProxyType, UserDict, ChainMap, OnlyMapping])
@pytest.mark.parametrize("options", [{}, {"frozen_box": True}, {"camel_killer_box": True}, {"box_dots": True}])
@pytest.mark.parametrize("box_class", [Box, ConfigBox])
class TestAnyMapping:
    DATA = {"n": {"y": 2}, "newKey": [{"a": 1}], "a": None}

    def test_gives_the_same_as_a_dict(self, mapping, options, box_class):
        bx = box_class({"n": {"x": 1, "y": 1}, "a": 1, "b": 2}, **options)
        for name in ("__or__", "__add__", "__sub__", "__ror__", "__radd__"):
            result = getattr(bx, name)(mapping(self.DATA))
            expected = getattr(bx, name)(self.DATA)
            assert result == expected and list(result) == list(expected) and type(result) is box_class
            assert result._box_config["frozen_box"] == bool(options.get("frozen_box"))

    def test_in_place(self, mapping, options, box_class):
        if options.get("frozen_box"):
            pytest.skip("can't be changed")
        for name in ("__ior__", "__iadd__", "__isub__"):
            bx, expected = (box_class({"n": {"x": 1}, "b": 2}, **options) for _ in range(2))
            assert getattr(bx, name)(mapping(self.DATA)) is bx
            getattr(expected, name)(self.DATA)
            assert bx == expected


def test_a_mapping_on_the_left_gives_a_box():
    assert OnlyMapping({"a": 1, "b": 1}) | Box(a=2) == Box(a=2, b=1)
    assert type(OnlyMapping({"a": 1}) + ConfigBox(b=2)) is ConfigBox
    assert MappingProxyType({"a": 1}) | Box(b=2) == {"a": 1, "b": 2}


@pytest.mark.parametrize("other", [[("b", 1)], "text", 5, None, {"a"}])
def test_other_types_are_still_rejected(other):
    bx = Box(a=1)
    for name in ("__or__", "__add__", "__sub__", "__ror__", "__radd__", "__ior__", "__iadd__", "__isub__"):
        with pytest.raises(BoxTypeError, match="two boxes or a box and a mapping"):
            getattr(bx, name)(other)
    with pytest.raises(TypeError):
        other - bx
    assert bx == {"a": 1}


def results(bx):
    return {
        "copy": bx.copy(),
        "| {}": bx | {},
        "+ {}": bx + {},
        "{} |": {} | bx,
        "{} +": {} + bx,
        "- {}": bx - {},
        "[:]": bx[:],
    }


class FromPath(Box):
    """A class with another __init__, whose nested Boxes have to be plain ones"""

    _box_internal_attrs = ("path",)

    def __init__(self, path, *args, **kwargs):
        super().__init__(*args, box_class=Box, **kwargs)
        self.path = path


class PassesBoxClass(Box):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, box_class=Box, **kwargs)


class NeedsHost(Box):
    def __init__(self, *args, **kwargs):
        kwargs["box_class"] = Box
        super().__init__(*args, **kwargs)
        if "host" not in self:
            raise ValueError("host is missing")


class WithDefaults(Box):
    _box_internal_attrs = ("source",)

    def __init__(self, *args, **kwargs):
        kwargs["box_class"] = Box
        super().__init__(*args, **kwargs)
        self.source = "here"
        self.setdefault("port", 80)


class TestResultClass:
    @pytest.mark.parametrize("frozen", [False, True])
    @pytest.mark.parametrize("box_class", [Box, Sub])
    @pytest.mark.parametrize("cls", [Box, Sub, ConfigBox, DDBox, StrictBox])
    def test_results_have_the_class_of_the_box(self, cls, box_class, frozen):
        bx = cls({"a": 1, "n": {"x": 1}}, box_class=box_class, frozen_box=frozen)
        for name, result in results(bx).items():
            assert type(result) is cls and result == bx, name
            assert type(result.n) is box_class, name
            assert result._box_config["box_class"] is box_class, name
            assert result._box_config["frozen_box"] is frozen, name

    def test_class_with_another_init(self):
        bx = FromPath("/etc", {"a": 1, "n": {"x": 1}})
        for result in ({"a": 2, "b": 1} | bx, {"b": 1} + bx):
            assert type(result) is FromPath and result == {"a": 1, "b": 1, "n": {"x": 1}}
            assert result.path == "/etc" and type(result.n) is Box
        for result in (bx - {"n": 1}, bx[:1]):
            assert type(result) is FromPath and result == {"a": 1} and result.path == "/etc"

    @pytest.mark.parametrize("cls", [PassesBoxClass, NeedsHost])
    def test_class_that_can_not_be_made_without_data(self, cls):
        bx = cls({"host": "a", "n": {"x": 1}})
        for result in ({"host": "b"} | bx, {"host": "b"} + bx, bx - {}, bx[:]):
            assert type(result) is cls and result == bx and type(result.n) is Box

    def test_init_that_sets_things_is_called(self):
        bx = WithDefaults(a=1, port=99)
        for name, result in results(bx).items():
            assert type(result) is WithDefaults and result.source == "here" and result == bx, name
        assert {"port": 1, "b": 1} | bx == {"port": 99, "a": 1, "b": 1}


class UpperBox(Box):
    def __setitem__(self, key, value):
        super().__setitem__(key.upper(), value)


class TestSubtractingABoxUsesTheRulesOfTheLeftSide:
    @pytest.mark.parametrize(
        "cls, options, left, right, expected",
        [
            (Box, {"camel_killer_box": True}, {"newKey": 1, "b": 2}, {"newKey": 1}, {"b": 2}),
            (Box, {"camel_killer_box": True}, {"aB": {"cD": 1, "eF": 2}}, {"aB": {"cD": 0}}, {"a_b": {"e_f": 2}}),
            (Box, {"box_dots": True}, {"a": {"x": 1, "y": 1}}, {"a.x": 1}, {"a": {"y": 1}}),
            (Box, {"box_dots": True}, {"a": {"x": 1, "y": 1, "z": 1}}, {"a": {"y": 1}, "a.x": 1}, {"a": {"z": 1}}),
            (ConfigBox, {}, {"Host": 1, "n": {"Host": 1, "b": 1}}, {"HOST": 1, "N": {"hosT": 1}}, {"n": {"b": 1}}),
            (ConfigBox, {"box_class": Box}, {"Host": 1, "b": 1}, {"HOST": 1}, {"b": 1}),
            (ConfigBox, {"camel_killer_box": True}, {"newKey": 1, "b": 1}, {"NEW_KEY": 1}, {"b": 1}),
            (UpperBox, {}, {"a": 1, "n": {"x": 1, "y": 1}}, {"a": 1, "n": {"x": 1}}, {"N": {"Y": 1}}),
            (Box, {"box_class": ConfigBox}, {"A": 1, "n": {"B": 1, "c": 1}}, {"a": 1, "n": {"b": 1}}, None),
        ],
    )
    def test_same_as_subtracting_the_dict(self, cls, options, left, right, expected):
        expected = {"A": 1, "n": {"c": 1}} if expected is None else expected
        for frozen in (False, True):
            bx = cls(left, **options, frozen_box=frozen)
            for other in (right, Box(right), Box(right, default_box=True), {k: box_or(v) for k, v in right.items()}):
                assert bx - other == expected and type(bx - other) is cls
                if cls is Box and not frozen:
                    assert (bx + other) - other == expected  # the keys + writes are those that - removes

    def test_keys_the_right_side_finds_by_its_own_rules_still_match(self):
        assert Box({"Host": 1, "n": {"A": 1, "b": 1}}) - ConfigBox({"HOST": 1, "N": {"a": 1}}) == {"n": {"b": 1}}
        assert Box({"newKey": 1, "b": 1}) - Box({"newKey": 1}, camel_killer_box=True) == {"b": 1}
        left = Box({"Host": 1, "N": {"A": 1, "b": {"x": 1, "y": 1}}}, box_dots=True)
        assert left - ConfigBox({"HOST": 1, "n": {"a": 1}, "N.b.x": 1}) == {"N": {"b": {"y": 1}}}
        assert left - ConfigBox({"HOST": 1, "n": {"a": 1, "B": {"X": 1}}}) == {"N": {"b": {"y": 1}}}

    def test_boxes_kept_by_intact_types_have_their_own_rules(self):
        inner = Box({"newKey": 1, "b": 1}, camel_killer_box=True)
        left = ConfigBox({"n": inner}, box_intact_types=(Box,))
        for right in ({"N": Box(newKey=1)}, Box(N=Box(newKey=1)), ConfigBox(N=Box(newKey=1))):
            assert left - right == {"n": {"b": 1}}
        same = ConfigBox({"n": ConfigBox(Key=1, b=1)}, box_intact_types=(Box,))
        assert same - Box({"n": Box(KEY=1)}, box_intact_types=(Box,)) == {"n": {"b": 1}}

    def test_values_of_the_right_side_are_not_looked_at(self):
        bx = Box({"newKey": "1", "b": "2"}, camel_killer_box=True, box_recast={"new_key": int}, default_box=True)
        assert bx - Box(newKey="text") == bx - Box(newKey=None) == {"b": "2"}

    def test_keys_set_by_an_init_are_neither_removed_nor_added(self):
        bx = WithDefaults(a=1, b=1, port=99)
        assert bx - {"a": 1} == {"b": 1, "port": 99} and list(bx - {"a": 1}) == ["b", "port"]
        assert bx - {"port": 1} == {"a": 1, "b": 1} and not hasattr(bx - {"port": 1}, "port")

    def test_deep_data_is_read_once(self):
        def nested(depth, key):
            data = {"leaf": 1}
            for _ in range(depth):
                data = {key: data, "k": 1}
            return data

        reads = []

        class Counting(ConfigBox):
            def __setitem__(self, key, value):
                reads.append(key)
                super().__setitem__(key, value)

        left = Counting(nested(40, "A"))
        right = Box(nested(40, "a"))
        reads.clear()
        assert left - right == {}
        assert len(reads) == 81


def box_or(value):
    return Box(value) if isinstance(value, dict) else value


class TestInPlaceSubtraction:
    def test_changes_the_box_and_the_boxes_in_it(self):
        a = b = Box(x=1, y=2, n={"a": 1, "b": 2}, gone={"a": 1}, empty={})
        nested, gone = a.n, a.gone
        a -= {"x": 1, "n": {"a": 0}, "gone": {"a": 1, "b": 1}, "empty": {}, "missing": 1}
        assert a is b and a == {"y": 2, "n": {"b": 2}}
        assert a.n is nested and gone == {"a": 1}
        a.n -= {"b": 1}
        assert a == {"y": 2, "n": {}} and a.n is nested
        a -= a
        assert a is b and a == {}

    @pytest.mark.parametrize("other", [{"a": 1}, {"n": {"x": 1}}, {"b": 1}, {}, Box(a=1)])
    def test_frozen_box_raises(self, other):
        bx = Box({"a": 1, "n": {"x": 1}}, frozen_box=True)
        with pytest.raises(BoxError, match="frozen"):
            bx -= other
        assert bx == {"a": 1, "n": {"x": 1}}

    def test_frozen_box_kept_by_intact_types_is_replaced(self):
        inner = Box({"x": 1, "y": 1, "d": {"z": 1, "w": 1}}, frozen_box=True)
        bx = Box({"first": inner, "second": inner, "last": 1}, box_intact_types=(Box,))
        bx -= {"first": {"x": 1, "d": {"z": 1}}, "second": {"missing": 1}, "last": 1}
        assert inner == {"x": 1, "y": 1, "d": {"z": 1, "w": 1}}
        assert bx == {"first": {"y": 1, "d": {"w": 1}}, "second": inner} and bx.second is inner
        assert bx.first._box_config["frozen_box"]
        bx -= {"second": inner}
        assert list(bx) == ["first"]

    def test_the_same_box_twice(self):
        inner = Box(x=1, y=1)
        bx = Box({"a": inner, "b": inner}, box_intact_types=(Box,))
        bx -= {"a": {"x": 1}, "b": {"x": 1}}
        assert bx == {"a": {"y": 1}, "b": {"y": 1}} and bx.a is inner

    def test_attributes_and_comments_go_with_their_keys(self):
        bx = Sub({"user-id": 1, "user_id": 2, "b": 1})
        bx.source = "here"
        bx.set_comment("user_id", "gone")
        bx.set_comment("b", "stays")
        bx -= {"user_id": 1}
        assert bx.user_id == 1 and bx.source == "here"
        assert bx.get_comment("b") == {"eol": "stays"}
        bx["user_id"] = 3
        assert bx.get_comment("user_id") is None

    def test_config_box_finds_keys_afterwards(self):
        bx = ConfigBox({"Host": 1, "max-retries": 2, "n": {"A": 1, "B": 2}})
        assert bx.HOST == 1 and bx.MAX_RETRIES == 2
        bx -= {"HOST": 1, "N": {"a": 1}}
        bx.host = 5
        assert bx == {"max-retries": 2, "n": {"B": 2}, "host": 5} and bx.Host == 5

    def test_unchanged_if_something_raises(self):
        class Keeps(ConfigBox):
            def __delitem__(self, key):
                if key == "keep-it":
                    raise BoxError("keep it")
                super().__delitem__(key)

        class Broken(OnlyMapping):
            def __getitem__(self, key):
                raise OSError("unreadable")

        bx = Keeps({"a-b": 1, "a_b": 2, "n": {"x": 1, "y": 1}, "keep-it": 3, "z": 4})
        bx.set_comment("a-b", "text")
        nested = bx.n
        for other, error in (
            ({"A-B": 1, "a_b": 1, "n": {"x": 1}, "KEEP-IT": 1}, BoxError),
            (Broken({"a": 1}), OSError),
            ([("z", 1)], BoxTypeError),
        ):
            with pytest.raises(error):
                bx -= other  # ty: ignore[unsupported-operator]
            assert list(bx.items()) == [("a-b", 1), ("a_b", 2), ("n", {"x": 1, "y": 1}), ("keep-it", 3), ("z", 4)]
            assert bx.n is nested and bx.a_b == 2 and bx.KEEP_IT == 3 and bx["A-B"] == 1
            assert bx.get_comment("a-b") == {"eol": "text"}
        del bx["a_b"]
        assert bx.a_b == 1

    @pytest.mark.parametrize("options", [{}, {"box_dots": True}, {"camel_killer_box": True}, {"default_box": True}])
    @pytest.mark.parametrize("cls", [Box, ConfigBox, Sub, WithDefaults])
    def test_same_as_minus(self, cls, options):
        data = {"aB": 1, "n": {"x": {"y": 1, "z": None}, "w": [1]}, "x.y": 2, "B": None, 5: 1}
        for other in (
            data,
            {"n": {"x": {"y": 1}}},
            {"n.x.y": 1},
            {"AB": 1, "a_b": 1},
            {"n": 1},
            {"N": {"X": 1}},
            {5: 2},
        ):
            for right in (other, Box(other), ConfigBox(other), OnlyMapping(other)):
                bx = cls(data, **{"default_box": True, **options})
                expected = bx - right
                bx -= right
                assert bx == expected and list(bx) == list(expected)


def double(value):
    return value * 2


class TestEachValueIsRecastOnce:
    """Values that come from a Box with the same box_recast were converted there"""

    options: dict[str, Any] = {"box_recast": {"price": double, "tags": split}}

    @pytest.mark.parametrize("box_class", [Box, ConfigBox])
    @pytest.mark.parametrize("frozen", [False, True])
    def test_operators_and_copies(self, box_class, frozen):
        data = {"price": 1, "tags": "a,b", "n": {"price": 2, "l": [{"price": 3}]}}
        bx = box_class(data, frozen_box=frozen, **self.options)
        for out in (bx | {}, {} | bx, bx + {}, {} + bx, bx - {}, bx[:], bx.copy(), bx | bx, bx + bx, Box() | bx):
            assert out.to_json() == bx.to_json()
        new = {"price": 5, "tags": "c", "n": {"price": 6, "l": [{"price": 7}]}}
        other = box_class(new, **self.options)
        for operand in (new, other):
            # As JSON, a frozen Box has tuples for lists
            assert (bx | operand).to_json() == (bx + operand).to_json() == other.to_json()
            assert (operand | bx).to_json() == (operand + bx).to_json() == bx.to_json()

    @pytest.mark.parametrize("box_class", [Box, ConfigBox])
    @pytest.mark.parametrize("method", ["update", "merge_update"])
    def test_update(self, box_class, method):
        bx, other = box_class(n={"x": 1}, **self.options), Box(price=1, n={"price": 1}, tags="a,b", **self.options)
        getattr(bx, method)(other, **({"new": 1} if method == "update" else {}))
        assert (bx.price, bx.n.price, bx.tags) == (2, 2, ["a", "b"])
        # New values are still converted, also after the update
        getattr(bx, method)({"price": 2, "n": {"price": 2}})
        assert (bx.price, bx.n.price) == (4, 4)
        bx.price = 1
        bx.update(other, tags="c")
        assert (bx.price, bx.tags) == (2, ["c"])
        # Another Box has not converted them
        getattr(bx, method)(Box(price=1, n={"price": 1}))
        assert (bx.price, bx.n.price) == (2, 2)

    def test_a_failed_update_does_not_turn_the_recast_off(self):
        class Refuses(Box):
            def __setitem__(self, key, value):
                if key == "bad":
                    raise ValueError(key)
                super().__setitem__(key, value)

        for method in ("update", "merge_update"):
            bx = Refuses(**self.options)
            with pytest.raises(ValueError):
                getattr(bx, method)(Box(bad=1, **self.options))
            bx.price = 1
            assert bx.price == 2

    def test_merging_a_nested_box_without_its_none_values(self):
        bx = Box(n={"x": 1}, default_box=True, **self.options)
        bx.merge_update({"n": Box(price=1, gone=None, **self.options)})
        assert bx == {"n": {"x": 1, "price": 2}}

    def test_lists_merged_item_by_item(self):
        bx = Box(l=[{"price": 1}], **self.options)
        bx.merge_update(Box(l=[{"price": 2}, {"price": 3}], **self.options), box_merge_lists="merge")
        assert bx == {"l": [{"price": 4}, {"price": 6}]}

    @pytest.mark.parametrize("path", ["n", "l[0].n"])
    def test_merging_into_an_intact_box(self, path):
        recast = {"n": lambda value: IntactBox(value, count=value.get("count", 0) + 1)}
        bx = Box({"n": {}, "l": [{"n": {}}]}, box_recast=recast, box_dots=True, box_intact_types=(IntactBox,))
        result = bx + {path: {"x": 1}}
        assert result[path] == {"count": 1, "x": 1} and bx[path] == {"count": 1}

    def test_a_key_that_only_matches_under_its_new_name_was_not_converted(self):
        options: dict[str, Any] = {"box_recast": {"my_price": double}}
        other = Box({"MyPrice": 1}, **options)
        assert other.MyPrice == 1
        for bx in (Box(other, camel_killer_box=True, **options), Box(camel_killer_box=True, **options) | other):
            assert bx == {"my_price": 2} == bx.copy()

    def test_dict_after_its_dotted_key(self):
        other = Box(price=1, **self.options)
        bx = Box([("a", {"x": 1}), ("b.x", 1), ("b", other)], box_dots=True, default_box=True, **self.options)
        assert bx.b == {"x": 1, "price": 2}

    def test_inplace_operators_on_a_recast_value(self):
        bx = Box(tags="a", n={"x": 1}, box_recast={"tags": split, "n": Sub})
        tags, nested = bx.tags, bx.n
        bx.tags += ["b"]
        bx["n"] |= {"y": 1}
        assert bx.tags is tags and bx.n is nested
        assert bx == {"tags": ["a", "b"], "n": {"x": 1, "y": 1}}


def test_config_box_recasts_once_in_any_case():
    calls = []
    recasts = {"port": lambda value: calls.append(value) or value + 1}
    config = ConfigBox({"PORT": 1, "n": {"Port": 1}}, box_recast=recasts)
    updated, merged = ConfigBox(box_recast=recasts), ConfigBox(box_recast=recasts)
    updated.update(config)
    merged.merge_update(config)
    copies = [config.copy(), copy.deepcopy(config), ConfigBox(config, box_recast=recasts), config | {}, config + {}]
    for result in (*copies, config - {}, config[:], {} | config, updated, merged):
        assert result == {"PORT": 2, "n": {"Port": 2}}
    assert calls == [1, 1]
    # A Box only looked for the exact key, so this value was not cast yet
    plain = Box({"PORT": 1}, box_recast=recasts)
    assert plain.PORT == 1 and ConfigBox(plain, box_recast=recasts).PORT == 2


def test_config_box_repeated_keys_with_box_dots():
    assert ConfigBox({"srv": {"x": 1}, "SRV": {"y": 2}}, box_dots=True) == {"SRV": {"y": 2}}
    options: dict[str, Any] = {"box_dots": True, "default_box": True}
    assert ConfigBox({"srv.x": 1, "SRV": {"y": 2}}, **options) == {"SRV": {"x": 1, "y": 2}}


@pytest.mark.parametrize("frozen", [False, True])
def test_results_of_operators_keep_the_options_of_nested_boxes(frozen):
    box = Box({"a": {"n": {}}, "l": [{"n": {}}]}, box_class=DDBox, frozen_box=frozen)
    results: list[Any] = [box | {}, box + {}, box - {}, box[:], {} | box, {} + box, box.copy()]
    for result in results:
        for nested in (result.a, result.a.n, result.l[0], result.l[0].n):
            assert nested._box_config["box_dots"] and nested._box_config["default_box"]
    outer = DDBox({"a": {"b": 1}}, box_class=Box)
    for result in (outer | {}, outer - {}, outer[:], {} | outer):
        assert type(result) is DDBox and result["a.b"] == 1 and result.a._box_config["default_box"]


@pytest.mark.parametrize("options", [{}, {"default_box": True}, {"frozen_box": True}, {"camel_killer_box": True}])
def test_subtracted_paths_only_remove_what_they_lead_to(options):
    def minus(left, right):
        bx = Box(left, box_dots=True, **options)
        results = [bx - right, bx - Box(right), bx - ConfigBox(right)]
        if not bx._box_config["frozen_box"]:
            bx -= right
            results.append(bx)
        assert all(result == results[0] for result in results)
        return results[0].to_json()

    data = {"a": {"b": 1, "c": {"d": 1, 5: 1}}, "n": 1, "l": [{"x": 1}]}
    for path in ("l[7]", "l[0].y", "l[0].x.y", "n.a", "n[0]", "a.b.x", "a.x", "x.y", "x[0]"):
        assert minus(data, {path: 1}) == minus(data, {"a": {path: 1}}) == minus(data, {})
    assert minus({"log": 1, "log.db": 2, "a": 1}, {"log.db": 0}) == '{"log": 1, "a": 1}'
    assert minus(data, {"a.c.d": 1, "a.b": {"x": 1}}) == '{"a": {"c": {"5": 1}}, "n": 1, "l": [{"x": 1}]}'
    assert minus(data, {"a.c": {"d": 1}, "a.c.5": 1, "l": 0}) == '{"a": {"b": 1}, "n": 1}'
    assert minus(data, {"a": {"c.d": 1, "b": 1}, "a.c.5": 1, "n": []}) == '{"l": [{"x": 1}]}'


@pytest.mark.parametrize("path", ["l[0]", "l[0].x", "a.l[0]", "a.l[0].x"])
@pytest.mark.parametrize("default_box", [False, True])
def test_paths_into_a_list_can_not_be_subtracted(path, default_box):
    data = {"l": [{"x": 1}], "a": {"l": [{"x": 1}]}, "b": 1}
    bx = Box(data, box_dots=True, default_box=default_box)
    for other in ({"b": 1, path: 1}, Box({path: 1})):
        with pytest.raises(BoxTypeError, match="it is in a BoxList"):
            bx - other
        with pytest.raises(BoxTypeError, match="it is in a BoxList"):
            bx -= other
    assert bx == data


@pytest.mark.parametrize("frozen", [False, True])
def test_subtraction_leaves_the_right_side_alone(frozen):
    mine = Box({"x": 1}, frozen_box=frozen)
    bx = Box({"n": {"x": 1, "y": 1, "z": 1}}, box_dots=True, box_intact_types=(Box,))
    assert bx - {"n": mine, "n.y": 1} == {"n": {"z": 1}}
    bx -= {"n": mine, "n.y": 1}
    assert bx == {"n": {"z": 1}} and mine == {"x": 1}
    bx = Box({"n": {"z": 1}, "t": (1,)}, box_dots=True, modify_tuples_box=True)
    assert bx - {"n": (1, 2), "n[0]": 3} == {"t": (1,)}


def test_nested_boxes_keep_their_namespace_in_place():
    class Frozen(Box):
        _box_defaults = {"frozen_box": True}

    bx = Box({"n": {"x": 1, "m": {"y": 1, "z": 1}}}, box_class=Frozen)
    expected = bx - {"n": {"m": {"y": 1}}}
    bx -= {"n": {"m": {"y": 1}}}
    for result in (bx, expected):
        assert result == {"n": {"x": 1, "m": {"z": 1}}}
        assert result.n._box_config["box_namespace"] == ("n",)
        assert result.n.m._box_config["box_namespace"] == ("n", "m")
