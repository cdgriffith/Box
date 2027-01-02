#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Comments attached to Box keys and BoxList items (#184).

Every Box and BoxList keeps the comments for its own keys or indexes, outside the data, in a
store of ``{key: {"before": [lines], "eol": str | None}}``. The outermost container can also hold
document comments, ``{"start": [lines], "end": [lines]}``.

YAML loaded with the ruamel.yaml round trip loader fills the stores, ``to_yaml`` writes them
back. ruamel attaches a comment line above a key to the previous key's token while parsing, so
``extract_comments`` walks the document in order and hands those trailing lines to the next key.
"""

from __future__ import annotations

import copy
import re
from collections import OrderedDict
from typing import Any

from box.converters import _ruamel_to_builtin, ruamel_available
from box.exceptions import BoxKeyError, BoxValueError
from box.recursion import limit_recursion

__all__ = [
    "extract_comments",
    "apply_comments",
    "has_comments",
    "commented_tree",
    "dump_yaml",
    "get_comment",
    "set_comment",
    "del_comment",
]

POSITIONS = ("before", "eol")
# Every character YAML treats as a line break. A comment line must never contain one, or the text
# after it would be read back as YAML content.
_LINE_BREAKS = re.compile("\r\n|[\r\n\x85\u2028\u2029]")
# Characters YAML can't have in a document at all (C0 / C1 controls and DEL, other than tab and the line
# breaks above, lone surrogates, U+FFFE and U+FFFF). A comment holding one would make to_yaml write YAML
# that can't be loaded again.
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufffe\uffff]")
DOCUMENT_POSITIONS = ("start", "end")


def _comment_text(raw: str) -> str:
    """
    A comment line of a document in its stored form, without the "# " in front. One that has anything else
    there ("#!/bin/sh", "## Title", "#") is stored as it is, with the "#", so it is written back unchanged.
    """
    raw = raw.strip()
    return raw[2:] if raw.startswith("# ") and not raw.startswith("# #") else raw


def _comment_line(text: str) -> str:
    """A stored comment line as it is written to the document, see _comment_text. A blank line stays blank."""
    return f"# {text}" if text and not text.startswith("#") else text


def _token_lines(value: str) -> list[str]:
    """The finished lines of a comment token in their stored form, blank lines as "". Every token ends with a break."""
    return [_comment_text(line) for line in _LINE_BREAKS.split(value)[:-1]]


def _text_to_lines(text: str) -> list[str]:
    """Comment text set through the API to stored lines, the "#" is optional there."""
    out = []
    for line in _LINE_BREAKS.split(text):
        if line.lstrip().startswith("#"):
            line = line.lstrip()[1:].lstrip()
            line = f"#{line}" if line.startswith("#") else line
        out.append(line)
    return out


def _public_line(line: str) -> str:
    """A stored comment line as get_comment returns it, without its "#"."""
    if line.startswith("#"):
        line = line[2:] if line.startswith("# ") else line[1:].lstrip()
    return line


def normalize(position: Any, text: Any, document: bool = False) -> Any:
    """Validate a comment set through the API and turn it into its stored form."""
    allowed = DOCUMENT_POSITIONS if document else POSITIONS
    if position not in allowed:
        raise BoxValueError(f"position must be one of {', '.join(repr(p) for p in allowed)}, not {position!r}")
    if text is None or text == "":
        return None
    if not isinstance(text, str):
        raise BoxValueError(f"comment must be a string, not {type(text).__name__}")
    if _CONTROL.search(text):
        raise BoxValueError("comments can't contain control characters or other characters YAML doesn't allow")
    if position == "eol":
        if _LINE_BREAKS.search(text):
            raise BoxValueError("an end of line comment must be a single line")
        return _text_to_lines(text)[0]
    return _text_to_lines(text)


def public(entry: dict | None) -> dict | None:
    """Stored comment entry to what get_comment returns: strings, missing positions left out."""
    if not entry:
        return None
    return {k: "\n".join(map(_public_line, v)) if isinstance(v, list) else _public_line(v) for k, v in entry.items()}


def get_comment(obj, key) -> dict | None:
    owner, key = obj._comment_owner(key)
    if key is None:
        return public(owner._comment_document(create=False))
    store = owner._comment_store(create=False)
    return public(store.get(key)) if store else None


def set_comment(obj, key, text, position=None) -> None:
    owner, key = obj._comment_owner(key)
    owner._comment_check_frozen()
    document = key is None
    position = position or ("start" if document else "eol")
    value = normalize(position, text, document=document)
    if document:
        entry = owner._comment_document()
    else:
        store = owner._comment_store()
        entry = store.setdefault(key, {})
    if value is None:
        entry.pop(position, None)
    else:
        entry[position] = value
    if not document and not entry:
        del store[key]


def del_comment(obj, key) -> None:
    owner, key = obj._comment_owner(key)
    owner._comment_check_frozen()
    if key is None:
        owner._comment_document().clear()
    else:
        store = owner._comment_store(create=False)
        if store:
            store.pop(key, None)


def take_comment(source, key, owner, own_key) -> None:
    """Copy the comment of a merged item to the one it became in `owner`, unless that has a comment already."""
    comment = (source._comment_store(create=False) or {}).get(key)
    if comment and not (owner._comment_store(create=False) or {}).get(own_key):
        owner._comment_store()[own_key] = copy.deepcopy(comment)


def take_item_comments(source, target) -> None:
    """The same for a list that was merged into `target` item by item."""
    for index in list(source._comment_store(create=False) or ()):
        take_comment(source, index, target, index)


def copy_slice(source, key, out) -> None:
    """Copy the comments of the items in the slice `key` of a list, renumbered from zero, and those of the document."""
    store = source.__dict__.get("_box_comments")
    if store:
        for new_index, old_index in enumerate(range(len(source))[key]):
            if old_index in store:
                out._comment_store()[new_index] = copy.deepcopy(store[old_index])
    document = source.__dict__.get("_box_comments_document")
    if document:
        out._comment_document().update(copy.deepcopy(document))


def _lost_lines(source: list[str], empty: bool) -> tuple[list[str], list[str]]:
    """
    The comment lines ruamel drops: those above the "---" and below the "..." of a document, and all of them
    when the document holds nothing else (`empty`).
    """

    def read(lines, marker):
        found = []
        for raw in lines:
            line = raw.strip()
            if not line or line.startswith("#"):
                found.append(_comment_text(line))
            elif raw.startswith(marker) and line.split()[0] == marker and not empty:
                return found if any(found) else []
            elif not raw.startswith(("%", "---", "...")):
                break
        return found if empty else []

    return read(source, "---"), [] if empty else read(reversed(source), "...")[::-1]


def extract_comments(root: Any, text: str = "") -> dict | None:
    """
    Collect the comments of a document loaded with the ruamel.yaml round trip loader.

    :param text: the YAML document, to tell a comment at the end of a line from one on its own line
    :return: ``{"start": lines, "end": lines, "items": items, "keys": {item: {"before": lines, "eol": text}}}``,
        or None when the data carries no comments (other loaders, or a document without any). An item is a number,
        ``items`` has the item it is in, 0 for the document, and its key there.
    """
    try:
        from ruamel.yaml.comments import CommentedMap, CommentedSeq
        from ruamel.yaml.scalarstring import FoldedScalarString, LiteralScalarString
    except ImportError:  # pragma: no cover (depends on installed packages)
        return None
    # Split into lines the way ruamel counts them
    source = re.split("\r\n|[\r\n]", text.removeprefix("\ufeff"))
    if not source[-1]:
        source.pop()
    start, end = _lost_lines(source, empty=root is None)
    # Not the whole path of an item: a mapping as a key in it would be hashed again for every comment below it
    items_found: list[Any] = [None]
    model: dict = {"start": start or None, "end": None, "items": items_found, "keys": {}}
    if not isinstance(root, (CommentedMap, CommentedSeq)):
        return model if start else None

    seen: set[int] = set()
    texts: dict = {}  # of the keys that are aliases, see _ruamel_to_builtin
    pending: list[str] = []
    last: int | None = None  # the item above the next comment
    last_value: Any = ""  # the value of that item
    last_line = 0
    dropped: set[int] = set()  # the lines that read_above found
    empty_items: dict[int, int] = {}  # the list items without a value by the line of their "-"

    def entry(path):
        return model["keys"].setdefault(path, {"before": [], "eol": None})

    def set_eol(path, line):
        if line != "#":  # without any text
            entry(path)["eol"] = line

    def handle(token, path, keep_break=False, dash=None, guess=""):
        """
        A comment that follows the item at `path`: on the item's line, on the lines below it, or both.
        `dash` is the list item that a comment directly behind a "-" belongs to, unless an empty item is on that
        line, and `keep_break` is set when a line break at the start of the token is a blank line, instead of the
        end of the item's line. Without the document's text, `guess` stands for what is in front of the comment on
        its line.
        """
        if token is None or id(token) in seen:
            return
        seen.add(id(token))
        lines = _token_lines(token.value)
        mark = token.start_mark
        first = mark.line
        if token.value.startswith("#"):
            above = source[first][: mark.column].strip() if first < len(source) else guess
            path = path if above.strip("-? ") else empty_items.get(first, dash)
            if above and path is not None:
                line = lines.pop(0)
                first += 1
                # A merge key is expanded, so there is no item left for a comment on its line
                if not above.lstrip("-? ").startswith("<<"):
                    set_eol(path, line)
        elif not keep_break:
            del lines[0]  # the line break that ends the item's line
        # ruamel moves the lines below an item without a value to the next one that has a value
        pending.extend(line for number, line in enumerate(lines, first) if number not in dropped)

    content_below: dict[int, int] = {}  # blank line or comment: the line of the next content

    def next_content(line):
        """The first line from `line` on that isn't blank or a comment, and its indentation."""
        end = line
        # Asked for every line of a long comment, which is only read once
        while end not in content_below and end < len(source) and source[end].lstrip()[:1] in ("", "#"):
            end += 1
        passed, end = range(line, end), content_below.get(end, end)
        content_below.update(dict.fromkeys(passed, end))
        found = source[end] if end < len(source) else ""
        content = found.lstrip()
        return content, len(found) - len(content)

    def below_dash(token, node):
        """Whether a comment in front of a list item is below its "-" (or behind it), not above it."""
        if node.fa.flow_style():
            return False
        line, column = node.lc.line, node.lc.col
        if source[line : line + 1] and source[line][column : column + 1] != "-":
            column = next_content(line + 1)[1]  # the list starts below its anchor or tag
        content, indent = next_content(token.start_mark.line + 1)
        return bool(content) and (indent != column or not content.startswith("-"))

    def read_above(line):
        """
        Add the comments above the item in `line` that ruamel dropped: above a list item in flow style that has one
        behind it too, and below a list that is the last item of a list. It never drops those below text, where the
        last lines of the text could look like comments.
        """
        nonlocal last_line
        first = line
        if line > last_line and not pending and isinstance(last_value, (CommentedMap, CommentedSeq, type(None))):
            while first and (not source[first - 1].strip() or source[first - 1].lstrip().startswith("#")):
                first -= 1
            pending.extend(map(_comment_text, source[first:line]))
            dropped.update(range(first, line))
        last_line = max(last_line, line)  # the line of an alias is that of its anchor

    @limit_recursion
    def walk(node, path):
        nonlocal last, last_value
        if isinstance(node, CommentedMap):
            # Keys from a merge key keep their comments where the merged mapping is defined
            items = node.non_merged_items() if getattr(node, "merge", None) else node.items()
            is_map = True
        elif isinstance(node, CommentedSeq):
            items = enumerate(node)
            is_map = False
        else:
            return
        if id(node) in seen:
            return  # an alias, the comments belong to the anchored node
        seen.add(id(node))
        node_comment = getattr(node.ca, "comment", None)
        if path and node_comment and len(node_comment) > 1:
            for token in node_comment[1] or ():
                handle(token, path, keep_break=True)
        for key, value in items:
            item_path = len(items_found)
            items_found.append((path, _ruamel_to_builtin(key, _merged=texts)))
            tokens = [*(node.ca.items.get(key) or ()), None, None, None, None]
            inside = []
            for token in tokens[1] or ():
                if not is_map and not isinstance(token, str) and below_dash(token, node):
                    inside.append(token)
                elif not isinstance(token, str):
                    handle(token, last, keep_break=True, dash=last)
            if not inside and source:
                # A list with a tag of its own, such as !If, doesn't have the lines and comments of its items
                own_line = value.lc.line if isinstance(value, (CommentedMap, CommentedSeq)) else 0
                read_above(((node.lc.data or {}).get(key) or (own_line,))[0])
            if pending:
                entry(item_path)["before"].extend(pending)
                pending.clear()
            last, last_value = item_path, value
            is_block = isinstance(value, (LiteralScalarString, FoldedScalarString))
            for token in inside:
                handle(token, item_path, dash=item_path)
            if value is None and not is_map and node.lc.data:  # None for a list with a tag of its own, such as !Ref
                empty_items[node.lc.item(key)[0]] = item_path
            # Comment on the first line of a block scalar, behind the "|"
            for header in tokens[3 if is_map else 1] or [getattr(getattr(value, "value", value), "comment", None)]:
                if isinstance(header, str) and id(value) not in seen:
                    seen.add(id(value))  # an alias of the block scalar has it once more
                    set_eol(item_path, _comment_text(header))
            after = tokens[2 if is_map else 0]
            is_flow = isinstance(value, (CommentedMap, CommentedSeq)) and value.fa.flow_style()
            if is_flow:
                walk(value, item_path)  # the comment is behind the closing bracket
                last_value = value
                after = after or (value.ca.comment or [None])[0]
            handle(after, item_path, keep_break=is_block, guess="" if is_block else "value")
            for token in tokens[3] or () if is_map else ():  # between "key:" and its nested value
                if not isinstance(token, str):
                    handle(token, item_path, keep_break=True)
            walk(value, item_path)
        for token in node.ca.end or ():  # comments below an item without a token of its own, such as "a: []"
            handle(token, last, keep_break=True, dash=last)

    behind, above = [*(getattr(root.ca, "comment", None) or ()), None, None][:2]
    if above:
        model["start"] = start + [line for token in above for line in _token_lines(token.value)]
        seen.update(id(token) for token in above)
    walk(root, 0)
    if behind:  # behind and below a document in flow style
        pending.extend(_token_lines(behind.value))
    if not root or root.fa.flow_style():
        last_value = root  # its last item is not above the next comment, but a closing bracket
    if not end:
        read_above(len(source))
    if pending or end:
        model["end"] = pending + end
    # walk refers to itself, so what it uses stays in memory until the garbage collector runs
    last_value = None
    source.clear()
    if not model["start"] and not model["end"] and not model["keys"]:
        return None
    return model


