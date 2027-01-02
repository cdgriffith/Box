from __future__ import annotations

from collections.abc import Mapping

# The private helpers are left out of the shipped .pyi stubs, which type checkers read instead of this source
from box.box import (
    _ALREADY_STORED,  # ty: ignore[missing-module-member]
    Box,
    _BoxTuple,  # ty: ignore[missing-module-member]
    _camel_killer,  # ty: ignore[missing-module-member]
    _class_sets,  # ty: ignore[missing-module-member]
    _list_index,  # ty: ignore[missing-module-member]
    _list_pos_re,  # ty: ignore[missing-module-member]
    _parse_box_dots,  # ty: ignore[missing-module-member]
)
from box.box_list import BoxList
from box.config_box import ConfigBox
from box.exceptions import BoxKeyError
from box.recursion import limit_recursion


@limit_recursion
def _existing_destination(target, key):
    """Check the destination used by item assignment without defaulting missing keys."""
    if isinstance(target, ConfigBox):
        key = target._ci_resolve(key)

    if isinstance(target, Box):
        if not _existing_parents(target):
            return False
        if target._Box__process_dotted_key(key):
            first, children = _parse_box_dots(target, key)
            first = target._Box__stored_key(target._Box__dots_int_key(first))
            if not dict.__contains__(target, first):
                return False
            child = dict.__getitem__(target, first)
            if hasattr(child, "__setitem__"):
                if isinstance(child, Box):
                    children = child._Box__dots_int_key(children)
                return _existing_destination(child, children)

        if not dict.__contains__(target, key) and target._Box__camel_destructive() and isinstance(key, str):
            key = _camel_killer(key)
        return dict.__contains__(target, key)

    follows_dots = isinstance(target, _BoxTuple) or (isinstance(target, BoxList) and target.box_options.get("box_dots"))
    if follows_dots and isinstance(key, str):
        if not key.startswith("["):
            return False
        index = _list_pos_re.search(key)
        if index is None:
            return False
        pos = _list_index(index.group(1))
        if pos >= len(target):
            return False
        if len(index.group()) == len(key):
            return True
        children = key[len(index.group()) :].removeprefix(".")
        child = target[pos]
        if isinstance(child, Box):
            children = child._Box__dots_int_key(children)
        return _existing_destination(child, children)

    if isinstance(target, dict):
        return dict.__contains__(target, key)
    return isinstance(target, Mapping) and any(stored is key or stored == key for stored in target)


def _existing_parents(target):
    """An ephemeral default must not attach new parent fields during this write."""
    while target._box_config.get("__pending_parent") is not None:
        parent, key, _ = target._box_config["__pending_parent"]
        if key is not _ALREADY_STORED and not dict.__contains__(parent, key):
            if not isinstance(target, ConfigBox) or not isinstance(parent, ConfigBox) or parent._ci_key(key) is None:
                return False
        target = parent
    return True


class StrictBox(Box):
    """
    A Box whose attributes can only update existing fields.

    Use item assignment or dictionary methods to add fields explicitly. Values
    remain mutable, and nested dictionaries use StrictBox by default.

    .. code-block:: python

        settings = StrictBox(host="localhost", port=8000)
        settings.port = 8080
        settings.prot = 8080  # raises BoxKeyError instead of adding a typo
        settings["debug"] = False
        settings.debug = True

    This restricts attribute assignment, not the shape or types of the data.
    Replacing a nested dictionary establishes its new fields. Normal Box
    options, property setters, other descriptors and declared internal attributes still apply.
    """

    def __setattr__(self, key, value):
        if key == "_box_config" or key in self._box_internal_attrs:
            return super().__setattr__(key, value)

        config = self._box_config
        if config["__created"] and not config["frozen_box"] and key not in self._protected_keys:
            if not _class_sets(self, key):
                resolved = config["__safe_keys"].get(self._safe_lookup(key), key)
                if not _existing_destination(self, resolved):
                    raise BoxKeyError(
                        f'Cannot create field "{key}" through attribute assignment; use item assignment instead'
                    )

        return super().__setattr__(key, value)
