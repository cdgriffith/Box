#!/usr/bin/env python
# -*- coding: utf-8 -*-

from box import Box, ConfigBox
from test.common import test_dict


class TestConfigBox:
    def test_config_box(self):
        g = {
            "b0": "no",
            "b1": "yes",
            "b2": "True",
            "b3": "false",
            "b4": True,
            "i0": "34",
            "f0": "5.5",
            "f1": "3.333",
            "l0": "4,5,6,7,8",
            "l1": "[2 3 4 5 6]",
        }

        cns = ConfigBox(bb=g)
        assert cns.bb.list("l1", spliter=" ") == ["2", "3", "4", "5", "6"]
        assert cns.bb.list("l0", mod=lambda x: int(x)) == [4, 5, 6, 7, 8]
        assert not cns.bb.bool("b0")
        assert cns.bb.bool("b1")
        assert cns.bb.bool("b2")
        assert not cns.bb.bool("b3")
        assert cns.bb.int("i0") == 34
        assert cns.bb.float("f0") == 5.5
        assert cns.bb.float("f1") == 3.333
        assert cns.bb.getboolean("b4"), cns.bb.getboolean("b4")
        assert cns.bb.getfloat("f0") == 5.5
        assert cns.bb.getint("i0") == 34
        assert cns.bb.getint("Hello!", 5) == 5
        assert cns.bb.getfloat("Wooo", 4.4) == 4.4
        assert cns.bb.getboolean("huh", True) is True
        assert cns.bb.list("Waaaa", [1]) == [1]
        assert repr(cns).startswith("ConfigBox(")

    def test_typed_accessors_use_the_default_when_default_box_is_on(self):
        c = ConfigBox({"name": "x", "port": "8080"}, default_box=True)

        assert c.bool("debug", True) is True
        assert c.int("missing_port", 8080) == 8080
        assert c.float("rate", 1.5) == 1.5
        assert c.list("items", [1, 2]) == [1, 2]
        assert c.getboolean("debug", True) is True
        assert c.getint("missing_port", 8080) == 8080
        assert c.getfloat("rate", 1.5) == 1.5

        # A present key is still converted, and item access still returns the empty box.
        assert c.int("port") == 8080
        assert isinstance(c["other_missing"], ConfigBox)

    def test_dir(self):
        b = ConfigBox(test_dict)

        for item in ("to_yaml", "to_dict", "to_json", "int", "list", "float"):
            assert item in dir(b)

    def test_config_default(self):
        bx4 = Box(default_box=True, default_box_attr=ConfigBox)
        assert isinstance(bx4.bbbbb, ConfigBox)
