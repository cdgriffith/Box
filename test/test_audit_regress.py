#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Code that worked with earlier versions: subclasses, old pickles, and the cheaper recursion guard"""

import base64
import pickle
import zlib

import pytest

from box import Box, BoxList, ConfigBox, DDBox, StrictBox
from box.recursion import create
from test.common import compiled_pypy, needs_recursion_error


class Response(Box):
    """Such as an API client has, it needs its data to tell its truth value"""

    def __bool__(self):
        return self["status"] == 200


class Table(Box):
    def __len__(self):
        return len(self.rows)


class Rows(BoxList):
    def __bool__(self):
        return self[0] is not None


@pytest.mark.parametrize("options", [{}, {"box_dots": True, "default_box": True}, {"frozen_box": True}])
def test_subclass_with_its_own_truth_value(options):
    response = Response({"status": 404, "nested": {"status": 200}}, **options)
    assert not response and response.nested
    assert response.copy().to_dict() == {"status": 404, "nested": {"status": 200}}
    assert Response.from_json('{"status": 200}', **options)
    if not compiled_pypy:  # its C API ends the process when such a __len__ raises
        assert len(Table({"rows": [1, 2]}, box_class=Box, **options)) == 2


def test_subclass_with_its_own_truth_value_operations():
    response = Response({"status": 200}, box_dots=True, default_box=True, box_class=Response)
    response["data.status"] = 404
    response["data.x"] = 1
    assert (response - {"status": 1}).to_dict() == {"data": {"status": 404, "x": 1}}
    assert (response - Box(data={"x": 1})).to_dict() == {"status": 200, "data": {"status": 404}}
    rows = Rows([1])
    rows.__init__(rows)
    assert rows == [1] and Rows([]) == []


# Made with python-box 7.4.1, which did not have the option camel_killer_box_keep_keys yet
BOX_7 = (
    # Box({"my-key": 1, 5: "five", "rows": [{"a b": 2}]}, box_dots=True)
    "eNqVUstu2zAQbBRHaeLUdYC+kr6SNiniQ3PrD/Tqwr9AUNLSS0QWBZJK7QAG2kMBCeChQLf/26XiAL5WAAlqhrszO9KPwd/fyaP+"
    "CfuZWV7zorD7lfc/NPlJVyFdrD7fwIqmO9O9MFD6FigMrPnuKBxtCkSpnaewz1Xf4qmvxIS3sCvPMpombk1hKOLV3FRKz2nNnQ+E"
    "yC1IDwW1zAonFQiWcsxyocgIj1wYFqBkU/pYTV0Yb70K6b1loXC6DVamAuGtrJwydsGtT7bZe0VhKjEHz+SIDd2CdZqRqNCGp/Fa"
    "76W2oDTHscPrUFlzB9WDi1wuoBQ3uizBbrDjhSm0Wgnf1CW4DTiKzQpGdM6ynFmq55WxnOE4MrryMvfCr2rmJuEwYhZyySHOwuO+"
    "1njHpsYPZwHLvGwKYP6gn6eUzsUMnvSzsy1XyxwI01/UuEzGoIeRMrXnGWO2V/isw+eY4IsWX7b4qsUTPMXXHb7p8G2H7/A9nk3w"
    "fIYfWvw4w0v8hBeYNJs2ds4OFc2arFkTjmK7cYvH6/tfJX4/wkFIll9ouocpps3/qbESXk7Y+fU/hAn9Qw==",
    # DDBox({"a.b": 1})
    "eNpNUNtqAjEQ7YoVL6hr79rLc33xI4pvBX8hxN1ZJ7huliRbtCC0D4Us5K3pX/YjOrtaMBAyOefM5cxH8+c3OKuPGy3ldqZRKoM8"
    "ixn9vDufz1/o/fbTT+8C7rFRB0v/Gui9d71KxSKZJWLl9/7ZdRiLFHADsbfEMs0TYGvYaWKxhS3tejEkvEhNXd+68OTLuDGKWrjJ"
    "KZjJDJhRPNOJVBtKGZ+yh25MZmwFhsgBDfMGSgtCDh2GlayeI1eQCDIV0O0mSr7DQVO6MOIbSNlapCmoIzbayFgkO2aKPAV9BAdV"
    "sZgQEVFb7V1LrDKpwLuwYkRmeGSY2eXETV23whREXBu/cO06Vxpd2f6PGWyjtIiB+E7tJ+VaVzvo195pLJ3zCDw2v3yhl7R0bNOi"
    "sWuxR3Hf4gAbOLQYWhxZvMBLvCrxusSbEm/xDsdTnCzw3uLDAh9J+TSlKrM/sOLDFQ==",
)


