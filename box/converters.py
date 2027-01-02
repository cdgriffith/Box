#!/usr/bin/env python
# -*- coding: utf-8 -*-
from __future__ import annotations

# Abstract converter functions for use in any Box class
import csv
import json
import tomllib
from io import BytesIO, StringIO, TextIOWrapper
from os import PathLike
from pathlib import Path
from typing import Any, cast

from box.exceptions import BoxError

pyyaml_available = True
ruamel_available = True
msgpack_available = True

try:
    from ruamel.yaml import YAML, version_info
    from ruamel.yaml.comments import CommentedSet
except ImportError:  # pragma: no cover (depends on installed packages)
    ruamel_available = False
else:
    if cast(tuple, version_info)[1] < 17:  # pragma: no cover (depends on installed packages)
        ruamel_available = False

try:
    import yaml
except ImportError:  # pragma: no cover (depends on installed packages)
    pyyaml_available = False

_MUTABLE_SETS: tuple[type, ...] = (set, CommentedSet) if ruamel_available else (set,)

MISSING_PARSER_ERROR = "No YAML Parser available, please install ruamel.yaml>=0.17 or PyYAML"

toml_write_library: Any | None = None

__all__ = [
    "_to_json",
    "_to_yaml",
    "_to_toml",
    "_to_csv",
    "_to_msgpack",
    "_to_toon",
    "_from_json",
    "_from_yaml",
    "_from_toml",
    "_from_csv",
    "_from_msgpack",
    "_from_toon",
]


# Reading uses tomllib, which is always available on the supported Python versions (3.11+)
toml_read_library = tomllib
toml_decode_error = tomllib.TOMLDecodeError


class BoxTomlDecodeError(BoxError, tomllib.TOMLDecodeError):
    """Toml Decode Error"""


# Writing needs tomli-w, or the older toml package as a fallback
try:
    import tomli_w
except ImportError:  # pragma: no cover (depends on installed packages)
    try:
        import toml
    except ImportError:
        pass
    else:
        toml_write_library = toml
else:
    toml_write_library = tomli_w


try:
    import msgpack
except ImportError:
    msgpack = None
    msgpack_available = False

toon_available = True

try:
    from toon_format import decode as toon_decode
    from toon_format import encode as toon_encode
except ImportError:
    toon_available = False

yaml_available = pyyaml_available or ruamel_available


def _can_freeze(value, intact_types=None):
    if intact_types and isinstance(value, intact_types):
        return False
    if isinstance(value, tuple):
        return any(_can_freeze(item, intact_types) for item in value)
    return isinstance(value, (*_MUTABLE_SETS, bytearray))


def _frozen_value(value, intact_types=None):
    """The form a frozen Box stores: sets and bytearrays, also inside tuples, become frozenset and bytes"""
    if not _can_freeze(value, intact_types):
        return value
    if isinstance(value, tuple):
        if type(value) is not tuple and not hasattr(value, "_make"):
            return value  # A tuple subclass may not accept its items as its only argument
        items = [_frozen_value(item, intact_types) for item in value]
        return tuple(items) if type(value) is tuple else value._make(items)
    return bytes(value) if isinstance(value, bytearray) else frozenset(value)


def _represent_frozensets_as_sets(representer):
    """Write a frozenset, as a frozen Box stores its sets, the same as a set unless the user registered another way"""
    representers = representer.yaml_representers
    if set in representers and frozenset not in representers:
        representer.yaml_representers = {
            **representers,
            frozenset: lambda rep, data: rep.yaml_representers[set](rep, set(data)),
        }


if pyyaml_available:  # pragma: no branch (depends on installed packages)
    _MAP_TAG = "tag:yaml.org,2002:map"
    _SEQ_TAG = "tag:yaml.org,2002:seq"
    _TUPLE_TAG = "tag:yaml.org,2002:python/tuple"

    class _BoxYamlDumper(yaml.Dumper):
        """
        PyYAML's default Dumper, writing tuple values as plain sequences as ruamel.yaml does. A frozen Box
        stores its lists as tuples, and the "!!python/tuple" tag cannot be read back by from_yaml.
        """

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            _represent_frozensets_as_sets(self)

        def serialize(self, node):
            _untag_tuple_values(node)
            super().serialize(node)

    def _untag_tuple_values(root):
        """
        Turn the tuple nodes reached through plain mappings and sequences into sequence nodes. Mapping keys
        (a list cannot be a key) and the contents of any other tagged object keep their tags.
        """
        tuples = []
        kept = set()
        seen = set()
        stack = [(root, False)]
        while stack:
            node, keep = stack.pop()
            if (id(node), keep) in seen:
                continue
            seen.add((id(node), keep))
            if keep:
                kept.add(id(node))
            elif node.tag == _TUPLE_TAG:
                tuples.append(node)
            keep = keep or node.tag not in (_MAP_TAG, _SEQ_TAG, _TUPLE_TAG)
            if isinstance(node, yaml.MappingNode):
                for key_node, value_node in node.value:
                    stack += [(key_node, True), (value_node, keep)]
            elif isinstance(node, yaml.SequenceNode):
                stack += [(child, keep) for child in node.value]
        for node in tuples:
            if id(node) not in kept:
                node.tag = _SEQ_TAG


