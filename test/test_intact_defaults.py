import pytest

from box import Box, BoxError, ConfigBox


class IntactDict(dict):
    pass


class IntactList(list):
    pass


@pytest.mark.parametrize("box_class", [Box, ConfigBox])
@pytest.mark.parametrize("method", ["get", "setdefault"])
@pytest.mark.parametrize("dotted", [False, True])
@pytest.mark.parametrize("value_class", [dict, list, IntactDict, IntactList])
def test_explicit_default_preserves_intact_object(box_class, method, dotted, value_class):
    value = value_class()
    value_data = {"nested": 1}
    if isinstance(value, dict):
        value.update(value_data)
    else:
        value.append(value_data)
    if isinstance(value, (IntactDict, IntactList)):
        value.marker = object()
    container = box_class({"parent": {}}, box_dots=dotted, box_intact_types=(value_class,))
    key = "parent.missing" if dotted else "missing"

    result = getattr(container, method)(key, value)

    assert result is value
    if method == "get":
        assert key not in container
    else:
        assert container[key] is value
        if isinstance(value, dict):
            value["added"] = 2
            assert container[key]["added"] == 2
        else:
            value.append(2)
            assert container[key][-1] == 2


@pytest.mark.parametrize("method", ["get", "setdefault"])
@pytest.mark.parametrize("value", [{"nested": {"value": 1}}, [{"value": 1}]])
def test_convertible_default_still_uses_box_class_and_options(method, value):
    class CustomBox(Box):
        pass

    container = CustomBox(box_dots=True, default_box=True)
    result = getattr(container, method)("missing", value)

    nested = result.nested if isinstance(result, Box) else result[0]
    assert type(nested) is CustomBox
    assert nested._box_config["box_dots"] is True
    assert nested._box_config["default_box"] is True
    assert ("missing" in container.keys()) is (method == "setdefault")


@pytest.mark.parametrize("method", ["get", "setdefault"])
def test_existing_value_wins_over_intact_default(method):
    value = {"unused": 1}
    container = Box({"present": 5}, box_intact_types=(dict,))
    assert getattr(container, method)("present", value) == 5
    assert value == {"unused": 1}


def test_frozen_box_does_not_store_an_intact_default():
    value = {"nested": 1}
    container = Box(frozen_box=True, box_intact_types=(dict,))
    assert container.get("missing", value) is value
    with pytest.raises(BoxError, match="frozen"):
        container.setdefault("missing", value)
    assert not container
    assert value == {"nested": 1}
