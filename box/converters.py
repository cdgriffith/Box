#!/usr/bin/env python
# -*- coding: utf-8 -*-
from __future__ import annotations

# Abstract converter functions for use in any Box class
import codecs
import csv
import errno
import json
import operator
import re
import sys
import tomllib
from collections.abc import Mapping
from datetime import datetime, time, timedelta, timezone
from io import BytesIO, StringIO, TextIOWrapper
from os import PathLike
from pathlib import Path
from typing import Any, cast

from box.exceptions import BoxError, BoxFileNotFoundError, BoxValueError
from box.recursion import limit_recursion

pyyaml_available = True
ruamel_available = True
msgpack_available = True
_BoxEmitter: Any = None
# YAML 1.1 has these as line breaks
_UNICODE_BREAKS = re.compile("[\x85\u2028\u2029]")

try:
    from ruamel.yaml import YAML, version_info
    from ruamel.yaml.comments import CommentedSet
except ImportError:  # pragma: no cover (depends on installed packages)
    ruamel_available = False
else:
    if cast(tuple, version_info)[1] < 17:  # pragma: no cover (depends on installed packages)
        ruamel_available = False
    else:  # pragma: no branch (depends on installed packages)

        def _text_keeping(emitter):
            """ruamel's emitter without the cases where its text is loaded as something else, or not at all"""

            class BoxEmitter(emitter):
                def analyze_scalar(self, scalar):
                    analysis = super().analyze_scalar(scalar)
                    if scalar[:1] in ("?", ":"):
                        analysis.allow_flow_plain = False  # "{? a: 1}" has the key "a"
                    if not scalar.isascii() and _UNICODE_BREAKS.search(scalar):  # can be loaded as a space
                        analysis.allow_flow_plain = analysis.allow_block_plain = analysis.allow_single_quoted = False
                    return analysis

                def choose_scalar_style(self):
                    style = super().choose_scalar_style()
                    if style and self.event.style == ">":
                        text = self.analysis.scalar
                        if style == ">" and re.search(r"(^|\n)\t", text):
                            style = "|"  # a blank line would be added next to a line that starts with a tab
                        if style != ">":
                            self.analysis.scalar = text.replace("\a", "")  # ruamel marks the folds with it
                    return style

                def _write_scalar(self, write, text, split):
                    width = self.best_width
                    if not self.indent and re.search(r"(---|\.\.\.)(\s|$)", text):
                        split = False  # at the start of a line it ends the document
                    if not split:
                        self.best_width = sys.maxsize  # a key has to stay on its line
                    try:
                        write(text, split)
                    finally:
                        self.best_width = width

                def write_plain(self, text, split=True):
                    self._write_scalar(super().write_plain, text, split and "  " not in text)

                def write_single_quoted(self, text, split=True):
                    self._write_scalar(super().write_single_quoted, text, split)

                def write_double_quoted(self, text, split=True):
                    # Only folded without escaped characters, a space can be added behind one. Up to ruamel.yaml
                    # 0.18.10 also behind a line break
                    plain = text.replace("\n", "") if cast(tuple, version_info) >= (0, 18, 11) else text
                    readable = plain.isprintable() and (self.allow_unicode or plain.isascii())
                    split = split and readable and not re.search(r'[\\"]|\n ', text)
                    self._write_scalar(super().write_double_quoted, text, split)

                def write_folded(self, text, *comment):
                    width = self.best_width
                    if "\n " in f"\n{text}":
                        self.best_width = sys.maxsize  # folding a line that starts with a space changes the text
                    super().write_folded(text, *comment)
                    self.best_width = width

            return BoxEmitter

        _BoxEmitter = _text_keeping(YAML().Emitter)
        _PureEmitter = YAML(typ="safe", pure=True).Emitter
        _BOX_EMITTERS = {YAML().Emitter: _BoxEmitter, _PureEmitter: _text_keeping(_PureEmitter)}

try:
    import yaml
except ImportError:  # pragma: no cover (depends on installed packages)
    pyyaml_available = False

