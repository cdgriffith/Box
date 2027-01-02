#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Every from_* method raises for an argument that neither Box nor the parser knows"""

from decimal import Decimal

import pytest

from box import Box, BoxList, box_from_file
from box.converters import pyyaml_available, ruamel_available

TEXTS = {"json": '{"toml": [1.10]}', "yaml": "toml: [1.10]", "toml": "toml = [1.10]"}


@pytest.fixture(params=["ruamel", "pyyaml"])
def library(request, monkeypatch):
    if not (ruamel_available if request.param == "ruamel" else pyyaml_available):
        pytest.skip(f"{request.param} is not installed")
    monkeypatch.setattr("box.converters.ruamel_available", request.param == "ruamel")
    return request.param


@pytest.mark.parametrize("kind", TEXTS)
def test_misspelled_options(library, kind, tmp_path):
    path = tmp_path / f"file.{kind}"
    path.write_text(TEXTS[kind])
    for load in (getattr(Box, f"from_{kind}"), getattr(BoxList, f"from_{kind}")):
        with pytest.raises(TypeError, match="frozen_bx"):
            load(TEXTS[kind], frozen_bx=True)
        with pytest.raises(TypeError, match="frozen_bx"):
            load(filename=path, frozen_bx=True)
    with pytest.raises(TypeError, match="frozen_bx"):
        box_from_file(path, frozen_bx=True)
    assert getattr(Box, f"from_{kind}")(TEXTS[kind], frozen_box=True) == {"toml": (1.1,)}


def test_loader_of_pyyaml_works_with_both_libraries(library):
    yaml = pytest.importorskip("yaml", exc_type=ImportError)
    assert Box.from_yaml("a: 1", Loader=yaml.SafeLoader) == {"a": 1}
    assert Box.from_yaml("a: 1", ruamel_typ="safe", ruamel_attrs={}) == {"a": 1}


def test_parse_float(tmp_path):
    path = tmp_path / "file.toml"
    path.write_text(TEXTS["toml"])
    assert str(Box.from_toml(TEXTS["toml"], parse_float=Decimal, box_dots=True)["toml[0]"]) == "1.10"
    assert str(BoxList.from_toml(filename=path, parse_float=Decimal)[0]) == "1.10"
    assert str(box_from_file(path, parse_float=Decimal)["toml"][0]) == "1.10"
