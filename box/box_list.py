#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright (c) 2017-2026 - Chris Griffith - MIT License
from __future__ import annotations

import bisect
import copy
import copyreg
import operator
from collections.abc import Iterable
from os import PathLike
from typing import Any

import box
from box import comments as _comments

# The private helpers are left out of the shipped .pyi stubs, which type checkers read instead of this source
from box.box import (
    _COMPILED,  # ty: ignore[missing-module-member]
    _LONG_PATH,  # ty: ignore[missing-module-member]
    _STANDS_FOR,  # ty: ignore[missing-module-member]
    _UNSET,  # ty: ignore[missing-module-member]
    BOX_OPTION_DEFAULTS,  # ty: ignore[missing-module-member]
    _attributes,  # ty: ignore[missing-module-member]
    _below_item,  # ty: ignore[missing-module-member]
    _BoxTuple,  # ty: ignore[missing-module-member]
    _check_box_class,  # ty: ignore[missing-module-member]
    _child_item,  # ty: ignore[missing-module-member]
    _copy_attributes,  # ty: ignore[missing-module-member]
    _copy_of,  # ty: ignore[missing-module-member]
    _dots_child_key,  # ty: ignore[missing-module-member]
    _dotted_list_keys,  # ty: ignore[missing-module-member]
    _in_child,  # ty: ignore[missing-module-member]
    _item_comment_owner,  # ty: ignore[missing-module-member]
    _makes_way,  # ty: ignore[missing-module-member]
    _nested_item,  # ty: ignore[missing-module-member]
    _options_for,  # ty: ignore[missing-module-member]
    _path_defaults,  # ty: ignore[missing-module-member]
    _recursive_tuples,  # ty: ignore[missing-module-member]
    _share_lists,  # ty: ignore[missing-module-member]
    _split_index,  # ty: ignore[missing-module-member]
    _to_native_tuple,  # ty: ignore[missing-module-member]
    _value_for,  # ty: ignore[missing-module-member]
)
from box.converters import (
    _PLAIN_TYPES,
    _encode_text,
    _from_csv,
    _from_json,
    _from_msgpack,
    _from_toml,
    _from_toon,
    _from_yaml_with_comments,
    _frozen_value,
    _pop_box_args,
    _to_csv,
    _to_json,
    _to_msgpack,
    _to_toml,
    _to_toon,
    _write_file,
    msgpack_available,
    toml_read_library,
    toml_write_library,
    toon_available,
    yaml_available,
)
from box.converters import BOX_PARAMETERS as BOX_PARAMETERS  # not used here, but always was in this module
from box.exceptions import BoxError, BoxKeyError, BoxTypeError
from box.recursion import create, limit_recursion

_LIST_OPTIONS = frozenset((*BOX_OPTION_DEFAULTS, _UNSET))


def _normalize_slice(key: slice) -> slice:
    # Resolve in list's order so data and comment updates share the same bounds.
    step = operator.index(key.step) if key.step is not None else None
    if step == 0:
        raise ValueError("slice step cannot be zero")
    start = operator.index(key.start) if key.start is not None else None
    stop = operator.index(key.stop) if key.stop is not None else None
    return slice(start, stop, step)


@limit_recursion
def _set_in_child(child, key, value):
    return child.__setitem__(_dots_child_key(child, key), _value_for(child, value))