# The libraries' own ways to write a datetime. TimeStamp is the type ruamel.yaml loads one as
_DATETIME_REPRESENTERS: list[Any] = []
TimeStamp: Any = None
if ruamel_available:  # pragma: no branch (depends on installed packages)
    from ruamel.yaml.composer import Composer
    from ruamel.yaml.constructor import RoundTripConstructor
    from ruamel.yaml.representer import RoundTripRepresenter, SafeRepresenter
    from ruamel.yaml.timestamp import TimeStamp

    _DATETIME_REPRESENTERS += [SafeRepresenter.represent_datetime, RoundTripRepresenter.represent_datetime]
if pyyaml_available:  # pragma: no branch (depends on installed packages)
    _DATETIME_REPRESENTERS.append(yaml.representer.SafeRepresenter.represent_datetime)

_MUTABLE_SETS: tuple[type, ...] = (set, CommentedSet) if ruamel_available else (set,)
# Values that are stored as they are, whatever the options
_PLAIN_TYPES = frozenset((str, int, float, bool, type(None), bytes, complex))

MISSING_PARSER_ERROR = "No YAML Parser available, please install ruamel.yaml>=0.17 or PyYAML"

_MERGE_TAG = "tag:yaml.org,2002:merge"
# Lists of mappings with one key each, which are no mappings in the data. A "<<" in them is a key like any other
_PAIRS_TAGS = ("tag:yaml.org,2002:omap", "tag:yaml.org,2002:pairs")
# "!!str text", and a plain "=" which YAML 1.1 reserves as a tag of its own
_YAML_STRING_TAGS = ("tag:yaml.org,2002:str", "tag:yaml.org,2002:value")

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


def _frozen_value(value, intact_types=None):
    """The form a frozen Box stores: sets and bytearrays, also inside tuples, become frozenset and bytes"""
    if intact_types and isinstance(value, intact_types):
        return value
    if isinstance(value, bytearray):
        return bytes(value)
    if isinstance(value, _MUTABLE_SETS):
        return frozenset(value)
    # Another tuple subclass may not accept its items as its only argument
    if isinstance(value, tuple) and (type(value) is tuple or hasattr(value, "_make")):
        items = [item if type(item) in _PLAIN_TYPES else _frozen_item(item, intact_types) for item in value]
        if not all(map(operator.is_, items, value)):
            return getattr(type(value), "_make", tuple)(items)
    return value


_frozen_item = limit_recursion(_frozen_value)


def _write_datetimes_with_t(representer):
    """
    Write the "T" of ISO 8601 and RFC 3339 between date and time, where the YAML libraries write a space, unless the
    user registered another way
    """
    for kind in (datetime, TimeStamp):
        write: Any = representer.yaml_representers.get(kind)
        if write in _DATETIME_REPRESENTERS:

            def write_with_t(rep, data, write=write):
                node = write(rep, data)
                node.value = node.value.replace(" ", "T", 1)
                return node

            representer.yaml_representers = {**representer.yaml_representers, kind: write_with_t}


def _add_box_types(representer):
    """
    Write a frozenset, as a frozen Box stores its sets, the same as a set, a namedtuple or other tuple subclass the
    same as a tuple, and a subclass of datetime the same as a datetime, unless the user registered another way
    """
    _write_datetimes_with_t(representer)
    representers = representer.yaml_representers
    multi_representers = representer.yaml_multi_representers
    if datetime in representers and datetime not in multi_representers:
        representer.yaml_multi_representers = multi_representers = {
            **multi_representers,
            # A time that isn't equal to itself is NaT, a missing time in pandas, which no YAML parser reads
            datetime: lambda rep, data: rep.yaml_representers[datetime if data == data else type(None)](rep, data),
        }
    if tuple in representers and tuple not in multi_representers:
        representer.yaml_multi_representers = {
            **multi_representers,
            tuple: lambda rep, data: rep.yaml_representers[tuple](rep, tuple(data)),
        }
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

        def serialize(self, node):
            _untag_tuple_values(node)
            super().serialize(node)

        def analyze_scalar(self, scalar):
            analysis = super().analyze_scalar(scalar)
            if not scalar.isascii() and _UNICODE_BREAKS.search(scalar):  # loaded as a space, unless it is escaped
                analysis.allow_flow_plain = analysis.allow_block_plain = analysis.allow_single_quoted = False
            return analysis

        def write_double_quoted(self, text, split=True):
            # A line that starts behind the width was folded again at once, which added a backslash to the text
            super().write_double_quoted(text, split and (self.indent or 0) + 1 < self.best_width)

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


