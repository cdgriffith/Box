#!/usr/bin/env python
# -*- coding: utf-8 -*-
import pytest

from box import Box, BoxError, BoxList, box_from_file
from box.converters import msgpack_available

pytestmark = pytest.mark.skipif(not msgpack_available, reason="msgpack is not installed")


def test_number_keys_need_an_option(tmp_path):
    for data in (Box({1: "a"}), BoxList([{1: "a"}])):
        path, cls = tmp_path / "file.msgpack", type(data)
        data.to_msgpack(filename=path)
        for load in (
            lambda **options: cls.from_msgpack(data.to_msgpack(), **options),
            lambda **options: cls.from_msgpack(filename=path, **options),
            lambda **options: box_from_file(path, **options),
        ):
            with pytest.raises(BoxError, match="strict_map_key=False") as caught:
                load()
            assert isinstance(caught.value, ValueError)
            assert load(strict_map_key=False) == data


def test_other_errors_stay_as_they_are():
    with pytest.raises(ValueError) as caught:
        Box.from_msgpack(b"\x81\xa1a")
    assert not isinstance(caught.value, BoxError)
