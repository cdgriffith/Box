#!/usr/bin/env python
# -*- coding: utf-8 -*-
from pathlib import Path
from typing import Any

import pytest

from box import Box, BoxError, BoxList, box_from_file, box_from_string
from test.common import test_root


class TestFromFile:
    def test_empty_yaml_list_round_trip(self, tmp_path):
        rows = BoxList()
        path = tmp_path / "rows.yaml"
        rows.to_yaml(filename=path)
        for result in (box_from_string(rows.to_yaml(), string_type="yaml"), box_from_file(path)):
            assert isinstance(result, BoxList)
            assert result == []

    @pytest.mark.parametrize("document", ["0", "false", "''"])
    def test_yaml_falsy_scalars_are_not_containers(self, document):
        with pytest.raises(BoxError):
            Box.from_yaml(document)
        with pytest.raises(BoxError):
            BoxList.from_yaml(document)

    def test_yaml_empty_containers_keep_their_type(self):
        assert isinstance(box_from_string("{}", string_type="yaml"), Box)
        with pytest.raises(BoxError):
            Box.from_yaml("[]")
        with pytest.raises(BoxError):
            BoxList.from_yaml("{}")

    def test_yaml_null_document(self):
        assert Box.from_yaml("null") == {}
        assert BoxList.from_yaml("null") == []

    def test_from_all(self):
        assert isinstance(box_from_file(Path(test_root, "data", "json_file.json")), Box)
        assert isinstance(box_from_file(Path(test_root, "data", "toml_file.tml")), Box)
        assert isinstance(box_from_file(Path(test_root, "data", "yaml_file.yaml")), Box)
        assert isinstance(box_from_file(Path(test_root, "data", "json_file.json"), file_type="json"), Box)
        assert isinstance(box_from_file(Path(test_root, "data", "toml_file.tml"), file_type="toml"), Box)
        assert isinstance(box_from_file(Path(test_root, "data", "yaml_file.yaml"), file_type="yaml"), Box)
        assert isinstance(box_from_file(Path(test_root, "data", "json_list.json")), BoxList)
        assert isinstance(box_from_file(Path(test_root, "data", "yaml_list.yaml")), BoxList)
        assert isinstance(box_from_file(Path(test_root, "data", "msgpack_file.msgpack")), Box)
        assert isinstance(box_from_file(Path(test_root, "data", "msgpack_list.msgpack")), BoxList)
        assert isinstance(box_from_file(Path(test_root, "data", "csv_file.csv")), BoxList)

    def test_from_file_box_options_csv(self):
        bl = box_from_file(Path(test_root, "data", "csv_file.csv"), frozen_box=True)
        assert bl[1].Name == "Sam"
        with pytest.raises(BoxError):
            bl[1].Name = "Pat"

    def test_bad_file(self):
        with pytest.raises(BoxError):
            box_from_file(Path(test_root, "data", "bad_file.txt"), file_type="json")
        with pytest.raises(BoxError):
            box_from_file(Path(test_root, "data", "bad_file.txt"), file_type="toml")
        with pytest.raises(BoxError):
            box_from_file(Path(test_root, "data", "bad_file.txt"), file_type="yaml")
        with pytest.raises(BoxError):
            box_from_file(Path(test_root, "data", "bad_file.txt"), file_type="msgpack")
        with pytest.raises(BoxError):
            box_from_file(Path(test_root, "data", "bad_file.txt"), file_type="unknown")
        with pytest.raises(BoxError):
            box_from_file(Path(test_root, "data", "bad_file.txt"))
        with pytest.raises(BoxError):
            box_from_file("does not exist")

    def test_from_string_all(self):
        with open(Path(test_root, "data", "json_file.json"), "r") as f:
            box_from_string(f.read())

        with open(Path(test_root, "data", "toml_file.tml"), "r", encoding="utf-8") as f:
            box_from_string(f.read(), string_type="toml")

        with open(Path(test_root, "data", "yaml_file.yaml"), "r") as f:
            box_from_string(f.read(), string_type="yaml")


class TestFromStringLikeFromFile:
    TEXTS = {
        "json": '{"a.b": 1}',
        "JSN": '[{"a": {"b": 1}}]',
        "YAML": "a: {b: 1}",
        ".yml": "- a: {b: 1}",
        "toml": "a.b = 1",
        "Tml": "[a]\nb = 1",
        "toon": "a:\n  b: 1",
        "csv": "a,b\n1,2\n",
        "CSV": "",
        "yaml": "",
    }

    @pytest.mark.parametrize("kind", TEXTS)
    def test_same_result(self, tmp_path, kind):
        path = tmp_path / "file.txt"
        path.write_text(self.TEXTS[kind])
        several: list[dict[str, Any]] = [{}, {"box_dots": True, "default_box": True}, {"frozen_box": True}]
        for options in several:
            from_string = box_from_string(self.TEXTS[kind], kind, **options)
            from_file = box_from_file(path, file_type=kind, **options)
            assert from_string == from_file and type(from_string) is type(from_file)
        if kind.lower() != "csv":
            assert box_from_string("a: {b: 1}", "yaml", box_dots=True)["a.b"] == 1

    def test_parser_options(self):
        assert box_from_string('{"a": 1}\n{"a": 2}', multiline=True) == [{"a": 1}, {"a": 2}]
        assert box_from_string("a;b\n1;2\n", "csv", delimiter=";") == [{"a": "1", "b": "2"}]

    def test_unknown_options(self, tmp_path):
        with pytest.raises(TypeError, match="box_dot"):
            box_from_string("{}", box_dot=True)
        with pytest.raises(TypeError, match="filename"):
            box_from_string("{}", filename=tmp_path / "other.json")
        for kind in ("msgpack", "pack", "xml", None):
            with pytest.raises(BoxError, match=f"Unsupported string_type of {kind}"):
                box_from_string("{}", kind)  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
