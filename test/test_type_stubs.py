#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""The type stubs must describe the classes they ship with"""

import ast
import importlib
import inspect
from pathlib import Path

import pytest

import box
from box import Box, BoxList, ConfigBox, DDBox, SBox

STUBS = sorted(Path(box.__file__).parent.glob("*.pyi"))


def stub_functions(tree, owner):
    """(qualified name, stub function, runtime function) of every public function and method in a stub"""
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            yield from stub_functions(node, getattr(owner, node.name))
        elif isinstance(node, ast.FunctionDef) and (not node.name.startswith("_") or node.name.startswith("__")):
            function = inspect.getattr_static(owner, node.name)
            if not isinstance(function, property):
                yield f"{owner.__name__}.{node.name}", node, getattr(function, "__func__", function)


@pytest.mark.parametrize("stub", STUBS, ids=lambda path: path.name)
def test_stub_matches_the_module(stub):
    module = importlib.import_module(f"box.{stub.stem}")
    tree = ast.parse(stub.read_text())
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            bases = [base.id for base in node.bases if isinstance(base, ast.Name)]
            assert bases == [base.__name__ for base in getattr(module, node.name).__bases__], node.name
        elif isinstance(node, ast.AnnAssign):
            assert hasattr(module, node.target.id), f"{node.target.id} only exists in the stub"
    for name, node, function in stub_functions(tree, module):
        parameters = inspect.signature(function).parameters
        for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            # Box options are only named in the stub, at run time they are read from the keyword arguments
            if arg.arg in parameters and parameters[arg.arg].default is None and arg.annotation is not None:
                annotation = ast.unparse(arg.annotation)
                assert "None" in annotation or "Any" in annotation, f"{name}({arg.arg}: {annotation}) defaults to None"


def test_from_methods_are_typed_as_the_class():
    tree = ast.parse(Path(box.__file__).with_name("box.pyi").read_text())
    for name, node, _ in stub_functions(tree, importlib.import_module("box.box")):
        if name.startswith("Box.from_"):
            assert ast.unparse(node.returns) == "Self", name
    assert type(ConfigBox.from_json('{"a": 1}')) is ConfigBox


def test_stubs_take_what_the_methods_take():
    functions: dict[str, dict[str, str | None]] = {}
    for module in ("box", "box_list"):
        tree = ast.parse(Path(box.__file__).with_name(f"{module}.pyi").read_text())
        for name, node, _ in stub_functions(tree, importlib.import_module(f"box.{module}")):
            functions[name] = {arg.arg: ast.unparse(arg.annotation) for arg in node.args.args if arg.annotation}
            functions[name]["return"] = ast.unparse(node.returns) if node.returns else None
    for operator in ("add", "radd", "iadd", "or", "ror", "ior", "sub", "isub"):
        assert functions[f"Box.__{operator}__"]["return"] == "Self"
    for cls in (Box, BoxList):
        name = cls.__name__
        assert functions[f"{name}.from_json"]["json_string"] == "str | bytes | bytearray | None"
        assert functions[f"{name}.to_yaml"]["default_flow_style"] == "bool | None"
        assert functions[f"{name}.from_yaml"]["yaml_string"] == "str | bytes | None"
    assert Box.from_json(bytearray(b'{"a": 1}')) == Box.from_json(b'{"a": 1}') == {"a": 1}
    assert BoxList.from_json(b"[1]") == [1]


def test_star_import_has_every_public_name():
    public = {name for name in vars(box) if not name.startswith("_") and not inspect.ismodule(vars(box)[name])}
    assert public == set(box.__all__)


def test_ddbox_is_an_sbox():
    assert isinstance(DDBox(a=1), SBox)