def _pop_box_args(kwargs: dict) -> dict:
    """Take the Box options out of the keyword arguments of a from_* method, the others are for its parser"""
    return {name: kwargs.pop(name) for name in list(kwargs) if name in BOX_PARAMETERS}


def _not_found(filename: str | PathLike, message: str) -> BoxFileNotFoundError:
    return BoxFileNotFoundError(errno.ENOENT, message, filename)


def _exists(filename: str | PathLike, create: bool = False) -> Path:
    path = Path(filename)
    if create:
        try:
            path.touch(exist_ok=True)
        except FileNotFoundError as err:
            raise _not_found(filename, f"Could not create file {filename} - {err}")
        except OSError as err:
            raise BoxError(f"Could not create file {filename} - {err}")
        else:
            return path
    if not path.exists():
        raise _not_found(filename, f'File "{filename}" does not exist')
    if not path.is_file():
        raise BoxError(f"{filename} is not a file")
    return path


def _encoding_name(encoding: str | None) -> str:
    """The standard name of an encoding, such as "utf-8" for "UTF8", or an empty string if there is none"""
    try:
        return codecs.lookup(encoding or "").name
    except LookupError:
        return ""


def _skip_bom(encoding: str) -> str:
    """The encoding to read a file with: for UTF-8 the one that skips a byte order mark at the start"""
    return "utf-8-sig" if _encoding_name(encoding) == "utf-8" else encoding


def _strip_bom(text: str) -> str:
    """Drop a byte order mark at the start of a string, as reading a file with _skip_bom does"""
    return text.removeprefix("\ufeff")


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
        try:
            f = open(filename, "r", encoding=_skip_bom(encoding), errors=errors)
        except FileNotFoundError:
            raise _not_found(filename, f'File "{filename}" does not exist')
        with f:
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
                for line in StringIO(_strip_bom(json_string), newline=None)
                if line.strip() and not line.strip().startswith("#")
            ]
        else:
            data = json.loads(_strip_bom(json_string), **kwargs)
    else:
        raise BoxError("from_json requires a string or filename")
    return data


def _plain_representer(representer):
    """
    Only the ruamel round trip dumper knows the types its loader makes, which from_yaml keeps for it. This
    lets the other dumpers write them as the plain strings and sets they stand for.
    """
    from ruamel.yaml.scalarstring import ScalarString

    class BoxRepresenter(representer):
        pass

    # The C emitter only takes exact strings
    BoxRepresenter.add_multi_representer(ScalarString, lambda self, data: self.represent_str(str(data)))
    BoxRepresenter.add_multi_representer(CommentedSet, representer.represent_set)
    return BoxRepresenter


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
        if "rt" not in ruamel_typ and hasattr(yaml_dumper.Representer, "represent_str"):
            yaml_dumper.Representer = _plain_representer(yaml_dumper.Representer)
        yaml_dumper.Emitter = _BOX_EMITTERS.get(yaml_dumper.Emitter, yaml_dumper.Emitter)
        yaml_dumper.default_flow_style = default_flow_style
        yaml_dumper.width = width
        for attr, value in ruamel_attrs.items():
            setattr(yaml_dumper, attr, value)
        # The representer is made when it is first used, with the attributes that are set by then
        if hasattr(yaml_dumper.representer, "sort_base_mapping_type_on_output"):  # pragma: no branch (older ruamel)
            yaml_dumper.representer.sort_base_mapping_type_on_output = sort_keys
        _add_box_types(yaml_dumper.representer)
        return yaml_dumper.dump(obj, stream=stream, **yaml_kwargs)

    if ruamel_available:
        with StringIO() as string_stream:
            ruamel_dump(string_stream)
            text = string_stream.getvalue()
    else:
        dumper = yaml_kwargs.pop("Dumper", None) or _BoxYamlDumper

        def make_dumper(*args, **kwargs):
            made = dumper(*args, **kwargs)
            _add_box_types(made)  # also for a Dumper passed by the user
            return made

        yaml_kwargs.update(default_flow_style=default_flow_style, width=width, sort_keys=sort_keys, Dumper=make_dumper)
        if "allow_unicode" in yaml_kwargs or not _encoding_name(encoding).startswith("utf"):
            text = yaml.dump(obj, **yaml_kwargs)
        else:
            text = yaml.dump(obj, allow_unicode=True, **yaml_kwargs)
            if text and _UNICODE_BREAKS.search(text):  # a Dumper of the user only keeps them when it escapes
                text = yaml.dump(obj, **yaml_kwargs)
    if not filename:
        return text
    _write_file(filename, _encode_text(text, encoding, errors))


