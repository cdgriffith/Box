from typing import Any

import pytest

from box import Box, BoxError, ConfigBox
from box.box import _FORCE_UNFROZEN  # ty: ignore[missing-module-member]


@pytest.mark.parametrize("frozen", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_addition_preserves_nested_frozen_state(reverse, frozen):
    incoming = {"nested": {"value": 1}, "rows": [{"value": 2}]}
    original = Box({"existing": {"value": 0}}, frozen_box=frozen)
    result = incoming + original if reverse else original + incoming

    assert result._box_config["frozen_box"] is frozen
    assert result.nested._box_config["frozen_box"] is frozen
    assert result.rows[0]._box_config["frozen_box"] is frozen
    assert original.to_dict() == {"existing": {"value": 0}}
    if frozen:
        assert isinstance(hash(result), int)
        with pytest.raises(BoxError):
            result.nested.value = 3
        with pytest.raises(BoxError):
            result.rows[0].value = 3
        with pytest.raises((BoxError, AttributeError)):
            result.rows.append({"value": 3})
    else:
        result.nested.value = 3
        result.rows[0].value = 3

    assert incoming == {"nested": {"value": 1}, "rows": [{"value": 2}]}


def test_frozen_addition_applies_recast_once_and_restores_freeze_on_error():
    original = Box(frozen_box=True, box_recast={"value": lambda value: int(value) + 1})
    result = original + {"value": 1, "nested": {"value": 2}}
    assert result.value == 2
    with pytest.raises(BoxError):
        result.value = 3
    with pytest.raises(BoxError):
        original.merge_update({"value": "invalid"}, _force_unfrozen=_FORCE_UNFROZEN)
    with pytest.raises(BoxError):
        original.new_value = 1


def test_frozen_addition_replaces_recast_dictionaries_with_box_dots():
    original = Box({"nested": {"old": 1}}, frozen_box=True, box_dots=True, box_recast={"nested": dict})
    result = original + {"nested": (("new", 2),)}
    assert result.nested == {"new": 2}
    with pytest.raises(BoxError):
        result.nested.new = 3


def test_forced_merge_restores_permission_after_reentrant_recast():
    def recast(value):
        original.merge_update({"marker": True}, _force_unfrozen=_FORCE_UNFROZEN)
        return int(value)

    original = Box(frozen_box=True, box_recast={"value": recast})
    original.merge_update({"value": "1", "after": 2}, _force_unfrozen=_FORCE_UNFROZEN)
    assert original.to_dict() == {"marker": True, "value": 1, "after": 2}
    assert "__force_unfrozen" not in original._box_config
    with pytest.raises(BoxError):
        original.after = 3


@pytest.mark.parametrize("box_class", [Box, ConfigBox])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("frozen", [False, True])
def test_union_preserves_nested_frozen_state(box_class, reverse, frozen):
    original = box_class({"existing": {"stored": 0}, "shared": {"original": 1}}, frozen_box=frozen)
    incoming = {"shared": {"incoming": 2}, "rows": [{"value": 3}]}

    result = incoming | original if reverse else original | incoming

    assert isinstance(result, box_class)
    assert result.shared == ({"original": 1} if reverse else {"incoming": 2})
    assert result.existing == {"stored": 0}
    assert result.rows[0] == {"value": 3}
    if frozen:
        assert isinstance(hash(result), int)
        with pytest.raises(BoxError):
            result.shared.extra = 4
        with pytest.raises(BoxError):
            result.rows[0].value = 4
        with pytest.raises((BoxError, AttributeError)):
            result.rows.append({"value": 5})
    else:
        result.shared.extra = 4
        result.rows[0].value = 4

    assert original.shared == {"original": 1}
    assert incoming == {"shared": {"incoming": 2}, "rows": [{"value": 3}]}


@pytest.mark.parametrize("operation", ["same-class", "boxed-values", "reflected"])
def test_frozen_union_copies_preboxed_mutable_children(operation):
    incoming = Box({"nested": {"value": 1}, "rows": [{"value": 2}]})
    frozen = Box({"other": 3}, frozen_box=True)
    if operation == "same-class":
        result = frozen | incoming
    elif operation == "boxed-values":
        result = frozen | {"nested": incoming.nested, "rows": incoming.rows}
    else:

        class ReflectedConfigBox(ConfigBox):
            def __ror__(self, other):
                return super().__ror__(other)

        result = incoming | ReflectedConfigBox({"other": 3}, frozen_box=True)

    expected = Box(incoming, frozen_box=True)
    assert result.nested == expected.nested
    assert result.rows == expected.rows
    assert result.rows is not incoming.rows
    assert isinstance(hash(result), int)
    with pytest.raises(BoxError):
        result.nested.value = 4
    with pytest.raises(BoxError):
        result.rows.append({"value": 5})
    with pytest.raises(BoxError):
        result.rows[0].value = 6

    incoming.nested.value = 7
    incoming.rows[0].value = 8
    incoming.rows.append({"value": 9})
    assert result.nested.value == 1
    assert len(result.rows) == 1
    assert result.rows[0].value == 2


@pytest.mark.parametrize("box_class", [Box, ConfigBox])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("key", ["a.b", "a.b.c"])
def test_frozen_union_creates_missing_dotted_parents(box_class, reverse, key):
    original = box_class({"z": 1}, frozen_box=True, box_dots=True, default_box=True)
    incoming = {key: 1}

    result = incoming | original if reverse else original | incoming

    assert result[key] == 1
    assert result.z == 1
    assert isinstance(hash(result), int)
    with pytest.raises(BoxError):
        result.a.extra = 2
    assert "__force_unfrozen" not in result._box_config
    assert "__force_unfrozen" not in result.a._box_config
    assert "a" not in original


@pytest.mark.parametrize("key", ["a.b", "a.b.c"])
def test_frozen_dotted_default_box_creates_missing_parents(key):
    options: dict[str, Any] = {"frozen_box": True, "box_dots": True, "default_box": True}
    constructed = Box({key: 1}, **options)
    added = {key: 1} + Box({"z": 1}, **options)

    for result in (constructed, added):
        assert result[key] == 1
        assert isinstance(hash(result), int)
        with pytest.raises(BoxError):
            result.a.extra = 2
        assert "__force_unfrozen" not in result.a._box_config


def _frozen_with_box_list():
    # Built from a Box, so "rows" is stored as a frozen BoxList rather than a tuple
    return Box(Box({"rows": [1, {"a": 1}]}), frozen_box=True)


@pytest.mark.parametrize(
    "operation",
    ["union", "add", "constructor", "update"],
)
def test_unfrozen_box_copies_frozen_box_list(operation):
    frozen = _frozen_with_box_list()
    if operation == "union":
        result = Box({"x": 1}) | frozen
    elif operation == "add":
        result = Box({"x": 1}) + frozen
    elif operation == "constructor":
        result = Box(frozen)
    else:
        result = Box()
        result.update(frozen)

    assert result.rows is not frozen.rows
    result.rows.append(2)
    assert result.rows == [1, {"a": 1}, 2]
    assert frozen.rows == [1, {"a": 1}]
    assert frozen.rows.box_options["frozen_box"] is True
    with pytest.raises(BoxError):
        frozen.rows.append(3)


@pytest.mark.parametrize(
    "operation",
    ["union", "add", "constructor", "update"],
)
def test_box_copies_box_list_with_other_options(operation):
    original = Box({"rows": [{"a": 1}]}, box_dots=True)
    if operation == "union":
        result = Box({"x": 1}) | original
    elif operation == "add":
        result = Box({"x": 1}) + original
    elif operation == "constructor":
        result = Box(original)
    else:
        result = Box()
        result.update(original)

    assert result.rows is not original.rows
    result.rows.append(2)
    assert original.rows == [{"a": 1}]
    assert original.rows.box_options["box_dots"] is True
    assert original["rows[0].a"] == 1


@pytest.mark.parametrize("operation", ["union", "add", "constructor"])
def test_frozen_dotted_write_into_existing_child(operation):
    options: dict[str, Any] = {"frozen_box": True, "box_dots": True, "default_box": True}
    original = Box({"z": 1, "n": {"m": 1}}, **options)
    if operation == "union":
        result = original | {"n.x": 2}
    elif operation == "add":
        result = original + {"n.x": 2}
    else:
        result = Box({"n": {"m": 1}, "n.x": 2}, **options)

    assert result.n == {"m": 1, "x": 2}
    assert isinstance(hash(result), int)
    with pytest.raises(BoxError):
        result.n.y = 3
    assert "__force_unfrozen" not in result.n._box_config
    if operation != "constructor":
        assert original.n == {"m": 1}
        assert "__force_unfrozen" not in original.n._box_config
        with pytest.raises(BoxError):
            original.n.y = 3


@pytest.mark.parametrize("box_class", [Box, ConfigBox])
def test_frozen_dotted_key_before_dict_merges_without_error(box_class):
    options: dict[str, Any] = {"frozen_box": True, "box_dots": True, "default_box": True}
    result = box_class({"n.x": 2, "n": {"m": 1, "nested": {"k": 3}, "items": [1, 2]}}, **options)

    assert result.to_dict() == {"n": {"x": 2, "m": 1, "nested": {"k": 3}, "items": (1, 2)}}
    assert isinstance(hash(result), int)
    assert "__force_unfrozen" not in result.n._box_config
    with pytest.raises(BoxError):
        result.n.y = 4
    with pytest.raises(BoxError):
        result.n.nested.y = 4


def test_frozen_dotted_key_before_dict_in_reflected_operators_and_yaml():
    options: dict[str, Any] = {"frozen_box": True, "box_dots": True, "default_box": True}
    base = Box({"z": 1}, **options)

    for result in (
        {"n.x": 2, "n": {"m": 1}} | base,
        {"n.x": 2, "n": {"m": 1}} + base,
        Box.from_yaml("z: 1\nn.x: 2\nn:\n  m: 1\n", **options),
    ):
        assert isinstance(result, Box)
        assert result.to_dict() == {"z": 1, "n": {"x": 2, "m": 1}}
        assert isinstance(hash(result), int)
        assert "__force_unfrozen" not in result.n._box_config
        with pytest.raises(BoxError):
            result.n.y = 3


@pytest.mark.parametrize("box_class", [Box, ConfigBox])
@pytest.mark.parametrize("frozen", [False, True])
def test_subtraction_preserves_nested_frozen_state(frozen, box_class):
    data = {"changed": {"x": 1, "y": {"z": 2}}, "kept": {"value": 1}, "rows": [{"value": 2}], "same": {"x": 1}}
    original = box_class(data, frozen_box=frozen)
    result = original - {"changed": {"x": 1}, "same": {"x": 1}}

    assert type(result) is box_class
    assert result == box_class(
        {"changed": {"y": {"z": 2}}, "kept": {"value": 1}, "rows": [{"value": 2}]}, frozen_box=frozen
    )
    for nested in (result, result.changed, result.changed.y, result.kept, result.rows[0]):
        assert nested._box_config["frozen_box"] is frozen
    if frozen:
        assert isinstance(hash(result), int)
        for nested in (result, result.changed, result.changed.y, result.kept, result.rows[0]):
            with pytest.raises(BoxError):
                nested.value = 3
    else:
        result.changed.value = 3
        result.kept.value = 3
        result.rows.append({"value": 3})
        assert original.changed == data["changed"]
        assert original.kept == data["kept"]

    assert original.same == {"x": 1}


def test_frozen_subtraction_of_a_box():
    frozen = Box({"a": {"x": 1, "y": 2}, "b": 1}, frozen_box=True)
    for other in (Box({"a": {"x": 1}}), Box({"a": {"x": 1}}, frozen_box=True)):
        result = frozen - other
        assert result == Box({"a": {"y": 2}, "b": 1}, frozen_box=True)
        assert isinstance(hash(result), int)
    assert frozen - frozen == {}
    unfrozen = Box({"a": {"x": 1, "y": 2}}) - frozen
    unfrozen.a = {"z": 1}
    assert unfrozen == {"a": {"z": 1}}
