#!/usr/bin/env python
# -*- coding: utf-8 -*-
import codecs

import pytest

from box import Box, BoxError, BoxList, box_from_file, box_from_string


@pytest.mark.parametrize("encoding", ["utf-8", "UTF8", "utf_8", "utf-8-sig"])
def test_json_files_with_a_byte_order_mark(tmp_path, encoding):
    path = tmp_path / "file.json"
    path.write_bytes(codecs.BOM_UTF8 + '{"a": "é"}'.encode())
    assert Box.from_json(filename=path, encoding=encoding) == {"a": "é"}
    assert box_from_file(path, encoding=encoding) == {"a": "é"}
    assert BoxList.from_json(filename=path, encoding=encoding, multiline=True) == [{"a": "é"}]
    path.write_bytes(codecs.BOM_UTF8 + b'[{"a": 1}]')
    assert box_from_file(path, encoding=encoding) == [{"a": 1}]


@pytest.mark.parametrize("encoding", ["utf-8", "UTF8", "utf-8-sig"])
def test_toml_and_csv_files_with_a_byte_order_mark(tmp_path, encoding):
    path = tmp_path / "file.toml"
    path.write_bytes(codecs.BOM_UTF8 + 'name = "é"\n'.encode())
    assert Box.from_toml(filename=path, encoding=encoding) == box_from_file(path, encoding=encoding) == {"name": "é"}
    path = tmp_path / "file.csv"
    path.write_bytes(codecs.BOM_UTF8 + "id,name\n1,é\n".encode())
    for rows in (BoxList.from_csv(filename=path, encoding=encoding), box_from_file(path, encoding=encoding)):
        assert rows == [{"id": "1", "name": "é"}]


def test_errors_say_what_is_wrong(tmp_path):
    path = tmp_path / "file.json"
    path.write_text('{"a": 1,\n "b"}')
    with pytest.raises(BoxError, match="File is not JSON as expected: .* line 2 column 5"):
        box_from_file(path)
    with pytest.raises(BoxError, match="File is not JSON as expected: .* line 2 column 5"):
        box_from_string('{"a": 1,\n "b"}')
    with pytest.raises(BoxError, match="File is not TOML as expected: .*line 1, column"):
        box_from_string("a = 1 b", "toml")


def test_strings_with_a_byte_order_mark():
    # A string read from a BOM file with plain utf-8 keeps the mark; the
    # string forms should accept it just like the filename forms do.
    assert Box.from_json("\ufeff{\"a\": 1}") == {"a": 1}
    assert BoxList.from_json("\ufeff{\"a\": 1}\n{\"a\": 2}\n", multiline=True) == [{"a": 1}, {"a": 2}]
    assert Box.from_toml("\ufeffname = \"é\"\n") == {"name": "é"}
    assert BoxList.from_csv("\ufeffid,name\n1,é\n") == [{"id": "1", "name": "é"}]
    assert box_from_string("\ufeff{\"a\": 1}") == {"a": 1}