@limit_recursion
def _with_merged_items(obj, known: dict) -> dict:
    """
    The items of a mapping and of all that it merges with "<<", as ruamel leaves out the keys of a mapping that was
    still incomplete when it was merged. Every mapping is only looked into once: one that merges the mapping above it
    twice, and so on, would take twice as long with every line.
    """
    if id(obj) not in known:
        merges = getattr(obj, "merge", None) or ()
        items = known[id(obj)] = dict(obj.non_merged_items() if merges else obj.items())
        for merged in merges:
            # Older versions have (position, mapping) here
            for k, v in _with_merged_items(merged[1] if isinstance(merged, tuple) else merged, known).items():
                items.setdefault(k, v)
    return known[id(obj)]


@limit_recursion
def _ruamel_to_builtin(obj, _parents: dict | None = None, _merged: dict | None = None):
    """Convert ruamel.yaml scalar types to plain Python builtins.

    ScalarFloat/ScalarInt survive Box.to_dict() and break serializers
    that only accept builtin float/int (issue #264). The same goes for TimeStamp, which also loses its
    time zone and microseconds in copy.deepcopy, and for the TaggedScalar used for a "!!str" value.

    ruamel string types (literal and folded blocks, quoted strings) are left alone so to_yaml keeps their
    formatting. Only their anchor is removed: with the strings of two documents that use the same anchor name
    in one Box, to_yaml wrote aliases to the wrong string.

    ScalarBoolean (used for anchored booleans) is not an int subclass, so it is checked
    explicitly rather than falling through to int.

    A YAML alias can point to a container it is in. Such a loop is kept, following it would never end, which
    crashes the interpreter when this module is compiled.
    """
    if isinstance(obj, (dict, list)):
        parents = {} if _parents is None else _parents
        merged = {} if _merged is None else _merged
        if id(obj) in parents:
            return parents[id(obj)]
        out: Any = {} if isinstance(obj, dict) else []
        parents[id(obj)] = out
        if isinstance(obj, dict):
            for k, v in (_with_merged_items(obj, merged) if getattr(obj, "merge", None) else obj).items():
                out[_ruamel_to_builtin(k, parents, merged)] = _ruamel_to_builtin(v, parents, merged)
        else:
            out.extend([_ruamel_to_builtin(v, parents, merged) for v in obj])
        del parents[id(obj)]
        return out
    if type(obj).__module__.startswith("ruamel"):
        from ruamel.yaml.scalarbool import ScalarBoolean

        if isinstance(obj, (bool, ScalarBoolean)):
            return bool(obj)
        if isinstance(obj, float):
            return float(obj)

        from ruamel.yaml.comments import TaggedScalar
        from ruamel.yaml.scalarstring import PlainScalarString

        if isinstance(obj, datetime):
            plain = datetime.combine(obj.date(), obj.timetz())
            source = getattr(obj, "_yaml")
            if plain.tzinfo is None and source["tz"]:  # ruamel.yaml before 0.18.6 gives it in UTC, without a time zone
                plain = plain.replace(tzinfo=timezone.utc).astimezone(timezone(source["delta"] or timedelta()))
            return plain
        if isinstance(obj, TaggedScalar) and obj.tag.value in _YAML_STRING_TAGS:
            return obj.value
        if isinstance(obj, (PlainScalarString, int)):
            # One copy for all aliases to it, a long text or number would fill up the memory otherwise
            copies = {} if _merged is None else _merged
            if id(obj) not in copies:
                copies[id(obj)] = int(obj) if isinstance(obj, int) else str(obj)
            return copies[id(obj)]
        if hasattr(obj, "yaml_set_anchor"):  # pragma: no branch (every type from_yaml leaves has it)
            obj.yaml_set_anchor(None)
        block = getattr(obj, "value", obj)
        if getattr(block, "comment", None):
            block.comment = None  # extract_comments has it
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