def _resolve_key(container, key):
    """(container, key) the YAML key of `container` ended up as, also below it with box_dots. None if it isn't there."""
    if isinstance(container, (list, tuple)):
        return (container, key) if isinstance(key, int) and 0 <= key < len(container) else None
    try:
        return container._comment_place(key)  # only a Box gets here
    except BoxKeyError:
        return None


def apply_comments(root, model: dict | None) -> None:
    """Store the comments of an extracted model on the Box / BoxList tree built from the same document."""
    if not model:
        return
    for position in DOCUMENT_POSITIONS:
        if model.get(position):
            root._comment_document()[position] = list(model[position])
    containers: dict[int, Any] = {0: root}  # found once, not again for each of their comments

    @limit_recursion
    def container(path):
        if path not in containers:
            parent, key = model["items"][path]
            node = container(parent)
            found = None if node is None else _resolve_key(node, key)
            if found is not None:
                node, key = found
                kind: Any = next(kind for kind in (list, tuple, dict) if isinstance(node, kind))
                node = kind.__getitem__(node, key)
            containers[path] = node if found is not None and hasattr(node, "_comment_store") else None
        return containers[path]

    for path, comment in model["keys"].items():
        parent, key = model["items"][path]
        node = container(parent)
        if node is None:
            continue  # the key disappeared when the Box was built
        found = _resolve_key(node, key)
        if found is None:
            continue
        node, key = found
        stored = {}
        if comment["before"]:
            stored["before"] = list(comment["before"])
        if comment["eol"]:
            stored["eol"] = comment["eol"]
        node._comment_store()[key] = stored
    containers.clear()  # container refers to itself, which would keep the Box until the garbage collector runs


