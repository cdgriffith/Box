#!/usr/bin/env python
# -*- coding: utf-8 -*-
from __future__ import annotations

import builtins
from functools import lru_cache
from itertools import islice

# The private helpers are left out of the shipped .pyi stubs, which type checkers read instead of this source
from box.box import (
    NO_DEFAULT,  # ty: ignore[missing-module-member]
    Box,
    _camel_killer,  # ty: ignore[missing-module-member]
    _can_change,  # ty: ignore[missing-module-member]
    _parse_box_dots,  # ty: ignore[missing-module-member]
)
from box.exceptions import BoxKeyError, BoxTypeError, BoxValueError

# Those of configparser, and "y", "t", "n", "f"
_TRUE_WORDS = ("y", "yes", "true", "t", "1", "on")
_FALSE_WORDS = ("n", "no", "false", "f", "0", "off", "")


def _as_bool(value):
    if not isinstance(value, str):
        return bool(value)
    word = value.strip().lower()
    if word not in _TRUE_WORDS and word not in _FALSE_WORDS:
        raise BoxValueError(f"Not a boolean: {value!r}")
    return word in _TRUE_WORDS


def _strip_brackets(text):
    """Remove the brackets around a whole list, "[1, 2]", but not those of its items, "a[0], b[1]"."""
    text = text.strip()
    closing = len(text) - len(text.rstrip("]"))
    depth = enclosing = len(text) - len(text.lstrip("["))
    for character in text[depth : len(text) - closing]:
        if character == "[":
            depth += 1
        elif character == "]":
            depth -= 1
            enclosing = min(enclosing, depth)
    pairs = max(min(enclosing, closing), 0)
    return text[pairs : len(text) - pairs].strip()


@lru_cache(maxsize=8)
def _lower_recast_keys(names):
    """
    The str keys of a box_recast by their lower case form. All Boxes nested in each other use the same ones, which
    would take long to convert again for each of them.
    """
    keys: dict = {}
    for name in names:
        if isinstance(name, str):
            keys.setdefault(name.lower(), name)
    return keys