class BoxList(list):
    """
    Drop in replacement of list, that converts added objects to Box or BoxList
    objects as necessary. Takes the options of Box, which it passes on to them.

    ``copy()``, ``+``, ``*`` and ``*=`` make new Boxes and BoxLists of the items, only a slice shares them.
    """

    def __new__(cls, *args, **kwargs):
        obj = super().__new__(cls, *args, **kwargs)
        # This is required for pickling to work correctly
        obj.box_options = {"box_class": box.Box, **kwargs}
        obj.box_org_ref = None
        return obj

    def __init__(self, iterable: Iterable | None = None, box_class: type[box.Box] = box.Box, **box_options):
        if not _LIST_OPTIONS.issuperset(box_options):
            unknown = sorted(box_options.keys() - _LIST_OPTIONS)
            raise BoxTypeError(f"Unknown BoxList options: {', '.join(unknown)}")
        values: Iterable = () if iterable is None else iterable
        if list.__len__(self):  # a subclass can have its own truth value or length
            values = list(values)
        super().clear()
        if iterable is not self:
            self.__dict__.pop("_box_comments", None)
            self.__dict__.pop("_box_comments_document", None)
        if box_class is not box.Box:
            _check_box_class(box_class)
        self.box_options = box_options
        self.box_options["box_class"] = box_class
        intact_types = box_options.get("box_intact_types")
        if not isinstance(intact_types, (tuple, type)) and isinstance(intact_types, Iterable):
            box_options["box_intact_types"] = tuple(intact_types)  # like Box, isinstance only takes a tuple
        self.box_org_ref = iterable
        # Not "if iterable", which raises for a NumPy array
        if iterable is not None:
            for x in values:
                list.append(self, x if type(x) in _PLAIN_TYPES else self._convert(x))
            if isinstance(iterable, (BoxList, _BoxTuple)) and iterable is not self:
                iterable._comment_copy_to(self)
        self.box_org_ref = None

    def __getitem__(self, item, _ignore_default=False):
        if self.box_options.get("box_dots") and isinstance(item, str) and item.startswith("["):
            pos, children = _split_index(item)
            value = super().__getitem__(pos)
            if children is None:
                return value
            children = _dots_child_key(value, children)
            if len(item) > _LONG_PATH and isinstance(value, (box.Box, BoxList, _BoxTuple)):
                return _child_item(value, children, _ignore_default)
            if _ignore_default and isinstance(value, (box.Box, BoxList, _BoxTuple)):
                return value.__getitem__(children, _ignore_default=True)
            return _below_item(value, children)
        if isinstance(item, tuple):
            return _nested_item(self, item)
        if isinstance(item, slice):
            if self.__dict__.get("_box_comments"):
                item = _normalize_slice(item)
            # A slice shares its items with the list, as a list slice does, so build the
            # result without _convert, which would copy every dict and list it is given.
            # list.extend would call BoxList.extend when compiled with Cython on PyPy.
            out = self._empty_copy(dict(self.box_options))
            for x in list.__getitem__(self, item):
                list.append(out, x)
            _comments.copy_slice(self, item, out)
            return out
        return super().__getitem__(item)

    def __delitem__(self, key):
        if self.box_options.get("frozen_box"):
            raise BoxError("BoxList is frozen")
        if self.box_options.get("box_dots") and isinstance(key, str) and key.startswith("["):
            pos, children = _split_index(key)
            if children is None:
                return self.__delitem__(pos)
            if not hasattr(self[pos], "__delitem__"):
                raise BoxKeyError(f"{key!r}")  # past a value, as a lookup does
            return _in_child(self[pos].__delitem__, _dots_child_key(self[pos], children))
        if isinstance(key, slice) and self.__dict__.get("_box_comments"):
            key = _normalize_slice(key)
        elif not isinstance(key, slice) and hasattr(type(key), "__index__"):
            key = operator.index(key)
        length = len(self)
        super().__delitem__(key)
        self._comment_after_delete(key, length)

    def __setitem__(self, key, value):
        if self.box_options.get("frozen_box"):
            raise BoxError("BoxList is frozen")
        if self.box_options.get("box_dots") and isinstance(key, str) and key.startswith("["):
            pos, children = _split_index(key)
            default_box = self.box_options.get("default_box")
            missing = default_box and pos >= len(self)
            current = child = None if missing else super().__getitem__(pos)
            if children is None:
                child = self._convert_over(current, value)
            else:
                if default_box and _makes_way(current):
                    # Only replace the element at ``pos`` with a fresh container when it is not one
                    # itself; otherwise a second dotted write into an existing element (e.g.
                    # ``a[0].y`` after ``a[0].x``) would discard the data already stored there.
                    # Mirrors Box.__changed_list, which does this while a Box is built.
                    if children.startswith("["):
                        child = box.BoxList(**self.box_options)
                    else:
                        box_class = self.box_options["box_class"]
                        defaults = _path_defaults(self.box_options)
                        child = box_class(*defaults, **_options_for(box_class, self.box_options))
                if not hasattr(child, "__setitem__"):
                    at = key[: key.index("]") + 1]
                    raise BoxTypeError(f"Cannot set {children!r} in the {type(child).__name__} at {at}")
                _set_in_child(child, children, value)
                if child is current:
                    return
            # The list is only changed once the value is in place, a rejected path or value leaves it as it was
            if missing:
                self.extend([None] * (pos - len(self) + 1))
            return super().__setitem__(pos, child)
        if isinstance(key, slice):
            # Those of an assigned list, as += keeps them. Read first, it can be this list
            comments = value._comment_store(create=False) if isinstance(value, (BoxList, _BoxTuple)) else None
            comments = dict(comments or {})
            if comments or self.__dict__.get("_box_comments"):
                key = _normalize_slice(key)

            def converted_items():
                for item in self._items_of(value):
                    yield self._convert(item, True)

            length = len(self)
            # Let list validate the slice before consuming replacement values.
            super().__setitem__(key, converted_items())
            self._comment_after_slice_set(key, length)
            if comments:
                start, _, step = key.indices(length)
                for index, comment in comments.items():
                    self._comment_store()[start + index * step] = copy.deepcopy(comment)
            return
        current = list.__getitem__(self, key) if isinstance(value, (box.Box, BoxList)) else None
        super().__setitem__(key, self._convert_over(current, value))

    def _convert_over(self, current, value):
        """Convert a value that replaces `current`, unless it is that Box or BoxList, as in ``rows[0] |= {...}``"""
        return value if value is current and isinstance(value, (box.Box, BoxList)) else self._convert(value, True)

    def __add__(self, other):
        if not isinstance(other, list):
            return self._reflected("__radd__", other, "BoxList can only be added to another list.")
        out = BoxList.copy(self)
        for item in self._items_of(other):
            list.append(out, item if type(item) in _PLAIN_TYPES else out._convert(item))
        if isinstance(other, BoxList):
            other._comment_copy_to(out, offset=len(self), document=False)
        return out

    def __mul__(self, count):
        try:
            count = operator.index(count)
        except TypeError:
            return self._reflected("__rmul__", count, "BoxList can only be multiplied by an integer.")
        out = self._empty_copy(dict(self.box_options))
        for _ in range(count):
            for item in list.__iter__(BoxList.copy(self)):
                list.append(out, item)
        self._comment_repeat(out, count, len(self))
        document = self.__dict__.get("_box_comments_document")
        if document:
            out._comment_document().update(copy.deepcopy(document))
        return out

    __rmul__ = __mul__

    def _reflected(self, name, other, message):
        """Let the other operand of + or * answer, as list does, for example a UserList or a NumPy array"""
        method = getattr(type(other), name, None)
        try:
            result = NotImplemented if method is None else method(other, self)
        except TypeError as err:
            raise BoxTypeError(message) from err
        if result is NotImplemented:
            raise BoxTypeError(message) from None
        return result

    def __iadd__(self, value):  # type: ignore[misc]  # list accepts any iterable for +=, not only lists
        if self.box_options.get("frozen_box"):
            raise BoxError("BoxList is frozen")
        self.extend(value)
        return self

    def __imul__(self, value):  # type: ignore[misc]
        if self.box_options.get("frozen_box"):
            raise BoxError("BoxList is frozen")
        value = operator.index(value)
        length = len(self)
        copies = value > 1 and any(isinstance(item, (dict, list, tuple)) for item in list.__iter__(self))
        result = super().__imul__(value)
        if copies:
            # As with *, every repetition gets its own Boxes
            for index in range(length, len(self)):
                item, namespace = list.__getitem__(self, index), self.box_options.get("box_namespace", ())
                list.__setitem__(self, index, _copy_of(item, self.box_options, {id(self): self}, namespace))
        if len(self) == 0:
            self.__dict__.pop("_box_comments", None)
        else:
            self._comment_repeat(self, value, length, first=1)
        return result

    def _is_intact_type(self, obj):
        if self.box_options.get("box_intact_types") and isinstance(obj, self.box_options["box_intact_types"]):
            return True
        return False

    def _convert(self, p_object, assigned=False):
        """What the list holds for `p_object`. The Box made of one that is `assigned` shares its BoxLists with it"""
        if type(p_object) in _PLAIN_TYPES:
            return p_object
        options: dict[str, Any] = self.box_options
        if isinstance(p_object, (dict, list)):
            if self._is_intact_type(p_object):
                return _value_for(None, p_object)
            if p_object is self or p_object is self.box_org_ref:
                return self
            new_class = self.__class__
            if isinstance(p_object, dict):
                new_class = options["box_class"]
                options = _options_for(new_class, options)
                if assigned and isinstance(p_object, box.Box) and _STANDS_FOR not in p_object._box_config:
                    options = _share_lists(options)
            elif type(p_object) is new_class:
                return p_object._rebuilt(dict(options))
            return create(new_class, p_object, options) if _COMPILED else new_class(p_object, **options)
        if isinstance(p_object, tuple) and not self._is_intact_type(p_object):
            named = hasattr(p_object, "_make")
            modify_tuples = options.get("modify_tuples_box")
            copied = self.box_org_ref
            if (
                not modify_tuples
                and (named or type(p_object) is _BoxTuple)
                and isinstance(copied, BoxList)
                and not copied._is_intact_type(p_object)
            ):
                # If the list that is copied had it, there are Boxes in its namedtuples
                modify_tuples = copied.box_options.get("modify_tuples_box")
            if type(p_object) is _BoxTuple or (modify_tuples and (named or type(p_object) is tuple)):  # as in Box
                return _recursive_tuples(p_object, recreate_tuples=modify_tuples, **options)
        if options.get("frozen_box"):
            return _frozen_value(p_object, options.get("box_intact_types"))
        return p_object

    def _items_of(self, other):
        """`other`, or a copy if it has modify_tuples_box and this list hasn't: _convert would share its namedtuples"""
        if (
            isinstance(other, BoxList)
            and other.box_options.get("modify_tuples_box")
            and not self.box_options.get("modify_tuples_box")
        ):
            return other._rebuilt(self.box_options)
        return other

    def append(self, p_object):
        self._comment_check_frozen()
        super().append(self._convert(p_object, True))

    def extend(self, iterable):
        self._comment_check_frozen()
        offset = len(self)
        items = list(self) if iterable is self else self._items_of(iterable)
        for item in items:
            self.append(item)
        if isinstance(iterable, (BoxList, _BoxTuple)):
            iterable._comment_copy_to(self, offset=offset, document=False)

    def insert(self, index, p_object):
        self._comment_check_frozen()
        index = operator.index(index)
        length = len(self)
        super().insert(index, self._convert(p_object, True))
        if self.__dict__.get("_box_comments"):
            at = min(max(index + length, 0) if index < 0 else index, length)
            if at < length:  # nothing moves when the item goes to the end
                self._comment_reindex(lambda k: k + 1 if k >= at else k)

    def pop(self, index=-1):
        self._comment_check_frozen()
        index = operator.index(index)
        length = len(self)
        value = super().pop(index)
        self._comment_after_delete(index, length)
        return value

    def remove(self, value):
        self.pop(self.index(value))

    def clear(self):
        self._comment_check_frozen()
        super().clear()
        self.__dict__.pop("_box_comments", None)

    def reverse(self):
        self._comment_check_frozen()
        super().reverse()
        last = len(self) - 1
        self._comment_reindex(lambda k: last - k)

    def sort(self, *, key=None, reverse=False):
        self._comment_check_frozen()
        if not self.__dict__.get("_box_comments"):
            return super().sort(key=key, reverse=reverse)
        # Work out where every item goes (same stable order as list.sort) so comments follow them
        sort_key = (lambda x: x) if key is None else key
        order = sorted(range(len(self)), key=lambda i: sort_key(list.__getitem__(self, i)), reverse=reverse)
        new_position = {old: new for new, old in enumerate(order)}
        super().__setitem__(slice(None), [list.__getitem__(self, i) for i in order])
        self._comment_reindex(new_position.get)

    # ---- Comments (#184), by item index ----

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

    def _comment_check_frozen(self):
        if self.box_options.get("frozen_box"):
            raise BoxError("BoxList is frozen")

    def _comment_reindex(self, mapping):
        store = self.__dict__.get("_box_comments")
        if store:
            moved = {}
            for index, comment in store.items():
                new_index = mapping(index)
                if new_index is not None:
                    moved[new_index] = comment
            self.__dict__["_box_comments"] = moved

    def _comment_after_delete(self, key, length):
        if not self.__dict__.get("_box_comments"):
            return
        if isinstance(key, slice):
            removed = sorted(range(*key.indices(length)))
            if removed:
                gone_set = set(removed)
                self._comment_reindex(lambda k: None if k in gone_set else k - bisect.bisect_left(removed, k))
            return
        gone = key + length if key < 0 else key
        if gone == length - 1:  # nothing moves, so taking items off the end stays as fast as for a list
            self.__dict__["_box_comments"].pop(gone, None)
            return
        self._comment_reindex(lambda k: None if k == gone else (k - 1 if k > gone else k))

    def _comment_after_slice_set(self, key, length):
        """Move the item comments after ``self[key] = values``, `length` is the size before it."""
        if not self.__dict__.get("_box_comments"):
            return
        start, stop, step = key.indices(length)
        if step != 1:
            # An extended slice replaces items one for one, the replacements start without a comment
            replaced = set(range(start, stop, step))
            self._comment_reindex(lambda k: None if k in replaced else k)
            return
        stop = max(start, stop)
        shift = len(self) - length

        def mapping(k):
            if k < start:
                return k
            return k + shift if k >= stop else None  # replaced items are new, they start without a comment

        self._comment_reindex(mapping)

    def _comment_repeat(self, out, count, length, first=0):
        """Copy the comments of the first `length` items to repetitions `first`..`count` of them in `out`."""
        store = self.__dict__.get("_box_comments")
        if store and count > first:
            target = out._comment_store()
            # For *= the target grows as we copy, so snapshot the original comments once.
            comments = list(store.items()) if out is self else store.items()
            for repeat in range(first, count):
                for index, comment in comments:
                    target[index + repeat * length] = copy.deepcopy(comment)

    def _comment_owner(self, key):
        return _item_comment_owner(self, key, "BoxList")

    def _comment_copy_to(self, other, offset=0, document=True):
        if len(self.__dict__) == 2:
            return
        store = self.__dict__.get("_box_comments")
        if store:
            other._comment_store().update(
                {k + offset: copy.deepcopy(v) for k, v in store.items() if k + offset < len(other)}
            )
        document = self.__dict__.get("_box_comments_document") if document else None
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

    def _dotted_helper(self) -> list[str]:
        return _dotted_list_keys(self)

    def __repr__(self):
        return f"{self.__class__.__name__}({self.to_list()})"

    def __str__(self):
        return str(self.to_list())

    def copy(self):
        """
        A BoxList of the same class, options and attributes with copies of its Boxes and BoxLists. Other items are
        shared. The ``__init__`` of the class isn't called.
        """
        return self.__duplicate({}, self.box_options.get("box_namespace"))

    def __duplicate(self, memo, namespace, deep=False):
        """A copy, made without the ``__init__`` of the class, like that of a Box"""
        out = BoxList.__new__(type(self))
        out.box_options = dict(self.box_options)
        if namespace is None:  # a list that was in no Box yet
            namespace = ()
        else:
            out.box_options["box_namespace"] = namespace
        memo[id(self)] = out
        memo.setdefault(id(memo), []).append(self)
        for item in list.__iter__(self):
            if type(item) not in _PLAIN_TYPES:
                item = copy.deepcopy(item, memo) if deep else _copy_of(item, out.box_options, memo, namespace)
            list.append(out, item)
        _copy_attributes(self, out, memo, deep)
        self._comment_copy_to(out)
        return out

    def _empty_copy(self, options):
        """An empty list of this class, with the attributes of this one. The ``__init__`` of a subclass isn't called"""
        out = BoxList.__new__(type(self))
        out.box_options = options
        _copy_attributes(self, out, {id(self): out})
        return out

    @limit_recursion
    def _rebuilt(self, options, stored=None):
        """A copy with the `options` of the Box or list it is put in, or with the `stored` items as they are"""
        out = self._empty_copy(options)
        out.box_org_ref = self  # a list that contains itself
        for item in self if stored is None else stored:
            list.append(out, item if stored is not None or type(item) in _PLAIN_TYPES else out._convert(item))
        out.box_org_ref = None
        self._comment_copy_to(out)
        return out

    def __copy__(self):
        return self.copy()

    def __deepcopy__(self, memo=None):
        return self.__duplicate({} if memo is None else memo, None, deep=True)

    def __reduce_ex__(self, protocol):
        # The default list pickling appends the items before restoring box_options, which
        # re-created every item with default options. Keep the items in the state instead,
        # __setstate__ stores them as they are. Self references still work because
        # pickle memoizes the new list before the state is saved.
        state = {k: v for k, v in self.__dict__.items() if k.startswith("_box_comments")}
        state.update(_attributes(self), box_options=self.box_options)
        if _UNSET in self.box_options:
            # Box 8 would pass it on to the Boxes in the list as data
            state["box_options"] = {k: v for k, v in self.box_options.items() if k != _UNSET}
            state[_UNSET] = self.box_options[_UNSET]
        if "items" in state:  # an attribute that was set on the list, not its items
            state["_own_items"] = state.pop("items")
        return copyreg.__newobj__, (self.__class__,), {**state, "items": list(self)}  # ty: ignore[missing-attribute]

    def __setstate__(self, state):
        # Without "items" it was pickled by Box 7 or earlier: they were already appended
        for item in state.get("items", ()):
            list.append(self, item)
        self.__dict__.update({k: v for k, v in state.items() if k not in ("items", "_own_items", _UNSET)})
        if "_own_items" in state:
            self.__dict__["items"] = state["_own_items"]
        if _UNSET in state:
            self.box_options[_UNSET] = state[_UNSET]
        # Older versions had other options
        if "box_namespace" not in self.box_options:
            for name in self.box_options.keys() - BOX_OPTION_DEFAULTS.keys():
                del self.box_options[name]

    @limit_recursion
    def __hash__(self) -> int:  # type: ignore[override]
        if self.box_options.get("frozen_box"):
            if any(item is self for item in self):
                raise BoxTypeError("unhashable BoxList: it contains itself")
            hashing = 98765
            hashing ^= hash(tuple(self))
            return hashing
        raise BoxTypeError("unhashable type: 'BoxList'")

    @limit_recursion
    def to_list(self) -> list:
        """Turn the BoxList and the Boxes in it back into a native python list and dictionaries."""
        new_list: list[Any] = []
        for x in self:
            if type(x) in _PLAIN_TYPES:
                new_list.append(x)
            elif x is self:
                new_list.append(new_list)
            elif isinstance(x, box.Box):
                new_list.append(x.to_dict())
            elif isinstance(x, BoxList):
                new_list.append(x.to_list())
            elif isinstance(x, tuple):
                new_list.append(_to_native_tuple(x))
            else:
                new_list.append(x)
        return new_list

    def to_json(
        self,
        filename: str | PathLike | None = None,
        encoding: str = "utf-8",
        errors: str = "strict",
        multiline: bool = False,
        **json_kwargs,
    ):
        """
        Transform the BoxList object into a JSON string.

        :param filename: If provided will save to file
        :param encoding: File encoding
        :param errors: How to handle encoding errors
        :param multiline: Put each item in list onto its own line, in a string or file. Can't be used with `indent`
        :param json_kwargs: additional arguments to pass to json.dump(s), `ensure_ascii` is False by default
        :return: string of JSON (if no filename provided)
        """
        if multiline:
            if json_kwargs.get("indent") is not None:
                raise BoxError("indent can't be used with multiline, from_json only reads one item per line")
            lines = [_to_json(item, filename=None, encoding=encoding, errors=errors, **json_kwargs) for item in self]
            text = "\n".join(lines)
            if not filename:
                return text
            _write_file(filename, _encode_text(text, encoding, errors))
        else:
            return _to_json(self.to_list(), filename=filename, encoding=encoding, errors=errors, **json_kwargs)

    @classmethod
    def from_json(
        cls,
        /,
        json_string: str | None = None,
        filename: str | PathLike | None = None,
        encoding: str = "utf-8",
        errors: str = "strict",
        multiline: bool = False,
        **kwargs,
    ):
        """
        Transform a json object string into a BoxList object. If the incoming
        json is a dict, you must use Box.from_json.

        :param json_string: string to pass to `json.loads`
        :param filename: filename to open and pass to `json.load`
        :param encoding: File encoding. A byte order mark at the start of a UTF-8 file is skipped
        :param errors: How to handle encoding errors
        :param multiline: One object per line, in a string or file. Empty lines and lines starting with "#" are skipped
        :param kwargs: parameters to pass to `BoxList()` or `json.loads`
        :return: BoxList object from json data
        """
        box_args = _pop_box_args(kwargs)

        data = _from_json(
            json_string, filename=filename, encoding=encoding, errors=errors, multiline=multiline, **kwargs
        )

        if not isinstance(data, list):
            raise BoxError(f"json data not returned as a list, but rather a {type(data).__name__}")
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
            Transform the BoxList object into a YAML string.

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
                self.to_list(),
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
        ):
            """
            Transform a yaml object string into a BoxList object. Uses the round trip loader of ruamel.yaml,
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
            :param kwargs: parameters to pass to `BoxList()`
            :return: BoxList object from yaml data
            """
            box_args = _pop_box_args(kwargs)

            data, comments = _from_yaml_with_comments(
                yaml_string=yaml_string, filename=filename, encoding=encoding, errors=errors, **kwargs
            )
            if data is None:
                result = cls(**box_args)
            elif not isinstance(data, list):
                raise BoxError(f"yaml data not returned as a list but rather a {type(data).__name__}")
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
        ):
            raise BoxError('yaml is unavailable on this system, please install the "ruamel.yaml" or "PyYAML" package')

    if toml_write_library is not None:

        def to_toml(
            self,
            filename: str | PathLike | None = None,
            key_name: str = "toml",
            encoding: str = "utf-8",
            errors: str = "strict",
        ):
            """
            Transform the BoxList object into a toml string. Written with `tomli-w`, or the older `toml` package if only
            that is installed.

            :param filename: File to write toml object to
            :param key_name: Specify the name of the key to store the list under
                (cannot directly convert to toml)
            :param encoding: File encoding
            :param errors: How to handle encoding errors
            :return: string of TOML (if no filename provided)
            """
            return _to_toml({key_name: self.to_list()}, filename=filename, encoding=encoding, errors=errors)

    else:  # pragma: no cover (depends on installed packages)

        def to_toml(
            self,
            filename: str | PathLike | None = None,
            key_name: str = "toml",
            encoding: str = "utf-8",
            errors: str = "strict",
        ):
            raise BoxError('toml is unavailable on this system, please install the "tomli-w" package')

    if toml_read_library is not None:

        @classmethod
        def from_toml(
            cls,
            toml_string: str | None = None,
            filename: str | PathLike | None = None,
            key_name: str = "toml",
            encoding: str = "utf-8",
            errors: str = "strict",
            **kwargs,
        ):
            """
            Transforms a toml string or file into a BoxList object

            :param toml_string: string to pass to `tomllib.loads`
            :param filename: filename to open and load
            :param key_name: Specify the name of the key to pull the list from
                (cannot directly convert from toml)
            :param encoding: File encoding. A byte order mark at the start of a UTF-8 file is skipped
            :param errors: How to handle encoding errors
            :param kwargs: parameters to pass to `BoxList()` or `tomllib.loads`, such as `parse_float`
            :return: BoxList object from toml data
            """
            box_args = _pop_box_args(kwargs)

            data = _from_toml(toml_string=toml_string, filename=filename, encoding=encoding, errors=errors, **kwargs)
            if key_name not in data:
                raise BoxError(f"The toml data has no key {key_name!r}, pass the one of the list as key_name")
            if not isinstance(data[key_name], list):
                raise BoxError(
                    f"toml data at {key_name!r} not returned as a list but rather a {type(data[key_name]).__name__}"
                )
            return cls(data[key_name], **box_args)

    else:  # pragma: no cover (depends on installed packages)

        @classmethod
        def from_toml(
            cls,
            toml_string: str | None = None,
            filename: str | PathLike | None = None,
            key_name: str = "toml",
            encoding: str = "utf-8",
            errors: str = "strict",
            **kwargs,
        ):
            raise BoxError('toml is unavailable on this system, please install the "toml" package')

    if msgpack_available:

        def to_msgpack(self, filename: str | PathLike | None = None, **kwargs):
            """
            Transform the BoxList object into msgpack bytes.

            :param filename: File to write msgpack object to
            :param kwargs: parameters to pass to `msgpack.packb`
            :return: bytes of msgpack (if no filename provided)
            """
            return _to_msgpack(self.to_list(), filename=filename, **kwargs)

        @classmethod
        def from_msgpack(cls, msgpack_bytes: bytes | None = None, filename: str | PathLike | None = None, **kwargs):
            """
            Transforms msgpack bytes or file into a BoxList object

            :param msgpack_bytes: bytes to pass to `msgpack.unpackb`
            :param filename: filename to open and pass to `msgpack.unpack`
            :param kwargs: parameters to pass to `BoxList()` or `msgpack.unpackb`. Keys that are not strings or bytes,
                such as numbers, need `strict_map_key=False`. Only use that for data you trust, as many numbers can be
                chosen so that they make a dict very slow
            :return: BoxList object from msgpack data
            """
            box_args = _pop_box_args(kwargs)

            data = _from_msgpack(msgpack_bytes=msgpack_bytes, filename=filename, **kwargs)
            if not isinstance(data, list):
                raise BoxError(f"msgpack data not returned as a list but rather a {type(data).__name__}")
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
        ):
            raise BoxError('msgpack is unavailable on this system, please install the "msgpack" package')

    if toon_available:

        def to_toon(
            self, filename: str | PathLike | None = None, encoding: str = "utf-8", errors: str = "strict", **kwargs
        ):
            """
            Transform the BoxList object into a TOON string.

            :param filename: File to write TOON object to
            :param encoding: File encoding
            :param errors: How to handle encoding errors
            :param kwargs: parameters to pass to `toon_format.encode`
            :return: string of TOON (if no filename provided)
            """
            return _to_toon(self.to_list(), filename=filename, encoding=encoding, errors=errors, **kwargs)

        @classmethod
        def from_toon(
            cls,
            toon_string: str | None = None,
            filename: str | PathLike | None = None,
            encoding: str = "utf-8",
            errors: str = "strict",
            **kwargs,
        ):
            """
            Transforms a TOON string or file into a BoxList object

            :param toon_string: string to pass to `toon_format.decode`
            :param filename: filename to open and pass to `toon_format.decode`
            :param encoding: File encoding
            :param errors: How to handle encoding errors
            :param kwargs: parameters to pass to `BoxList()` or `toon_format.decode`
            :return: BoxList object
            """
            box_args = _pop_box_args(kwargs)

            data = _from_toon(toon_string=toon_string, filename=filename, encoding=encoding, errors=errors, **kwargs)
            if not isinstance(data, list):
                raise BoxError(f"toon data not returned as a list but rather a {type(data).__name__}")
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
        ):
            raise BoxError('toon is unavailable on this system, please install the "toon_format" package')

    def to_csv(self, filename: str | PathLike | None = None, encoding: str = "utf-8", errors: str = "strict", **kwargs):
        """
        Transform the BoxList object into a CSV string, with a header row. None is written as an empty field.

        Every item has to be a dictionary with the same keys, the first one sets the column order. Pass `fieldnames` to
        choose the columns and their order yourself. The rules of `csv.DictWriter` apply then: a missing key is written
        as `restval`, a key that isn't in `fieldnames` raises ValueError unless `extrasaction` is "ignore", and an empty
        list gives only the header.

        :param filename: If provided will save to file
        :param encoding: File encoding
        :param errors: How to handle encoding errors
        :param kwargs: additional arguments to pass to `csv.DictWriter`, such as `fieldnames`, `delimiter` and `quoting`
        :return: string of CSV (if no filename provided)
        """
        return _to_csv(self.to_list(), filename=filename, encoding=encoding, errors=errors, **kwargs)

    @classmethod
    def from_csv(
        cls,
        csv_string: str | None = None,
        filename: str | PathLike | None = None,
        encoding: str = "utf-8",
        errors: str = "strict",
        **kwargs,
    ):
        """
        Transform a CSV string or file into a BoxList object, with a Box of strings for every row after the header.

        :param csv_string: string of CSV
        :param filename: filename to open
        :param encoding: File encoding. A byte order mark at the start of a UTF-8 file is skipped
        :param errors: How to handle encoding errors
        :param kwargs: parameters to pass to `Box()` or `csv.DictReader`, such as `delimiter` and `fieldnames`
        :return: BoxList object from csv data
        """
        box_args = _pop_box_args(kwargs)

        data = _from_csv(csv_string=csv_string, filename=filename, encoding=encoding, errors=errors, **kwargs)
        return cls(data, **box_args)