BOX_PARAMETERS = (
    "default_box",
    "default_box_attr",
    "default_box_none_transform",
    "default_box_create_on_get",
    "frozen_box",
    "camel_killer_box",
    "camel_killer_box_keep_keys",
    "conversion_box",
    "modify_tuples_box",
    "box_safe_prefix",
    "box_duplicates",
    "box_intact_types",
    "box_dots",
    "box_dots_exclude",
    "box_recast",
    "box_class",
    "box_namespace",
)


def _exists(filename: str | PathLike, create: bool = False) -> Path:
    path = Path(filename)
    if create:
        try:
            path.touch(exist_ok=True)
        except OSError as err:
            raise BoxError(f"Could not create file {filename} - {err}")
        else:
            return path
    if not path.exists():
        raise BoxError(f'File "{filename}" does not exist')
    if not path.is_file():
        raise BoxError(f"{filename} is not a file")
    return path


def _encode_text(text: str, encoding: str, errors: str, newline: str | None = None) -> bytes:
    """The bytes a file opened with these options would hold after writing ``text``"""
    out = BytesIO()
    stream = TextIOWrapper(out, encoding=encoding, errors=errors, newline=newline)
    stream.write(text)
    stream.flush()
    return out.getvalue()


def _write_file(filename: str | PathLike, data: bytes) -> None:
    """Only takes finished output, as opening the file first would empty it before a conversion that then fails"""
    _exists(filename, create=True).write_bytes(data)


def _to_json(
    obj, filename: str | PathLike | None = None, encoding: str = "utf-8", errors: str = "strict", **json_kwargs
):
    json_kwargs.setdefault("ensure_ascii", False)
    if filename:
        with StringIO() as string_stream:
            json.dump(obj, string_stream, **json_kwargs)
            _write_file(filename, _encode_text(string_stream.getvalue(), encoding, errors))
    else:
        return json.dumps(obj, **json_kwargs)


def _from_json(
    json_string: str | None = None,
    filename: str | PathLike | None = None,
    encoding: str = "utf-8",
    errors: str = "strict",
    multiline: bool = False,
    **kwargs,
):
    if filename:
        with open(filename, "r", encoding=encoding, errors=errors) as f:
            if multiline:
                data = [
                    json.loads(line.strip(), **kwargs)
                    for line in f
                    if line.strip() and not line.strip().startswith("#")
                ]
            else:
                data = json.load(f, **kwargs)
    elif json_string or (multiline and json_string is not None):
        if multiline:
            data = [
                json.loads(line.strip(), **kwargs)
                for line in StringIO(json_string, newline=None)
                if line.strip() and not line.strip().startswith("#")
            ]
        else:
            data = json.loads(json_string, **kwargs)
    else:
        raise BoxError("from_json requires a string or filename")
    return data


def _to_yaml(
    obj,
    filename: str | PathLike | None = None,
    default_flow_style: bool = False,
    encoding: str = "utf-8",
    errors: str = "strict",
    ruamel_typ: str = "rt",
    ruamel_attrs: dict | None = None,
    width: int = 120,
    sort_keys: bool = False,
    **yaml_kwargs,
):
    """
    Keys are written in insertion order. ``sort_keys=True`` sorts them alphabetically instead
    (PyYAML and the ruamel ``safe`` / ``unsafe`` dumpers, the default ruamel ``rt`` dumper never sorts).
    """
    if not ruamel_available and not pyyaml_available:
        raise BoxError(MISSING_PARSER_ERROR)
    if not ruamel_attrs:
        ruamel_attrs = {}

    def ruamel_dump(stream):
        yaml_dumper = YAML(typ=ruamel_typ)
        yaml_dumper.default_flow_style = default_flow_style
        yaml_dumper.width = width
        if hasattr(yaml_dumper.representer, "sort_base_mapping_type_on_output"):  # pragma: no branch (older ruamel)
            yaml_dumper.representer.sort_base_mapping_type_on_output = sort_keys
        for attr, value in ruamel_attrs.items():
            setattr(yaml_dumper, attr, value)
        _represent_frozensets_as_sets(yaml_dumper.representer)
        return yaml_dumper.dump(obj, stream=stream, **yaml_kwargs)

    if ruamel_available:
        with StringIO() as string_stream:
            ruamel_dump(string_stream)
            text = string_stream.getvalue()
    else:
        yaml_kwargs.setdefault("Dumper", _BoxYamlDumper)
        text = yaml.dump(obj, default_flow_style=default_flow_style, width=width, sort_keys=sort_keys, **yaml_kwargs)
    if not filename:
        return text
    _write_file(filename, _encode_text(text, encoding, errors))


