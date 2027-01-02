#!/usr/bin/env python
# -*- coding: utf-8 -*-
import tomllib
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Any

import pytest

from box import Box, BoxError, BoxList, box_from_file, converters
from test.common import MissingTime


@pytest.fixture(params=["tomli_w", "toml"])
def toml_writer(request, monkeypatch):
    """Run a test with each library to_toml can use"""
    library = pytest.importorskip(request.param)
    monkeypatch.setattr(converters, "toml_write_library", library)
    return request.param


@pytest.mark.skipif(converters.toml_write_library is None, reason="no TOML writer is installed")
class TestTomlWriters:
    @pytest.mark.parametrize("frozen", [False, True])
    @pytest.mark.parametrize(
        "value",
        [
            [{"host": "a", "port": 1}, {"host": "b"}],
            ({"host": "a"},),
            [[{"a": 1}], [{"b": {"c": [{"d": 1}]}}]],
            [1, {"a": 1}, [2]],
            [{"a": 1}, [2]],
            [{"a": {}}, {}],
            [{"a": [{"b": {"c d": {}}}]}],
            {"a": [], "b": {}, "c": [[], [1, [2]]]},
        ],
    )
    def test_nested_values(self, toml_writer, value, frozen):
        box = Box({"v": value, "t": {"v": value}}, frozen_box=frozen)
        # JSON writes tuples as lists too, so this is the data with nothing lost
        assert Box.from_toml(box.to_toml()) == Box.from_json(box.to_json())
        box_list = BoxList([value], frozen_box=frozen)
        assert BoxList.from_toml(box_list.to_toml()) == BoxList.from_json(box_list.to_json())

    @pytest.mark.parametrize(
        "text",
        ["C:\\x86\\bin", "D:\\apps\\x64", "a\\x41", "\x1b[0m", "\x00", "\x7f", "\x80", "\"'\\", "a\r\n\tb", "é\u2028"],
    )
    def test_strings(self, toml_writer, text, tmp_path):
        box = Box({"v": text, "l": [text, {"v": text}]})
        assert Box.from_toml(box.to_toml()) == box
        box.to_toml(filename=tmp_path / "out.toml")
        assert Box.from_toml(filename=tmp_path / "out.toml") == box

    def test_subclasses_of_builtins(self, toml_writer):
        class Text(str):
            pass

        class Number(int):
            pass

        box = Box({"s": Text("ab"), "n": Number(3), "l": [Text("ab"), Number(3)]})
        assert tomllib.loads(box.to_toml()) == {"s": "ab", "n": 3, "l": ["ab", 3]}

    @pytest.mark.skipif(not converters.ruamel_available, reason="ruamel.yaml is not installed")
    def test_yaml_to_toml(self, toml_writer):
        box = Box.from_yaml("block: |\n  text\nwhen: 2020-01-02T03:04:05Z\n")
        assert tomllib.loads(box.to_toml()) == tomllib.loads('block = "text\\n"\nwhen = 2020-01-02T03:04:05Z')

    @pytest.mark.parametrize("key", [1, 1.5, True, None, (1, 2), b"a"])
    def test_keys_have_to_be_strings(self, toml_writer, key):
        with pytest.raises(TypeError, match="TOML keys have to be strings.*, at t"):
            Box({"t": {key: 1}}).to_toml()

    @pytest.mark.parametrize(
        "value",
        [
            PurePosixPath("/etc"),
            1j,
            {1},
            frozenset(),
            b"ab",
            bytearray(b"a"),
            range(2),
            object(),
            iter("ab"),
            MissingTime(1, 1, 1),
        ],
    )
    def test_values_toml_has_no_type_for(self, toml_writer, value, tmp_path):
        path = tmp_path / "out.toml"
        path.write_text("old")
        for data in ({"v": value}, {"v": {"w": [{"x": value}]}}, {"v": [1, [value]]}, {"v": [{"x": 1}, value]}):
            for frozen in (False, True):
                with pytest.raises(TypeError, match="not TOML serializable"):
                    Box(data, frozen_box=frozen).to_toml(filename=path)
        with pytest.raises(TypeError, match="not TOML serializable"):
            BoxList([value]).to_toml()
        assert path.read_text() == "old"

    def test_values_toml_has_a_type_for(self, toml_writer):
        when = datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        box = Box(a=[True, 1, 1.5, "x"], b=when, c=when.date(), d=when.time(), e=Decimal("1.5"), f=float("inf"))
        assert Box.from_toml(box.to_toml()) == box
        with pytest.raises(ValueError, match="offset times"):
            Box(t=when.timetz()).to_toml()

    def test_mappings_that_are_no_dicts(self, toml_writer):
        box = Box(a=MappingProxyType({"b": 1, "c": {"d": 2}}), l=[MappingProxyType({"x": 1})])
        assert Box.from_toml(box.to_toml()) == {"a": {"b": 1, "c": {"d": 2}}, "l": [{"x": 1}]}
        bad_tables: list[dict[Any, Any]] = [{"n": None}, {1: 2}]
        for bad in bad_tables:
            with pytest.raises(TypeError):
                Box(a=MappingProxyType(bad)).to_toml()

    def test_keys(self, toml_writer):
        box = Box({"a b": {"": {"c.d": 1, '"': 2}}, "é": [{"x y": 1}]})
        assert Box.from_toml(box.to_toml()) == box

    def test_keys_the_toml_package_damages(self, monkeypatch):
        monkeypatch.setattr(converters, "toml_write_library", pytest.importorskip("toml"))
        for key in ("a\\x41", "\x1b", "a\n"):
            with pytest.raises(BoxError, match="tomli-w"):
                Box({"t": {key: 1}}).to_toml()

    @pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "latin-1"])
    def test_file_encoding_round_trip(self, toml_writer, encoding, tmp_path):
        path = tmp_path / "out.toml"
        box = Box({"name": "é", "text": "a\r\nb"})
        box.to_toml(filename=path, encoding=encoding)
        assert path.read_text(encoding=encoding).startswith('name = "é"')
        assert Box.from_toml(filename=path, encoding=encoding) == box
        assert box_from_file(path, encoding=encoding) == box

    def test_file_encoding_errors(self, toml_writer, tmp_path):
        path = tmp_path / "out.toml"
        path.write_text("old")
        with pytest.raises(UnicodeEncodeError):
            Box(a="é").to_toml(filename=path, encoding="ascii")
        assert path.read_text() == "old"
        Box(a="é").to_toml(filename=path, encoding="ascii", errors="replace")
        assert path.read_text() == 'a = "?"\n'