def _read_yaml(filename: str | PathLike, encoding: str, errors: str) -> StringIO:
    """The text of a YAML file, as a stream that carries its name for the parser's error messages."""
    _exists(filename)
    with open(filename, "r", encoding=encoding, errors=errors) as f:
        stream = StringIO(f.read())
    stream.name = filename  # type: ignore[attr-defined]
    return stream


def _from_yaml_with_comments(
    yaml_string: str | None = None,
    filename: str | PathLike | None = None,
    encoding: str = "utf-8",
    errors: str = "strict",
    **kwargs,
):
    """Like _from_yaml, also returning the comments found in the document (see box.comments)."""
    from box.comments import extract_comments

    source: Any = _read_yaml(filename, encoding, errors) if filename else yaml_string
    raw = _load_yaml(source, **kwargs)
    comments = None
    if ruamel_available and kwargs.get("ruamel_typ", "rt") == "rt":
        text = source.getvalue() if filename else source
        comments = extract_comments(raw, text if isinstance(text, str) else "")
    return _ruamel_to_builtin(raw), comments


MAX_ALIAS_ITEMS = 1_000_000


class _AliasLimit:
    """
    Counts the items that the aliases and merge keys of a YAML document add, before anything is built from it. The
    parsers give one object for all aliases to it, a Box gets a copy for each. With aliases in what other aliases refer
    to, a few hundred bytes would grow to more than fits into memory.

    An item is one of a list or one key with its value. ``round_trip`` is for that loader of ruamel.yaml, where a key
    that is merged more than once stays one key. The others copy the keys every time. It also allows a mapping as a key,
    and hashes the keys of that one three times for each of its own hashes. So every mapping around it that is a key too
    triples the time, 50 bytes would take days. The other loaders reject such a key.
    """

    def __init__(self, limit: int, round_trip: bool):
        self.limit = limit
        self.round_trip = round_trip
        self.added = 0
        self.sizes: dict[int, int] = {}  # node: its items, with all the items in them
        self.keys: dict[int, dict] = {}  # mapping that merges or is merged: the items of each of its keys
        self.parents: dict[int, int] = {}  # node that the current one is in: how often a Box in itself is copied
        self.in_itself: dict[int, int] = {}  # mapping in itself: the items that one which merges it has more
        self.loops: set[int] = set()

    def add(self, items: int, cause: str = "aliases"):
        self.added += items
        if self.added > self.limit:
            raise BoxError(
                f"The {cause} in the YAML document add more than {self.limit} items. "
                "If you trust it, pass a higher max_alias_items"
            )

    def size(self, node, parent=None) -> int:
        """The items in a node. Those that are there already count as added when it is reached again by an alias"""
        if type(node.value) is not list:
            return 0
        if id(node) in self.parents:
            if node is not parent:  # Box takes a list in itself, a longer loop has no end
                self.loops.add(id(node))
            if node is not parent or node.id == "mapping":
                self.parents[id(node)] += 1
            return 0
        known = self.sizes.get(id(node))
        if known is None:
            return self.first_size(node)
        self.add(known)
        return known

    @limit_recursion
    def first_size(self, node) -> int:
        self.parents[id(node)] = 0
        size, merged, content, parent = 0, [], node.value, node
        pairs = node.tag in _PAIRS_TAGS and node.id == "sequence"
        if pairs:
            size, parent = len(content), None
            # The parser rejects other entries. All items of a long one, for each alias to it, could fill up the memory
            content = [entry.value[0] for entry in content if entry.id == "mapping" and len(entry.value) == 1]
        for item in content:
            if type(item) is not tuple:
                size += 1 + (self.size(item, parent) if type(item.value) is list else 0)
                continue
            key, value = item
            if type(value.value) is list:
                if key.tag == _MERGE_TAG and not pairs:
                    sources = [value] if value.id == "mapping" else value.value
                    merged += [source for source in sources if source.id == "mapping"]  # the parser rejects others
                    continue
                size += self.size(value, parent)
            size += 1
            if type(key.value) is list:
                self.size(key, parent)
                items = self.key_size(key)
                self.add(items - self.sizes.get(id(key), 0), "mappings as keys")
                size += items
        if merged and self.round_trip:
            size += self.merge(node, merged)
        else:
            for other in merged:
                size += self.size(other, node)
                copied = self.in_itself.get(id(other), 0)
                self.add(copied)
                size += copied
        copies, once = self.parents.pop(id(node)), size
        for _ in range(copies):
            # The copy has all that the Box holds so far, so each of these keys doubles it
            self.add(size)
            size += size
        if copies:  # a mapping that merges it is not in itself, so each of these keys holds a whole copy there
            self.in_itself[id(node)] = once + (copies - 1) * size
        if id(node) in self.loops:
            self.add(size * sys.getrecursionlimit())  # so often it is copied until RecursionError
        self.sizes[id(node)] = size
        return size

    def key_size(self, key) -> int:
        """The items in a key, three times those of a mapping, see above"""
        items = self.sizes.get(id(key), 0)
        return 3 * items if self.round_trip and key.id == "mapping" else items

    def merge(self, node, merged) -> int:
        """The items that merge keys add to a mapping"""
        keys = self.keys_of(node)
        size = 0
        for other in merged:
            is_alias = id(other) in self.sizes or id(other) in self.parents
            if id(other) not in self.sizes:
                self.size(other, node)
            for key, items in self.keys_of(other).items():
                new = key not in keys
                if new:
                    keys[key] = items
                    size += items
                if is_alias:
                    self.add(items if new else 1)
        self.keys[id(node)] = keys
        return size

    def keys_of(self, node) -> dict:
        keys = self.keys.get(id(node))
        if keys is None:
            keys = {
                (key.tag, key.value) if type(key.value) is str else id(key): 1
                + self.key_size(key)
                + self.sizes.get(id(value), 0)
                for key, value in node.value
                if key.tag != _MERGE_TAG or type(value.value) is not list
            }
            if id(node) in self.sizes:  # otherwise some of its items are not known yet
                self.keys[id(node)] = keys
        return keys