def has_comments(obj) -> bool:
    """True when any Box / BoxList in the tree, also inside tuples, has a key, item or document comment."""
    seen = set()
    pending = [obj]  # not recursive, a tuple can be nested deeper than a Box
    while pending:
        obj = pending.pop()
        if hasattr(obj, "_comment_store"):
            if obj._comment_store(create=False) or obj._comment_document(create=False):
                return True
        elif not isinstance(obj, tuple):
            continue
        if id(obj) not in seen:
            seen.add(id(obj))
            pending.extend(obj.values() if isinstance(obj, dict) else obj)
    return False


if ruamel_available:  # pragma: no branch (depends on installed packages)
    from ruamel.yaml.error import CommentMark
    from ruamel.yaml.tokens import CommentToken

    from box.converters import _BoxEmitter

    class _CommentEmitter(_BoxEmitter):
        """ruamel's round trip emitter, without the cases where a comment changes the data around it."""

        def write_line_break(self, data=None):
            super().write_line_break(data)
            # Left set when comments follow both "key:" and the "-" below it, the next line was then joined
            self.no_newline = False

        def write_indicator(self, *args, **kwargs):
            super().write_indicator(*args, **kwargs)
            # Left set for the first item of a list when a comment follows "key:". If that item is a "!!set", or a
            # "{" or "[" with long text in it, its first line break was left out
            self.no_newline = False

        def determine_block_hints(self, text):
            """An end of line comment of a block scalar goes behind its "|" or ">", below the text it isn't one."""
            hints, *rest = super().determine_block_hints(text)
            comment = self.event.comment
            if comment and comment[0]:
                hints += f"  {comment[0].value.strip()}"
                comment[0] = None
            return (hints, *rest)

        def write_comment(self, comment, pre=False):
            if pre:
                if self.open_ended and not comment.value.strip():
                    return  # a blank line would be added to the text of the "|+" block scalar above
                self.open_ended = False
                # Level with the key or list dash, whatever indentation is used
                in_list = self.indents.values and self.indents.values[-1][1]
                comment.start_mark = CommentMark((self.indent or 0) + (self.sequence_dash_offset if in_list else 0))
            super().write_comment(comment, pre)

        def write_pre_comment(self, event):
            # True only for comments written now: ruamel indents a flow style key that has them once more
            new = [c for c in (event.comment or (None, None))[1] or () if not getattr(c, "pre_done", False)]
            return super().write_pre_comment(event) and bool(new)


