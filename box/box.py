#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright (c) 2017-2026 - Chris Griffith - MIT License
"""
Improved dictionary access through dot notation with additional tools.
"""

from __future__ import annotations

import copy
import operator
import re
import sys
import unicodedata
import warnings
from collections.abc import Callable, Generator, Iterable, Mapping
from functools import partial, partialmethod, singledispatchmethod
from inspect import signature
from keyword import iskeyword
from numbers import Number
from os import PathLike
from types import MemberDescriptorType, MethodType
from typing import Any
from weakref import ref

import box
from box import comments as _comments
from box.converters import (
    _PLAIN_TYPES,
    _from_json,
    _from_msgpack,
    _from_toml,
    _from_toon,
    _from_yaml_with_comments,
    _frozen_value,
    _pop_box_args,
    _to_json,
    _to_msgpack,
    _to_toml,
    _to_toon,
    msgpack_available,
    toml_read_library,
    toml_write_library,
    toon_available,
    yaml_available,
)
from box.converters import BOX_PARAMETERS as BOX_PARAMETERS  # not used here, but always was in this module
from box.exceptions import BoxError, BoxKeyError, BoxNotDictError, BoxTypeError, BoxValueError, BoxWarning
from box.recursion import create, limit_recursion

__all__ = ["Box"]

# A "_" goes in front of a capitalized word, but not behind a separator such as the "-" of "Content-Type"
_first_cap_re = re.compile(r"([\w ])([A-Z][a-z]+)")
_first_cap_any_re = re.compile("(.)([A-Z][a-z]+)")
_all_cap_re = re.compile("([a-z0-9])([A-Z])")
_list_pos_re = re.compile(r"\[(\d+)\]")
_comment_index_re = re.compile(r"\[-?\d+\]")  # the comment API also takes negative indexes

# a sentinel object for indicating no default, in order to allow users
# to pass `None` as a valid default value
NO_DEFAULT = object()
# a sentinel object for indicating when to skip adding a new namespace, allowing `None` keys
NO_NAMESPACE = object()
# the only value merge_update() takes for its internal _force_unfrozen, which data from outside can't hold
_FORCE_UNFROZEN = object()
# in "__pending_parent", instead of a key: the parent already holds the Box, only the parent itself has to be attached
_ALREADY_STORED = object()
# Attributes that are never taken from the data. NumPy and GPU libraries reserve all but the first for their own use
_NOT_FROM_DATA = frozenset(
    ("_box_config", "__array__", "__array_interface__", "__array_struct__", "__cuda_array_interface__")
)
# PyPy's signature of these builtins lists the class itself as a required argument
_PYPY_CLASS_PARAMETERS = ("floattype", "frozensettype", "tupletype")


def _is_ipython():
    try:
        from IPython import get_ipython
    except ImportError:
        ipython = False
    else:
        ipython = True if get_ipython() else False

    return ipython


#: A nested Box is made with `create` then, a pure Python __init__ counts towards the recursion limit by itself
_COMPILED = limit_recursion(_is_ipython) is not _is_ipython


def _exception_cause(e):
    """
    Unwrap BoxKeyError and BoxValueError errors to their cause.

    Use with `raise ... from _exception_cause(err)` to avoid deeply nested stacktraces, but keep the
    context.
    """
    return e.__cause__ if isinstance(e, (BoxKeyError, BoxValueError)) else e


def _split_first_cap(match):
    """_first_cap_re for text that isn't ASCII, where an accent or vowel sign can be a character of its own"""
    before, word = match.groups()
    return f"{before}_{word}" if before == " " or before.isalnum() or f"x{before}".isidentifier() else match.group()


def _is_key(key, other):
    """Whether a dict takes both for one key. Comparing pandas.NA with other keys gives no truth value"""
    # operator.is_() as compiled code on PyPy gets a new object for the same number every time
    return operator.is_(key, other) or (hash(key) == hash(other) and key == other)


def _camel_killer(attr):
    """
    CamelKiller, qu'est-ce que c'est?

    Taken from http://stackoverflow.com/a/1176023/3244542
    """
    if attr.isascii() and attr.islower() and " " not in attr and "__" not in attr:
        return str.__str__(attr)  # as every key that is stored already
    # No str(attr): the key is the value of a (str, Enum) member, str() gives its name
    s1 = _first_cap_re.sub(r"\1_\2", attr) if attr.isascii() else _first_cap_any_re.sub(_split_first_cap, attr)
    s2 = _all_cap_re.sub(r"\1_\2", s1)
    # Only tried from the first space of a run, every space takes quadratic time in a key with many spaces
    return re.sub("(?<! )(?: *_)+", "_", s2.lower())


def _as_python_reads(name):
    """
    Python normalizes identifiers in source code (PEP 3131), ``box.µ`` (U+00B5) asks for the name "μ" (U+03BC).
    Names that are too long to be written in source code stay as they are, normalize() can take quadratic time.
    """
    return name if name.isascii() or len(name) > 255 else unicodedata.normalize("NFKC", name)


def _list_index(digits):
    """The index in a "[1]" path segment. int() rejects very long numbers, which are past the end of any list."""
    try:
        return int(digits)
    except ValueError:
        return sys.maxsize


def _split_index(path):
    """Split the box_dots path "[1].key" into 1 and "key", None if nothing follows the index"""
    list_pos = _list_pos_re.match(path)
    if list_pos is None:
        raise BoxTypeError(f"Invalid list index: {path!r}")
    children = path[list_pos.end() :]
    return _list_index(list_pos.group(1)), children.removeprefix(".") if children else None


def _item_comment_owner(items, key, name):
    """(container, index) that holds the comment for `key` of a BoxList or _BoxTuple, following box_dots paths."""
    if key is None:
        return items, None
    index = children = None
    if hasattr(type(key), "__index__") and not isinstance(key, bool):
        index = operator.index(key)
    elif isinstance(key, str) and _comment_index_re.match(key):
        negative = key.startswith("[-")
        index, children = _split_index(f"[{key[2:]}" if negative else key)
        index = -index if negative else index
    if index is not None and -len(items) <= index < len(items):
        index %= len(items)
        if children is None:
            return items, index
        child = (list if isinstance(items, list) else tuple).__getitem__(items, index)
        if hasattr(child, "_comment_owner"):
            return _in_child(child._comment_owner, _dots_child_key(child, children))
    raise BoxKeyError(f"{key!r} is not in the {name}, comments can only be attached to existing items")


def _nested_item(items, indexes):
    """The item at ``items[0, 1]``, which is ``items[0][1]`` for a list in a list"""
    for index in indexes:
        if not isinstance(items, (list, _BoxTuple)):
            raise BoxTypeError(f"Cannot numpy-style indexing on {type(items).__name__}.")
        items = items[index]
    return items


class _BoxTuple(tuple):
    """
    The tuple ``frozen_box`` stores a list as. Unlike a plain tuple it can carry comments (#184) and
    follows ``box_dots`` list paths such as ``"[0].key"``.
    """

    _kept: dict[int, Any] = {}  # The Boxes that box_intact_types left as they are, by id

    def __getitem__(self, item, _ignore_default=False):
        if isinstance(item, str) and item.startswith("["):
            pos, children = _split_index(item)
            value = tuple.__getitem__(self, pos)
            if children is None:
                return value
            children = _dots_child_key(value, children)
            if len(item) > _LONG_PATH and isinstance(value, (Box, box.BoxList, _BoxTuple)):
                return _child_item(value, children, _ignore_default)
            if _ignore_default and isinstance(value, (Box, box.BoxList, _BoxTuple)):
                return value.__getitem__(children, _ignore_default=True)
            return _below_item(value, children)
        if isinstance(item, tuple):
            return _nested_item(self, item)
        if isinstance(item, slice):
            out = _BoxTuple(tuple.__getitem__(self, item))
            _comments.copy_slice(self, item, out)
            return out
        return tuple.__getitem__(self, item)

    def __path_child(self, key):
        """The item a box_dots path goes on in and the rest of the path. The tuple itself can't be changed"""
        list_pos = _list_pos_re.match(key) if isinstance(key, str) else None
        if list_pos is None or list_pos.end() == len(key):
            raise BoxTypeError(f"Cannot change {key!r} of a tuple")
        child = tuple.__getitem__(self, _list_index(list_pos.group(1)))
        if not hasattr(child, "__setitem__"):
            raise BoxTypeError(f"Cannot change {key[list_pos.end() :]!r} of the {type(child).__name__} at {key!r}")
        return child, _dots_child_key(child, key[list_pos.end() :].removeprefix("."))

    def __setitem__(self, key, value):
        child, children = self.__path_child(key)
        child.__setitem__(children, _value_for(child, value))

    def __delitem__(self, key):
        child, children = self.__path_child(key)
        child.__delitem__(children)

    def _dotted_helper(self):
        return _dotted_list_keys(self)

    def _comment_store(self, create: bool = True) -> Any:
        store = self.__dict__.get("_box_comments")
        if store is None and create:
            store = self.__dict__["_box_comments"] = {}
        return store

    def _comment_document(self, create: bool = True) -> Any:
        document = self.__dict__.get("_box_comments_document")
        if document is None and create:
            document = self.__dict__["_box_comments_document"] = {}
        return document

    def _comment_copy_to(self, other, offset=0, document=True):
        for index, comment in (self._comment_store(create=False) or {}).items():
            other._comment_store()[index + offset] = copy.deepcopy(comment)
        if document:
            other._comment_document().update(copy.deepcopy(self._comment_document(create=False) or {}))

    def _comment_check_frozen(self):
        raise BoxError("The comments of a tuple, as frozen_box stores its lists, can't be changed")

    def _comment_owner(self, key):
        return _item_comment_owner(self, key, "frozen list")

    def get_comment(self, key: Any = None) -> dict | None:
        """The comments of an item (see ``BoxList.get_comment``), ``None`` for the document comments."""
        return _comments.get_comment(self, key)

    def set_comment(self, key: Any, text: Any, position: str | None = None) -> None:
        _comments.set_comment(self, key, text, position)

    def del_comment(self, key: Any = None) -> None:
        _comments.del_comment(self, key)


def _recursive_tuples(iterable, box_class, recreate_tuples=False, **options):
    return _as_tuples(iterable, box_class, recreate_tuples, options)


@limit_recursion
def _as_tuples(iterable, box_class, recreate_tuples, options):
    # Without **options, as Python 3.15 does not count calls that pass **kwargs towards the recursion limit
    intact_types = options.get("box_intact_types") or ()
    frozen = options.get("frozen_box")
    box_options = _options_for(box_class, {"box_class": box_class, **options})
    out_list = []
    kept = {}
    for i in iterable:
        if isinstance(i, intact_types):
            i = _value_for(None, i)
            out_list.append(i)
            if isinstance(i, Box):
                kept[id(i)] = i
        elif isinstance(i, dict):
            out_list.append(box_class(i, **box_options))
        elif isinstance(i, box.BoxList) and not frozen:
            out_list.append(i._rebuilt({"box_class": box_class, **options}))
        elif isinstance(i, list) and not frozen:
            out_list.append(box.BoxList(i, box_class, **options))  # only a frozen Box stores lists as tuples
        elif isinstance(i, (list, _BoxTuple)) or (recreate_tuples and isinstance(i, tuple)):
            if i is iterable:  # all that is in front of it would be copied until the recursion limit
                raise RecursionError("A list that contains itself can't be stored as a tuple")
            out_list.append(_as_tuples(i, box_class, recreate_tuples, options))
        elif frozen:
            out_list.append(_frozen_value(i, intact_types))
        else:
            out_list.append(i)
    if isinstance(iterable, tuple) and type(iterable) not in (tuple, _BoxTuple):
        # A namedtuple keeps its type and its names. If no item changes, it or a struct_time stays the same object
        if all(map(operator.is_, out_list, iterable)):
            return iterable
        if hasattr(iterable, "_make"):
            return iterable._make(out_list)
    out = _BoxTuple(out_list)
    if isinstance(iterable, (box.BoxList, _BoxTuple)):
        iterable._comment_copy_to(out)
    if kept and frozen:
        out._kept = kept
    return out


@limit_recursion
def _to_native_tuple(iterable):
    """Convert a tuple's Box/BoxList members back to native types.

    ``frozen_box`` stores lists as tuples of Boxes, so ``to_dict`` needs to
    turn those nested Boxes back into plain dicts to remain serializable.
    """
    out_list = []
    for i in iterable:
        if isinstance(i, Box):
            out_list.append(i.to_dict())
        elif isinstance(i, box.BoxList):
            out_list.append(i.to_list())
        elif isinstance(i, tuple):
            out_list.append(_to_native_tuple(i))
        else:
            out_list.append(i)
    if type(iterable) not in (tuple, _BoxTuple) and all(map(operator.is_, out_list, iterable)):
        return iterable  # nothing to convert: a namedtuple or struct_time stays what it is
    return getattr(type(iterable), "_make", tuple)(out_list)


def _parse_box_dots(bx, item):
    """Split a box_dots key at its first "." or "[". Callers only pass keys that contain one."""
    first, dot, children = item.partition(".")
    bracket = first.find("[")
    if bracket >= 0:
        return item[:bracket], item[bracket:]
    if not dot:
        raise BoxError("Could not split box dots properly")
    return first, children


def _makes_way(value):
    """A box_dots path that goes on below such a list item replaces it with a container, with default_box"""
    return value is None or isinstance(value, (str, Number))


def _path_defaults(options):
    """What a container that a box_dots path creates starts with: the items of a dict as default_box_attr, if any"""
    default = options.get("default_box_attr")
    if isinstance(default, dict) and not isinstance(default, options.get("box_intact_types") or ()):
        return (default.items(),)
    return ()


def _holds_nothing(value):
    """Text and tuples hold nothing below a box_dots path, like numbers: the key is missing"""
    if isinstance(value, (str, bytes, bytearray, tuple)):
        return not isinstance(value, _BoxTuple)
    return not hasattr(value, "__getitem__")


def _below_item(value, path):
    """``value[path]`` for a list item and the rest of the box_dots path that leads through it"""
    try:
        return value[path]
    except TypeError:
        if _holds_nothing(value):
            raise BoxKeyError(f"{path!r}") from None
        raise


def _goes_past_value(child, path):
    """Whether the box_dots `path` in `child` goes on below a value that holds nothing, which can be a list item"""
    if isinstance(child, (box.BoxList, _BoxTuple)):
        indexes, rest = _leading_indexes(path)
        for index in indexes:
            if not isinstance(child, (box.BoxList, _BoxTuple)):
                return _holds_nothing(child)
            if isinstance(index, str) or index >= len(child):  # the path is wrong, or ends at a missing item
                return False
            child = child[index]
        if rest is None:
            return False
    return _holds_nothing(child)


def _leading_indexes(path):
    """Split "[1][2].key" into (1, 2) and "key", None if nothing follows. A wrong index gives the error message"""
    indexes, pos = [], 0
    while path.startswith("[", pos):
        list_pos = _list_pos_re.match(path, pos)
        if list_pos is None:
            return f"Invalid list index: {path[pos:]!r}", None
        indexes.append(_list_index(list_pos.group(1)))
        pos = list_pos.end()
        if pos == len(path):
            return tuple(indexes), None
        pos += path.startswith(".", pos)
    return tuple(indexes), path[pos:]


def _refuse_frozen(child):
    """A path in the data a Box is built from can't change a frozen Box that box_intact_types kept as it is"""
    if child._box_config["frozen_box"]:
        raise BoxError("Box is frozen")


def _dots_child_key(child, key):
    """The rest of a box_dots path that goes on in ``child``, digits match the int key of a Box, see __dots_int_key"""
    return child._Box__dots_int_key(key) if isinstance(child, Box) else key


def _value_for(child, value):
    """
    What `child` gets at the end of a box_dots path, or with None what box_intact_types keeps as it is. Only a Box or
    BoxList makes a copy of a stand-in for a Box, see __to_copy. Others get that Box itself.
    """
    if isinstance(value, Box) and not isinstance(child, (Box, box.BoxList, _BoxTuple)):
        return value._box_config.get(_STANDS_FOR, value)
    return value


#: A shorter box_dots path can't lead to more calls than the recursion limit allows, so they need not count
_LONG_PATH = 1000


