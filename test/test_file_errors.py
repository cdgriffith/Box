#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""A missing file is the same error in every format, for "except BoxError" and "except FileNotFoundError\""""

import errno
import pickle

import pytest

from box import Box, BoxError, BoxList, box_from_file
from box.converters import msgpack_available, toml_write_library, toon_available, yaml_available
from box.exceptions import BoxFileNotFoundError

FORMATS = {
    "json": True,
    "yaml": yaml_available,
    "toml": toml_write_library is not None,
    "msgpack": msgpack_available,
    "toon": toon_available,
}
METHODS = [(cls, kind) for cls in (Box, BoxList) for kind, available in FORMATS.items() if available]


@pytest.mark.parametrize("cls, kind", [*METHODS, (BoxList, "csv")])
def test_missing_file(cls, kind, tmp_path):
    missing, folder = tmp_path / f"nope.{kind}", tmp_path / "nope" / f"file.{kind}"
    data = Box(a=1) if cls is Box else BoxList([{"a": 1}])
    for call in (
        lambda: getattr(cls, f"from_{kind}")(filename=missing),
        lambda: getattr(cls, f"from_{kind}")(filename=str(missing)),
        lambda: box_from_file(missing),
        lambda: getattr(data, f"to_{kind}")(filename=folder),
    ):
        with pytest.raises(BoxError) as caught:
            call()
        error = caught.value
        assert type(error) is BoxFileNotFoundError and isinstance(error, FileNotFoundError)
        assert error.errno == errno.ENOENT and "nope" in str(error.filename) and str(error.filename) in str(error)
        again = pickle.loads(pickle.dumps(error))
        assert (str(again), again.errno, again.filename) == (str(error), error.errno, error.filename)


def test_message_without_an_error_number():
    assert str(BoxFileNotFoundError("gone")) == "gone"