def test_pickles_of_box_7():
    bx, shorthand = [pickle.loads(zlib.decompress(base64.b64decode(text))) for text in BOX_7]
    assert bx == {"my-key": 1, 5: "five", "rows": [{"a b": 2}]} and shorthand == {"a": {"b": 1}}
    assert bx.my_key == 1 and bx.x5 == "five" and bx.rows[0].a_b == 2 and shorthand["a.b"] == 1
    assert not hasattr(bx, "missing") and "my_key" in dir(bx)
    bx["rows[0].c"] = 3
    bx.update(new={"d-e": 4})
    assert bx.pop("my-key") == 1 and bx.new.d_e == 4 and bx.copy() == bx
    assert pickle.loads(pickle.dumps(bx)) == {5: "five", "rows": [{"a b": 2, "c": 3}], "new": {"d-e": 4}}


def test_config_box_updated_from_itself():
    config = ConfigBox(host=1, Port=2)
    config.update((key.upper(), value) for key, value in config.items())
    assert list(config.items()) == [("HOST", 1), ("PORT", 2)]
    config.update({"a": 1}, b=2)
    config.update(None)
    config.update()
    assert config == {"HOST": 1, "PORT": 2, "a": 1, "b": 2}
    with pytest.raises(TypeError):
        config.update(1)


def test_attribute_of_a_kept_key():
    """camel_killer_box_keep_keys keeps the spelling of a key, whatever the class"""
    for cls in (Box, ConfigBox, StrictBox):
        bx = cls({"HOST": 1, "MaxRetries": 2, "z": 3}, camel_killer_box=True, camel_killer_box_keep_keys=True)
        bx.host = 4
        bx.max_retries = 5
        assert list(bx.items()) == [("HOST", 4), ("MaxRetries", 5), ("z", 3)]
    config = ConfigBox(HOST=1, z=3)
    config.host = 4
    assert list(config.items()) == [("z", 3), ("host", 4)]


def test_fromkeys_of_a_subclass_without_arguments():
    class Defaults(Box):
        def __init__(self):
            super().__init__(default_box=True, box_class=Box)

    assert Defaults.fromkeys(["a", "b"], 1) == {"a": 1, "b": 1}


def test_create():
    """How a compiled Box makes the Boxes nested in it"""
    assert create(Box, {"a": {"b": 1}}, {"box_dots": True})["a.b"] == 1


def looped_list():
    items = BoxList([1], box_dots=True)
    items.append(items)
    return items


def deep_tuple():
    value: tuple = ()
    for _ in range(100000):
        value = (value,)
    return value


LONG = "[1]" * 50000


@needs_recursion_error
@pytest.mark.parametrize(
    "call",
    [
        lambda: looped_list()[LONG],
        lambda: Box(a=looped_list(), box_dots=True).get(f"a{LONG}"),
        lambda: f"a{LONG}" in Box(a=looped_list(), box_dots=True),
        lambda: looped_list().__delitem__(f"{LONG}[0]"),
        lambda: looped_list().set_comment(LONG, "x"),
        lambda: Box(a=deep_tuple(), frozen_box=True),
    ],
)
def test_recursion_limit_of_reads(call):
    """These still ended the process of a compiled Box"""
    with pytest.raises(RecursionError):
        call()


@pytest.mark.parametrize("frozen", [False, True])
def test_long_paths(frozen):
    long = "k" * 2000
    bx = DDBox({"a": {"b": {long: 1}}, "rows": [[{long: 2}]]}, frozen_box=frozen)
    for path, value in ((f"a.b.{long}", 1), (f"rows[0][0].{long}", 2)):
        assert bx[path] == bx.get(path) == value and path in bx and f"{path}x" not in bx
        assert bx.get(f"{path}x", 3) == 3
