#!/usr/bin/env python
# -*- coding: utf-8 -*-
from pathlib import Path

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

        with open(Path(test_root, "data", "toml_file.tml"), "r") as f:
            box_from_string(f.read(), string_type="toml")

        with open(Path(test_root, "data", "yaml_file.yaml"), "r") as f:
            box_from_string(f.read(), string_type="yaml")