def _is_long(path):
    """Whether the calls for a path have to count. "[0]" goes on as "[0]" below the key "", where a Box can be itself"""
    return len(path) > _LONG_PATH or path[0] == "["


@limit_recursion
def _in_child(method, *args):
    """Go on with a box_dots path in the value its first part leads to, with a call that counts when compiled"""
    return method(*args)


def _child_item(child, key, _ignore_default):
    """``child[key]`` for the rest of a long path, through the same calls as a short one"""
    if _ignore_default:
        return _in_child(partial(child.__getitem__, key, _ignore_default=True))
    return _in_child(operator.getitem, child, key)


def _dotted_segment(key):
    """A str or int key as a box_dots path names it, whatever text a subclass such as an Enum formats as"""
    return str.__str__(key) if isinstance(key, str) else int.__repr__(key)


@limit_recursion
def _dotted_below(value, path):
    """The box_dots path of every value in `value`, which is at `path` itself. Empty if no path goes on in it"""
    if isinstance(value, Box):
        # An intact Box may have been made without box_dots
        if value._box_config["box_dots"]:
            keys = value._dotted_keys(nested=True)
            return [f"{path}.{key if type(key) is str else _dotted_segment(key)}" for key in keys]
    elif isinstance(value, _BoxTuple) or (isinstance(value, box.BoxList) and value.box_options.get("box_dots")):
        return [f"{path}{below}" for below in value._dotted_helper()]
    return []


def _dotted_list_keys(items):
    """The box_dots path of every value in a BoxList or _BoxTuple, relative to it, such as ``"[0].key"``"""
    paths: list[str] = []
    for idx, item in enumerate(items):
        # Only containers can go on, and most values are none
        paths += (isinstance(item, (dict, list, tuple)) and _dotted_below(item, f"[{idx}]")) or [f"[{idx}]"]
    return paths


#: Every Box option and its default. Subclasses can change these defaults with ``_box_defaults``.
BOX_OPTION_DEFAULTS: dict[str, Any] = {
    "default_box": False,
    "default_box_attr": NO_DEFAULT,
    "default_box_none_transform": True,
    "default_box_create_on_get": False,
    "frozen_box": False,
    "camel_killer_box": False,
    "camel_killer_box_keep_keys": False,
    "conversion_box": True,
    "modify_tuples_box": False,
    "box_safe_prefix": "x",
    "box_duplicates": "ignore",
    "box_intact_types": (),
    "box_recast": None,
    "box_dots": False,
    "box_dots_exclude": None,
    "box_class": None,
    "box_namespace": (),
}


#: The options that change a key or value when it is stored
_STORE_OPTIONS = ("box_dots", "box_recast", "box_duplicates", "camel_killer_box", "frozen_box", "modify_tuples_box")


#: In the config of a Box whose box_class is another class, and in the options of its lists: the options that nobody
#: passed and their values. See _options_for
_UNSET = "__unset"

#: In the config of the copy of a Box that is assigned or appended, while it is made: it shares the BoxLists with it
_SHARE_LISTS = "__share_lists"

#: In the config of a stand-in for a Box, that Box: a copy of the stand-in doesn't share the BoxLists, see __to_copy
_STANDS_FOR = "__stands_for"


class _Assigned(tuple):
    """
    The box_namespace for the copy of a Box that is assigned or appended, which tells that copy to share its BoxLists.
    A subclass or function as box_class could take an option of its own for data, or refuse it. It counts once: the
    class can keep its options to make other Boxes with them.
    """

    given: dict[str, Any]
    used = False

    def __reduce__(self):
        return tuple, (tuple(self),)  # a class can keep its options, and other versions of Box don't know _Assigned


def _share_lists(options):
    """The `options` for the copy of a Box that is assigned or appended"""
    namespace = _Assigned(options.get("box_namespace") or ())
    namespace.given = {"box_namespace": options["box_namespace"]} if "box_namespace" in options else {}
    return {**options, "box_namespace": namespace}


def _build_box_config(cls, kwargs: dict) -> dict:
    """
    Build the box config for `cls`, removing the Box options from `kwargs` so only data keys remain.

    An option passed explicitly wins, then the class ``_box_defaults``, then ``BOX_OPTION_DEFAULTS``.
    """
    config: dict[str, Any] = {**BOX_OPTION_DEFAULTS, **cls._box_resolved_defaults}
    passed: Any = ()
    if kwargs:
        namespace = kwargs.get("box_namespace")
        if type(namespace) is _Assigned:
            del kwargs["box_namespace"]
            kwargs.update(namespace.given)
            if not namespace.used:
                config[_SHARE_LISTS] = namespace
        # A subclass of BoxList passed on its box_options, which always have a box_class. Otherwise it is a key
        if isinstance(kwargs.get(_UNSET), dict) and "box_class" in kwargs:
            options = _options_for(cls, kwargs)
            kwargs.clear()
            kwargs.update(options)
        merged = {**config, **kwargs}
        if len(merged) == len(config):  # only options, as for every nested Box
            config, passed = merged, kwargs
        else:
            passed = [name for name in kwargs if name in config]
            for name in passed:
                config[name] = kwargs.pop(name)
    box_class = config["box_class"]
    if box_class is None:
        box_class = config["box_class"] = cls
    if config["default_box_attr"] is NO_DEFAULT:
        config["default_box_attr"] = box_class
    config["box_intact_types"] = tuple(config["box_intact_types"])
    config["box_dots_exclude"] = re.compile(config["box_dots_exclude"]) if config["box_dots_exclude"] else None
    if box_class is not cls and isinstance(box_class, type):
        config[_UNSET] = {name: config[name] for name in BOX_OPTION_DEFAULTS if name not in passed}
    if passed is kwargs:
        kwargs.clear()
    config["__created"] = False
    config["__safe_keys"] = {}
    if cls._box_ignores_case:
        config["__ignores_case"] = True
    return config


def _same_options(options, config, unused=False):
    """
    Whether items converted with the `options` of a BoxList or Box are what `config` would make of them. An option that
    isn't there has its default. The namespace doesn't count, it changes with every place a value is put in. An `unused`
    list has no items and was in no Box yet, so only the options it was given count, and its box_class if it isn't Box.
    """
    if options.get("default_box_attr") is config["default_box_attr"]:
        if {**options, "box_namespace": config["box_namespace"]} == config:
            return True  # found out at once for a list that was just copied for this Box
    for name, default in BOX_OPTION_DEFAULTS.items():
        if unused and (name not in options or (name == "box_class" and options[name] is Box)):
            continue
        value, other = options.get(name, default), config[name]
        if value is other or name == "box_namespace":
            continue
        if value is NO_DEFAULT:
            value = options.get("box_class")
        if name == "box_dots_exclude" and value and other:
            value = re.compile(value)  # a Box has compiled its own, a BoxList not
        # default_box_attr can be anything, a NumPy array for example has no truth value when compared
        if value is not other and (name == "default_box_attr" or value != other):
            return False
    return True


def _options_for(box_class, options, recast=False):
    """
    The `options` of a Box or BoxList as the nested Box of `box_class` in it gets them. Those nobody passed are left out
    where that class has its own default in its _box_defaults. Those that are just the default of Box are left out as
    well, so the nested Box knows that nobody passed them. With `recast` the class is not box_class but one from
    box_recast, it takes the options of the outer Box.
    """
    unset = options.get(_UNSET)
    if unset is None:
        return options
    defaults = box_class._box_resolved_defaults
    out = {}
    for name, value in options.items():
        if name == _UNSET:
            continue
        if name in unset and value is unset[name]:
            if name in defaults:
                leave_out = not recast
            elif name == "default_box_attr":
                leave_out = value is options.get("box_class", box_class)
            else:
                leave_out = value == BOX_OPTION_DEFAULTS[name]
            if leave_out:
                continue
        out[name] = value
    return out


#: What Box and BoxList keep in attributes of their own
_OWN_ATTRIBUTES = ("_box_config", "box_options", "box_org_ref", "_box_comments", "_box_comments_document")


@limit_recursion
def _copy_of(value, options, memo, namespace):
    """
    What a copy holds for a `value` in a Box or BoxList with `options`: copies of Boxes, BoxLists and tuples of them,
    which keep their class. Other values are shared. In `memo` are the copies by the id of the original, also those of
    dicts, lists and sets for the attributes.
    """
    if id(value) in memo and isinstance(value, (Box, box.BoxList)):
        return memo[id(value)]
    if isinstance(value, options.get("box_intact_types") or ()):
        return value
    if isinstance(value, Box):
        return value._Box__duplicate(memo, namespace)
    if isinstance(value, box.BoxList):
        return value._BoxList__duplicate(memo, namespace)
    if not isinstance(value, tuple) or options.get("frozen_box"):
        return value  # nothing in the tuples of a frozen Box can change
    if type(value) is not _BoxTuple and not (options.get("modify_tuples_box") and hasattr(value, "_make")):
        return value
    items = [_copy_of(item, options, memo, namespace) for item in value]
    if type(value) is not _BoxTuple:
        return value if all(map(operator.is_, items, value)) else value._make(items)
    out = _BoxTuple(items)
    value._comment_copy_to(out)
    return out


def _attributes(obj):
    """
    The attributes that the class or the user set on a Box or BoxList. What a cached_property kept is left out, also
    one of another package: it belongs to the items of `obj`.
    """
    if len(obj.__dict__) == (1 if isinstance(obj, Box) else 2):
        return {}
    return {
        name: value
        for name, value in list(obj.__dict__.items())
        if name not in _OWN_ATTRIBUTES and not _is_cached_property(_class_attribute(obj, name))
    }


def _is_cached_property(attr):
    return _keeps_value_on_instance(attr) and not hasattr(type(attr), "__set__")


def _copy_attributes(obj, new, memo, deep=False, shared=()):
    """
    Give a copy the attributes of `obj`. As with copy.copy() they are shared, except for the dicts, lists and sets in
    one whose name isn't in `shared`: the class can write to them, such as to an index of its items.
    """
    for name, value in _attributes(obj).items():
        if deep:
            value = copy.deepcopy(value, memo)
        new.__dict__[name] = _in_copy(value, memo, deep or name in shared)


@limit_recursion
def _in_copy(value, memo, keep=False):
    """
    What a copy has in place of an attribute: its own one of the Boxes in `memo`, also for a method of it or a weak
    reference to it, and its own dicts, lists and sets, also those in each other. With `keep` these stay the same.
    """
    if isinstance(value, (dict, list, set)) and not isinstance(value, (Box, box.BoxList)):
        if keep:
            return value
        if id(value) not in memo:
            out = memo[id(value)] = copy.copy(value)
            memo.setdefault(id(memo), []).append(value)
            if out is not value and not isinstance(out, set):  # a frozendict is its own copy
                for key, item in list(out.items() if isinstance(out, dict) else enumerate(out)):
                    if (own := _in_copy(item, memo)) is not item:
                        out[key] = own
    elif isinstance(value, MethodType) and id(value.__self__) in memo:
        return MethodType(value.__func__, memo[id(value.__self__)])
    elif type(value) is ref and id(value()) in memo:
        return ref(memo[id(value())], value.__callback__)
    return memo.get(id(value), value)


def _class_attribute(obj, key):
    """What a subclass of Box defines as `key`, None if nothing. getattr() would call the __get__ of a descriptor"""
    if type(obj) is Box:
        return None
    box_bases = Box.__mro__  # what Box, dict and object define isn't from a subclass
    for base in type(obj).__mro__:
        if base not in box_bases and key in base.__dict__:
            return base.__dict__[key]
    return None


def _keeps_value_on_instance(attr):
    """Like functools.cached_property: with a __get__ alone, and not one of the kinds of methods"""
    return (
        hasattr(type(attr), "__get__")
        and not callable(attr)
        and not isinstance(attr, (classmethod, partialmethod, singledispatchmethod))
    )


def _class_sets(obj, key):
    """Whether the class takes an assignment to the attribute `key`, such as a property with a setter does"""
    attr = _class_attribute(obj, key)
    if attr is None:
        return key == "__class__"
    if isinstance(attr, property):
        return attr.fset is not None or type(attr).__set__ != property.__set__
    if hasattr(type(attr), "__set__"):
        return not isinstance(attr, MemberDescriptorType)  # names in __slots__ stay keys
    return _keeps_value_on_instance(attr)


def _class_deletes(obj, key):
    """Whether the class takes the deletion of the attribute `key`, such as a property with a deleter does"""
    attr = _class_attribute(obj, key)
    if attr is None:
        return False
    if isinstance(attr, property):
        return attr.fdel is not None or type(attr).__delete__ != property.__delete__
    if hasattr(type(attr), "__delete__"):
        return not isinstance(attr, MemberDescriptorType)
    return key in obj.__dict__ and _keeps_value_on_instance(attr)


def _all_items(source):
    """
    The items of a mapping as dict.update() reads them: with its keys() and ``[]``, which a subclass can have changed.
    Otherwise they are taken at once, as another thread can add keys meanwhile.
    """
    cls = type(source)  # that of a proxy, such as weakref.proxy(), has no keys()
    if cls is dict or cls is Box:
        return list(dict.items(source))
    if issubclass(cls, Box) and cls.keys is Box.keys and cls.__getitem__ is Box.__getitem__:
        return list(dict.items(source))
    return [(k, source[k]) for k in list(source.keys())]


def _can_change(value):
    """Whether ``box.key += ...`` changes the value itself and stores it again, which makes it no new one"""
    return isinstance(value, (Box, box.BoxList)) or type(value).__hash__ is None


def _check_box_class(box_class):
    """Raise BoxTypeError for a class that isn't a Box. A function that returns one is fine as well"""
    if isinstance(box_class, type) and not issubclass(box_class, Box):
        raise BoxTypeError(
            f"box_class must be a subclass of Box, not {box_class.__name__}. To keep nested values of a type as they "
            f"are, for example dicts, use box_intact_types=(dict,)"
        )


