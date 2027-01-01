#!/usr/bin/env python
# -*- coding: utf-8 -*-
from __future__ import annotations

import builtins

# The private helpers are left out of the shipped .pyi stubs, which type checkers read instead of this source
from box.box import Box, _camel_killer, _parse_box_dots  # ty: ignore[missing-module-member]
from box.exceptions import BoxError, BoxTypeError


class ConfigBox(Box):
    """
    Modified box object to add object transforms.

    Allows for build in transforms like:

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

    Only ``str`` keys are matched this way, other keys must match exactly.
    """

    _protected_keys = dir(Box) + ["bool", "int", "float", "list", "getboolean", "getfloat", "getint"]

    # Case-insensitive key matching.
    #
    # `__ci_index` in the box config maps key.lower() to the stored key, so a miss costs a dict
    # lookup rather than a scan of every key. `__ci_len` is the dict size the index was last in
    # sync with. Writes and deletes made through ConfigBox keep the index current. Any other
    # write (Box internals storing directly on the dict) changes the size, which makes the next
    # lookup rebuild the index.
    #
    # `__ci_safe` does the same for attributes that stand for another key, such as max_retries for
    # "max-retries". It is only built once such an attribute is looked up in another case.

    def _ci_index(self):
        config = self._box_config
        index = config.get("__ci_index")
        if index is None or config.get("__ci_len") != dict.__len__(self):
            index = {}
            for key in dict.keys(self):
                if isinstance(key, str):
                    index[key.lower()] = key
            config["__ci_index"] = index
            config["__ci_len"] = dict.__len__(self)
            config["__ci_safe"] = None
        return index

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
        if found is not None:
            return found
        config = self._box_config
        if config["box_dots"] and ("." in key or "[" in key):
            if config["box_dots_exclude"] and config["box_dots_exclude"].match(key):
                return key
            # Match the first segment of a dotted path, nested ConfigBoxes match the rest
            first, rest = _parse_box_dots(self, key)
            found = self._ci_key(first)
            if found is not None and found != first:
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
            safe_index = {safe.lower(): safe for safe, key in config["__safe_keys"].items() if isinstance(key, str)}
            config["__ci_safe"] = safe_index
        return safe_index.get(safe_key.lower(), safe_key)

    def _ci_after_write(self, key, len_before, was_present):
        """Update the index after `key` was written or deleted through ConfigBox."""
        config = self._box_config
        index = config.get("__ci_index")
        if index is None:
            return
        if config.get("__ci_len") != len_before:
            config["__ci_index"] = None
            return
        present = dict.__contains__(self, key)
        if isinstance(key, str):
            lowered = key.lower()
            if present:
                index[lowered] = key
                if config.get("__ci_safe") is not None:
                    safe_key = self._safe_attr(key)
                    config["__ci_safe"][safe_key.lower()] = safe_key
            else:
                config["__ci_safe"] = None
                if index.get(lowered) == key:
                    del index[lowered]
        expected = len_before + int(present and not was_present) - int(was_present and not present)
        if dict.__len__(self) == expected:
            config["__ci_len"] = expected
        else:
            # Something besides `key` changed (for example a dotted write), rebuild on next use
            config["__ci_index"] = None

    def _ci_stored(self, key):
        """The spelling a written `key` ends up with: camel_killer_box stores str keys converted."""
        config = self._box_config
        if isinstance(key, str) and config["camel_killer_box"] and not config["camel_killer_box_keep_keys"]:
            return _camel_killer(key)
        return key

    def _ci_check_frozen(self):
        if (
            self._box_config["frozen_box"]
            and self._box_config["__created"]
            and not self._box_config.get("__force_unfrozen")
        ):
            raise BoxError("Box is frozen")

    def _ci_take_over(self, key, keep_value=False):
        """
        Remove a stored key that differs from `key` only by case, so `key` replaces it.
        With keep_value its value is stored again under the new spelling.

        When the old key is only removed (keep_value is False), return a callable that
        puts it back. Callers use it to undo the removal if the replacing write is later
        rejected, so a rejected value leaves the existing key intact (#377). Returns None
        when there was nothing to take over or its value was kept.
        """
        existing = self._ci_key(key)
        if existing is None or existing == key:
            return None
        self._ci_check_frozen()
        comments = self._box_config.get("__comments")
        moved_comment = bool(comments) and existing in comments
        if moved_comment:
            # The comment stays with the key under its new spelling
            comments[self._ci_stored(key)] = comments.pop(existing)
        value = dict.__getitem__(self, existing)
        len_before = dict.__len__(self)
        dict.__delitem__(self, existing)
        if self._box_config["conversion_box"]:
            safe_keys = self._box_config["__safe_keys"]
            safe_key = self._safe_attr(existing)
            if safe_keys.get(safe_key) == existing:
                del safe_keys[safe_key]
        self._ci_after_write(existing, len_before, True)
        if keep_value:
            len_before = dict.__len__(self)
            if self._box_config["conversion_box"]:
                self._box_config["__safe_keys"][self._safe_attr(key)] = key
            dict.__setitem__(self, key, value)
            self._ci_after_write(key, len_before, False)
            return None

        def undo():
            if moved_comment:
                comments[existing] = comments.pop(self._ci_stored(key))
            restore_len = dict.__len__(self)
            if self._box_config["conversion_box"]:
                self._box_config["__safe_keys"][self._safe_attr(existing)] = existing
            dict.__setitem__(self, existing, value)
            self._ci_after_write(existing, restore_len, False)

        return undo

    def _comment_resolve(self, key):
        found = self._ci_key(key)
        return found if found is not None else super()._comment_resolve(key)  # ty: ignore[missing-attribute]

    def __getitem__(self, item, _ignore_default=False):
        return super().__getitem__(self._ci_resolve(item), _ignore_default=_ignore_default)

    def __contains__(self, item):
        if super().__contains__(item):
            return True
        resolved = self._ci_resolve(item)
        return resolved != item and super().__contains__(resolved)

    def __setitem__(self, key, value):
        undo = None
        if key != "_box_config":
            self._ci_check_frozen()
            if isinstance(key, str) and not dict.__contains__(self, key):
                resolved = self._ci_resolve(key)
                if resolved != key and not dict.__contains__(self, resolved):
                    # Dotted path whose first segment matched, the nested box handles the rest
                    key = resolved
                else:
                    undo = self._ci_take_over(key)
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

    def update(self, *args, **kwargs):
        if self._box_config["frozen_box"] and not self._box_config.get("__force_unfrozen"):
            raise BoxError("Box is frozen")
        if len(args) > 1:
            raise BoxTypeError(f"update expected at most 1 argument, got {len(args)}")
        pairs = []
        single_arg = next(iter(args), None)
        if single_arg is not None:
            if hasattr(single_arg, "keys"):
                # By keys(), as dict.update does: iterating the object need not yield its keys (a sqlite3.Row
                # yields its values)
                pairs.extend((k, single_arg[k]) for k in single_arg.keys())
            else:
                pairs.extend(single_arg)
        pairs.extend(kwargs.items())
        # One pair at a time so a later spelling of the same key replaces an earlier one
        for k, v in pairs:
            undo = self._ci_take_over(k)
            len_before = dict.__len__(self)
            was_present = dict.__contains__(self, k)
            try:
                super().update(((k, v),))
            except Exception:
                if undo is not None:
                    undo()  # a rejected value must not drop the key it was replacing (#377)
                raise
            self._ci_after_write(k, len_before, was_present)

    def _after_merge_update_item(self, key):
        # An in-place merge can bypass __setitem__. Adopt the incoming spelling
        # only after that entry has succeeded. An ordinary write handled it already.
        self._ci_take_over(self._ci_stored(key), keep_value=True)

    def merge_update(self, *args, **kwargs):
        if not kwargs.get("_force_unfrozen"):
            self._ci_check_frozen()
        return super().merge_update(*args, **kwargs)

    def _flush_pending_parent(self):
        pending = self._box_config.get("__pending_parent")
        if pending is not None:
            parent, key = pending
            if isinstance(parent, ConfigBox) and parent._ci_key(key) not in (None, key):
                # The key was given a value (under another spelling) since this child was handed
                # out, so the child is stale and is not attached. Ancestors still are, like Box.
                self._box_config.pop("__pending_parent", None)
                parent._flush_pending_parent()
                return
        super()._flush_pending_parent()  # ty: ignore[missing-attribute]

    def __dir__(self) -> builtins.list[str]:
        return super().__dir__() + ["bool", "int", "float", "list", "getboolean", "getfloat", "getint"]

    def _transform_value(self, item, default):
        """
        Return the value of `item` for the bool, int, float and list methods.

        Without a default this is attribute access. With one, `item` is looked up like attribute access
        but without the default_box fallback, so a missing key raises and the caller returns the default
        rather than an empty box (#392).
        """
        if default is None:
            return self.__getattr__(item)
        try:
            return self.__getitem__(item, _ignore_default=True)
        except KeyError:
            if self._box_config["conversion_box"] and isinstance(item, str):
                safe_key = self._safe_lookup(item)
                if safe_key in self._box_config["__safe_keys"]:
                    return self.__getitem__(self._box_config["__safe_keys"][safe_key], _ignore_default=True)
            raise

    def bool(self, item, default=None):
        """
        Return value of key as a boolean

        :param item: key of value to transform
        :param default: value to return if item does not exist
        :return: approximated bool of value
        """
        try:
            item = self._transform_value(item, default)
        except AttributeError as err:
            if default is not None:
                return default
            raise err

        if isinstance(item, (bool, int)):
            return bool(item)

        # The configparser false values, plus "n" and "f"
        if isinstance(item, str) and item.strip().lower() in ("n", "no", "false", "f", "0", "off"):
            return False

        return True if item else False

    def int(self, item, default=None):
        """
        Return value of key as an int

        :param item: key of value to transform
        :param default: value to return if item does not exist
        :return: int of value
        """
        try:
            item = self._transform_value(item, default)
        except AttributeError as err:
            if default is not None:
                return default
            raise err
        return int(item)

    def float(self, item, default=None):
        """
        Return value of key as a float

        :param item: key of value to transform
        :param default: value to return if item does not exist
        :return: float of value
        """
        try:
            item = self._transform_value(item, default)
        except AttributeError as err:
            if default is not None:
                return default
            raise err
        return float(item)

    def list(self, item, default=None, spliter: str = ",", strip=True, mod=None):
        """
        Return value of key as a list

        :param item: key of value to transform
        :param mod: function to map against list
        :param default: value to return if item does not exist
        :param spliter: character to split str on
        :param strip: clean the list with the `strip`
        :return: list of items
        """
        try:
            item = self._transform_value(item, default)
        except AttributeError as err:
            if default is not None:
                return default
            raise err
        if isinstance(item, (builtins.list, tuple)):
            # Already a list, e.g. loaded from YAML or JSON, there is no
            # string to split. Return a copy so the box cannot be changed
            # through the result.
            out = builtins.list(item)
        elif isinstance(item, str):
            if strip:
                item = item.strip().lstrip("[").rstrip("]").strip()
            out = [x.strip() if strip else x for x in item.split(spliter)] if item else []
        else:
            raise BoxTypeError(f"Cannot return a {type(item).__name__} value as a list")
        if mod:
            return builtins.list(map(mod, out))
        return out

    # loose configparser compatibility

    def getboolean(self, item, default=None):
        return self.bool(item, default)

    def getint(self, item, default=None):
        return self.int(item, default)

    def getfloat(self, item, default=None):
        return self.float(item, default)

    def __repr__(self):
        return f"{self.__class__.__name__}({str(self.to_dict())})"