def _set_ruamel_comment(out, key, comment):
    """Attach the comments of an item to `out`, in the slots where ruamel puts them when it loads a document."""
    eol = comment.get("eol")
    # ruamel.yaml before 0.17.5 has no default for the end mark
    eol = CommentToken(f" {_comment_line(eol)}", CommentMark(0), None) if eol else None
    before = [CommentToken(f"{_comment_line(line)}\n", CommentMark(0), None) for line in comment.get("before") or ()]
    out.ca.items[key] = [None, before, eol, None] if isinstance(out, dict) else [eol, before, None, None]


def _own_copy(value):
    """
    A copy of the date, set, tuple or other value at a key with a comment, or of that key. ruamel writes an object it
    already wrote as an alias, which can't have a comment of its own.
    """
    if type(value) in (tuple, frozenset):  # copy.copy() gives the same object
        return tuple([*value]) if type(value) is tuple else set(value)
    return copy.copy(value)


@limit_recursion  # values kept by box_intact_types can be nested deeper than a Box
def commented_tree(obj, plain, _seen=None):
    """
    Turn `plain` (the to_dict / to_list output of `obj`) into ruamel CommentedMap / CommentedSeq
    objects carrying the comments stored on `obj` and its nested boxes.
    """
    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    seen = _seen if _seen is not None else set()
    if isinstance(plain, tuple) and (hasattr(obj, "_comment_store") or has_comments(obj)):
        plain = list(plain)  # a frozen list, or another tuple with Boxes that have comments
    if isinstance(plain, OrderedDict) or not isinstance(plain, (dict, list)):
        return plain  # kept by box_intact_types, ruamel writes an OrderedDict as "!!omap"
    if id(plain) in seen:
        return plain  # self references are written as they are
    seen = seen | {id(plain)}
    store = (obj._comment_store(create=False) if hasattr(obj, "_comment_store") else None) or {}
    if isinstance(plain, dict):
        out = CommentedMap()
        items = [(key, value, dict.get(obj, key) if isinstance(obj, dict) else None) for key, value in plain.items()]
    else:
        out = CommentedSeq([None] * len(plain))
        items = [
            (
                index,
                value,
                (list if isinstance(obj, list) else tuple).__getitem__(obj, index)
                if isinstance(obj, (list, tuple)) and index < len(obj)
                else None,
            )
            for index, value in enumerate(plain)
        ]
    for key, value, child in items:
        item = commented_tree(child, value, seen)
        if key in store:
            key = key if isinstance(key, frozenset) else _own_copy(key)
            item = _own_copy(item) if item is value and id(value) not in seen else item
            _set_ruamel_comment(out, key, store[key])
        out[key] = item
    return out