class Box(dict):
    """
    Improved dictionary access through dot notation with additional tools.

    :param default_box: Similar to defaultdict, return a default value
    :param default_box_attr: Specify the default replacement. A callable is called for every missing key, with the
        key and the Box as arguments if it has parameters named `key` and `box_instance`. For a missing box_dots
        path that is once, with the whole path as key, while a dict is the default for every part of the path. A dict
        or list it returns is converted like other values, and a Box must be a new one each time, as writing to it
        adds it at the missing key. A dict, list or other object with a `copy` method is copied. Other objects inside
        it, such as sets, are shared by all keys: use a function for such defaults.
        The default, a dict and a list get the options of this Box, so their missing keys have defaults too. Another
        class, or a Box that a function returns, only has its own options, also in copies of this Box
    :param default_box_none_transform: When using default_box, leave out keys with a None value when a Box, also a
        nested one, is made from a dict, so they act as missing keys. None values set in any other way, such as
        ``Box(a=None)``, ``box.a = None`` or ``box.update({"a": None})``, are kept and returned. Also makes `get`
        without a default return the default_box value for a missing key. True by default
    :param default_box_create_on_get: On lookup of a key that doesn't exist, also store the default value.
        False by default: lookups never change the Box, assigning through a missing key still creates it
    :param frozen_box: After creation, the box cannot be modified. Its lists become tuples, and a BoxList stays one that
        is frozen as well, so two frozen Boxes with the same data can differ: a BoxList never equals a tuple. Lists and
        dicts inside tuples stay as they are, so they can be changed and the Box has no hash, unless modify_tuples_box
        is on
    :param camel_killer_box: Convert CamelCase to snake_case. Separators other than spaces stay, "Content-Type" is
        stored as "content-type"
    :param camel_killer_box_keep_keys: With camel_killer_box, keep the original keys and only add
        snake_case attribute aliases for them (needs conversion_box)
    :param conversion_box: Check for near matching keys as attributes
    :param modify_tuples_box: Recreate incoming tuples with dicts into Boxes, otherwise tuples are left as they are.
        A namedtuple keeps its type
    :param box_safe_prefix: Conversion box prefix for unsafe attributes
    :param box_duplicates: "ignore", "error" or "warn" when keys of a conversion_box have the same attribute, or when
        camel_killer_box turns two keys of the same dict into one
    :param box_intact_types: tuple of types to ignore converting, such values are stored as they are. Only
        copy.deepcopy() and pickle copy them
    :param box_recast: cast certain keys to a specified type, a dict of key to type or function. Values from another
        Box with the same box_recast are not cast again. Any error raised by it becomes a BoxValueError with that error
        as its cause
    :param box_dots: access nested Boxes by period separated keys in string, and list items by "[0]". Indexes are
        0 or higher, only the comment methods take "[-1]". Reading or popping an index past the end of a list raises
        IndexError, also with default_box, where `get` returns the default.
        WARNING: With default_box too, writing to a missing path creates it and fills gaps in lists with None. A short
        key such as "a[300000000]" then uses up the memory, so don't load keys from untrusted sources with both
    :param box_dots_exclude: optional regular expression for dotted keys to exclude, matched from the start of the key.
        A key with a "[" is only excluded if the whole key matches: ``v1.*`` keeps "v1.0[beta]", ``v1`` allows "v1[0]"
    :param box_class: change what type of class sub-boxes will be created as, a subclass of Box. Its `_box_defaults`
        apply to them, for example box_dots and default_box of a DDBox. Options passed to this Box go before those.
        Copies, slices and the results of operators have the class of the Box itself
    :param box_namespace: the namespace this (possibly nested) Box lives within, a tuple of the parent keys.
        False turns it off

    Attribute access uses what a subclass defines before the data: methods, properties, other descriptors such as a
    ``functools.cached_property``, and plain class attributes. Assigning to or deleting a property, descriptor or
    cached_property goes through it too. Assigning to the name of a plain class attribute stores a key, which only
    item access reads then: with ``timeout = 10`` in the class, ``box.timeout`` is always 10.

    Subclasses may set ``_box_internal_attrs`` to a tuple of attribute names that are stored on
    the instance instead of in the dict data (see ``_box_internal_attrs`` below).

    copy(), copy.deepcopy(), slices and operators don't call the ``__init__`` and ``__setitem__`` of a subclass for what
    is in the Box. The result has the same options, items and attributes, as copy.copy() gives for any object, but not
    the value of a cached_property.
    """

    _box_config: dict[str, Any]

    #: Names that subclasses can list to keep "internal-only" attributes.
    #: Setting or deleting one of these names with attribute access stores it on the
    #: instance (``object.__setattr__``) rather than in the dict data, so it is never
    #: exported, iterated, compared or hashed. Those of the parent classes are added to them, and a single
    #: name can be given as a string. See the "Internal Attributes" docs.
    _box_internal_attrs: tuple[str, ...] = ()

    #: Box options this class uses when they are not passed explicitly, for example
    #: ``_box_defaults = {"default_box": True}``. Subclasses inherit and extend them.
    #: See the "Subclassing Box" docs.
    _box_defaults: dict[str, Any] = {}
    _box_resolved_defaults: dict[str, Any] = {}
    # A ConfigBox finds the keys of box_recast in any case. Only used to see what was cast already
    _box_ignores_case = False

    _protected_keys = [
        "to_dict",
        "to_json",
        "to_yaml",
        "from_yaml",
        "from_json",
        "from_toml",
        "to_toml",
        "to_msgpack",
        "from_msgpack",
        "to_toon",
        "from_toon",
        "merge_update",
        "get_comment",
        "set_comment",
        "del_comment",
    ] + [attr for attr in dir({}) if not attr.startswith("_")]

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        # Merged along the inheritance chain, so a subclass only lists what it changes
        defaults = {}
        for base in reversed(cls.__mro__):
            defaults.update(base.__dict__.get("_box_defaults", {}))
        cls.__merge_internal_attrs()
        unknown = sorted(set(defaults) - set(BOX_OPTION_DEFAULTS))
        if unknown:
            raise BoxError(f"Unknown Box options in {cls.__name__}._box_defaults: {', '.join(unknown)}")
        cls._box_resolved_defaults = defaults

    @classmethod
    def __merge_internal_attrs(cls):
        """Add the names that the parents list in their _box_internal_attrs, and take a single string as one name"""
        names: dict[str, None] = {}
        for base in reversed(cls.__mro__):
            listed = base.__dict__.get("_box_internal_attrs") or ()
            names.update(dict.fromkeys([listed] if isinstance(listed, str) else listed))
        own = cls._box_internal_attrs
        if isinstance(own, str) or set(names) != set(own or ()):
            # The same kind of container, as a subclass can have been written with Parent._box_internal_attrs + [...]
            kind = type(own) if type(own) in (list, set, frozenset) else tuple
            cls._box_internal_attrs = kind(names)

    def __new__(cls, /, *args: Any, **kwargs: Any):
        """
        Due to the way pickling works in python 3, we need to make sure
        the box config is created as early as possible.
        """
        config = _build_box_config(cls, kwargs)
        obj = super().__new__(cls, *args, **kwargs)
        # Pickle reconstructs via __new__ + item assignment + __setstate__.
        # Item assignment happens first, while this Box still has default options,
        # so nested Box/BoxList values must be stored as-is (see __setitem__).
        config["__unpickling"] = True
        object.__setattr__(obj, "_box_config", config)
        return obj

    def __init__(self, /, *args: Any, **kwargs: Any):
        super().__init__()
        try:
            before = self._box_config
        except BoxError:  # the __new__ of a class need not call the one of Box
            before = {}
        config = _build_box_config(self.__class__, kwargs)
        if _SHARE_LISTS in before:  # the __init__ of a class need not pass on its options
            config[_SHARE_LISTS] = before[_SHARE_LISTS]
        object.__setattr__(self, "_box_config", config)
        if config["box_class"] is not self.__class__:
            _check_box_class(config["box_class"])
        duplicates = config["box_duplicates"]
        if duplicates != "ignore":
            if not isinstance(duplicates, str) or (duplicates != "error" and not duplicates.startswith("warn")):
                raise BoxValueError(f'box_duplicates must be "ignore", "warn" or "error", got {duplicates!r}')
            if not config["conversion_box"]:
                raise BoxError("box_duplicates are only for conversion_boxes")
        if config["camel_killer_box_keep_keys"] and config["camel_killer_box"] and not config["conversion_box"]:
            raise BoxError("camel_killer_box_keep_keys needs conversion_box, it provides the snake_case aliases")
        if dict.__len__(self):  # a subclass can have its own truth value or length
            self.__keep_items(before)
        renamed = None if duplicates == "ignore" else self.__renamed_keys()
        itself = NO_DEFAULT
        if len(args) == 1:
            source = args[0]
            if isinstance(source, str):
                raise BoxValueError("Cannot extrapolate Box from string")
            if isinstance(source, (dict, Mapping)) or hasattr(source, "keys"):
                if type(source) is type(self):
                    itself, items = source, source.__items_to_copy()
                elif isinstance(source, (dict, Mapping)):
                    itself, items = source, source.items()
                else:
                    # Anything with keys() and item access is a mapping to dict() and to Box.update(), a sqlite3.Row
                    # for one. Read it as one here too, not as an iterable of pairs, which a Row's values are not.
                    items = {k: source[k] for k in source.keys()}.items()
                # The items of a Box went through its options already. A copy doesn't recast them again, and with
                # box_dots a key with a separator is the literal key it was there, not a path
                if isinstance(source, Box):
                    config["__copied"] = source._box_config
                self.__fill(items, renamed, source, config["default_box"] and self.__skips_none(source))
                config.pop("__copied", None)
                if isinstance(source, Box):
                    source._comment_copy_to(self)
            elif isinstance(source, Iterable):
                self.__fill(source, renamed)
            else:
                raise BoxValueError("First argument must be mapping or iterable")
        elif args:
            raise BoxTypeError(f"Box expected at most 1 argument, got {len(args)}")
        if kwargs:
            self.__fill(kwargs.items(), renamed, itself)

        config["__created"] = True
        config.pop("__own", None)
        if _SHARE_LISTS in config:
            config.pop(_SHARE_LISTS).used = True

    def __items_to_copy(self):
        """
        The items for another Box of this class, whatever its items() makes of them. If it has a __getitem__ and a
        __setitem__ of its own, they can undo each other, so what the other Box stores again has to be read by it.
        """
        cls, config_box = type(self), box.ConfigBox
        if cls is not Box and cls.__getitem__ not in (Box.__getitem__, config_box.__getitem__):
            if cls.__setitem__ not in (Box.__setitem__, config_box.__setitem__):
                return [(key, self[key]) for key in dict.keys(self)]
        return list(dict.items(self))  # at once, another thread can add keys meanwhile

    def __fill(self, items, renamed=None, itself=NO_DEFAULT, skip_none=False):
        """
        Store the items of a dict or another Box, which get their own copies of its BoxLists, see __unshared. `itself`
        is that dict. If it is one of its own values, that value becomes a copy of this Box with the items before it, as
        following it would never end. For `renamed` see __check_renamed.
        """
        for key, value in items:
            if value is None and skip_none:
                continue
            if value is itself:
                value = self
            if renamed is not None:
                self.__check_renamed(key, renamed)
            if isinstance(value, box.BoxList) and _SHARE_LISTS not in self._box_config:
                value = self.__unshared(key, value)
            self.__setitem__(key, value)

    def __keep_items(self, before):
        """The items that are there already when ``__init__`` is called, they were stored with the options `before`"""
        if before.get("__created"):
            # Called again, for example by a class that always returns the same Box. Its items went through the options
            # then. They and the nested Boxes stay the same objects, and keep their comments and attributes
            for name in ("__comments", "__comments_document", "__safe_keys", "__pending_parent", "__kept"):
                if name in before:
                    self._box_config[name] = before[name]
            self.__renew_safe_keys()
            return
        items = list(dict.items(self))
        # Set by a subclass before it called this __init__, store them again with the options that are new to them
        super().clear()
        self._box_config["__copied"] = before
        for k, v in items:
            self.__setitem__(k, v)
        del self._box_config["__copied"]

    @classmethod
    def fromkeys(cls, iterable, value=None, /):
        defaults = cls._box_resolved_defaults
        if not defaults.get("frozen_box") and defaults.get("box_duplicates", "ignore") == "ignore":
            return super().fromkeys(iterable, value)
        # dict.fromkeys adds the keys to an empty Box, which a class that is frozen by its _box_defaults refuses, and
        # one by one, so keys that camel_killer_box makes one aren't noticed
        return cls((key, value) for key in iterable)

    def __transforms_none(self):
        return self._box_config["default_box"] and self._box_config["default_box_none_transform"]

    def __skips_none(self, source):
        """
        Whether the None values of `source` are left out, as default_box_none_transform treats them as missing. A Box
        with that option itself only holds those that were put there on purpose, they are kept.
        """
        return self.__transforms_none() and not (isinstance(source, Box) and source.__transforms_none())

    def __add__(self, other: Mapping[Any, Any]):
        if not isinstance(other, (dict, Mapping)):
            raise BoxTypeError("Box can only merge two boxes or a box and a mapping.")
        new_box = self.copy()
        new_box.merge_update(other, _force_unfrozen=_FORCE_UNFROZEN)  # type: ignore[attr-defined]
        return new_box

    def __radd__(self, other: Mapping[Any, Any]):
        if not isinstance(other, (dict, Mapping)):
            raise BoxTypeError("Box can only merge two boxes or a box and a mapping.")

        new_box = other.copy() if isinstance(other, Box) else self.__new_from_plain(other)
        new_box.merge_update(self, _force_unfrozen=_FORCE_UNFROZEN)  # type: ignore[attr-defined]
        new_box._box_config["frozen_box"] = self._box_config["frozen_box"]  # type: ignore[attr-defined]
        return new_box

    def __new_from_plain(self, other):
        """A top-level Box of this box's class and options holding the data of a plain dict or another mapping."""
        return self.__filled_with(other, self.__detached_config())

    def __filled_with(self, data, options):
        """
        A Box of this class with the attributes of this one, which stores the items of `data` itself. Its ``__init__``
        isn't called, see __duplicate.
        """
        new = Box.__new__(type(self), **options)
        _copy_attributes(self, new, {id(self): new})
        Box.__init__(new, data, **options)
        return new

    def __iadd__(self, other: Mapping[Any, Any]):
        if not isinstance(other, (dict, Mapping)):
            raise BoxTypeError("Box can only merge two boxes or a box and a mapping.")
        self.merge_update(other)
        return self

    def __or__(self, other: Mapping[Any, Any]):
        if not isinstance(other, (dict, Mapping)):
            raise BoxTypeError("Box can only merge two boxes or a box and a mapping.")
        return self.copy().__union_update(other)

    def __ror__(self, other: Mapping[Any, Any]):
        if not isinstance(other, (dict, Mapping)):
            raise BoxTypeError("Box can only merge two boxes or a box and a mapping.")
        frozen = self._box_config["frozen_box"]
        if not isinstance(other, Box):
            new_box = self.__new_from_plain(other)
        elif other._box_config["frozen_box"] == frozen:
            new_box = other.copy()
        else:
            new_box = other.__filled_with(other, {**other.__detached_config(), "frozen_box": frozen})
        return new_box.__union_update(self)

    def __union_update(self, other: Mapping[Any, Any]):
        # Let the new box accept writes without constructing mutable children.
        self._box_config["__force_unfrozen"] = True
        try:
            self.update(other)
        finally:
            del self._box_config["__force_unfrozen"]
            self._box_config.pop("__own", None)
        return self

    def __ior__(self, other: Mapping[Any, Any]):  # type: ignore[override]  # ty: ignore[incompatible-method-override]
        if not isinstance(other, (dict, Mapping)):
            raise BoxTypeError("Box can only merge two boxes or a box and a mapping.")
        self.update(other)
        return self

    def __sub__(self, other: Mapping[Any, Any]):
        if not isinstance(other, (dict, Mapping)):
            raise BoxTypeError("Box can only compare two boxes or a box and a mapping.")
        config = self.__detached_config()
        return self.__minus(self.__subtrahends(other, config), self.__detached_namespace())

    def __isub__(self, other: Mapping[Any, Any]):
        if not isinstance(other, (dict, Mapping)):
            raise BoxTypeError("Box can only compare two boxes or a box and a mapping.")
        self._check_frozen()
        removals: list[tuple[Box, Any, Any]] = []
        self.__find_removals(self.__subtrahends(other), removals)
        # Everything that can be refused comes before the first change
        changes = [
            (owner, key, None if others is None else owner.__nested_minus(key, others))
            for owner, key, others in removals
        ]
        before: dict[int, tuple[Box, dict, dict]] = {}
        try:
            for owner, key, difference in changes:
                if id(owner) not in before:
                    before[id(owner)] = (owner, dict(dict.items(owner)), owner.__saved_config())
                if difference is not None:
                    dict.__setitem__(owner, key, difference)
                elif dict.__contains__(owner, key):  # a Box can be in there twice
                    del owner[key]
        except BaseException:  # from the __delitem__ of a subclass
            for owner, items, config in before.values():
                dict.clear(owner)
                dict.update(owner, items)
                owner._box_config.clear()
                owner._box_config.update(config)
            raise
        return self

    def __saved_config(self):
        """The config with its own copy of what changes when a key is deleted"""
        return {
            name: {k: dict(v) if isinstance(v, dict) else v for k, v in value.items()}
            if isinstance(value, dict) and name.startswith("__")
            else value
            for name, value in self._box_config.items()
        }

    @limit_recursion
    def __find_removals(self, others, removals):
        """
        Add what ``-`` leaves out to `removals`: the Box, the key in it, and None, or for a frozen Box, which can't be
        changed in place, `others` to subtract from it. Returns whether nothing is left of this Box.
        """
        left = dict.__len__(self)
        others = self.__with_paths(others)
        for item in self:
            if not self.__is_in(item, others):
                continue
            gone = True
            if self.__are_boxes(item, others):
                child = self[item]
                found = len(removals)
                gone = child.__find_removals(self.__nested(item, others), removals)
                if gone or child._box_config["frozen_box"]:
                    changed = len(removals) > found
                    del removals[found:]
                    if changed and not gone:
                        removals.append((self, item, others))
            if gone:
                removals.append((self, item, None))
                left -= 1
        return not left

    @limit_recursion
    def __minus(self, others, namespace):
        """A copy without the keys that any of `others` has, see __subtrahends()"""
        remaining = {}
        first, *more = others = self.__with_paths(others)
        for item in self:
            if item not in first and not (more and self.__is_in(item, more)):
                # Only the class has a key that isn't stored
                remaining[item] = dict.__getitem__(self, item) if dict.__contains__(self, item) else self[item]
            elif self.__are_boxes(item, others):
                # The operator only takes one Box, but the class of the nested one may have its own
                difference = self.__nested_minus(item, others) if more else self[item] - first[item]
                if dict.__len__(difference):
                    remaining[item] = difference
        return self.__duplicate({}, namespace, remaining)

    def __nested_minus(self, item, others):
        child = self[item]
        return child.__minus(self.__nested(item, others), child._box_config["box_namespace"])

    def __subtrahends(self, other, config=None):
        """
        What to look for the keys of this Box in, to subtract `other`: in `other` as this Box reads it, so a key
        matches however it would be stored here, and if it is a Box with rules of its own in `other` itself too.
        """
        has_rules = False
        if isinstance(other, Box):
            plain = (False, Box.__setitem__, Box.__contains__)
            rules = other.__key_rules()
            if self.__key_rules() in (plain, rules):
                return [other]
            has_rules = rules != plain or other._box_config["box_dots"]
        read = self.__read_keys(other, config)
        return [other, read] if has_rules else [read]

    def __read_keys(self, other=(), config=None):
        """A Box with the keys of `other` as this Box stores them. box_dots paths stay as they are, see __with_paths"""
        # Only the keys of other count: its values must not be able to drop or reject one
        only_keys = {
            "box_recast": None,
            "box_duplicates": "ignore",
            "box_dots": False,
            "default_box": False,
            "frozen_box": False,
        }
        options = {**(config or self.__box_config()), **only_keys}
        plain: Any = box.ConfigBox if self._box_ignores_case else Box
        own_rules = self.__key_rules()[1:] != (plain.__setitem__, plain.__contains__)
        read: Any = dict.__new__(type(self) if own_rules else plain)
        read.__dict__["_box_config"] = _build_box_config(type(self), dict(options))
        # Without the attributes of this Box: a __setitem__ that saves every change would save `other` in its place
        try:
            Box.update(read, other)
            for key in self if own_rules else ():
                read.get(key)  # all that is done with it later
        except Exception:  # from the class, which can miss an attribute or reject a value
            read = dict.__new__(plain)
            read.__dict__["_box_config"] = _build_box_config(type(self), options)
            Box.update(read, other)
        return read

    def __with_paths(self, others):
        """
        `others`, and the box_dots paths in them by the key of this Box they start with. A path removes what it leads
        to, so nothing if it leads nowhere, and never a whole value that it can't go on in.
        """
        paths = None
        for other in others if self._box_config["box_dots"] else ():
            for path in other:
                if not self.__process_dotted_key(path) or path not in self:
                    continue
                if dict.__contains__(self, self._comment_resolve(path)):  # a literal key
                    continue
                key, children = _parse_box_dots(self, path)
                key = self._comment_resolve(self.__dots_int_key(key))
                child = self[key]
                if not isinstance(child, Box):
                    raise BoxTypeError(f"Cannot subtract {path!r}, it is in a {type(child).__name__}")
                if paths is None:
                    paths = self.__read_keys()
                if not dict.__contains__(paths, key):
                    paths.__store(key, child.__read_keys())
                paths[key].__store(child.__dots_int_key(children), other[path])
        return others if paths is None else [paths, *others]

    def __key_rules(self):
        """What decides under which key an item is stored and found. Boxes with the same rules agree about all keys"""
        return bool(self.__camel_destructive()), type(self).__setitem__, type(self).__contains__

    def __is_in(self, item, others):
        return any(item in other for other in others)

    def __are_boxes(self, item, others):
        """Whether there is a Box under `item` here and in all of `others` that have the key, so only its keys go"""
        return isinstance(self.get(item), Box) and all(
            isinstance(other.get(item), Box) for other in others if item in other
        )

    def __nested(self, item, others):
        """The __subtrahends() for the Box under `item`"""
        child = self[item]
        found = [other.get(item) for other in others if item in other]
        if len(others) > 1 and child.__key_rules() == self.__key_rules():
            # Read by the rules of this Box already, doing that again on every level would take quadratic time. Only
            # a Box kept by box_intact_types hasn't been, it is the same one in both
            if item not in others[-1] or found[0] is not found[-1]:
                return found
        return [read for value in {id(value): value for value in found}.values() for read in child.__subtrahends(value)]

    @limit_recursion
    def __hash__(self):
        if self._box_config["frozen_box"]:
            hashing = 54321
            for item in self.items():
                hashing ^= hash(item)
            return hashing
        raise BoxTypeError('unhashable type: "Box"')

    def __dir__(self) -> list[str]:
        items = set(super().__dir__())
        # Only show items accessible by dot notation
        for key in self.keys():
            if isinstance(key, str) and key.isidentifier() and not iskeyword(key):
                items.add(key)

        keep_keys = self._box_config["camel_killer_box_keep_keys"] and self._box_config["camel_killer_box"]
        for key in self.keys():
            if key not in items or keep_keys:
                if self._box_config["conversion_box"]:
                    key = self._safe_attr(key)
                    if key:
                        items.add(key)

        return list(items)

    def __contains__(self, item):
        if super().__contains__(item):
            return True
        if not isinstance(item, str):
            return False
        config = self._box_config
        # camel_killer_box renames keys on the way in, and __getitem__ maps the
        # original spelling back, so membership must accept it too. get(),
        # pop() and setdefault() all test membership first.
        if config["camel_killer_box"] and self.__camel_destructive() and super().__contains__(_camel_killer(item)):
            return True
        if not config["box_dots"] or not self.__process_dotted_key(item):
            return False
        first_item, children = _parse_box_dots(self, item)
        first_item = self.__dots_int_key(first_item)
        if not super().__contains__(first_item):
            if self.__camel_destructive() and super().__contains__(_camel_killer(first_item)):
                first_item = _camel_killer(first_item)
            else:
                return False
        it = self[first_item]
        if isinstance(it, Box):
            children = it.__dots_int_key(children)
            return _in_child(it.__contains__, children) if _is_long(item) else children in it
        if isinstance(it, (box.BoxList, _BoxTuple)):
            # children is the rest of the path starting with "[", e.g. "[0].x"
            try:
                it.__getitem__(children, _ignore_default=True)
            except (KeyError, IndexError, TypeError):
                return False
            return True
        # An intact dict or another mapping is traversed by lookups, writes and deletions as well. Other values
        # (strings, numbers) are not
        return isinstance(it, Mapping) and children in it

    def keys(self, dotted: bool = False):
        """
        The keys of the Box, like dict.keys().

        :param dotted: Return a sorted list with the box_dots path of every value instead, such as
            ``["a.b", "c[0].d"]`` (needs box_dots)
        """
        if not dotted:
            return super().keys()

        if not self._box_config["box_dots"]:
            raise BoxError("Cannot return dotted keys as this Box does not have `box_dots` enabled")

        return self._dotted_keys(nested=False)

    def _dotted_keys(self, *, nested: bool):
        keys = set()
        exclude = self._box_config["box_dots_exclude"]
        for key, value in self.items():
            if type(key) is str and type(value) in _PLAIN_TYPES:
                keys.add(key)
            # An int key can be a path segment too, see __dots_int_key. bool is an int, but "True" isn't digits
            elif isinstance(key, (str, int)) and not isinstance(key, bool):
                segment = _dotted_segment(key)
                # A string key wins for every path through this segment. Only
                # a top-level integer can still be addressed directly as an int.
                if isinstance(key, int) and dict.__contains__(self, segment):
                    if not nested:
                        keys.add(key)
                    continue
                # A literal key with a separator is only found on its own, a path that goes on below it is split
                # inside the key. A path that box_dots_exclude matches is not split at all
                literal = isinstance(key, str) and ("." in key or "[" in key)
                paths = []
                if isinstance(value, (dict, list, tuple)) and not literal:
                    paths = _dotted_below(value, segment)
                if exclude:
                    paths = [path for path in paths if self.__process_dotted_key(path)]
                keys.update(paths or [key])
        return sorted(keys, key=lambda x: str(x))

    def items(self, dotted: bool = False):
        """
        The items of the Box, like dict.items().

        :param dotted: Return a list of (path, value) for every path of ``keys(dotted=True)`` instead (needs box_dots)
        """
        if not dotted:
            return super().items()

        if not self._box_config["box_dots"]:
            raise BoxError("Cannot return dotted keys as this Box does not have `box_dots` enabled")

        return [(k, self[k]) for k in self.keys(dotted=True)]

    def get(self, key, default=NO_DEFAULT):
        if key not in self:
            if default is NO_DEFAULT:
                if self.__transforms_none():
                    return self.__get_default(key)
                else:
                    return None
            if isinstance(default, self._box_config["box_intact_types"]):
                return default
            if isinstance(default, dict) and not isinstance(default, Box):
                return self.__new_nested(key, default)
            if isinstance(default, list) and not isinstance(default, box.BoxList):
                return box.BoxList(default, **self.__box_config(extra_namespace=key))
            return default
        return self[key]

    def copy(self):
        """
        A Box of the same class, options and attributes with copies of the nested Boxes and BoxLists. Other values, and
        types in box_intact_types, are shared with the original, copy.deepcopy() copies them too. The ``__init__`` of
        the class isn't called.
        """
        return self.__duplicate({}, self.__detached_namespace())

    def __duplicate(self, memo, namespace, items=None, deep=False):
        """
        A copy, a slice or a difference, which only has the `items` left. No method of the class is called: its
        ``__init__`` can need other arguments or set other keys, and its ``__setitem__`` can change the values again.
        """
        new: Any = dict.__new__(type(self))
        shared = () if memo else self._box_internal_attrs or ()  # as documented, but not those of nested Boxes
        # An option can have been changed in the config, and a class can keep something in it. Copied at once, as
        # update() in another thread adds a mark to it
        config = self._box_config.copy()
        for name in list(config):
            if name[:2] == "__" and name not in (_UNSET, "__ignores_case"):
                del config[name]
        config.update({"box_namespace": namespace, "__created": True, "__safe_keys": {}})
        new.__dict__["_box_config"] = config
        memo[id(self)] = new
        memo.setdefault(id(memo), []).append(self)  # as copy.deepcopy() does, the id must not be used again
        for key, value in list(dict.items(self)) if items is None else items.items():
            if deep:
                key, value = copy.deepcopy(key, memo), copy.deepcopy(value, memo)
            elif type(value) not in _PLAIN_TYPES:
                value = _copy_of(value, config, memo, namespace is not False and (*namespace, key))
            new.__store(key, value)
        for safe_key in list(self._box_config.get("__safe_shared", ())):  # which one of several keys it stands for
            key = self._box_config["__safe_keys"].get(safe_key, NO_DEFAULT)
            if dict.__contains__(new, key):
                new._add_safe_key(key)
        _copy_attributes(self, new, memo, deep, shared)
        self._comment_copy_to(new)
        return new

    def __copy__(self):
        return self.copy()

    def __deepcopy__(self, memodict=None):
        return self.__duplicate({} if memodict is None else memodict, self._box_config["box_namespace"], deep=True)

    def __getnewargs_ex__(self):
        # Pickle stores the items before __setstate__ restores the options. They were renamed, recast and converted
        # when they were first stored, so the _box_defaults of a subclass must not do that again.
        new: Any = type(self).__new__
        if new is not Box.__new__ and all(p.kind is not p.VAR_KEYWORD for p in signature(new).parameters.values()):
            return (), {}  # the __new__ of the class takes no options
        options = {name: BOX_OPTION_DEFAULTS[name] for name in self._box_resolved_defaults if name in _STORE_OPTIONS}
        if self._box_config["box_intact_types"]:
            options["box_intact_types"] = self._box_config["box_intact_types"]
        return (), options

    def __setstate__(self, state):
        self.__dict__.update(state)
        safe_names = self.__dict__.pop("__safe_names", None)
        # Pickled by an older version, it can lack options that were added since, and have some that are gone
        # Not as an attribute: a subclass can refuse it in its __setattr__, or store it as a key
        self.__dict__["_box_config"] = {**BOX_OPTION_DEFAULTS, **state["_box_config"]}
        if "box_namespace" not in state["_box_config"]:  # Before Box 7, which is when options were removed
            for name in self._box_config.keys() - BOX_OPTION_DEFAULTS.keys():
                if not name.startswith("__"):
                    del self._box_config[name]
        self._box_config["__created"] = True
        self._box_config["__unpickling"] = False
        if safe_names != 9:
            self.__renew_safe_keys()

    def __renew_safe_keys(self):
        """Box 9 gives some keys another attribute than the version this Box was pickled with"""
        config = self._box_config
        named = list(config.get("__safe_keys", {}).values())
        config["__safe_keys"] = {}
        config.pop("__safe_shared", None)
        config.pop("__ci_index", None)  # a ConfigBox also drops its index of the attributes with this one
        for key in (*self.keys(), *named):  # the key that had an attribute keeps it
            self._add_safe_key(key)

    def __dots_int_key(self, item):
        """
        A segment of a box_dots path made of digits also matches the int key with that value, so
        "a.2" reaches {"a": {2: ...}} (#123). Only used for path segments, a str key of the same
        value wins, and plain (non dotted) keys are never mapped.
        """
        if (
            isinstance(item, str)
            and item[-1:].isdigit()
            and item.isascii()
            and item.lstrip("-").isdigit()
            and self._box_config["box_dots"]
            and not dict.__contains__(self, item)
        ):
            try:
                as_int = int(item)
            except ValueError:  # "--5", or more digits than int() converts
                return item
            if dict.__contains__(self, as_int):
                return as_int
        return item

    def __camel_destructive(self):
        """camel_killer_box renames keys to snake_case unless camel_killer_box_keep_keys is set"""
        return self._box_config["camel_killer_box"] and not self._box_config["camel_killer_box_keep_keys"]

    def __stored_key(self, key):
        """The key a new or existing item is stored under, camel_killer_box renames str keys that aren't there"""
        if isinstance(key, str) and self.__camel_destructive() and not dict.__contains__(self, key):
            return _camel_killer(key)
        return key

    def __was(self, option):
        """While this Box is filled with the items of another one: an option that Box applied to them already"""
        return self._box_config.get("__copied", {}).get(option)

    def __process_dotted_key(self, item):
        if not self._box_config["box_dots"] or not isinstance(item, str):
            return False
        exclude = self._box_config["box_dots_exclude"]
        # The start of "v1[0]" can be an excluded key
        if exclude and (exclude.fullmatch(item) if "[" in item else exclude.match(item)):
            return False
        return ("." in item or "[" in item) and not ("__copied" in self._box_config and self.__was("box_dots"))

    def __get_default(self, item, detached=False):
        """The default for a missing key. A `detached` one is neither stored in this Box nor linked to it."""
        config = self._box_config
        create = config["default_box_create_on_get"]
        if create and isinstance(item, str) and item in ("getdoc", "shape") and _is_ipython():
            return None  # IPython only looks whether they are there, which must not store them
        # Lookups never change a frozen Box
        store = create and not (config["frozen_box"] and config["__created"]) and not detached
        dotted = config["box_dots"] and self.__process_dotted_key(item)
        if dotted:
            # get() and attribute access come here without going on in the values the path starts with
            owner, rest = self.__owner_of_missing(item)
            if owner is not self or rest != item:
                return owner.__get_default(rest, detached)
            # A default dict can hold the next keys of the path
            default_value = config["default_box_attr"]
            from_dict = isinstance(default_value, dict) and not isinstance(default_value, config["box_intact_types"])
            # A new Box is stored as it is, like that of a missing key: box_recast is only for assigned values
            plain = not store or default_value is config["box_class"]
            if from_dict or (plain and not detached):
                value = self.__get_default_path(item, store, from_dict, detached)
                # It is linked to the Boxes on the way, a copy isn't
                return value.copy() if detached and isinstance(value, (Box, box.BoxList)) else value
        value = self.__new_default(item)
        if detached:
            return value
        if store:
            if dotted:
                first_item, children = _parse_box_dots(self, item)
                first_item = self.__stored_key(self.__dots_int_key(first_item))
                # An existing first_item only gets here when its value can't be looked into
                # (for example an int), so there is nowhere to store the default
                if first_item not in self:
                    self.__create_parent(first_item, children, value)
                    # The parent may hold its own copy of the value
                    value = self.__getitem__(item, _ignore_default=True)
            else:
                self.__store(self.__stored_key(item), value)
        elif isinstance(value, Box) and value is not self:
            # Lookups stay ephemeral, but a later assignment on this child
            # should create the missing parent keys (see _flush_pending_parent).
            # A strong reference is required: intermediate ephemeral parents are otherwise garbage collected.
            value._box_config["__pending_parent"] = (self, self.__stored_key(item), ())
        return value

    def __owner_of_missing(self, path):
        """The nested Box that a missing box_dots path ends or goes on in, and the rest of the path. Or this Box"""
        owner, rest = self, path
        while owner.__process_dotted_key(rest):
            key, children = _parse_box_dots(owner, rest)
            child = dict.get(owner, owner._comment_resolve(owner.__dots_int_key(key)), NO_DEFAULT)
            if child is NO_DEFAULT:
                break
            if not isinstance(child, Box):
                indexes, children = _leading_indexes(children)
                if children is None:
                    return self, path
                for index in indexes:
                    if not isinstance(child, (box.BoxList, _BoxTuple)) or index >= len(child):
                        return self, path
                    child = child[index]
                if not isinstance(child, Box):
                    return self, path
            if not child._box_config["default_box"]:
                return self, path
            owner, rest = child, child.__dots_int_key(children)
        return owner, rest

    def __get_default_path(self, path, store, from_dict, detached):
        """
        The default at the end of a missing box_dots path, linked to the ephemeral Boxes it needs on the way. So a later
        assignment creates the path, and nothing if its first key has been given a value since, as in box["a"]["b"].

        With `from_dict` the parents are defaults too, which can already hold the next key. Otherwise they are empty.
        """
        default_value = self._box_config["default_box_attr"]
        made_here = (
            from_dict
            or default_value is self._box_config["box_class"]
            or (default_value is dict and not issubclass(dict, self._box_config["box_intact_types"]))
        )
        value = None if made_here else self.__new_default(path)
        if not made_here and (value is self or not isinstance(value, Box)):
            return value
        owner, rest, parts = self, path, 0
        while True:
            key, children = _parse_box_dots(owner, rest) if owner.__process_dotted_key(rest) else (rest, None)
            key = owner.__stored_key(owner.__dots_int_key(key))
            if key in owner:
                if owner is self:  # its value can't be looked into, so there is no place for the default
                    return self.__new_default(path) if value is None else value
                try:
                    # With default_box_create_on_get, a lookup would store the default, and so attach the owner
                    found = (owner.pop if detached else owner.__getitem__)(owner.__dots_int_key(rest))
                except (IndexError, KeyError, TypeError) as err:
                    if store and isinstance(err, BoxTypeError):  # an index that can't be stored, as below
                        raise
                    return self.__new_default(path)
                if store:
                    owner._flush_pending_parent()
                return found
            indexes, children = ((), None) if children is None else _leading_indexes(children)
            parts += 1 + len(indexes)
            if parts > _LONG_PATH:
                break
            if children is None and value is not None:
                child = value
            elif from_dict:
                child = owner.__new_default(key)
            else:
                child = owner.__new_nested(key, in_list=bool(indexes))
            child._box_config["__pending_parent"] = (owner, key, indexes)
            if children is None:
                if store:
                    child._flush_pending_parent()
                return child
            owner, rest = child, children
        # Assigning to a path this deep fails as well
        value = self.__new_default(path) if value is None else value
        value._box_config["__pending_parent"] = (self, path, "Too many parts in a box_dots path")
        return value

    def __new_default(self, item):
        """A new default value for the missing key `item`"""
        default_value = self._box_config["default_box_attr"]
        intact_types = self._box_config["box_intact_types"]
        if type(default_value) in _PLAIN_TYPES:
            value = default_value
        elif isinstance(default_value, (dict, list)) and isinstance(default_value, intact_types):
            value = copy.copy(default_value)
        elif (default_value is dict or default_value is list) and issubclass(default_value, intact_types):
            value = default_value()
        elif default_value is self._box_config["box_class"] or default_value is dict:
            value = self.__new_nested(item)
        elif isinstance(default_value, dict):
            # As pairs, its keys need not be strings and can be named like a Box option
            value = self.__new_nested(item, default_value.items())
            value.__link_nested()
        elif isinstance(default_value, list) or default_value is list:
            items = default_value if isinstance(default_value, list) else None
            value = box.BoxList(items, **self.__box_config(extra_namespace=item))
        elif isinstance(default_value, Callable):
            # Parameters named key / box_instance receive the missing key and this box. Any other
            # parameter must be optional, so plain factories such as int, set or a lambda work too.
            args = []
            kwargs = {}
            try:
                params = list(signature(default_value).parameters.values())
            except (TypeError, ValueError):  # pragma: no cover (callables without a readable signature)
                params = []
            for param in params:
                if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD) or param.name in _PYPY_CLASS_PARAMETERS:
                    continue
                if param.name in ("key", "box_instance"):
                    passed = item if param.name == "key" else self
                    if param.kind is param.POSITIONAL_ONLY:
                        args.append(passed)
                    else:
                        kwargs[param.name] = passed
                elif param.default is param.empty:
                    raise BoxError(
                        "default_box_attr can only have the required arguments 'key' and 'box_instance', "
                        f"not {param.name!r}"
                    )
            value = default_value(*args, **kwargs)
            if isinstance(value, intact_types) or isinstance(value, (Box, box.BoxList)):
                pass
            elif isinstance(value, dict):
                value = self.__new_nested(item, value.items())
                value.__link_nested()
            elif isinstance(value, list):
                value = box.BoxList(value, **self.__box_config(extra_namespace=item))
        elif hasattr(default_value, "copy"):
            value = default_value.copy()
        else:
            value = default_value
        return value

    def __link_nested(self):
        """Writing to a Box nested in an ephemeral default has to attach that default, see _flush_pending_parent"""
        nested = list(self.values())
        seen = set()  # a list can contain itself
        while nested:
            value = nested.pop()
            if id(value) in seen or isinstance(value, self._box_config["box_intact_types"]):
                continue
            seen.add(id(value))
            if isinstance(value, Box):
                value._box_config["__pending_parent"] = (self, _ALREADY_STORED, ())
                nested.extend(value.values())
            elif isinstance(value, box.BoxList):
                nested.extend(value)

    def __new_nested(self, key, *args, in_list=False):
        """A new Box for `key`, or for the list there: a box_class, or for a key the Box class that box_recast has"""
        options = self.__box_config(extra_namespace=key)
        recast = None if in_list else self.__recast_of(key)
        if isinstance(recast, type) and issubclass(recast, Box):
            return recast(*args, **_options_for(recast, options, recast=True))
        box_class = self._box_config["box_class"]
        return box_class(*args, **_options_for(box_class, options))

    def __recast_of(self, key):
        """The type or function that box_recast has for `key`, None if there is none"""
        recasts = self._box_config["box_recast"]
        if not recasts:
            return None
        return recasts.get(key if key in recasts else self._recast_key(recasts, key, self.__stored_key(key)))

    def __box_config(self, extra_namespace: Any = NO_NAMESPACE) -> dict:
        """
        The options of this Box: to make another one of this class, or with `extra_namespace` those for the list under
        that key. A Box under it gets them from _options_for.
        """
        config = self._box_config
        out = {name: config[name] for name in BOX_OPTION_DEFAULTS}
        if extra_namespace is not NO_NAMESPACE and config["box_namespace"] is not False:
            if config["camel_killer_box"]:
                extra_namespace = self.__stored_key(extra_namespace)
            out["box_namespace"] = (*out["box_namespace"], extra_namespace)
        if _UNSET in config:
            unset = config[_UNSET]
            if extra_namespace is NO_NAMESPACE:
                # The class has the same defaults for them, and the new Box has to know that nobody passed them
                out = {k: v for k, v in out.items() if k not in unset or v is not unset[k] or k == "box_namespace"}
            else:
                out[_UNSET] = unset
        return out

    def __detached_config(self) -> dict:
        """The options for a copy, which has no namespace until it is nested again. False stays: it is turned off"""
        config = self.__box_config()
        if config["box_namespace"] is not False:
            del config["box_namespace"]
        return config

    def __detached_namespace(self):
        return self._box_config["box_namespace"] is not False and ()

    def __shares_lists(self, value):
        """
        Whether the copy of the Box `value` that is stored here shares its lists with it. Only one that is assigned
        itself does, not one in the data that this Box is made from or that update() gets.
        """
        config = self._box_config
        assigned = _SHARE_LISTS in config or (config["__created"] and "__copied" not in config)
        return assigned and _STANDS_FOR not in value._box_config

    def __to_copy(self):
        """A stand-in for this Box that is copied like one in the data of a Box, wherever it is assigned or appended"""
        out: Any = dict.__new__(type(self))
        out.__dict__.update(self.__dict__)
        out.__dict__["_box_config"] = {**self._box_config, _STANDS_FOR: self}
        dict.update(out, {k: out if v is self else v for k, v in list(dict.items(self))})
        return out

    def __recast(self, item, stored_key, value):
        """The value to store, and if it is a new Box or BoxList of the type asked for, to be stored as it is"""
        recasts = self._box_config["box_recast"]
        # The Box this value comes from did the same, unless only the new name of the key is in box_recast
        before = self.__was("box_recast") == recasts
        done = before and item in recasts
        if item not in recasts:
            found = self._recast_key(recasts, item, stored_key)
            if found not in recasts:
                return value, False
            # Another ConfigBox found it by the same key. Strings only differ in their case then
            done = before and self.__was("__ignores_case") and str(found).lower() == str(item).lower()
            item = found
        if _can_change(value) and dict.get(self, stored_key) is value:
            return value, False  # box.key += [1] stores the list that is already here, with new items
        recast = recasts[item]
        try:
            if isinstance(recast, type) and issubclass(recast, (Box, box.BoxList)):
                options = self.__box_config(extra_namespace=stored_key)
                if issubclass(recast, Box):
                    options = _options_for(recast, options, recast=True)
                    if isinstance(value, Box) and self.__shares_lists(value):
                        options = _share_lists(options)
                return create(recast, value, options) if _COMPILED else recast(value, **options), True
            if done or "__recast_done" in self._box_config:
                return value, False
            return recast(value), False
        except (RecursionError, MemoryError):
            raise
        except Exception as err:
            # What is in a dict or list stays out of the message. It can be secret, and str() ends the whole process for
            # one that is nested thousands of levels deep, in a thread of Python 3.12 or 3.13
            left_out = isinstance(value, (dict, list, tuple)) or (isinstance(value, (str, bytes)) and len(value) > 100)
            shown = f"a {type(value).__name__}" if left_out else value
            path = ".".join(map(str, (*(self._box_config["box_namespace"] or ()), stored_key)))
            message = f"Cannot convert {shown} to {recast} for key {path!r}"
            raise BoxValueError(message) from _exception_cause(err) or err

    def _recast_key(self, recasts, key, stored_key):
        """What to look for in box_recast if `key` isn't there, as camel_killer_box renames it"""
        return stored_key

    def _add_safe_key(self, key):
        """Let the attribute of `key` stand for it, other keys with the same attribute are remembered"""
        config = self._box_config
        if not config["conversion_box"]:
            return
        safe_key = self._safe_attr(key)
        safe_keys = config["__safe_keys"]
        other = safe_keys.get(safe_key, key)
        if other is not key and not _is_key(other, key):
            shared = config.setdefault("__safe_shared", {}).setdefault(safe_key, {})
            shared.setdefault(other)
            shared.pop(key, None)
            shared[key] = None
        safe_keys[safe_key] = key

    def _drop_safe_key(self, key):
        """Release the attribute of a deleted `key`, to the last set of the other keys it also stands for"""
        if not self._box_config["conversion_box"]:
            return
        safe_key = self._safe_attr(key)
        safe_keys = self._box_config["__safe_keys"]
        all_shared = self._box_config.get("__safe_shared", {})
        shared = all_shared.get(safe_key, {})
        shared.pop(key, None)
        if safe_key in safe_keys and _is_key(safe_keys[safe_key], key):
            if shared:
                # Taken out and put back, reversed() would skip every key deleted before
                safe_keys[safe_key], _ = shared.popitem()
                shared[safe_keys[safe_key]] = None
            else:
                del safe_keys[safe_key]
                all_shared.pop(safe_key, None)

    def __store(self, item, value):
        """Store a converted value. Nothing changes before, so a rejected one leaves no attribute or parent behind."""
        config = self._box_config
        if config["box_duplicates"] != "ignore":
            self._conversion_checks(item)
        if "__pending_parent" in config:
            hash(item)  # an unhashable key is rejected too, before the parent is attached
            self._flush_pending_parent()
        super().__setitem__(item, value)
        self._add_safe_key(item)

    def __unshared(self, key, value):
        """
        The copy of a BoxList that this Box gets when it is filled with the data of a dict or another Box. Only
        box.key = box_list shares the list. A frozen Box makes its own copy of every list, see __setitem__.
        """
        if (
            self._box_config["frozen_box"]
            or isinstance(value, self._box_config["box_intact_types"])
            or dict.get(self, self._comment_resolve(key)) is value
        ):
            return value
        options = self.__box_config(extra_namespace=key)
        recast = self.__recast_of(key)
        if isinstance(recast, type) and issubclass(recast, (Box, box.BoxList)):
            return value  # makes a new one
        if recast is not None:
            # What it returns is converted where it is stored, with the options of this Box. Doing that here as well
            # would take twice as long on every level
            options = {**value.box_options, "box_namespace": options["box_namespace"]}
        return value._rebuilt(options)

    def __rebuilds_tuple(self, item, value):
        """
        Whether the Boxes in a tuple have to be made again with the options of this Box. A _BoxTuple holds those that
        another Box made, which can be frozen or still change, and so does a namedtuple from a Box with
        modify_tuples_box. Other tuples are left alone without that option.
        """
        config = self._box_config
        if not isinstance(value, _BoxTuple):
            return config["modify_tuples_box"] or (
                self.__was("modify_tuples_box")
                and hasattr(value, "_make")
                and not isinstance(value, self.__was("box_intact_types"))
            )
        if config["frozen_box"]:
            # Nothing in the tuples of a frozen Box can change, so its copies share them
            return not ("__copied" in config and _same_options(config["__copied"], config))
        return dict.get(self, item) is not value

    def __slice(self, item):
        items = dict(list(dict.items(self))[item])  # at once, as another thread can delete keys meanwhile
        return self.__duplicate({}, self._box_config["box_namespace"], items)

    def __getitem__(self, item, _ignore_default=False):
        try:
            return super().__getitem__(item)
        except KeyError as err:
            if isinstance(item, str) and item == "_box_config":
                cause = _exception_cause(err)
                raise BoxKeyError("_box_config should only exist as an attribute and is never defaulted") from cause
            if isinstance(item, slice):
                # In Python 3.12 this changes to a KeyError instead of TypeError
                return self.__slice(item)
            # Before a path, as an unconverted key is, see __contains__
            if self._box_config["camel_killer_box"] and self.__camel_destructive() and isinstance(item, str):
                converted = _camel_killer(item)
                if converted in self.keys():
                    return super().__getitem__(converted)
            if self._box_config["box_dots"] and self.__process_dotted_key(item):
                first_item, children = _parse_box_dots(self, item)
                first_item = self.__dots_int_key(first_item)
                if not dict.__contains__(self, first_item) and self.__camel_destructive():
                    first_item = _camel_killer(first_item)
                if dict.__contains__(self, first_item) or first_item in self.keys():  # a subclass can add keys
                    child = self[first_item]
                    if isinstance(child, Box):
                        children = child.__dots_int_key(children)
                    try:
                        if isinstance(child, (Box, box.BoxList, _BoxTuple)):
                            if _is_long(item):
                                return _child_item(child, children, _ignore_default)
                            if _ignore_default:
                                return child.__getitem__(children, _ignore_default=True)
                        return child[children]
                    except (KeyError, TypeError):
                        if not _goes_past_value(child, children):
                            raise
            if self._box_config["default_box"] and not _ignore_default:
                return self.__get_default(item)
            raise BoxKeyError(str(err)) from _exception_cause(err)
        except TypeError as err:
            if isinstance(item, slice):  # pragma: no cover (Python 3.11, slices became hashable in 3.12)
                return self.__slice(item)
            raise BoxTypeError(str(err)) from _exception_cause(err)

    def __getattr__(self, item):
        if item in _NOT_FROM_DATA and item not in self.__dict__:
            if item == "_box_config":  # before any method that needs it
                raise BoxError("_box_config key must exist")
            raise BoxKeyError(f"{item}: Keys with this name are only found by item access")
        try:
            try:
                value = self.__getitem__(item, _ignore_default=True)
            except KeyError:
                value = object.__getattribute__(self, item)
        except AttributeError as err:
            if self._box_config["conversion_box"]:
                safe_key = self._safe_lookup(item)
                if safe_key in self._box_config["__safe_keys"]:
                    return self.__getitem__(self._box_config["__safe_keys"][safe_key])
            # An internal attribute that isn't set is no missing key, and neither is a name the class defines: that
            # only gets here when its property raised AttributeError. Names in __slots__ stay keys
            if (
                self._box_config["default_box"]
                and item not in self._box_internal_attrs
                and isinstance(_class_attribute(self, item), (type(None), MemberDescriptorType))
            ):
                if item.startswith("_") and item.endswith("_"):
                    raise BoxKeyError(f"{item}: Does not exist and internal methods are never defaulted")
                return self.__get_default(item)
            raise BoxKeyError(*err.args) from _exception_cause(err)
        return value

    @limit_recursion
    def _flush_pending_parent(self):
        """
        With `default_box_create_on_get=False` a missing key returns an ephemeral child Box that is
        not stored in its parent. The first time something is actually written to that child, attach it
        (and any ephemeral ancestors) to the parent so `b.a.b = 1` creates `a`.

        Nothing is attached if the key has been given a real value since the child was handed out:
        the stale child is left detached rather than overwriting data, so writes to it are lost
        just like any other ephemeral lookup.
        """
        pending = self._box_config.get("__pending_parent")
        if pending is None:
            return
        # `indexes` lead to this child in a list that is missing at `key`, or say why there can't be one
        parent, key, indexes = pending
        if isinstance(indexes, str):
            raise BoxTypeError(indexes)
        # _comment_resolve: a ConfigBox may have got the key in another case
        missing = key is not _ALREADY_STORED and not dict.__contains__(parent, parent._comment_resolve(key))
        value: Any = self
        if missing:
            parent._check_frozen()
            if parent._box_config["box_duplicates"] != "ignore":
                parent._conversion_checks(key)  # a rejected key must not leave the parents of this one behind
            for index in reversed(indexes):
                items = box.BoxList(**parent.__box_config(extra_namespace=key))
                for item in [*([None] * index), value]:
                    list.append(items, item)
                value = items
        parent._flush_pending_parent()
        if missing:
            dict.__setitem__(parent, key, value)
            parent._add_safe_key(key)
        del self._box_config["__pending_parent"]

    def _comment_store(self, create: bool = True) -> Any:
        store = self._box_config.get("__comments")
        if store is None and create:
            store = self._box_config["__comments"] = {}
        return store

    def _comment_document(self, create: bool = True) -> Any:
        document = self._box_config.get("__comments_document")
        if document is None and create:
            document = self._box_config["__comments_document"] = {}
        return document

    def _comment_check_frozen(self):
        if self._box_config["frozen_box"] and self._box_config["__created"]:
            raise BoxError("Box is frozen")

    def _comment_resolve(self, key):
        """The stored key a key from YAML or the comment API refers to (camel_killer renames keys)."""
        if dict.__contains__(self, key):
            return key
        if isinstance(key, str) and self.__camel_destructive():
            converted = _camel_killer(key)
            if dict.__contains__(self, converted):
                return converted
        return key

    def _comment_owner(self, key):
        """(container, key) that holds the comment for `key`, following box_dots paths."""
        if key is None:
            return self, None
        return self._comment_place(key)

    def _comment_place(self, key):
        """_comment_owner() for a key of the data, which can be None"""
        resolved = self._comment_resolve(key)
        if dict.__contains__(self, resolved):
            return self, resolved
        if self.__process_dotted_key(key):
            first, children = _parse_box_dots(self, key)
            first = self._comment_resolve(self.__dots_int_key(first))
            if dict.__contains__(self, first):
                child = dict.__getitem__(self, first)
                if isinstance(child, (Box, box.BoxList, _BoxTuple)):
                    return _in_child(child._comment_owner, _dots_child_key(child, children))
        raise BoxKeyError(f"{key!r} is not in the Box, comments can only be attached to existing keys")

    def _comment_copy_to(self, other):
        for key, comment in (self._box_config.get("__comments") or {}).items():
            try:  # camel_killer_box may have renamed it on the way, or box_dots split it
                owner, key = other._comment_place(key)
            except BoxKeyError:
                continue
            owner._comment_store()[key] = copy.deepcopy(comment)
        document = self._box_config.get("__comments_document")
        if document:
            other._comment_document().update(copy.deepcopy(document))

    # ---- Comments (#184): kept outside the data, written by to_yaml with ruamel.yaml ----

    def get_comment(self, key: Any = None) -> dict | None:
        """
        Return the comments of `key` as ``{"before": text, "eol": text}`` (a position without a comment
        is left out), or None. ``key=None`` returns the document comments ``{"start": ..., "end": ...}``.
        With box_dots, `key` can be a dotted path.
        """
        return _comments.get_comment(self, key)

    def set_comment(self, key: Any, text: Any, position: str | None = None) -> None:
        """
        Attach a comment to an existing key. `position` is "eol" (default, on the key's line) or
        "before" (lines above the key, may contain newlines). ``key=None`` sets a document comment,
        position "start" (default) or "end". An empty `text` removes the comment at that position.
        """
        _comments.set_comment(self, key, text, position)

    def del_comment(self, key: Any = None) -> None:
        """Remove every comment of `key` (``None``: the document comments)."""
        _comments.del_comment(self, key)

    def __getstate__(self):
        # Ephemeral-child bookkeeping (a reference to the parent) must never be pickled, and ids are no use in a copy
        state = self.__dict__.copy()
        config = state["_box_config"]
        if "__pending_parent" in config or "__kept" in config:
            state["_box_config"] = {k: v for k, v in config.items() if k not in ("__pending_parent", "__kept")}
        state["__safe_names"] = 9  # the major version whose _safe_attr made the "__safe_keys"
        return state

    def _check_frozen(self):
        config = self._box_config
        if config["frozen_box"] and config["__created"] and not config.get("__force_unfrozen"):
            raise BoxError("Box is frozen")

    def __setitem__(self, key, value):
        config = self._box_config
        if config["frozen_box"]:
            self._check_frozen()
        # A literal key with a separator comes before a path, as in lookups and deletions. An empty Box has none, and
        # a long path makes one for every segment
        if (
            config["box_dots"]
            and self.__process_dotted_key(key)
            and not (dict.__len__(self) and dict.__contains__(self, self.__stored_key(key)))
        ):
            first_item, children = _parse_box_dots(self, key)
            first_item = self.__stored_key(self.__dots_int_key(first_item))
            if "__copied" in config and config["__created"] and isinstance(value, Box):
                if not isinstance(value, config["box_intact_types"]):
                    value = value.__to_copy()  # from update(), which the Box at the end of the path doesn't know
            if dict.__contains__(self, first_item) or first_item in self.keys():  # as in __getitem__
                child = self[first_item]
                filling = config.get("__force_unfrozen")
                # The list of a frozen Box is a tuple, but not one that box_intact_types means
                intact = not isinstance(child, _BoxTuple) and isinstance(child, config["box_intact_types"])
                if isinstance(child, (box.BoxList, _BoxTuple)):
                    if intact and not config["__created"]:
                        intact = id(child) not in self.__own()  # a list that an earlier path created isn't the user's
                    if filling or config["frozen_box"] or not (config["__created"] or intact):
                        return super().__setitem__(first_item, self.__changed_list(first_item, child, children, value))
                elif filling and (intact or not isinstance(child, Box)) and hasattr(child, "__setitem__"):
                    # An operator shares intact values, and objects such as a UserDict, with its operand
                    if id(child) not in self.__own():
                        child = copy.copy(child)
                        self.__own()[id(child)] = child
                        super().__setitem__(first_item, child)
                if hasattr(child, "__setitem__"):
                    return self.__set_dotted(child, _dots_child_key(child, children), value)
            elif config["default_box"]:
                return self.__create_parent(first_item, children, value)
            else:
                raise BoxKeyError(
                    f"There is no {first_item!r} to store {key!r} in, box_dots makes that key a path. Turn on "
                    "default_box to create what is missing, or keep keys with dots as they are with box_dots_exclude"
                )
        stored_key = self.__stored_key(key) if config["camel_killer_box"] else key
        if config["box_recast"]:
            value, recast_box = self.__recast(key, stored_key, value)
            if recast_box and not self.__has_dotted(stored_key):
                return self.__store(stored_key, value)
        if type(value) in _PLAIN_TYPES:
            return self.__store(stored_key, value)
        if config["frozen_box"]:
            value = _frozen_value(value, config["box_intact_types"])
        # Types in box_intact_types are stored as they are
        if config["box_intact_types"] and isinstance(value, config["box_intact_types"]):
            value = _value_for(None, value)
            if isinstance(value, Box) and config["frozen_box"]:
                config.setdefault("__kept", {})[id(value)] = value
            return self.__store(stored_key, value)
        # Pickle sets items before __setstate__, so this Box still has default
        # options. Nested Box/BoxList objects already carry the correct config
        # from their own unpickle; recreating them here would drop box_dots etc.
        if config.get("__unpickling") and isinstance(value, (Box, box.BoxList, _BoxTuple)):
            return self.__store(stored_key, value)
        # This is the magic sauce that makes sub dictionaries into new box objects
        if isinstance(value, dict):
            # If a dotted key already wrote to the Box at this key, merge the new dict into it instead of overwriting
            # it. Without one the key is repeated, and the last value wins as in a dict
            # This fixes issue #305 where dotted keys are lost when a non-dotted key with the same prefix comes after
            if self.__has_dotted(stored_key):
                skip_none = self.__skips_none(value)
                child = self[stored_key]
                renamed = child.__renamed_keys()
                before = child.__mark_copied(value)
                try:
                    for k, v in value.items():
                        if v is not None or not skip_none:
                            if renamed is not None:
                                child.__check_renamed(k, renamed)
                            v = child.__unshared(k, v) if isinstance(v, box.BoxList) else v
                            self.__set_in_child(child, k, v)
                finally:
                    child.__unmark_copied(before)
                return
            # The Box that is already stored here stays the same object, as in box.nested |= {...}
            if isinstance(value, Box) and dict.get(self, stored_key) is value:
                return self.__store(stored_key, value)
            # We always re-create even if it was already a Box object to pass down configurations correctly
            box_class = config["box_class"]
            options = _options_for(box_class, self.__box_config(extra_namespace=stored_key))
            if isinstance(value, Box) and self.__shares_lists(value):
                options = _share_lists(options)
            value = create(box_class, value, options) if _COMPILED else box_class(value, **options)
        elif isinstance(value, list) and not isinstance(value, box.BoxList):
            if config["frozen_box"]:
                value = _recursive_tuples(
                    value,
                    recreate_tuples=config["modify_tuples_box"],
                    **self.__box_config(extra_namespace=stored_key),
                )
            else:
                options = self.__box_config(extra_namespace=stored_key)
                value = create(box.BoxList, value, options) if _COMPILED else box.BoxList(value, **options)
        elif isinstance(value, box.BoxList):
            own, options = self.__box_config(extra_namespace=stored_key), value.box_options
            unused = not list.__len__(value) and "box_namespace" not in options
            other_unset = _UNSET in options and _UNSET not in own
            if config["frozen_box"] or other_unset or not _same_options(options, own, unused):
                # A frozen Box gets its own frozen copy, the list it was given stays as it was. A list that was built
                # with other options, for example by another Box, keeps them and its items, this Box gets a copy
                value = value._rebuilt(own)
            else:
                options.update(own)
        elif isinstance(value, tuple) and self.__rebuilds_tuple(stored_key, value):
            value = _recursive_tuples(
                value,
                recreate_tuples=config["modify_tuples_box"] or bool(self.__was("modify_tuples_box")),
                **self.__box_config(extra_namespace=stored_key),
            )
        self.__store(stored_key, value)

    def __create_parent(self, key, children, value):
        """Store a new container under the missing `key` of a box_dots path, holding `value` at the rest of the path"""
        # Filled before it is stored, so a path or value that is rejected doesn't leave an empty container behind.
        # A path continuing with "[...]" needs a list, otherwise "[0]" is stored under an empty-string key of a Box
        if children.startswith("["):
            frozen = self._box_config["frozen_box"]
            container = _BoxTuple() if frozen else box.BoxList(**self.__box_config(extra_namespace=key))
            if frozen or not self._box_config["__created"]:
                container = self.__changed_list(key, container, children, value)
            else:
                container[children] = value
        else:
            created = self._box_config["__created"]  # the data a Box is built from stays as it is
            container = self.__new_nested(key, *(_path_defaults(self._box_config) if created else ()))
            self.__set_dotted(container, _dots_child_key(container, children), value)
        self.__store(key, container)

    def __own(self):
        """
        What was copied to write to it since this Box is being built, or filled by an operator, by id. It is written to
        directly from then on, a copy for every path would take quadratic time. See also __set_dotted.
        """
        return self._box_config.setdefault("__own", {})

    def __set_dotted(self, child, key, value):
        """
        Write a dotted key's remainder into a child. While this Box is being built, the Boxes this writes to or adds are
        remembered, so a dict that comes for them later is merged, see __setitem__. True marks those that are
        the value of a dotted key, which the same key replaces when it comes again.
        """
        if self._box_config["__created"] or not isinstance(child, Box):
            return self.__set_in_child(child, key, value)
        marked = self.__own().setdefault("dotted", {})
        is_dict = isinstance(value, dict)
        # Missing if the path goes on below `key`, the child does this then
        before = dict.get(child, child._comment_resolve(key)) if is_dict else None
        if marked.get(id(before), (None, False))[1]:
            del marked[id(before)]
        self.__set_in_child(child, key, value)
        marked[id(child)] = child, False
        stored = dict.get(child, child._comment_resolve(key)) if is_dict else None
        if isinstance(stored, Box):
            marked.setdefault(id(stored), (stored, True))

    def __has_dotted(self, key):
        """Whether a dotted key wrote to the Box under `key` while this Box is being built, see __set_dotted"""
        config = self._box_config
        if not config["box_dots"] or config["__created"] or key not in self:
            return False
        return id(self[key]) in self.__own().get("dotted", ())

    @limit_recursion
    def __changed_list(self, key, items, path, value):
        """
        `items`, the list stored under `key`, with `value` at the box_dots `path` in it. The first change makes a copy:
        the lists of a frozen Box that is being built can't be written to, and those of a Box filled by an operator
        belong to its operand. In a Box that isn't frozen a tuple stays as it is, only the Boxes in it can change.
        """
        config = self.__box_config(extra_namespace=key)
        kept = getattr(items, "_kept", None)
        pos, children = _split_index(path)
        fixed = isinstance(items, _BoxTuple) and not config["frozen_box"]
        if fixed and children is None and "__recast_done" not in self._box_config:  # not a merged item
            raise BoxTypeError(f"Cannot change {path!r} of a tuple")
        fills = config["default_box"] and not fixed
        missing = pos - len(items) + 1 if fills else 0
        current = child = None if missing > 0 else items[pos]
        own = self.__own()
        if children is not None:
            if fills and _makes_way(child):
                if children.startswith("["):
                    child = _BoxTuple() if config["frozen_box"] else box.BoxList(**config)
                else:
                    defaults = _path_defaults(config) if self._box_config["__created"] else ()
                    child = self.__new_nested(key, *defaults, in_list=True)
                    own[id(child)] = child
            if isinstance(child, (box.BoxList, _BoxTuple)):
                child = self.__changed_list(key, child, children, value)
            elif hasattr(child, "__setitem__"):
                if kept and id(child) in kept and not self._box_config["__created"]:
                    _refuse_frozen(child)
                if id(child) not in own:
                    intact = isinstance(child, config["box_intact_types"]) or not isinstance(child, dict)
                    child = copy.copy(child) if intact else self.__new_nested(key, child, in_list=True)
                    own[id(child)] = child
                    if isinstance(child, Box):  # What it took over from the first one is no intact value of the user
                        child._box_config["__kept"] = {**items[pos]._box_config.get("__kept", {})}
                self.__set_in_child(child, _dots_child_key(child, children), value)
            else:
                at = path[: path.index("]") + 1]
                raise BoxTypeError(f"Cannot set {children!r} in the {type(child).__name__} at {at}")
            if child is current:
                return items
        elif isinstance(items, box.BoxList):
            child = items._convert(value)
        else:
            converted = _recursive_tuples([value], recreate_tuples=config["modify_tuples_box"], **config)
            child, kept = converted[0], {**(kept or {}), **converted._kept}
        out: Any = items
        if id(items) not in own:
            changed = [*items, *([None] * missing)]
            changed[pos] = child
            if isinstance(items, box.BoxList):
                intact = isinstance(items, config["box_intact_types"])
                out = items._rebuilt(dict(items.box_options) if intact else config, stored=changed)
                own[id(out)] = out
            else:
                out = _BoxTuple(changed)
                items._comment_copy_to(out)
                if kept:
                    out._kept = kept
        else:
            for _ in range(missing):
                list.append(items, None)
            list.__setitem__(items, pos, child)
        return out

    @limit_recursion
    def __set_in_child(self, child, key, value):
        """
        Write a dotted key's remainder into a child. While this Box is being built, or filled by an operator, so is a
        child Box: it was created for this one and belongs to it alone, so it can be written to although it is frozen.
        A frozen Box that box_intact_types kept as it is was not, and neither was any in a Box that isn't frozen.
        """
        building = not self._box_config["__created"]
        filling = self._box_config.get("__force_unfrozen")
        if not isinstance(child, Box) or not (building or filling):
            return child.__setitem__(key, _value_for(child, value))
        if building and (not self._box_config["frozen_box"] or id(child) in self._box_config.get("__kept", ())):
            _refuse_frozen(child)
        flags = {**({"__created": False} if building else {"__force_unfrozen": True}), "__own": self.__own()}
        if "__recast_done" in self._box_config:
            flags["__recast_done"] = True
        config = child._box_config
        before = {name: config[name] for name in flags if name in config}
        config.update(flags)
        try:
            return child.__setitem__(key, value)
        finally:
            for name in flags:
                if name in before:
                    config[name] = before[name]
                else:
                    del config[name]

    def __setattr__(self, key, value):
        # Python sets __orig_class__ on the result of Box[str, int](...)
        if key in ("_box_config", "__orig_class__") or key in self._box_internal_attrs:
            return object.__setattr__(self, key, value)
        if self._box_config["frozen_box"] and self._box_config["__created"]:
            raise BoxError("Box is frozen")
        if key in self._protected_keys and key != "__class__":
            raise BoxKeyError(f'Key name "{key}" is protected')

        # A property with a setter, another descriptor or a cached_property of a subclass
        if _class_sets(self, key):
            return super().__setattr__(key, value)

        # Match attribute reads: a key that item access finds takes precedence over a converted name.
        if not dict.__contains__(self, key):
            converted = self._box_config["__safe_keys"].get(self._safe_lookup(key), key)
            # Both can be the same key. A ConfigBox would take over the spelling of the attribute then, but with
            # camel_killer_box_keep_keys a key keeps its own
            if converted is not key and (key not in self or converted == self._comment_resolve(key)):
                key = converted
        self.__setitem__(key, value)

    def __delitem__(self, key):
        if self._box_config["frozen_box"]:
            raise BoxError("Box is frozen")
        stored_key = self.__stored_key(key)
        if stored_key in self.keys():
            key = stored_key
        elif self.__process_dotted_key(key):
            first_item, children = _parse_box_dots(self, key)
            first_item = self.__dots_int_key(first_item)
            child = self.__getitem__(first_item, _ignore_default=True)
            if isinstance(child, Box):
                children = child.__dots_int_key(children)
            if hasattr(child, "__delitem__") and not _goes_past_value(child, children):
                return _in_child(child.__delitem__, children)
        try:
            super().__delitem__(key)
        except KeyError as err:
            raise BoxKeyError(str(err)) from _exception_cause(err)
        store = self._box_config.get("__comments")
        if store:
            store.pop(key, None)
        self._drop_safe_key(key)

    def __delattr__(self, item):
        if item in self._box_internal_attrs:
            return object.__delattr__(self, item)
        if self._box_config["frozen_box"]:
            raise BoxError("Box is frozen")
        if item == "_box_config":
            raise BoxError('"_box_config" is protected')
        if item in self._protected_keys:
            raise BoxKeyError(f'Key name "{item}" is protected')

        # A property with a deleter, another descriptor or the value of a cached_property of a subclass
        if _class_deletes(self, item):
            return super().__delattr__(item)
        try:
            self.__delitem__(item)
        except KeyError as err:
            if self._box_config["conversion_box"]:
                safe_key = self._safe_lookup(item)
                if safe_key in self._box_config["__safe_keys"]:
                    self.__delitem__(self._box_config["__safe_keys"][safe_key])
                    return
            if self._box_config["default_box"] and not self._box_config["default_box_create_on_get"]:
                # Every attribute of a default_box looks present (hasattr is True) without being
                # stored, so deleting a missing one is a no-op. argparse.parse_args relies on this.
                return
            raise BoxKeyError(*err.args) from _exception_cause(err)

    def pop(self, key, *args):
        if self._box_config["frozen_box"]:
            raise BoxError("Box is frozen")

        if len(args) > 1:
            raise BoxTypeError('pop() takes only one optional argument "default"')
        if key in self:
            item = self[key]
            del self[key]
            return item
        if args:
            return args[0]
        if self.__process_dotted_key(key):
            try:
                self.__getitem__(key, _ignore_default=True)  # an index past the end of a list raises IndexError
            except KeyError:
                pass
        owner, rest = self.__owner_of_missing(key)
        if owner._box_config["default_box"]:
            # Nothing to remove, and like any popped value the default is not part of this Box
            return owner.__get_default(rest, detached=True)
        raise BoxKeyError(f"{key}")

    def clear(self):
        if self._box_config["frozen_box"]:
            raise BoxError("Box is frozen")
        super().clear()
        self._box_config["__safe_keys"].clear()
        for name in ("__safe_shared", "__comments", "__ci_index"):  # the last one is that of a ConfigBox
            self._box_config.pop(name, None)

    def popitem(self):
        if self._box_config["frozen_box"]:
            raise BoxError("Box is frozen")
        try:
            # Most recently inserted like dict. Taken out and put back, as the last of keys() is found by
            # skipping every item popped before
            key, value = super().popitem()
        except KeyError:
            raise BoxKeyError("Empty box") from None
        super().__setitem__(key, value)
        return key, self.pop(key)

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}({self})"

    def __str__(self) -> str:
        return str(self.to_dict())

    def __iter__(self) -> Generator:  # type: ignore[type-arg]
        for key in self.keys():
            yield key

    def __reversed__(self) -> Generator:  # type: ignore[type-arg]
        for key in reversed(list(self.keys())):
            yield key

    @limit_recursion
    def to_dict(self) -> dict:
        """
        Turn the Box and sub Boxes back into a native python dictionary.

        :return: python dictionary of this Box
        """
        out_dict: dict = {}
        for k, v in _all_items(self):
            if type(v) in _PLAIN_TYPES:
                pass
            elif v is self:
                v = out_dict
            elif isinstance(v, Box):
                v = v.to_dict()
            elif isinstance(v, box.BoxList):
                v = v.to_list()
            elif isinstance(v, tuple):
                v = _to_native_tuple(v)
            out_dict[k] = v
        return out_dict

    def update(self, /, *args, **kwargs):
        if self._box_config["frozen_box"] and not self._box_config.get("__force_unfrozen"):
            raise BoxError("Box is frozen")
        if len(args) > 1:
            raise BoxTypeError(f"update expected at most 1 argument, got {len(args)}")
        single_arg = next(iter(args), None)
        renamed = self.__renamed_keys()
        before = self.__mark_copied(single_arg)
        try:
            if single_arg is not None:
                # As dict.update does: by keys(), not by iterating the object, which need not yield its keys
                # (a sqlite3.Row yields its values). Read first, a write can rename a key of a ConfigBox, and the
                # items can come from it as well
                self.__fill(_all_items(single_arg) if hasattr(single_arg, "keys") else single_arg, renamed)
                if isinstance(single_arg, Box):
                    self.__take_comments(single_arg, single_arg)
            if kwargs:
                self.__mark_copied(None)  # these are new values
                self.__fill(kwargs.items(), renamed)
        finally:
            self.__unmark_copied(before)

    def __mark_copied(self, source):
        """
        Values that come from another Box went through its options, `__was` tells which ones matter here. Without a Box
        as `source` there are none, but the values are copies as well, see __shares_lists. Returns what
        __unmark_copied() puts back: a subclass can call update() in its __setitem__ while it is filled from another
        Box.
        """
        before = self._box_config.get("__copied")
        copied = {}
        if isinstance(source, Box):
            names = ("box_recast", "modify_tuples_box", "box_intact_types", "__ignores_case")
            copied = {name: source._box_config.get(name) for name in names}
        self._box_config["__copied"] = copied
        return before

    def __unmark_copied(self, before):
        self._box_config.pop("__copied", None)
        if before is not None:
            self._box_config["__copied"] = before

    def __take_comments(self, other, merged):
        """After the items in `merged`, all or some of those of `other`, were put in this Box: a key that has no
        comment gets the one it has in `other`"""
        for key in list(other._comment_store(create=False) or ()):
            if dict.__contains__(merged, key):
                try:
                    owner, own_key = self._comment_place(key)  # it can be a box_dots path here
                except BoxKeyError:
                    continue
                _comments.take_comment(other, key, owner, own_key)

    def _after_merge_update_item(self, key):
        """Called after an individual merge_update entry has succeeded."""

    @limit_recursion
    def merge_update(self, /, *args, **kwargs):
        """
        Recursively update the Box, merging nested dictionaries instead of
        overwriting them like the built-in ``dict.update``. Takes the same arguments: a mapping or
        pairs, keywords, or both, the keywords are merged last.

        The ``box_merge_lists`` keyword controls how lists sharing a key are
        combined:

        * ``None`` (default) - the incoming list replaces the existing one
        * ``"extend"`` - the incoming items are appended to the existing list
        * ``"unique"`` - only incoming items not already present are appended
        * ``"merge"`` - lists are merged element by element, recursing into
          dictionaries that share the same index so their keys are combined.
          Lists nested directly inside lists are merged the same way, any other
          value at a shared index is replaced by the incoming one, and extra
          incoming elements are appended.

        If the existing value is not a list, the incoming list always replaces it. That includes the tuples
        that a frozen Box, and a Box made from one, has in place of lists.

        Any other value raises ``BoxValueError``. Note that merging is done in place
        and is not atomic, if an error is raised (for example by ``box_recast``)
        part of the update may already have been applied. A frozen Box raises
        ``BoxError`` before anything is merged. Keys and list items that have no
        comment get the one from the incoming Box or BoxList, existing comments stay.

        .. code-block:: python

            box_one = Box({"data": [{"a": 1}, {"b": 2}]})
            box_one.merge_update({"data": [{"c": 3}]}, box_merge_lists="merge")
            # Box({'data': [{'a': 1, 'c': 3}, {'b': 2}]})

        :param box_merge_lists: strategy used to merge lists, see above
        """
        merge_type = None
        if "box_merge_lists" in kwargs:
            merge_type = kwargs.pop("box_merge_lists")
        if merge_type not in (None, False, "extend", "unique", "merge"):
            raise BoxValueError(f'box_merge_lists must be None, "extend", "unique" or "merge", got {merge_type!r}')
        force_unfrozen = kwargs.get("_force_unfrozen") is _FORCE_UNFROZEN
        nested_options = {"box_merge_lists": merge_type}
        if force_unfrozen:
            nested_options["_force_unfrozen"] = kwargs.pop("_force_unfrozen")
        else:
            self._check_frozen()
        intact_types = self._box_config["box_intact_types"]

        copied = self._box_config.get("__copied")
        was_force_unfrozen = self._box_config.get("__force_unfrozen", False)
        if force_unfrozen:
            # Permit merge writes without passing mutable options to newly created children.
            self._box_config["__force_unfrozen"] = True

        try:

            def merge_box(target, incoming):
                if not self.__skips_none(incoming):
                    target.merge_update(incoming, **nested_options)
                    return
                # Nested None values are left out, as they are when a new nested dict is stored
                kept = {k: v for k, v in incoming.items() if v is not None}
                if not isinstance(incoming, Box):
                    target.merge_update(kept, **nested_options)
                    return
                # Still a Box with the same options, so the values are not recast again
                merged = Box.__new__(Box)
                merged._box_config = {k: v for k, v in incoming._box_config.items() if k != "__comments"}
                dict.update(merged, kept)
                target.merge_update(merged, **nested_options)
                target.__take_comments(incoming, merged)

            def own(target, item):
                # A Box that is appended would share its lists with the one in `target`, see __shares_lists
                converts = isinstance(target, box.BoxList) and not target._is_intact_type(item)
                return item.__to_copy() if converts and isinstance(item, Box) else item

            def merge_lists(target, incoming, config):
                # Element by element: dicts at the same index are merged recursively, lists at the
                # same index are merged the same way, anything else is replaced by the incoming
                # value, and incoming elements beyond the end of `target` are appended.
                if not isinstance(target, box.BoxList):
                    incoming = box.BoxList(incoming, **config)  # an intact list doesn't convert its items
                for index, item in enumerate(incoming):
                    if index >= len(target):
                        target.append(own(target, item))
                        continue
                    current = target[index]
                    if isinstance(current, Box) and isinstance(item, dict) and not isinstance(item, intact_types):
                        merge_box(current, item)
                    elif isinstance(current, list) and isinstance(item, list) and not isinstance(item, intact_types):
                        limit_recursion(merge_lists)(current, item, config)  # a list can contain itself
                    else:
                        target[index] = own(target, item)
                if isinstance(target, box.BoxList) and isinstance(incoming, box.BoxList):
                    _comments.take_item_comments(incoming, target)

            renamed = self.__renamed_keys()

            def convert_and_set(k, v):
                if renamed is not None:
                    self.__check_renamed(k, renamed)
                # Merged as it is and converted once, where it is stored. Converting a dict first would run
                # box_recast on it twice and look for its box_dots paths in that dict alone
                if isinstance(v, (dict, list)) and not isinstance(v, intact_types):
                    current = self[k] if k in self else None
                    if isinstance(v, dict) and isinstance(current, Box):
                        stored = dict.get(self, self._comment_resolve(k))
                        if force_unfrozen and (isinstance(current, intact_types) or stored is not current):
                            # Kept by box_intact_types or in a list, so an operator shares it with its operand
                            current = current.copy()
                            merge_box(current, v)
                            self._box_config["__recast_done"] = True
                            try:
                                self.__setitem__(k, current)
                            finally:
                                del self._box_config["__recast_done"]
                            return
                        merge_box(current, v)
                        return
                    if isinstance(v, list):
                        config = self.__box_config(extra_namespace=k)
                        if merge_type and isinstance(current, box.BoxList):
                            v = current._items_of(v)
                        if merge_type == "merge" and isinstance(current, list):
                            merge_lists(current, v, config)
                            return
                        if merge_type and isinstance(current, list):
                            converted = box.BoxList(v, **config)
                            if not isinstance(current, box.BoxList):
                                v = converted  # an intact list doesn't convert its items
                            if merge_type == "extend":
                                items: Any = [own(current, item) for item in v]
                                if isinstance(v, box.BoxList):  # it can have comments
                                    items = v._rebuilt(v.box_options, items)  # ty: ignore[missing-attribute]
                                current.extend(items)
                                return
                            commented = isinstance(v, box.BoxList) and isinstance(current, box.BoxList)
                            for index, (item, converted_item) in enumerate(zip(list(v), converted)):
                                if converted_item not in current:
                                    current.append(own(current, item))
                                    if commented:
                                        _comments.take_comment(v, index, current, len(current) - 1)
                            return
                        if isinstance(v, box.BoxList):
                            v = self.__unshared(k, v)
                self.__setitem__(k, v)

            if len(args) > 1:
                raise BoxTypeError(f"merge_update expected at most 1 argument, got {len(args)}")
            single_arg = next(iter(args), None)
            self.__mark_copied(single_arg)
            if single_arg is not None:
                # By keys(), as dict.update does; see update(). Read first, it may be a Box nested in this one
                for k, v in _all_items(single_arg) if hasattr(single_arg, "keys") else single_arg:
                    convert_and_set(k, v)
                    self._after_merge_update_item(k)
                if isinstance(single_arg, Box):
                    self.__take_comments(single_arg, single_arg)

            if kwargs:
                self.__mark_copied(None)  # these are new values
            for key in kwargs:
                convert_and_set(key, kwargs[key])
                self._after_merge_update_item(key)

        finally:
            # merge_lists refers to itself, which would keep this Box in memory until the garbage collector runs
            merge_box = merge_lists = own = None  # ty: ignore[invalid-assignment]
            self.__unmark_copied(copied)
            if force_unfrozen:
                if was_force_unfrozen:
                    self._box_config["__force_unfrozen"] = was_force_unfrozen
                else:
                    self._box_config.pop("__force_unfrozen", None)
                    self._box_config.pop("__own", None)

    def setdefault(self, item, default=None):
        if item in self:
            return self[item]

        self[item] = default
        return self[item]

    def _safe_lookup(self, attr):
        """The ``__safe_keys`` entry that the attribute `attr` stands for"""
        # camel_killer_box_keep_keys would shorten the "__" in the attribute of a key such as "user[_id]"
        return attr if attr in self._box_config["__safe_keys"] else self._safe_attr(attr)

    def _safe_attr(self, attr):
        """Convert a key into something that is accessible as an attribute"""
        if self._box_config["camel_killer_box_keep_keys"] and self._box_config["camel_killer_box"]:
            # Keys keep their spelling, the attribute alias is the snake_case form
            if isinstance(attr, str):
                attr = _camel_killer(attr)
        if isinstance(attr, str):
            # By assuming most people are using string first we get substantial speed ups
            if attr.isidentifier() and not iskeyword(attr):
                return attr if attr.isascii() else _as_python_reads(attr)
            attr = str.__str__(attr)  # The value of a (str, Enum) member, str() gives its name
        elif isinstance(attr, tuple):
            attr = "_".join([str(x) for x in attr])
        else:
            attr = attr.decode("utf-8", "ignore") if isinstance(attr, bytes) else str(attr)
        if self._box_config["camel_killer_box"]:
            attr = _camel_killer(attr)

        if attr.isidentifier() and not iskeyword(attr):
            return _as_python_reads(attr)

        if sum(1 for character in attr if character.isidentifier() and not iskeyword(character)) == 0:
            attr = f"{self._box_config['box_safe_prefix']}{attr}"
            if attr.isidentifier() and not iskeyword(attr):
                return _as_python_reads(attr)

        out = []
        length = 0  # up to the last character of the key, without a "_" that stands for what follows it
        last_safe = 0
        for i, character in enumerate(attr):
            if f"x{character}".isidentifier():
                last_safe = i
                out.append(character)
                length = len(out)
            elif not out:
                continue
            else:
                if last_safe == i - 1:
                    out.append("_")

        out = "".join(out[:length])

        # A keyword, or its first character is a digit or another one that can't start a name
        if not out.isidentifier() or iskeyword(out):
            out = f"{self._box_config['box_safe_prefix']}{out}"

        return _as_python_reads(out)

    def _conversion_checks(self, item):
        """
        Internal use for checking if a duplicate safe attribute already exists

        :param item: Item to see if a dup exists
        """
        safe_item = self._safe_attr(item)

        other = self._box_config["__safe_keys"].get(safe_item, item)
        if not _is_key(other, item):
            self.__report_duplicate(item, other, safe_item)

    def __report_duplicate(self, item, other, safe_item):
        dups = [f"{item}({safe_item})", f"{other}({safe_item})"]
        if self._box_config["box_duplicates"].startswith("warn"):
            warnings.warn(f"Duplicate conversion attributes exist: {dups}", BoxWarning)
        else:
            raise BoxError(f"Duplicate conversion attributes exist: {dups}")

    def __renamed_keys(self):
        """
        For __check_renamed, the keys of one source such as a dict by the name camel_killer_box gives them. None if it
        doesn't rename keys or nobody wants to know about duplicates.
        """
        return {} if self._box_config["box_duplicates"] != "ignore" and self.__camel_destructive() else None

    def __check_renamed(self, key, renamed):
        """Report a key that replaces another one of the same source, once stored they can't be told apart"""
        if not isinstance(key, str):
            return
        name = _camel_killer(key)
        other = renamed.setdefault(name, key)
        if other == key or self._same_key(other, key):
            return
        try:
            (box_of_other, stored_other), (box_of_key, stored) = self._comment_owner(other), self._comment_owner(key)
        except BoxKeyError:
            return  # two box_dots paths into something that isn't a Box, for example an intact dict
        if box_of_other is box_of_key and stored_other == stored:
            self.__report_duplicate(key, other, self._safe_attr(name))

    def _same_key(self, key, other):
        """Whether two spellings are meant to be one key, which isn't a duplicate then"""
        return False

    def to_json(
        self,
        filename: str | PathLike | None = None,
        encoding: str = "utf-8",
        errors: str = "strict",
        **json_kwargs,
    ):
        """
        Transform the Box object into a JSON string.

        :param filename: If provided will save to file
        :param encoding: File encoding
        :param errors: How to handle encoding errors
        :param json_kwargs: additional arguments to pass to json.dump(s), `ensure_ascii` is False by default
        :return: string of JSON (if no filename provided)
        """
        return _to_json(self.to_dict(), filename=filename, encoding=encoding, errors=errors, **json_kwargs)

    @classmethod
    def from_json(
        cls,
        /,
        json_string: str | None = None,
        filename: str | PathLike | None = None,
        encoding: str = "utf-8",
        errors: str = "strict",
        **kwargs,
    ) -> Box:
        """
        Transform a json object string into a Box object. If the incoming
        json is a list, you must use BoxList.from_json.

        :param json_string: string to pass to `json.loads`
        :param filename: filename to open and pass to `json.load`
        :param encoding: File encoding. A byte order mark at the start of a UTF-8 file is skipped
        :param errors: How to handle encoding errors
        :param kwargs: parameters to pass to `Box()` or `json.loads`
        :return: Box object from json data
        """
        box_args = _pop_box_args(kwargs)

        data = _from_json(json_string, filename=filename, encoding=encoding, errors=errors, **kwargs)

        if not isinstance(data, dict):
            raise BoxNotDictError(f"json data not returned as a dictionary, but rather a {type(data).__name__}")
        return cls(data, **box_args)

    if yaml_available:

        def to_yaml(
            self,
            filename: str | PathLike | None = None,
            default_flow_style: bool = False,
            encoding: str = "utf-8",
            errors: str = "strict",
            width: int = 120,
            **yaml_kwargs,
        ):
            """
            Transform the Box object into a YAML string.

            :param filename:  If provided will save to file
            :param default_flow_style: False will recursively dump dicts
            :param encoding: File encoding
            :param errors: How to handle encoding errors
            :param width: Line width for YAML output. Text that a line break could change stays on one line
            :param sort_keys: True sorts keys alphabetically, the default False keeps insertion order. The
                default ruamel.yaml "rt" dumper never sorts
            :param ruamel_typ: ruamel.yaml only, type of dumper: "rt" (default), "safe" or "unsafe"
            :param ruamel_attrs: ruamel.yaml only, dict of attributes to set on its `YAML` object
            :param yaml_kwargs: additional arguments to pass to the `dump` of the YAML library in use. PyYAML writes
                accents and other scripts as they are, like ruamel.yaml, unless the encoding isn't a Unicode one or
                `allow_unicode` is False
            :return: string of YAML (if no filename provided)
            """
            return _comments.dump_yaml(
                self,
                self.to_dict(),
                filename=filename,
                default_flow_style=default_flow_style,
                encoding=encoding,
                errors=errors,
                width=width,
                **yaml_kwargs,
            )

        @classmethod
        def from_yaml(
            cls,
            yaml_string: str | None = None,
            filename: str | PathLike | None = None,
            encoding: str = "utf-8",
            errors: str = "strict",
            **kwargs,
        ) -> Box:
            """
            Transform a yaml object string into a Box object. Uses the round trip loader of ruamel.yaml,
            or the SafeLoader of PyYAML if ruamel.yaml is not installed.

            A `!!set` is loaded as the `CommentedSet` of ruamel.yaml, which keeps its order when it is saved again. It
            compares equal to a `set`, but isn't an instance of it. PyYAML and `ruamel_typ="safe"` give a `set`. With
            `frozen_box` it becomes a `frozenset`, whose order changes from one run to the next.

            :param yaml_string: string to load
            :param filename: filename to open and load
            :param encoding: File encoding
            :param errors: How to handle encoding errors
            :param ruamel_typ: ruamel.yaml only, type of loader: "rt" (default), "safe" or "unsafe"
            :param ruamel_attrs: ruamel.yaml only, dict of attributes to set on its `YAML` object,
                for example ``{"version": "1.1"}``
            :param max_alias_items: how many list items and keys the aliases of the document may add, as every alias
                becomes a copy. Raises BoxError above 1,000,000 by default, None turns the limit off. With the "rt"
                loader the items of a mapping that is a key count too, three times for every such mapping around it
            :param Loader: PyYAML only, its loader class, ignored with ruamel.yaml
            :param kwargs: parameters to pass to `Box()`
            :return: Box object from yaml data
            """
            box_args = _pop_box_args(kwargs)

            data, comments = _from_yaml_with_comments(
                yaml_string=yaml_string, filename=filename, encoding=encoding, errors=errors, **kwargs
            )
            if data is None:
                result = cls(**box_args)
            elif not isinstance(data, dict):
                raise BoxNotDictError(f"yaml data not returned as a dictionary but rather a {type(data).__name__}")
            else:
                result = cls(data, **box_args)
            _comments.apply_comments(result, comments)
            return result

    else:  # pragma: no cover (depends on installed packages)

        def to_yaml(
            self,
            filename: str | PathLike | None = None,
            default_flow_style: bool = False,
            encoding: str = "utf-8",
            errors: str = "strict",
            width: int = 120,
            **yaml_kwargs,
        ):
            raise BoxError('yaml is unavailable on this system, please install the "ruamel.yaml" or "PyYAML" package')

        @classmethod
        def from_yaml(
            cls,
            yaml_string: str | None = None,
            filename: str | PathLike | None = None,
            encoding: str = "utf-8",
            errors: str = "strict",
            **kwargs,
        ) -> Box:
            raise BoxError('yaml is unavailable on this system, please install the "ruamel.yaml" or "PyYAML" package')

    if toml_write_library is not None:

        def to_toml(self, filename: str | PathLike | None = None, encoding: str = "utf-8", errors: str = "strict"):
            """
            Transform the Box object into a toml string. Written with `tomli-w`, or the older `toml` package if only
            that is installed.

            :param filename: File to write toml object to
            :param encoding: File encoding
            :param errors: How to handle encoding errors
            :return: string of TOML (if no filename provided)
            """
            return _to_toml(self.to_dict(), filename=filename, encoding=encoding, errors=errors)

    else:  # pragma: no cover (depends on installed packages)

        def to_toml(self, filename: str | PathLike | None = None, encoding: str = "utf-8", errors: str = "strict"):
            raise BoxError('toml is unavailable on this system, please install the "tomli-w" package')

    if toml_read_library is not None:

        @classmethod
        def from_toml(
            cls,
            toml_string: str | None = None,
            filename: str | PathLike | None = None,
            encoding: str = "utf-8",
            errors: str = "strict",
            **kwargs,
        ) -> Box:
            """
            Transforms a toml string or file into a Box object

            :param toml_string: string to pass to `tomllib.loads`
            :param filename: filename to open and load
            :param encoding: File encoding. A byte order mark at the start of a UTF-8 file is skipped
            :param errors: How to handle encoding errors
            :param kwargs: parameters to pass to `Box()` or `tomllib.loads`, such as `parse_float`
            :return: Box object
            """
            box_args = _pop_box_args(kwargs)

            data = _from_toml(toml_string=toml_string, filename=filename, encoding=encoding, errors=errors, **kwargs)
            return cls(data, **box_args)

    else:  # pragma: no cover (depends on installed packages)

        @classmethod
        def from_toml(
            cls,
            toml_string: str | None = None,
            filename: str | PathLike | None = None,
            encoding: str = "utf-8",
            errors: str = "strict",
            **kwargs,
        ) -> Box:
            raise BoxError('toml is unavailable on this system, please install the "tomli" package')

    if msgpack_available:

        def to_msgpack(self, filename: str | PathLike | None = None, **kwargs):
            """
            Transform the Box object into msgpack bytes.

            :param filename: File to write msgpack object to
            :param kwargs: parameters to pass to `msgpack.packb`
            :return: bytes of msgpack (if no filename provided)
            """
            return _to_msgpack(self.to_dict(), filename=filename, **kwargs)

        @classmethod
        def from_msgpack(
            cls,
            msgpack_bytes: bytes | None = None,
            filename: str | PathLike | None = None,
            **kwargs,
        ) -> Box:
            """
            Transforms msgpack bytes or file into a Box object

            :param msgpack_bytes: bytes to pass to `msgpack.unpackb`
            :param filename: filename to open and pass to `msgpack.unpack`
            :param kwargs: parameters to pass to `Box()` or `msgpack.unpackb`. Keys that are not strings or bytes,
                such as numbers, need `strict_map_key=False`. Only use that for data you trust, as many numbers can be
                chosen so that they make a dict very slow
            :return: Box object
            """
            box_args = _pop_box_args(kwargs)

            data = _from_msgpack(msgpack_bytes=msgpack_bytes, filename=filename, **kwargs)
            if not isinstance(data, dict):
                raise BoxNotDictError(f"msgpack data not returned as a dictionary but rather a {type(data).__name__}")
            return cls(data, **box_args)

    else:  # pragma: no cover (depends on installed packages)

        def to_msgpack(self, filename: str | PathLike | None = None, **kwargs):
            raise BoxError('msgpack is unavailable on this system, please install the "msgpack" package')

        @classmethod
        def from_msgpack(
            cls,
            msgpack_bytes: bytes | None = None,
            filename: str | PathLike | None = None,
            encoding: str = "utf-8",
            errors: str = "strict",
            **kwargs,
        ) -> Box:
            raise BoxError('msgpack is unavailable on this system, please install the "msgpack" package')

    if toon_available:

        def to_toon(
            self, filename: str | PathLike | None = None, encoding: str = "utf-8", errors: str = "strict", **kwargs
        ):
            """
            Transform the Box object into a TOON string.

            :param filename: File to write TOON object to
            :param encoding: File encoding
            :param errors: How to handle encoding errors
            :param kwargs: parameters to pass to `toon_format.encode`
            :return: string of TOON (if no filename provided)
            """
            return _to_toon(self.to_dict(), filename=filename, encoding=encoding, errors=errors, **kwargs)

        @classmethod
        def from_toon(
            cls,
            toon_string: str | None = None,
            filename: str | PathLike | None = None,
            encoding: str = "utf-8",
            errors: str = "strict",
            **kwargs,
        ) -> Box:
            """
            Transforms a TOON string or file into a Box object

            :param toon_string: string to pass to `toon_format.decode`
            :param filename: filename to open and pass to `toon_format.decode`
            :param encoding: File encoding
            :param errors: How to handle encoding errors
            :param kwargs: parameters to pass to `Box()` or `toon_format.decode`
            :return: Box object
            """
            box_args = _pop_box_args(kwargs)

            data = _from_toon(toon_string=toon_string, filename=filename, encoding=encoding, errors=errors, **kwargs)
            if not isinstance(data, dict):
                raise BoxNotDictError(f"toon data not returned as a dictionary but rather a {type(data).__name__}")
            return cls(data, **box_args)

    else:  # pragma: no cover (depends on installed packages)

        def to_toon(
            self, filename: str | PathLike | None = None, encoding: str = "utf-8", errors: str = "strict", **kwargs
        ):
            raise BoxError('toon is unavailable on this system, please install the "toon_format" package')

        @classmethod
        def from_toon(
            cls,
            toon_string: str | None = None,
            filename: str | PathLike | None = None,
            encoding: str = "utf-8",
            errors: str = "strict",
            **kwargs,
        ) -> Box:
            raise BoxError('toon is unavailable on this system, please install the "toon_format" package')
