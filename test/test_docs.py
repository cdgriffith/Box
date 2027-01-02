#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""The documentation and the code say the same thing."""

import re
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

import box
from box import Box, BoxError, BoxKeyError, BoxList, ConfigBox
from box.box import BOX_OPTION_DEFAULTS  # ty: ignore[missing-module-member]
from box.converters import BOX_PARAMETERS

README = Path(__file__).parent.parent / "README.rst"


def test_every_option_is_in_the_docstring_and_passed_through():
    documented = re.findall(r":param (\w+):", Box.__doc__ or "")
    assert sorted(documented) == sorted(BOX_OPTION_DEFAULTS) == sorted(BOX_PARAMETERS)


def test_unknown_string_type_message():
    with pytest.raises(BoxError, match="Unsupported string_type of msgpack"):
        box.box_from_string("a", string_type="msgpack")


@pytest.mark.skipif(not README.exists(), reason="the README is not part of the installed package tests")
def test_extras_of_the_readme():
    project = tomllib.loads(README.with_name("pyproject.toml").read_text(encoding="utf-8"))["project"]
    extras = project["optional-dependencies"]
    assert extras["toml"] == extras["tomli"] == ["tomli-w"]
    assert extras["toon"] == ["toon-format"] and "toon-format" not in extras["all"]
    shorthand = re.search(
        r"`\[all\]` is shorthand for:.*?python-box\[(.*?)\]", README.read_text(encoding="utf-8"), re.S
    )
    assert shorthand and sorted(extras["all"]) == sorted(sum((extras[name] for name in shorthand[1].split(",")), []))


@pytest.mark.skipif(not README.exists(), reason="the README is not part of the installed package tests")
def test_versions_in_the_readme():
    readme, major = README.read_text(encoding="utf-8"), box.__version__.split(".")[0]
    assert set(re.findall(r"~=(\d+)\.\d", readme)) == {major}
    project = tomllib.loads(README.with_name("pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert f"Box {major} is tested on python {project['requires-python'].removeprefix('>=')}+" in readme


@pytest.mark.skipif(not README.exists(), reason="the README is not part of the installed package tests")
def test_readme_python_examples_run():
    blocks = re.findall(r"^\.\. code:: python\n\n((?:(?: {4,}.*)?\n)+)", README.read_text(encoding="utf-8"), re.M)
    assert len(blocks) >= 5
    namespace: dict = {"Box": Box, "BoxList": BoxList}
    for block in blocks:
        lines = [line for line in block.splitlines() if line.strip()]
        indent = len(lines[0]) - len(lines[0].lstrip())
        fails = [line for line in lines if "raises BoxKeyError" in line]
        code = "\n".join(line[indent:] for line in lines if line not in fails)
        exec(code, namespace)
        for line in fails:
            with pytest.raises(BoxKeyError):
                exec(line.strip(), namespace)


def test_which_box_lists_are_shared():
    """What the README says about it"""
    dots: dict[str, Any] = {"box_dots": True}
    none: dict[str, Any] = {}
    for items, list_options, box_options, shared in (
        ([], none, dots, True),
        ([1], none, none, True),
        ([1], dots, dots, True),
        ([1], none, dots, False),
        ([], dots, none, False),
    ):
        box_list = BoxList(items, **list_options)
        bx = Box(**box_options)
        bx.rows = box_list
        assert (bx.rows is box_list) is shared


def test_which_defaults_have_defaults_too():
    """What the docstring of Box says about default_box_attr"""
    for default in (Box, {"a": 1}, lambda: {"a": 1}):
        assert type(Box(default_box=True, default_box_attr=default).missing.also) is Box
    for default in (ConfigBox, lambda: Box()):
        with pytest.raises(BoxKeyError):
            Box(default_box=True, default_box_attr=default).missing.also


def test_which_none_values_are_left_out():
    """What the docstring of Box says about default_box_none_transform"""
    data = {"a": None, "n": {"a": None}}
    assert Box(data, default_box=True) == {"n": {}}
    bx = Box(a=None, default_box=True)
    bx.b = None
    bx.update(data, c=None)
    assert bx == {"a": None, "b": None, "c": None, "n": {}}


def test_data_from_outside():
    """What the README says about it"""
    data: dict = {"name": "eve", "default_box": True, "default_box_attr": "yes"}
    assert Box(**data).is_admin == "yes" and Box(data).get("is_admin", False) is False
    with pytest.raises(BoxKeyError):
        Box(data).is_admin
    assert Box({"is-admin": True}).is_admin is True and Box({"is-admin": True}).get("is_admin", False) is False


def test_box_box_is_the_module():
    import box.box as module
    from box import box as imported

    assert module is imported is box.box is sys.modules["box.box"]
    assert module.Box is Box and not hasattr(module, "ConfigBox")


@pytest.mark.skipif(not README.exists(), reason="the README is not part of the installed package tests")
def test_wheels_are_tested_without_the_source_folder():
    """The tests import the box folder next to them, if there is one"""
    options = tomllib.loads(README.with_name("pyproject.toml").read_text(encoding="utf-8"))["tool"]["cibuildwheel"]
    assert "test" in options["test-sources"] and "box" not in options["test-sources"]
    assert "{package}" not in options["test-command"] and "{project}" not in options["test-command"]