def _document_lines(obj, position) -> str:
    document = obj._comment_document(create=False) if hasattr(obj, "_comment_document") else None
    if not document or not document.get(position):
        return ""
    return "".join(f"{_comment_line(line)}\n" for line in document[position])


def dump_yaml(obj, plain, filename=None, encoding: str = "utf-8", errors: str = "strict", **yaml_kwargs):
    """
    to_yaml for Box and BoxList: with comments and the ruamel round trip dumper, write them out,
    otherwise only dump `plain`, the to_dict / to_list output of `obj`.
    """
    from box import converters

    use_comments = converters.ruamel_available and yaml_kwargs.get("ruamel_typ", "rt") == "rt" and has_comments(obj)
    if not use_comments:
        return converters._to_yaml(plain, filename=filename, encoding=encoding, errors=errors, **yaml_kwargs)
    yaml_kwargs["ruamel_attrs"] = {"Emitter": _CommentEmitter, **(yaml_kwargs.get("ruamel_attrs") or {})}
    body = converters._to_yaml(commented_tree(obj, plain), encoding=encoding, errors=errors, **yaml_kwargs)
    # Document comments are written as text: ruamel drops a blank line after a start comment
    text = _document_lines(obj, "start") + body + _document_lines(obj, "end")
    if not filename:
        return text
    converters._write_file(filename, converters._encode_text(text, encoding, errors))
    return None
