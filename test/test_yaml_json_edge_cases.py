#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""JSON, YAML and msgpack edge cases, and how box_from_file and box_from_string pick and report them."""

import copy
import json
from datetime import datetime, timedelta, timezone

import pytest

import box.converters as converters
from box import Box, BoxError, BoxList, box_from_file, box_from_string
from box.exceptions import BoxValueError

needs_ruamel = pytest.mark.skipif(not converters.ruamel_available, reason="ruamel.yaml is not installed")


@pytest.fixture(params=["ruamel", "pyyaml"])
def backend(request, monkeypatch):
    if not getattr(converters, f"{request.param}_available"):
        pytest.skip(f"{request.param} is not installed")
    if request.param == "pyyaml":
        monkeypatch.setattr(converters, "ruamel_available", False)


class TestFromFileErrors:
    DATA = {"my key": 1, "my-key": 2, "n": "x"}

    @pytest.mark.parametrize("fmt", ["json", "yaml", "msgpack", "toon"])
    @pytest.mark.parametrize("nested", [False, True])
    def test_box_errors_are_not_replaced(self, tmp_path, fmt, nested):
        path = tmp_path / f"data.{fmt}"
        getattr(BoxList([self.DATA]) if nested else Box(self.DATA), f"to_{fmt}")(filename=path)
        with pytest.raises(BoxError, match="Duplicate conversion attributes"):
            box_from_file(path, box_duplicates="error")
        with pytest.raises(BoxValueError, match="Cannot convert x"):
            box_from_file(path, box_recast={"n": int})

    @pytest.mark.parametrize("fmt", ["json", "yaml", "msgpack", "toon"])
    def test_scalar_documents(self, tmp_path, fmt):
        import msgpack

        path = tmp_path / f"data.{fmt}"
        path.write_bytes(msgpack.packb(1) if fmt == "msgpack" else b"1")
        with pytest.raises(BoxError, match="not returned as a list"):
            box_from_file(path)
        if fmt != "msgpack":
            with pytest.raises(BoxError, match="not returned as a list"):
                box_from_string("1", string_type=fmt)

    def test_yaml_value_the_parser_cannot_convert(self, tmp_path):
        path = tmp_path / "data.yaml"
        path.write_text("released: 2024-13-45\n")
        with pytest.raises(BoxError, match="not YAML"):
            box_from_file(path)
        with pytest.raises(BoxError, match="not YAML"):
            box_from_string("released: 2024-13-45", string_type="yaml")

    def test_wrong_encoding_is_reported_as_such(self, tmp_path):
        path = tmp_path / "data.yaml"
        path.write_bytes("a: é".encode("latin-1"))
        with pytest.raises(UnicodeDecodeError):
            box_from_file(path)
        assert box_from_file(path, encoding="latin-1") == {"a": "é"}

    @pytest.mark.parametrize("fmt", ["json", "yaml", "toon"])
    def test_box_from_string_without_content(self, fmt):
        with pytest.raises(BoxError, match="requires a string or filename"):
            box_from_string(None, string_type=fmt)  # ty: ignore[invalid-argument-type]


class TestJson:
    def test_decoder_class(self, tmp_path):
        class Decoder(json.JSONDecoder):
            def __init__(self, **kwargs):
                super().__init__(parse_int=str, **kwargs)

        path = tmp_path / "data.json"
        path.write_text('{"a": 1}')
        assert Box.from_json('{"a": 1}', cls=Decoder) == {"a": "1"}
        assert BoxList.from_json("[1]", cls=Decoder, box_dots=True) == ["1"]
        assert box_from_file(path, cls=Decoder) == {"a": "1"}

    @pytest.mark.parametrize("multiline", [False, True])
    def test_file_that_cannot_be_created(self, tmp_path, multiline):
        with pytest.raises(BoxError, match="Could not create file"):
            BoxList([1]).to_json(filename=tmp_path / "missing" / "data.json", multiline=multiline)