def _ruamel_to_builtin(obj):
    """Convert ruamel.yaml numeric and boolean scalar types to plain Python builtins.

    ScalarFloat/ScalarInt survive Box.to_dict() and break serializers
    that only accept builtin float/int (issue #264).

    Only numbers and booleans are converted. ruamel string types (literal and folded
    blocks, quoted strings) are left alone so to_yaml keeps their formatting, and
    ScalarBoolean (used for anchored booleans) is not an int subclass, so it is checked
    explicitly rather than falling through to int.
    """
    if isinstance(obj, dict):
        return {_ruamel_to_builtin(k): _ruamel_to_builtin(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_ruamel_to_builtin(v) for v in obj]
    if type(obj).__module__.startswith("ruamel"):
        from ruamel.yaml.scalarbool import ScalarBoolean

        if isinstance(obj, (bool, ScalarBoolean)):
            return bool(obj)
        if isinstance(obj, int):
            return int(obj)
        if isinstance(obj, float):
            return float(obj)
    return obj


def _from_yaml(
    yaml_string: str | None = None,
    filename: str | PathLike | None = None,
    encoding: str = "utf-8",
    errors: str = "strict",
    ruamel_typ: str = "rt",
    ruamel_attrs: dict | None = None,
    **kwargs,
):
    return _ruamel_to_builtin(
        _load_yaml(yaml_string, filename, encoding, errors, ruamel_typ=ruamel_typ, ruamel_attrs=ruamel_attrs, **kwargs)
    )


def _from_yaml_with_comments(*args, **kwargs):
    """Like _from_yaml, also returning the comments found in the document (see box.comments)."""
    from box.comments import extract_comments

    raw = _load_yaml(*args, **kwargs)
    return _ruamel_to_builtin(raw), extract_comments(raw)


def _load_yaml(
    yaml_string: str | None = None,
    filename: str | PathLike | None = None,
    encoding: str = "utf-8",
    errors: str = "strict",
    ruamel_typ: str = "rt",
    ruamel_attrs: dict | None = None,
    **kwargs,
):
    """Load YAML as the parser returns it (ruamel round trip types included)."""
    if not ruamel_attrs:
        ruamel_attrs = {}
    if filename:
        _exists(filename)
        with open(filename, "r", encoding=encoding, errors=errors) as f:
            if ruamel_available:
                yaml_loader = YAML(typ=ruamel_typ)
                for attr, value in ruamel_attrs.items():
                    setattr(yaml_loader, attr, value)
                data = yaml_loader.load(stream=f)
            elif pyyaml_available:
                if "Loader" not in kwargs:
                    kwargs["Loader"] = yaml.SafeLoader
                data = yaml.load(f, **kwargs)
            else:
                raise BoxError(MISSING_PARSER_ERROR)
    elif yaml_string is not None:
        if ruamel_available:
            yaml_loader = YAML(typ=ruamel_typ)
            for attr, value in ruamel_attrs.items():
                setattr(yaml_loader, attr, value)
            data = yaml_loader.load(stream=yaml_string)
        elif pyyaml_available:
            if "Loader" not in kwargs:
                kwargs["Loader"] = yaml.SafeLoader
            data = yaml.load(yaml_string, **kwargs)
        else:
            raise BoxError(MISSING_PARSER_ERROR)
    else:
        raise BoxError("from_yaml requires a string or filename")
    return data


def _check_toml_serializable(obj, path: str = "") -> None:
    """TOML has no null, and the toml package silently drops a None value instead of failing."""
    if obj is None:
        raise TypeError(f"None is not TOML serializable, at {path or 'the top level'}")
    if isinstance(obj, dict):
        for key, value in obj.items():
            _check_toml_serializable(value, f"{path}.{key}" if path else str(key))
    elif isinstance(obj, (list, tuple)):
        for index, value in enumerate(obj):
            _check_toml_serializable(value, f"{path}[{index}]")


def _to_toml(obj, filename: str | PathLike | None = None, encoding: str = "utf-8", errors: str = "strict"):
    _check_toml_serializable(obj)
    if filename:
        if toml_write_library.__name__ == "toml":  # type: ignore
            # The toml package writes text, tomli-w writes bytes
            with StringIO() as string_stream:
                toml_write_library.dump(obj, string_stream)  # type: ignore
                _write_file(filename, _encode_text(string_stream.getvalue(), encoding, errors))
        else:
            with BytesIO() as bytes_stream:
                toml_write_library.dump(obj, bytes_stream)  # type: ignore
                _write_file(filename, bytes_stream.getvalue())
    else:
        return toml_write_library.dumps(obj)  # type: ignore


def _from_toml(
    toml_string: str | None = None,
    filename: str | PathLike | None = None,
    encoding: str = "utf-8",
    errors: str = "strict",
):
    if filename:
        _exists(filename)
        with open(filename, "rb") as f:
            data = toml_read_library.load(f)
    elif toml_string is not None:
        data = toml_read_library.loads(toml_string)
    else:
        raise BoxError("from_toml requires a string or filename")
    return data


def _to_msgpack(obj, filename: str | PathLike | None = None, **kwargs):
    data = msgpack.packb(obj, **kwargs)  # ty: ignore[missing-union-attribute]
    if not filename:
        return data
    _write_file(filename, data)


def _from_msgpack(msgpack_bytes: bytes | None = None, filename: str | PathLike | None = None, **kwargs):
    if filename:
        _exists(filename)
        with open(filename, "rb") as f:
            data = msgpack.unpack(f, **kwargs)  # ty: ignore[missing-union-attribute]
    elif msgpack_bytes:
        data = msgpack.unpackb(msgpack_bytes, **kwargs)  # ty: ignore[missing-union-attribute]
    else:
        raise BoxError("from_msgpack requires a string or filename")
    return data


def _to_toon(obj, filename: str | PathLike | None = None, encoding: str = "utf-8", errors: str = "strict", **kwargs):
    text = toon_encode(obj, **kwargs)
    if not filename:
        return text
    _write_file(filename, _encode_text(text, encoding, errors))


def _from_toon(
    toon_string: str | None = None,
    filename: str | PathLike | None = None,
    encoding: str = "utf-8",
    errors: str = "strict",
    **kwargs,
):
    if filename:
        _exists(filename)
        with open(filename, "r", encoding=encoding, errors=errors) as f:
            data = toon_decode(f.read(), **kwargs)
    elif toon_string is not None:
        data = toon_decode(toon_string, **kwargs)
    else:
        raise BoxError("from_toon requires a string or filename")
    return data


def _to_csv(
    box_list, filename: str | PathLike | None = None, encoding: str = "utf-8", errors: str = "strict", **kwargs
):
    if not box_list:
        raise BoxError("BoxList must contain at least one dictionary to convert to csv")
    try:
        csv_column_names = list(box_list[0].keys())
    except AttributeError:
        raise BoxError("BoxList must contain the same dictionary structure for every item to convert to csv") from None
    columns = set(csv_column_names)
    for row in box_list:
        try:
            row_columns = set(row.keys())
        except AttributeError:
            raise BoxError(
                "BoxList must contain the same dictionary structure for every item to convert to csv"
            ) from None
        if row_columns != columns:
            raise BoxError("BoxList must contain the same dictionary structure for every item to convert to csv")

    out_data = StringIO("")
    writer = csv.DictWriter(out_data, fieldnames=csv_column_names, **kwargs)
    writer.writeheader()
    for data in box_list:
        writer.writerow(data)
    if not filename:
        return out_data.getvalue()
    _write_file(filename, _encode_text(out_data.getvalue(), encoding, errors, newline=""))


def _from_csv(
    csv_string: str | None = None,
    filename: str | PathLike | None = None,
    encoding: str = "utf-8",
    errors: str = "strict",
    **kwargs,
):
    if csv_string:
        with StringIO(csv_string, newline="") as cs:
            reader = csv.DictReader(cs, **kwargs)
            return [row for row in reader]
    if not filename:
        raise BoxError("from_csv requires a string or filename")
    _exists(filename)
    with open(filename, "r", encoding=encoding, errors=errors, newline="") as f:
        reader = csv.DictReader(f, **kwargs)
        return [row for row in reader]
