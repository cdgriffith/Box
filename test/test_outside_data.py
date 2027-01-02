#!/usr/bin/env python
# -*- coding: utf-8 -*-
import subprocess
import sys

import pytest

from box import Box, BoxKeyError, ConfigBox, DDBox, SBox


@pytest.mark.parametrize("cls", [Box, ConfigBox, DDBox, SBox])
@pytest.mark.parametrize("name", ["__array__", "__array_interface__", "__array_struct__", "__cuda_array_interface__"])
@pytest.mark.parametrize("options", [{}, {"frozen_box": True}, {"default_box": True}, {"box_dots": True}])
def test_the_attributes_numpy_asks_for_do_not_come_from_the_data(cls, name, options):
    box = cls({name: {"x": [1]}, "nested": {name: 1}}, **options)
    assert not hasattr(box, name) and not hasattr(box.nested, name)
    with pytest.raises(BoxKeyError):
        getattr(box, name)
    assert box[name]["x"][0] == 1 and box.nested[name] == 1 and box.to_dict()["nested"] == {name: 1}


def test_a_class_can_have_the_attributes_numpy_asks_for():
    class Row(Box):
        def __array__(self, dtype=None, copy=None):
            return list(self.values())

    assert Row(a=1).__array__() == [1]


@pytest.mark.parametrize(
    "read", ["Box.from_yaml(text, ruamel_typ='safe')", "Box.from_yaml(filename=name, ruamel_typ='safe')"]
)
def test_deep_yaml_with_the_safe_loader_does_not_end_the_process(read, tmp_path):
    """It did with ruamel.yaml.clib, which ruamel.yaml installs along with it before 0.19"""
    pytest.importorskip("ruamel.yaml")
    file = tmp_path / "deep.yaml"
    file.write_text("a: " + "[" * 50000 + "]" * 50000)
    script = (
        "import sys\nfrom box import Box\n"
        "name = sys.argv[1]\ntext = open(name).read()\n"
        f"try:\n    {read}\nexcept RecursionError:\n    print('raised')\n"
    )
    result = subprocess.run([sys.executable, "-c", script, str(file)], capture_output=True, text=True, timeout=60)
    assert (result.returncode, result.stdout.strip()) == (0, "raised"), result.stderr