class TestYamlLoading:
    def test_empty_string_is_an_empty_document(self, backend, tmp_path):
        path = tmp_path / "data.yaml"
        path.write_text("")
        assert Box.from_yaml("") == Box.from_yaml(filename=path) == Box()
        assert BoxList.from_yaml("") == BoxList.from_yaml(filename=path) == BoxList()
        assert box_from_string("", string_type="yaml") == box_from_file(path) == Box()
        with pytest.raises(BoxError, match="requires a string or filename"):
            Box.from_yaml()

    def test_timestamps_are_datetimes(self, backend):
        text = "a: 2001-12-14T21:59:43.10-05:00\nb: 2001-12-15T02:59:43Z\n2001-12-15T02:59:43Z: key\n"
        loaded = Box.from_yaml(text, conversion_box=False)
        expected = datetime(2001, 12, 14, 21, 59, 43, 100000, timezone(timedelta(hours=-5)))
        for value in (loaded, copy.deepcopy(loaded), Box.from_yaml(loaded.to_yaml(), conversion_box=False)):
            assert value.a == expected
            assert type(value.a) is datetime
            assert value.b == datetime(2001, 12, 15, 2, 59, 43, tzinfo=timezone.utc)
            assert type(list(value)[2]) is datetime
        assert Box.from_msgpack(Box(a=loaded.a).to_msgpack(datetime=True), timestamp=3) == {"a": expected}

    def test_str_tag_is_a_string(self, backend):
        loaded = Box.from_yaml("port: !!str 8080\n!!str 1: key\ntext: !!str |\n  lit\nempty: !!str\n")
        assert loaded.to_dict() == {"port": "8080", "1": "key", "text": "lit\n", "empty": ""}
        assert json.loads(loaded.to_json()) == loaded
        assert Box.from_yaml(loaded.to_yaml()) == loaded

    @needs_ruamel
    def test_plain_equals_sign_is_a_string(self):
        assert Box.from_yaml("op: =\n").to_dict() == {"op": "="}
        assert Box.from_yaml(Box(op="=").to_yaml()) == {"op": "="}

    @needs_ruamel
    def test_other_tags_are_kept(self):
        assert Box.from_yaml("a: !env &x HOME\nb: *x\n").to_yaml() == "a: &id001 !env HOME\nb: *id001\n"


@needs_ruamel
class TestRuamelTypes:
    @pytest.mark.filterwarnings("error")
    @pytest.mark.parametrize("value", ["{}", "'{}'", "|\n  {}", ">\n  {}", "!env {}", "!!set {{{}: null}}"])
    def test_same_anchor_in_two_documents(self, value):
        attrs = {"preserve_quotes": True}
        one = Box.from_yaml(f"a: &x {value.format('one')}\nb: *x\n", ruamel_attrs=attrs)
        two = Box.from_yaml(f"a: &x {value.format('two')}\nb: *x\n", ruamel_attrs=attrs)
        mixed = Box(a=one.a, c=two.a, b=one.b, d=two.b)

        loaded = Box.from_yaml(mixed.to_yaml())

        assert [str(v) for v in loaded.values()] == [str(v) for v in mixed.values()]

    def test_string_formatting_is_kept(self):
        text = "lit: |\n  one\n  two\nfold: >\n  one\n  two\n"
        assert Box.from_yaml(text).to_yaml() == text

    @pytest.mark.parametrize("ruamel_typ", ["safe", "unsafe"])
    def test_other_dumpers_write_round_trip_types(self, ruamel_typ, tmp_path):
        text = "lit: |\n  one\nfold: >\n  two\nanchor: &x three\nalias: *x\nset: !!set {b: null}\na: 1\n"
        loaded = Box.from_yaml(text)
        plain = {"lit": "one\n", "fold": "two\n", "anchor": "three", "alias": "three", "set": {"b"}, "a": 1}
        out = loaded.to_yaml(ruamel_typ=ruamel_typ)
        assert out == Box(plain).to_yaml(ruamel_typ=ruamel_typ)
        assert Box.from_yaml(out, ruamel_typ="safe") == plain
        assert list(Box.from_yaml(loaded.to_yaml(ruamel_typ=ruamel_typ, sort_keys=True))) == sorted(plain)
        loaded.to_yaml(filename=tmp_path / "data.yaml", ruamel_typ=ruamel_typ)
        assert (tmp_path / "data.yaml").read_text() == out


@needs_ruamel
def test_yaml_set_keeps_its_order():
    """Documented: the type of ruamel.yaml, not a set"""
    text = "t: !!set\n  z:\n  a:\n  m:\n"
    bx = Box.from_yaml(text)
    assert type(bx.t).__name__ == "CommentedSet" and bx.t == {"a", "m", "z"} and not isinstance(bx.t, set)
    assert [line.strip(" ?:") for line in bx.to_yaml().splitlines()[1:]] == ["z", "a", "m"]
    assert type(Box.from_yaml(text, ruamel_typ="safe").t) is set