def _limit_aliases(loader, max_alias_items: int, round_trip: bool = False):
    """Let a loader check the nodes of a document between parsing it and building the data"""
    get_single_node = loader.get_single_node

    def get_checked_node():
        node = get_single_node()
        if node is not None:
            _AliasLimit(max_alias_items, round_trip).size(node)
        return node

    loader.get_single_node = get_checked_node


def _load_yaml(
    yaml_string: Any = None,
    filename: str | PathLike | None = None,
    encoding: str = "utf-8",
    errors: str = "strict",
    ruamel_typ: str = "rt",
    ruamel_attrs: dict | None = None,
    max_alias_items: int | None = MAX_ALIAS_ITEMS,
    **kwargs,
):
    """Load YAML as the parser returns it (ruamel round trip types included)."""
    unknown = kwargs.keys() - {"Loader"}  # only PyYAML uses it, but the same call has to work with both libraries
    if unknown:
        raise TypeError(f"from_yaml() got an unexpected keyword argument {min(unknown)!r}")
    if filename:
        yaml_string = _read_yaml(filename, encoding, errors)
    if yaml_string is None:
        raise BoxError("from_yaml requires a string or filename")
    # Every alias starts with a "*". The text of an open file isn't known yet
    text = yaml_string.getvalue() if isinstance(yaml_string, StringIO) else yaml_string
    has_star = "*" in text if isinstance(text, str) else b"*" in text if isinstance(text, bytes) else True
    if ruamel_available:
        yaml_loader = YAML(typ=ruamel_typ)
        for attr, value in (ruamel_attrs or {}).items():
            setattr(yaml_loader, attr, value)
        get_parser = yaml_loader.get_constructor_parser

        def get_limited_parser(stream):
            constructor, parser = get_parser(stream)
            if constructor is parser:  # pragma: no cover (depends on installed packages)
                # The C parser of ruamel.yaml.clib, for "safe". It ends the process for deep data if it composes it too
                composer = Composer()
                composer.loader = constructor
                constructor.max_depth = getattr(yaml_loader, "max_depth", 0)  # not in older versions
                constructor.get_single_node = composer.get_single_node
            round_trip = isinstance(constructor, RoundTripConstructor)
            if max_alias_items is not None and (has_star or round_trip):  # which also counts mappings as keys
                _limit_aliases(constructor.composer, max_alias_items, round_trip)
            return constructor, parser

        yaml_loader.get_constructor_parser = get_limited_parser
    elif not pyyaml_available:
        raise BoxError(MISSING_PARSER_ERROR)
    try:
        if ruamel_available:
            return yaml_loader.load(stream=yaml_string)
        loader_class: Any = kwargs.get("Loader", yaml.SafeLoader)

        def limited_loader(stream):
            loader = loader_class(stream)
            _limit_aliases(loader, cast(int, max_alias_items))
            return loader

        limit = has_star and max_alias_items is not None
        return yaml.load(yaml_string, Loader=cast(Any, limited_loader) if limit else loader_class)
    except (LookupError, AttributeError, TypeError, AssertionError) as err:
        # What both parsers let out for a value that doesn't fit its tag, such as "!!bool x", "!!int ''" or "!!set x",
        # a list in a mapping that is a key, and a key that an "!!omap" has twice
        raise ValueError(f"Invalid value in the YAML document: {type(err).__name__} {err}") from err