class TestTomlReader:
    def test_file_encoding(self, tmp_path):
        path = tmp_path / "in.toml"
        path.write_bytes(b'\xef\xbb\xbftoml = ["a"]\r\ntext = """a\r\nb"""\r\n')
        assert Box.from_toml(filename=path, encoding="utf-8-sig") == {"toml": ["a"], "text": "a\nb"}
        assert BoxList.from_toml(filename=path, encoding="utf-8-sig") == ["a"]

    def test_file_errors(self, tmp_path):
        path = tmp_path / "in.toml"
        path.write_bytes(b'a = "x\xff"\n')
        with pytest.raises(UnicodeDecodeError):
            Box.from_toml(filename=path)
        assert Box.from_toml(filename=path, errors="replace").a == "x\ufffd"

    def test_bare_carriage_return_is_still_invalid(self, tmp_path):
        path = tmp_path / "in.toml"
        path.write_bytes(b"a = 1\rb = 2\n")
        with pytest.raises(tomllib.TOMLDecodeError):
            Box.from_toml(filename=path)


def test_csv_of_frozen_rows_has_no_box_repr():
    rows = [{"a": {"b": 1}, "c": ({"d": 2},)}]
    for box_list in (BoxList(rows), BoxList(rows, frozen_box=True), BoxList(rows, modify_tuples_box=True)):
        assert BoxList.from_csv(box_list.to_csv()) == [{"a": "{'b': 1}", "c": "({'d': 2},)"}]


class TestCsvFieldnames:
    ROWS = [{"id": 1, "name": "Ada", "x": 0}, {"id": 2, "name": "Bo", "x": {"y": 1}}]

    @pytest.mark.parametrize("options", [{}, {"frozen_box": True}, {"box_dots": True}])
    def test_columns_and_their_order(self, options, tmp_path):
        rows, path = BoxList(self.ROWS, **options), tmp_path / "out.csv"
        for fieldnames in (["name", "id"], ("name", "id"), iter(["name", "id"])):
            assert rows.to_csv(fieldnames=fieldnames, extrasaction="ignore") == "name,id\r\nAda,1\r\nBo,2\r\n"
        rows.to_csv(filename=path, fieldnames=["x"], extrasaction="ignore", lineterminator="\n")
        assert path.read_text() == "x\n0\n{'y': 1}\n"

    def test_rules_of_dict_writer(self):
        rows = BoxList([{"id": 1, "x": 0}, {"id": 2}])
        assert rows.to_csv(fieldnames=["id", "x"], restval="-") == "id,x\r\n1,0\r\n2,-\r\n"
        with pytest.raises(ValueError, match="'x'"):
            rows.to_csv(fieldnames=["id"])

    def test_empty_list(self):
        assert BoxList().to_csv(fieldnames=["id"]) == "id\r\n"
        assert BoxList.from_csv(BoxList().to_csv(fieldnames=["id"])) == []
        with pytest.raises(BoxError):
            BoxList().to_csv(fieldnames=None)

    @pytest.mark.parametrize("bad", [1, "text", [1], None])
    def test_items_have_to_be_dicts(self, bad):
        with pytest.raises(BoxError, match="dictionaries"):
            BoxList([{"id": 1}, bad]).to_csv(fieldnames=["id"], extrasaction="ignore")