class ConfigBox(Box):
    """
    Modified box object to add object transforms.

    Allows for built in transforms like:

    cns = ConfigBox(my_bool='yes', my_int='5', my_list='5,4,3,3,2')

    cns.bool('my_bool') # True
    cns.int('my_int') # 5
    cns.list('my_list', mod=lambda x: int(x)) # [5, 4, 3, 3, 2]

    String keys are case-insensitive, like configparser options. Lookups, ``in``,
    deletion and attribute access find a key whatever its case:

    cns = ConfigBox(HOST='localhost')
    cns.host, cns['Host'], 'host' in cns # 'localhost', 'localhost', True

    A ConfigBox never holds two keys that differ only by case. Writing a key that
    matches an existing one replaces it, and the latest write always wins: both its
    value and its spelling are kept, and the key moves to the end like a new key.

    ConfigBox({'Foo': 1, 'foo': 2}) # ConfigBox({'foo': 2})

    The keys of ``box_recast`` match in any case too, an exact match goes first.

    Only ``str`` keys are matched this way, other keys must match exactly.
    Comparing with ``==`` is not affected, as for a dict the spelling has to be the same.
    """

    _box_ignores_case = True
    _protected_keys = dir(Box) + ["bool", "int", "float", "list", "getboolean", "getfloat", "getint"]

    # Case-insensitive key matching.
    #
    # `__ci_index` in the box config maps key.lower() to the stored key, so a miss costs a dict
    # lookup rather than a scan of every key. `__ci_len` is the dict size the index was last in
    # sync with. Writes and deletes made through ConfigBox keep the index current. Any other
    # write (Box internals storing directly on the dict) changes the size, which makes the next
    # lookup add the new keys, the last ones of the dict, or rebuild the index if there are fewer.
    #
    # `__ci_safe` does the same for attributes that stand for another key, such as max_retries for
    # "max-retries": a list of those that differ only by case, the last one is used. It is only built
    # once such an attribute is looked up in another case.

    def _ci_index(self):
        config = self._box_config
        size = dict.__len__(self)
        # Other threads can look up keys at the same time: a new index is stored once it is complete, and its size
        # after it. So the size is read first here
        known = config.get("__ci_len", 0)
        index = config.get("__ci_index")
        if index is None or known > size:
            index = {key.lower(): key for key in dict.keys(self) if isinstance(key, str)}
            config.update({"__ci_safe": None, "__ci_index": index, "__ci_len": size})
        elif known < size:
            added = list(islice(dict.__reversed__(self), size - known))
            for key in reversed(added):
                self._ci_index_key(key)
            config["__ci_len"] = size
        return index

    def _ci_index_key(self, key):
        if isinstance(key, str):
            self._box_config["__ci_index"][key.lower()] = key
        self._ci_index_safe(key)

    def _ci_index_safe(self, key):
        """Update `__ci_safe` after a write or the deletion of `key`: its attribute can stand for another key now"""
        config = self._box_config
        index = config.get("__ci_safe")
        if index is not None:
            safe_key = self._safe_attr(key)
            names = [name for name in index.get(safe_key.lower(), ()) if name != safe_key]
            if isinstance(config["__safe_keys"].get(safe_key), str):
                names.append(safe_key)
            if names:
                index[safe_key.lower()] = names  # never without it, as another thread may read it
            else:
                index.pop(safe_key.lower(), None)

    def _ci_key(self, key):
        """Return the stored key equal to `key` ignoring case, or None. Only str keys are matched."""
        if not isinstance(key, str):
            return None
        if dict.__contains__(self, key):
            return key
        found = self._ci_index().get(key.lower())
        if found is not None and dict.__contains__(self, found):
            return found
        return None

    def _ci_resolve(self, key):
        """Return the key to use for `key`: the stored spelling if one matches, `key` otherwise."""
        if not isinstance(key, str) or dict.__contains__(self, key):
            return key
        found = self._ci_key(key)
        return self._ci_dotted(key) if found is None else found

    def _ci_dotted(self, key):
        """Return a box_dots path with the stored spelling of its first segment, nested ConfigBoxes match the rest."""
        if self._Box__process_dotted_key(key):
            first, rest = _parse_box_dots(self, key)
            found = self._ci_key(first)
            if found is not None and found != first:
                found = str.__str__(found)  # the value of a (str, Enum) member, formatting it gives its name
                return f"{found}{rest}" if rest.startswith("[") else f"{found}.{rest}"
        return key

    def _safe_lookup(self, attr):
        """Match an attribute such as max_retries for the key "max-retries" ignoring case, an exact match wins."""
        safe_key = super()._safe_lookup(attr)  # ty: ignore[missing-attribute]
        config = self._box_config
        if safe_key in config["__safe_keys"] or self._ci_key(attr) is not None or hasattr(type(self), attr):
            return safe_key
        # The _ci_key miss went through _ci_index, which drops an outdated __ci_safe
        safe_index = config.get("__ci_safe")
        if safe_index is None:
            safe_index = {}
            for safe, key in config["__safe_keys"].items():
                if isinstance(key, str):
                    safe_index.setdefault(safe.lower(), []).append(safe)
            config["__ci_safe"] = safe_index
        return safe_index.get(safe_key.lower(), [safe_key])[-1]

    def _ci_after_write(self, key, len_before, was_present):
        """Update the index after `key` was written or deleted through ConfigBox."""
        config = self._box_config
        index = config.get("__ci_index")
        if index is None:
            return
        present = dict.__contains__(self, key)
        if config.get("__ci_len") != len_before:
            # Keys that were added in another way are the last ones of the dict, also with a new one behind them
            if config["__ci_len"] > len_before or not present:
                config["__ci_index"] = None
            return
        if present:
            self._ci_index_key(key)
        elif was_present:
            if isinstance(key, str) and index.get(key.lower()) == key:
                del index[key.lower()]
            self._ci_index_safe(key)
        expected = len_before + int(present and not was_present) - int(was_present and not present)
        if dict.__len__(self) == expected:
            config["__ci_len"] = expected
        # Otherwise other keys were added (for example by a dotted write), _ci_index adds them on next use

    def _ci_stored(self, key):
        """The spelling a written `key` ends up with: camel_killer_box stores str keys converted."""
        return _camel_killer(key) if isinstance(key, str) and self._Box__camel_destructive() else key

    def _ci_merges(self, existing, value):
        """
        Whether what is stored under `existing`, another spelling of the key, stays, as Box does for the same spelling.
        It is the `value` itself, as in ``box.ROWS += [1]``, or a Box that a dict is merged into, which comes after a
        box_dots path through its key while the ConfigBox is built, {"srv.x": 1, "SRV": {}}
        """
        config = self._box_config
        stored = dict.__getitem__(self, existing)
        if stored is value and _can_change(value):
            return True
        if config["__created"] or not config["box_dots"] or not isinstance(value, dict):
            return False
        return isinstance(stored, Box)

    def _ci_take_over(self, key, existing, keep_value=False):
        """
        Remove the stored key `existing` that differs from `key` only by case, so `key` replaces it.
        With keep_value its value is stored again under the new spelling.

        When the old key is only removed (keep_value is False), return a callable that
        puts it back. Callers use it to undo the removal if the replacing write is later
        rejected, so a rejected value leaves the existing key intact (#377). Returns None
        when there was nothing to take over or its value was kept.
        """
        if existing is None or existing == key:
            return None
        self._check_frozen()
        comments = self._box_config.get("__comments")
        moved_comment = bool(comments) and existing in comments
        if moved_comment:
            # The comment stays with the key under its new spelling
            comments[self._ci_stored(key)] = comments.pop(existing)
        value = dict.__getitem__(self, existing)
        len_before = dict.__len__(self)
        dict.__delitem__(self, existing)
        self._drop_safe_key(existing)
        self._ci_after_write(existing, len_before, True)
        if keep_value:
            key = self._ci_stored(key)
            len_before = dict.__len__(self)
            self._add_safe_key(key)
            dict.__setitem__(self, key, value)
            self._ci_after_write(key, len_before, False)
            return None

        def undo():
            if moved_comment:
                comments[existing] = comments.pop(self._ci_stored(key))
            restore_len = dict.__len__(self)
            self._add_safe_key(existing)
            dict.__setitem__(self, existing, value)
            self._ci_after_write(existing, restore_len, False)

        return undo

    def _comment_resolve(self, key):
        found = self._ci_key(key)
        return found if found is not None else super()._comment_resolve(key)  # ty: ignore[missing-attribute]

    def _recast_key(self, recasts, key, stored_key):
        if stored_key in recasts or not isinstance(key, str):
            return stored_key
        keys = _lower_recast_keys(tuple(recasts))
        found = keys.get(key.lower())
        return keys.get(stored_key.lower(), stored_key) if found is None else found

    def _same_key(self, key, other):
        return key.lower() == other.lower()

    def __getitem__(self, item, _ignore_default=False):
        return super().__getitem__(self._ci_resolve(item), _ignore_default=_ignore_default)

    def __contains__(self, item):
        # As __getitem__ does. Trying the path as it is first would take twice as long on every level
        return super().__contains__(self._ci_resolve(item))

    def __setitem__(self, key, value):
        self._check_frozen()
        undo = None
        if isinstance(key, str) and not dict.__contains__(self, key):
            key = self._ci_dotted(key)
            existing = self._ci_key(key)
            if existing is not None:
                undo = self._ci_take_over(key, existing, keep_value=self._ci_merges(existing, value))
        len_before = dict.__len__(self)
        was_present = dict.__contains__(self, key)
        try:
            super().__setitem__(key, value)
        except Exception:
            if undo is not None:
                undo()  # a rejected value must not drop the key it was replacing (#377)
            raise
        self._ci_after_write(key, len_before, was_present)

    def __delitem__(self, key):
        key = self._ci_resolve(key)
        len_before = dict.__len__(self)
        was_present = dict.__contains__(self, key)
        super().__delitem__(key)
        self._ci_after_write(key, len_before, was_present)

    def update(self, /, *args, **kwargs):
        # Read first: a write can rename a key of this ConfigBox, and the items can come from it as well. Box does
        # the same for a mapping
        if len(args) == 1 and args[0] is not None and not hasattr(args[0], "keys"):
            args = (list(args[0]),)
        super().update(*args, **kwargs)

    def _after_merge_update_item(self, key):
        # An in-place merge can bypass __setitem__. Adopt the incoming spelling
        # only after that entry has succeeded. An ordinary write handled it already.
        key = self._ci_stored(key)
        self._ci_take_over(key, self._ci_key(key), keep_value=True)

    def _transform_value(self, item, default, convert):
        """What `convert` makes of the value of `item`, or the default as it is"""
        try:
            value = self._value_or_error(item, default)
        except AttributeError:
            if default is NO_DEFAULT:
                raise
            return default
        return convert(value)

    def _value_or_error(self, item, default):
        """
        Return the value of `item` for the bool, int, float and list methods.

        Without a default this is attribute access. With one, `item` is looked up like attribute access
        but without the default_box fallback, so a missing key raises and the caller returns the default
        rather than an empty box (#392).
        """
        if default is NO_DEFAULT:
            # Attributes are always str, and the methods of the box are no values to convert
            if not isinstance(item, str) or (item not in self and item in self._protected_keys):
                return self[item]
            return self.__getattr__(item)
        try:
            return self.__getitem__(item, _ignore_default=True)
        except (KeyError, IndexError, TypeError) as err:
            if not isinstance(item, str):
                raise
            if self._box_config["conversion_box"]:
                safe_key = self._safe_lookup(item)
                if safe_key in self._box_config["__safe_keys"]:
                    return self.__getitem__(self._box_config["__safe_keys"][safe_key], _ignore_default=True)
            if isinstance(err, BoxKeyError):
                raise
            # A box_dots path can also end at a missing list item or go on past a plain value
            raise BoxKeyError(str(err)) from err

    def bool(self, item, default=NO_DEFAULT):
        """
        Return value of key as a boolean. The strings "y", "yes", "t", "true", "on" and "1" are True, "n", "no",
        "f", "false", "off", "0" and blank ones are False, in any case. Any other text, such as "disabled" or a
        misspelled "flase", raises BoxValueError, a ValueError as in configparser. Values that aren't text are
        False if they are empty or zero

        :param item: key of value to transform
        :param default: value to return if item does not exist, None for example. Without one a missing item raises
            BoxKeyError
        :return: bool of value
        """
        return self._transform_value(item, default, _as_bool)

    def int(self, item, default=NO_DEFAULT):
        """
        Return value of key as an int

        :param item: key of value to transform
        :param default: value to return if item does not exist, None for example. Without one a missing item raises
            BoxKeyError
        :return: int of value
        """
        return self._transform_value(item, default, int)

    def float(self, item, default=NO_DEFAULT):
        """
        Return value of key as a float

        :param item: key of value to transform
        :param default: value to return if item does not exist, None for example. Without one a missing item raises
            BoxKeyError
        :return: float of value
        """
        return self._transform_value(item, default, float)

    def list(self, item, default=NO_DEFAULT, spliter: str = ",", strip=True, mod=None):
        """
        Return value of key as a list. A list or tuple is copied, a string is split, other values
        raise BoxTypeError

        :param item: key of value to transform
        :param mod: function to map against list
        :param default: value to return if item does not exist, None for example. Without one a missing item raises
            BoxKeyError
        :param spliter: character to split str on
        :param strip: clean the list with the `strip`
        :return: list of items
        """

        def convert(value):
            if isinstance(value, (builtins.list, tuple)):
                # Already a list, e.g. loaded from YAML or JSON, there is no
                # string to split. Return a copy so the box cannot be changed
                # through the result.
                out = builtins.list(value)
            elif isinstance(value, str):
                if strip:
                    value = _strip_brackets(value)
                out = [x.strip() if strip else x for x in value.split(spliter)] if value else []
            else:
                raise BoxTypeError(f"Cannot return a {type(value).__name__} value as a list")
            return builtins.list(map(mod, out)) if mod else out

        return self._transform_value(item, default, convert)

    # loose configparser compatibility

    def getboolean(self, item, default=NO_DEFAULT):
        return self.bool(item, default)

    def getint(self, item, default=NO_DEFAULT):
        return self.int(item, default)

    def getfloat(self, item, default=NO_DEFAULT):
        return self.float(item, default)

    def __repr__(self):
        return f"{self.__class__.__name__}({str(self.to_dict())})"