@limit_recursion
def _check_toml_serializable(obj, path: str = "") -> None:
    """TOML has no null, and the toml package silently drops a None value instead of failing."""
    if obj is None:
        raise TypeError(f"None is not TOML serializable, at {path or 'the top level'}")
    if isinstance(obj, datetime) and obj != obj:  # a missing time in pandas
        raise TypeError(f"{obj} is not TOML serializable, at {path}")
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            key_path = f"{path}.{key}" if path else str(key)
            if not isinstance(key, str):
                raise TypeError(f"TOML keys have to be strings, not {type(key).__name__}, at {key_path}")
            _check_toml_serializable(value, key_path)
    elif isinstance(obj, (list, tuple)):
        for index, value in enumerate(obj):
            _check_toml_serializable(value, f"{path}[{index}]")


def _toml_package_dumps(obj) -> str:
    """
    The toml package looks a value up by its exact type and writes an unknown iterable as an array of its items: only
    the keys of a dict inside a tuple or a nested list, and the characters of a str subclass such as a ruamel.yaml text
    block. It also damages strings with control characters or a backslash before an x.
    """
    encoder: Any = toml_write_library.TomlEncoder()  # type: ignore

    def dump_value(value):
        if isinstance(value, str):
            # A JSON string is a valid TOML string, except that TOML doesn't allow a bare DEL
            return json.dumps(str.__str__(value), ensure_ascii=False).replace("\x7f", "\\u007f")
        if isinstance(value, Mapping):
            return "{" + ", ".join(f"{dump_value(k)} = {dump_value(v)}" for k, v in value.items()) + "}"
        if isinstance(value, (list, tuple)):
            return encoder.dump_list(value)
        if isinstance(value, time) and value.tzinfo:
            raise ValueError("TOML does not support offset times")  # the package would leave out the offset
        for known_type, dump in encoder.dump_funcs.items():
            if isinstance(value, known_type):
                return dump(value)
        # The package would write the text of repr(), or an array of the items
        raise TypeError(f"Object of type {type(value).__name__!r} is not TOML serializable")

    def has_empty_table(table):
        return any(isinstance(v, Mapping) and (not v or has_empty_table(v)) for v in table.values())

    def prepare(value):
        """
        The package writes a list with any dict in it as an array of tables, which drops empty tables and fails on
        other items. So only a list it gets right stays a list, all others become tuples, which it writes inline.
        """
        if isinstance(value, Mapping):
            for key in value:
                if "\\x" in repr(key) or re.fullmatch(r"[\w-]+\n", key, re.ASCII):
                    raise BoxError(f"The toml package can't write the key {key!r}, please install tomli-w")
            return {str.__str__(k): prepare(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            if value and all(isinstance(item, Mapping) and not has_empty_table(item) for item in value):
                return [prepare(item) for item in value]
            return tuple(value)
        return value

    encoder.dump_value = dump_value
    return toml_write_library.dumps(prepare(obj), encoder=encoder)  # type: ignore


def _to_toml(obj, filename: str | PathLike | None = None, encoding: str = "utf-8", errors: str = "strict"):
    _check_toml_serializable(obj)
    if toml_write_library.__name__ == "toml":  # type: ignore
        text, newline = _toml_package_dumps(obj), None
    else:
        text, newline = toml_write_library.dumps(obj), ""  # type: ignore
    if not filename:
        return text
    _write_file(filename, _encode_text(text, encoding, errors, newline=newline))


def _from_toml(
    toml_string: str | None = None,
    filename: str | PathLike | None = None,
    encoding: str = "utf-8",
    errors: str = "strict",
    **kwargs,
):
    if filename:
        _exists(filename)
        # tomllib.load only reads UTF-8. It normalizes \r\n itself and rejects a bare \r, so keep line endings as is
        with open(filename, "r", encoding=_skip_bom(encoding), errors=errors, newline="") as f:
            data = toml_read_library.loads(f.read(), **kwargs)
    elif toml_string is not None:
        data = toml_read_library.loads(_strip_bom(toml_string), **kwargs)
    else:
        raise BoxError("from_toml requires a string or filename")
    return data


def _to_msgpack(obj, filename: str | PathLike | None = None, **kwargs):
    data = msgpack.packb(obj, **kwargs)  # ty: ignore[missing-union-attribute]
    if not filename:
        return data
    _write_file(filename, data)


def _from_msgpack(msgpack_bytes: bytes | None = None, filename: str | PathLike | None = None, **kwargs):
    try:
        if filename:
            _exists(filename)
            with open(filename, "rb") as f:
                return msgpack.unpack(f, **kwargs)  # ty: ignore[missing-union-attribute]
        if msgpack_bytes:
            return msgpack.unpackb(msgpack_bytes, **kwargs)  # ty: ignore[missing-union-attribute]
    except ValueError as err:
        if "not allowed for map key" not in str(err):
            raise
        raise BoxValueError(
            f"{err}. If you trust the data, pass strict_map_key=False to load keys that are not strings or bytes"
        ) from err
    raise BoxError("from_msgpack requires a string or filename")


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


def _common_columns(box_list) -> list:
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
            raise BoxError(
                "BoxList must contain the same dictionary structure for every item to convert to csv, "
                "unless you pass the columns as fieldnames"
            )
    return csv_column_names


def _to_csv(
    box_list, filename: str | PathLike | None = None, encoding: str = "utf-8", errors: str = "strict", **kwargs
):
    csv_column_names = kwargs.pop("fieldnames", None)
    if csv_column_names is None:
        csv_column_names = _common_columns(box_list)
    else:
        csv_column_names = list(csv_column_names)  # older versions of csv use up an iterator
        if not all(hasattr(row, "keys") for row in box_list):
            raise BoxError("BoxList must only contain dictionaries to convert to csv")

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
        with StringIO(_strip_bom(csv_string), newline="") as cs:
            reader = csv.DictReader(cs, **kwargs)
            return [row for row in reader]
    if not filename:
        raise BoxError("from_csv requires a string or filename")
    _exists(filename)
    with open(filename, "r", encoding=_skip_bom(encoding), errors=errors, newline="") as f:
        reader = csv.DictReader(f, **kwargs)
        return [row for row in reader]
