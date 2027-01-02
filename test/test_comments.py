#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Comments on Box keys and BoxList items, read from and written to YAML (#184)."""

import copy
import json
import pickle
from typing import Any

import pytest

import box.converters as converters
from box import Box, BoxError, BoxKeyError, BoxList, ConfigBox
from box.exceptions import BoxValueError

pytestmark = pytest.mark.skipif(not converters.ruamel_available, reason="comments need ruamel.yaml")

DOCUMENT = """\
# Service settings
# second line

name: box  # the name
# Where to listen
server:
  host: localhost  # bind address

  port: 8080
# Things
items:
# first
- a  # eol a
- b
last: 1
# end of the document
"""


class TestReadAndWrite:
    def test_round_trip_is_unchanged(self):
        assert Box.from_yaml(DOCUMENT).to_yaml() == DOCUMENT

    def test_comments_are_read(self):
        bx = Box.from_yaml(DOCUMENT)
        assert bx.get_comment(None) == {"start": "Service settings\nsecond line\n", "end": "end of the document"}
        assert bx.get_comment("name") == {"eol": "the name"}
        assert bx.get_comment("server") == {"before": "Where to listen"}
        assert bx.server.get_comment("host") == {"eol": "bind address"}
        assert bx.server.get_comment("port") == {"before": ""}  # the blank line
        assert bx["items"].get_comment(0) == {"before": "first", "eol": "eol a"}
        assert bx["items"].get_comment(1) is None
        assert bx.get_comment("last") is None

    def test_data_is_unaffected(self):
        bx = Box.from_yaml(DOCUMENT)
        plain = {"name": "box", "server": {"host": "localhost", "port": 8080}, "items": ["a", "b"], "last": 1}
        assert bx.to_dict() == plain
        assert json.loads(bx.to_json()) == plain
        assert bx == plain
        assert Box.from_yaml(DOCUMENT) == Box(plain)

    def test_edits_keep_comments_on_their_keys(self):
        bx = Box.from_yaml(DOCUMENT)
        del bx.name
        bx.server.port = 9090
        bx.server.timeout = 30
        bx.new = "x"
        out = bx.to_yaml()
        assert out.startswith("# Service settings\n# second line\n\n# Where to listen\nserver:\n")
        assert "  host: localhost  # bind address\n\n  port: 9090\n  timeout: 30\n" in out
        assert "the name" not in out
        assert out.endswith("last: 1\nnew: x\n# end of the document\n")

    def test_comment_between_key_and_nested_value(self):
        bx = Box.from_yaml("server:\n  # inside\n  host: x\n")
        assert bx.server.get_comment("host") == {"before": "inside"}
        assert bx.to_yaml() == "server:\n  # inside\n  host: x\n"

    def test_nested_list_of_maps(self):
        src = "items:\n- a: 1  # one\n  b: 2\n# second item\n- a: 3\n"
        bx = Box.from_yaml(src)
        assert bx["items"][0].get_comment("a") == {"eol": "one"}
        assert bx["items"].get_comment(1) == {"before": "second item"}
        assert bx.to_yaml() == src

    def test_document_without_comments_has_none(self):
        bx = Box.from_yaml("a: 1\nb: [1, 2]\n")
        assert bx.get_comment(None) is None
        assert bx._box_config.get("__comments") is None

    def test_comment_only_document(self):
        bx = Box.from_yaml("# nothing here\n")
        assert bx == {}

    def test_numeric_keys(self):
        bx = Box.from_yaml("1: one  # first\n2.5: x\n")
        assert bx.get_comment(1) == {"eol": "first"}
        assert bx.to_yaml() == "1: one  # first\n2.5: x\n"

    def test_files(self, tmp_path):
        path = tmp_path / "config.yaml"
        path.write_text(DOCUMENT)
        bx = Box.from_yaml(filename=path)
        bx.set_comment("last", "still last")
        out = tmp_path / "out.yaml"
        assert bx.to_yaml(filename=out) is None
        assert out.read_text() == DOCUMENT.replace("last: 1\n", "last: 1  # still last\n")

    def test_box_list_documents(self):
        src = "# people\n- name: a  # first\n# then\n- name: b\n"
        bl = BoxList.from_yaml(src)
        assert bl.get_comment(None) == {"start": "people"}
        assert bl[0].get_comment("name") == {"eol": "first"}
        assert bl.get_comment(1) == {"before": "then"}
        assert bl.to_yaml() == src


class TestApi:
    def test_set_get_delete(self):
        bx = Box(a=1, b={"c": 2})
        bx.set_comment("a", "eol text")
        bx.set_comment("a", "line one\nline two", position="before")
        bx.b.set_comment("c", "nested")
        assert bx.get_comment("a") == {"eol": "eol text", "before": "line one\nline two"}
        assert bx.to_yaml() == "# line one\n# line two\na: 1  # eol text\nb:\n  c: 2  # nested\n"
        bx.del_comment("a")
        assert bx.get_comment("a") is None
        bx.set_comment("b", "")  # empty text removes that position
        assert bx.get_comment("b") is None

    def test_remove_one_position(self):
        bx = Box(a=1)
        bx.set_comment("a", "x")
        bx.set_comment("a", "y", position="before")
        bx.set_comment("a", None)
        assert bx.get_comment("a") == {"before": "y"}

    def test_hash_prefix_is_optional(self):
        bx = Box(a=1)
        bx.set_comment("a", "# already commented")
        assert bx.get_comment("a") == {"eol": "already commented"}

    def test_document_comments(self):
        bx = Box(a=1)
        bx.set_comment(None, "header\n\nmore")
        bx.set_comment(None, "footer", position="end")
        assert bx.to_yaml() == "# header\n\n# more\na: 1\n# footer\n"
        bx.del_comment()
        assert bx.to_yaml() == "a: 1\n"

    @pytest.mark.parametrize(
        "args, error",
        [
            (("a", "two\nlines"), "single line"),
            (("a", "x", "start"), "position must be one of 'before', 'eol'"),
            ((None, "x", "eol"), "position must be one of 'start', 'end'"),
            (("a", 5), "must be a string"),
        ],
    )
    def test_invalid(self, args, error):
        with pytest.raises(BoxValueError, match=error):
            Box(a=1).set_comment(*args)

    def test_missing_keys(self):
        with pytest.raises(BoxKeyError, match="existing keys"):
            Box().set_comment("missing", "x")
        with pytest.raises(BoxKeyError):
            Box().get_comment("missing")
        with pytest.raises(BoxKeyError, match="existing items"):
            BoxList([1]).set_comment(3, "x")
        with pytest.raises(BoxKeyError):
            Box(a={"b": 1}).set_comment("a.b", "x")  # dotted paths need box_dots

    def test_box_dots_paths(self):
        bx = Box({"a": {"b": 1}, "l": [{"x": 1}, 2]}, box_dots=True)
        bx.set_comment("a.b", "deep")
        bx.set_comment("l[0].x", "in a list")
        bx.set_comment("l[1]", "item")
        assert bx.a.get_comment("b") == {"eol": "deep"}
        assert bx["l"][0].get_comment("x") == {"eol": "in a list"}
        assert bx.get_comment("l[1]") == {"eol": "item"}
        assert bx.get_comment("l[-1]") == {"eol": "item"}

    def test_box_dots_int_segments(self):
        bx = Box({"a": {2: "two"}}, box_dots=True)
        bx.set_comment("a.2", "int key")
        assert bx.a.get_comment(2) == {"eol": "int key"}

    def test_negative_list_index(self):
        bl = BoxList([1, 2, 3])
        bl.set_comment(-1, "last")
        assert bl.get_comment(2) == {"eol": "last"}

    def test_methods_are_protected_names(self):
        for name in ("get_comment", "set_comment", "del_comment"):
            with pytest.raises(BoxKeyError, match="protected"):
                setattr(Box(), name, 1)

    def test_frozen(self):
        bx = Box.from_yaml("a: 1  # kept\n", frozen_box=True)
        assert bx.get_comment("a") == {"eol": "kept"}
        with pytest.raises(BoxError, match="frozen"):
            bx.set_comment("a", "x")
        with pytest.raises(BoxError, match="frozen"):
            bx.del_comment("a")
        bl = BoxList([1], frozen_box=True)
        with pytest.raises(BoxError, match="frozen"):
            bl.set_comment(0, "x")


class TestKeepingCommentsInSync:
    def test_delete_pop_popitem_clear(self):
        bx = Box(a=1, b=2, c=3, d=4)
        for key in "abcd":
            bx.set_comment(key, key)
        del bx["a"]
        bx.pop("b")
        bx.popitem()
        assert bx.get_comment("c") == {"eol": "c"}
        bx["a"] = 1
        assert bx.get_comment("a") is None  # a re-added key starts clean
        bx.clear()
        bx.c = 1
        assert bx.get_comment("c") is None

    def test_overwriting_a_value_keeps_the_comment(self):
        bx = Box(a=1, b={"x": 1})
        bx.set_comment("a", "kept")
        bx.set_comment("b", "kept too")
        bx.a = 2
        bx.b = {"y": 2}
        assert bx.get_comment("a") == {"eol": "kept"}
        assert bx.get_comment("b") == {"eol": "kept too"}

    def test_merge_update_and_update_keep_existing(self):
        bx = Box.from_yaml("a:\n  b: 1  # keep\n")
        bx.merge_update({"a": {"c": 2}})
        bx.update(z=1)
        assert bx.a.get_comment("b") == {"eol": "keep"}

    def test_copy_deepcopy_pickle_and_rebuild(self):
        bx = Box.from_yaml(DOCUMENT)
        for other in (bx.copy(), copy.copy(bx), copy.deepcopy(bx), pickle.loads(pickle.dumps(bx)), Box(bx)):
            assert other.to_yaml() == DOCUMENT
        other = copy.deepcopy(bx)
        other.server.set_comment("host", "changed")
        assert bx.server.get_comment("host") == {"eol": "bind address"}

    def test_moving_a_subtree(self):
        bx = Box.from_yaml(DOCUMENT)
        target = Box()
        target.settings = bx.server
        assert target.settings.get_comment("host") == {"eol": "bind address"}

    def test_box_list_index_changes(self):
        bl = BoxList(["a", "b", "c", "d"])
        for index in range(4):
            bl.set_comment(index, "abcd"[index])

        def comments():
            return [(bl.get_comment(i) or {}).get("eol") for i in range(len(bl))]

        bl.insert(1, "new")
        assert comments() == ["a", None, "b", "c", "d"]
        bl.pop(1)
        assert comments() == ["a", "b", "c", "d"]
        del bl[0]
        assert comments() == ["b", "c", "d"]
        bl.remove("c")
        assert comments() == ["b", "d"]
        bl.insert(-1, "x")
        assert bl == ["b", "x", "d"] and comments() == ["b", None, "d"]
        bl.reverse()
        assert comments() == ["d", None, "b"]
        bl.sort()
        assert bl == ["b", "d", "x"] and comments() == ["b", "d", None]
        bl.sort(key=lambda v: v == "b", reverse=True)
        assert bl == ["b", "d", "x"] and comments() == ["b", "d", None]
        bl.append("e")
        bl += ["f"]
        assert comments() == ["b", "d", None, None, None]
        bl.pop()
        bl[0:2] = ["y"]  # slice writes drop the list's item comments
        assert comments() == [None, None, None]
        bl.set_comment(0, "again")
        bl.clear()
        bl.append(1)
        assert bl.get_comment(0) is None

    def test_box_list_copies_and_pickles(self):
        bl = BoxList.from_yaml("- 1  # one\n- 2\n")
        for other in (copy.copy(bl), copy.deepcopy(bl), pickle.loads(pickle.dumps(bl)), BoxList(bl)):
            assert other.get_comment(0) == {"eol": "one"}

    def test_config_box_any_case_and_latest_write(self):
        cb = ConfigBox.from_yaml("Host: x  # the host\n")
        assert cb.get_comment("host") == {"eol": "the host"}
        cb.set_comment("HOST", "renamed later")
        cb["host"] = "y"  # the latest spelling wins, the comment goes with it
        assert cb.to_yaml() == "host: y  # renamed later\n"

    def test_camel_killer_keys(self):
        bx = Box.from_yaml("loadBalancer: x  # lb\n", camel_killer_box=True)
        assert bx.get_comment("load_balancer") == {"eol": "lb"}
        assert bx.get_comment("loadBalancer") == {"eol": "lb"}
        assert bx.to_yaml() == "load_balancer: x  # lb\n"

    def test_comments_of_keys_that_box_dots_splits(self):
        text = (
            "# start\n\nlog.level: debug  # for now\napp:\n  # above\n  log.level: info  # app\n"
            "srv[1].port: 80  # port\nsrv[1].tags:  # tags\n  - a  # first\nnull: 1  # none\n"
        )
        options: dict[str, Any] = {"box_dots": True, "default_box": True}
        bx = Box.from_yaml(text, **options)
        assert bx.to_yaml() == (
            "# start\n\nlog:\n  level: debug  # for now\napp:\n  log:\n    # above\n    level: info  # app\n"
            "srv:\n- \n- port: 80  # port\n  tags:  # tags\n  - a  # first\nnull: 1  # none\n"
        )
        plain = Box.from_yaml(text)
        assert Box(plain, **options).to_yaml() == bx.copy().to_yaml() == bx.to_yaml()
        merged = Box(**options) | plain
        assert merged.get_comment("app.log.level") == {"before": "above", "eol": "app"}
        frozen = Box.from_yaml(text, frozen_box=True, **options)
        assert frozen.get_comment("srv[1].port") == {"eol": "port"}

    def test_comment_of_a_key_that_is_not_stored(self):
        class Short(Box):
            def __setitem__(self, key, value):
                if key != "drop.me":
                    super().__setitem__(key, value)

        text = "drop.me:  # gone\n  x: 1  # gone too\ndrop.it: 2  # kept\n"
        options: dict[str, Any] = {"box_dots": True, "default_box": True, "box_class": Box}
        for bx in (Short.from_yaml(text, **options), Short(Box.from_yaml(text), **options)):
            assert bx.to_yaml() == "drop:\n  it: 2  # kept\n"


class TestOtherBackends:
    def test_safe_dumper_ignores_comments(self):
        bx = Box.from_yaml(DOCUMENT)
        assert "#" not in bx.to_yaml(ruamel_typ="safe")

    def test_safe_loader_reads_none(self):
        bx = Box.from_yaml(DOCUMENT, ruamel_typ="safe")
        assert bx.get_comment(None) is None and bx.get_comment("name") is None

    def test_pyyaml(self, monkeypatch):
        if not converters.pyyaml_available:
            pytest.skip("PyYAML is not installed")
        monkeypatch.setattr(converters, "ruamel_available", False)
        bx = Box.from_yaml(DOCUMENT)
        assert bx.get_comment("name") is None
        bx.set_comment("name", "ignored by PyYAML")
        assert "#" not in bx.to_yaml()

    def test_output_without_comments_is_unchanged(self):
        data = {"z": 1, "a": {"b": [1, {"c": 2}]}}
        assert Box(data).to_yaml() == converters._to_yaml(data)
        assert BoxList([data]).to_yaml() == converters._to_yaml([data])


class TestEdgeCases:
    def test_missing_keys_and_paths(self):
        with pytest.raises(BoxKeyError):
            Box(camel_killer_box=True).set_comment("missingKey", "x")
        dotted = Box({"a": 1, "l": [1]}, box_dots=True)
        for key in ("nope.x", "a.x", "l[0].x", "l[5]", "l[x]", "l.x"):
            with pytest.raises(BoxKeyError):
                dotted.set_comment(key, "x")
        with pytest.raises(BoxKeyError):
            BoxList([1]).set_comment(1.5, "x")

    def test_delete_without_comments(self):
        bx = Box(a=1)
        bx.del_comment("a")
        bl = BoxList([1])
        bl.del_comment(0)
        bl.set_comment(0, "x")
        bl.del_comment(0)
        assert bl.get_comment(0) is None

    def test_box_list_document_and_positions(self):
        bl = BoxList([1, 2])
        bl.set_comment(None, "top")
        bl.set_comment(0, "above", position="before")
        bl.set_comment(0, None, position="before")
        assert bl.get_comment(0) is None
        assert copy.copy(bl).get_comment(None) == {"start": "top"}
        bl.del_comment()
        assert bl.get_comment(None) is None

    def test_box_list_without_comments_keeps_working(self):
        bl = BoxList([3, 1, 2])
        bl.sort()
        bl.reverse()
        del bl[0:1]
        assert bl == [2, 1]

    def test_dotted_list_deletion_keeps_surviving_comments(self):
        values = BoxList.from_yaml("- first  # first comment\n- second  # second comment\n", box_dots=True)
        del values["[0]"]
        assert values.to_yaml() == "- second  # second comment\n"

    def test_sort_with_comments_evaluates_keys_once(self):
        values = BoxList.from_yaml("- z  # Z\n- a  # A\n")
        ranks = {"z": 2, "a": 1}
        assert values.sort(key=ranks.pop) is None
        assert ranks == {}
        assert values.to_yaml() == "- a  # A\n- z  # Z\n"

    def test_slice_delete_drops_removed_comments_and_moves_the_rest(self):
        bl = BoxList([1, 2, 3])
        bl.set_comment(0, "gone")
        bl.set_comment(2, "x")
        del bl[0:1]
        assert bl.get_comment(0) is None
        assert bl.get_comment(1) == {"eol": "x"}

    def test_empty_comment_and_missing_final_newline(self):
        bx = Box.from_yaml("a: 1 #\nb: 2  # two\n# end")
        assert bx.get_comment("a") is None
        assert bx.get_comment("b") == {"eol": "two"}
        assert bx.get_comment(None) == {"end": "end"}

    def test_frozen_lists_keep_item_comments(self):
        text = "l:\n- a: 1  # in a frozen list\n"
        bx = Box.from_yaml(text, frozen_box=True)
        assert bx.to_dict() == {"l": ({"a": 1},)}  # frozen boxes store lists as tuples
        assert bx.l[0].get_comment("a") == {"eol": "in a frozen list"}
        assert bx.to_yaml() == text

    def test_box_dots_split_parent_key(self):
        bx = Box.from_yaml("a.b:\n  c: 1  # c\n", box_dots=True, default_box=True)
        assert bx.to_dict() == {"a": {"b": {"c": 1}}}

    def test_self_reference(self):
        bx = Box(a=1)
        dict.__setitem__(bx, "me", bx)  # Box itself never builds cycles, guard against them anyway
        assert bx.to_yaml() == "&id001\na: 1\nme: *id001\n"
        bx.set_comment("a", "x")
        assert "a: 1  # x" in bx.to_yaml()


class TestCommentTextIsNeverYaml:
    @pytest.mark.parametrize("brk", ["\n", "\r", "\r\n", "\x85", "\u2028", "\u2029"])
    def test_end_of_line_comments_reject_every_line_break(self, brk):
        with pytest.raises(BoxValueError, match="single line"):
            Box(a=1).set_comment("a", f"x{brk}injected: 1")

    @pytest.mark.parametrize("brk", ["\n", "\r", "\r\n", "\x85", "\u2028", "\u2029"])
    @pytest.mark.parametrize("key, position", [("a", "before"), (None, "start"), (None, "end")])
    def test_multi_line_comments_stay_comments(self, brk, key, position):
        bx = Box(a=1)
        bx.set_comment(key, f"one{brk}injected: 1", position=position)
        out = bx.to_yaml()
        assert Box.from_yaml(out).to_dict() == {"a": 1}, out
        assert "# injected: 1" in out

    @pytest.mark.parametrize("char", ["\x00", "\x08", "\x0b", "\x0c", "\x1b", "\x7f"])
    def test_control_characters_are_rejected(self, char):
        with pytest.raises(BoxValueError, match="control characters"):
            Box(a=1).set_comment("a", f"x{char}y", position="before")

    @pytest.mark.parametrize("char", ["\x80", "\x84", "\x86", "\x9b", "\x9f", "\ud800", "\udfff", "\ufffe", "\uffff"])
    @pytest.mark.parametrize("key, position", [("a", "eol"), ("a", "before"), (None, "start"), (None, "end")])
    def test_characters_yaml_does_not_allow_are_rejected(self, char, key, position):
        # Written into a comment they made to_yaml produce YAML that can't be loaded again
        bx = Box(a=1)
        with pytest.raises(BoxValueError, match="control characters"):
            bx.set_comment(key, f"x{char}y", position=position)
        assert bx.get_comment(key) is None

    @pytest.mark.parametrize("char", ["\xa0", "\u3000", "\ufeff", "\ufffd", "\U0001f600"])
    def test_printable_unicode_is_fine(self, char):
        bx = Box(a=1)
        bx.set_comment("a", f"x{char}y")
        assert Box.from_yaml(bx.to_yaml()).get_comment("a") == {"eol": f"x{char}y"}

    def test_tabs_are_fine(self):
        bx = Box(a=1)
        bx.set_comment("a", "x\ty")
        assert Box.from_yaml(bx.to_yaml()).get_comment("a") == {"eol": "x\ty"}


@pytest.mark.parametrize("count", [0, -1, -3])
def test_inplace_repetition_drops_comments_of_removed_items(count):
    values = BoxList.from_yaml("# list heading\n- old  # obsolete explanation\n")
    original = values
    values *= count
    assert values is original
    assert values == []
    values.append("new")
    assert values.get_comment(0) is None
    assert values.get_comment() == {"start": "list heading"}
    assert values.to_yaml() == "# list heading\n- new\n"


@pytest.mark.parametrize("count", [1, 2])
def test_inplace_repetition_keeps_surviving_item_comments(count):
    values = BoxList.from_yaml("- old  # explanation\n")
    original = values
    values *= count
    assert values is original
    assert values == ["old"] * count
    assert values.get_comment(0) == {"eol": "explanation"}


def test_inplace_repetition_keeps_comments_on_false_valued_subclass():
    class FalseBoxList(BoxList):
        def __bool__(self):
            return False

    values = FalseBoxList(["old"])
    values.set_comment(0, "explanation")
    values *= 1
    assert values.get_comment(0) == {"eol": "explanation"}


@pytest.mark.parametrize("operation", ["read", "delete", "assign"])
@pytest.mark.parametrize("bounds", [(1, 3, None), (3, None, -2), (2, 2, 1)])
def test_slice_with_comments_evaluates_bounds_once(operation, bounds):
    events = []

    class Index:
        def __init__(self, name, value):
            self.name, self.value = name, value
            self.called = False

        def __index__(self):
            if self.called:
                raise RuntimeError("index evaluated twice")
            self.called = True
            events.append(self.name)
            return self.value

    values = BoxList(["a", "b", "c", "d"])
    for i, value in enumerate(values):
        values.set_comment(i, value)
    selection = slice(
        *(Index(name, value) if value is not None else None for name, value in zip(("start", "stop", "step"), bounds))
    )
    plain_selection = slice(*bounds)
    expected = list(values)
    if operation == "read":
        expected = expected[plain_selection]
        values = values[selection]
    elif operation == "delete":
        del expected[plain_selection]
        del values[selection]
    else:
        replacement = ["new"] * len(expected[plain_selection])
        expected[plain_selection] = replacement
        values[selection] = replacement
    assert values == expected
    assert events == [
        name for name, value in zip(("step", "start", "stop"), (bounds[2], bounds[0], bounds[1])) if value is not None
    ]
    for i, value in enumerate(values):
        assert values.get_comment(i) == (None if value == "new" else {"eol": value})


@pytest.mark.parametrize("operation", ["read", "delete", "assign"])
def test_slice_with_comments_rejects_zero_step_before_bounds(operation):
    evaluated = []

    class Index:
        def __init__(self, name, value):
            self.name, self.value = name, value

        def __index__(self):
            evaluated.append(self.name)
            return self.value

    values = BoxList(["a", "b", "c"])
    values.set_comment(0, "keep")
    selection = slice(Index("start", 0), Index("stop", 2), Index("step", 0))
    with pytest.raises(ValueError, match="slice step cannot be zero"):
        if operation == "read":
            _ = values[selection]
        elif operation == "delete":
            del values[selection]
        else:
            values[selection] = ["x"]
    assert evaluated == ["step"]
    assert values == ["a", "b", "c"]
    assert values.get_comment(0) == {"eol": "keep"}


BASE = "host: a  # base\ndb:\n  url: x  # base url\n  name: n\n"
PROD = "# prod file\nhost: b  # prod\nport: 1  # port\ndb:  # prod db\n  url: u  # prod url\n  name: m  # prod name\n"
MERGED = "host: b  # base\ndb:  # prod db\n  url: u  # base url\n  name: m  # prod name\nport: 1  # port\n"


class TestCommentsOfMergedBoxes:
    """New keys bring their comments, comments that are already there stay"""

    @pytest.mark.parametrize("frozen", [False, True])
    @pytest.mark.parametrize("cls", [Box, ConfigBox])
    def test_merge(self, cls, frozen):
        base, prod = (cls.from_yaml(text, frozen_box=frozen) for text in (BASE, PROD))
        assert (base + prod).to_yaml() == MERGED
        union = (base | prod).to_yaml()
        assert "host: b  # base\n" in union and "port: 1  # port\n" in union and "db:  # prod db\n" in union
        assert base == cls.from_yaml(BASE) and base.to_yaml() == cls.from_yaml(BASE).to_yaml()
        for result in ({} | prod, {} + prod, {"host": 1} | prod):
            assert result.get_comment("host") == {"eol": "prod"} and result.get_comment() is None

    @pytest.mark.parametrize("cls", [Box, ConfigBox])
    def test_in_place(self, cls):
        prod = cls.from_yaml(PROD)
        boxes = [cls.from_yaml(BASE) for _ in range(4)]
        boxes[0] += prod
        boxes[1].merge_update(prod)
        boxes[2] |= prod
        boxes[3].update(prod)
        assert boxes[0].to_yaml() == boxes[1].to_yaml() == MERGED
        assert boxes[2].to_yaml() == boxes[3].to_yaml() == (cls.from_yaml(BASE) | prod).to_yaml()
        boxes[0].set_comment("port", "changed")
        assert prod.get_comment("port") == {"eol": "port"}

    def test_keys_stored_under_another_name(self):
        prod = Box({"newKey": 1, "a.b": 2, "HOST": 3, "l[0].x": 4, "n": None})
        for key in prod:
            prod.set_comment(key, key)
        camel = Box(camel_killer_box=True) | prod
        assert camel.get_comment("new_key") == {"eol": "newKey"}
        for name in ("__or__", "__add__"):
            dots = getattr(Box({"a": {"c": 1}, "l": [{}]}, box_dots=True), name)(prod)
            assert dots.a.get_comment("b") == {"eol": "a.b"} and dots.l[0].get_comment("x") == {"eol": "l[0].x"}
        config = ConfigBox(host=1)
        config.set_comment("host", "mine")
        assert (config | prod).get_comment("HOST") == {"eol": "mine"}
        assert (ConfigBox(Host=1) | prod).get_comment("host") == {"eol": "HOST"}

    def test_a_key_that_is_not_there_afterwards(self):
        class Skips(Box):
            def __setitem__(self, key, value):
                if key != "port":
                    super().__setitem__(key, value)

        assert (Skips() | Box.from_yaml(PROD)).to_yaml().startswith("host: b  # prod\ndb:  # prod db\n")

    def test_none_that_is_left_out_brings_no_comment(self):
        other = Box(n={"a": None, "b": 2})
        other.n.set_comment("a", "none")
        other.n.set_comment("b", "two")
        bx = Box({"n": {"a": 1}}, default_box=True)
        bx.merge_update(other)
        assert bx == {"n": {"a": 1, "b": 2}}
        assert bx.n.get_comment("a") is None and bx.n.get_comment("b") == {"eol": "two"}
        bx.merge_update({"n": {"c": None, "d": 1}})
        assert bx.n.d == 1 and "c" not in bx.n

    @pytest.mark.parametrize(
        "mode, expected",
        [
            (None, "l:\n- a  # two\n- c  # three\n- x: 2  # in\n"),
            ("extend", "l:\n- a  # one\n- b\n- x: 1\n- a  # two\n- c  # three\n- x: 2  # in\n"),
            ("unique", "l:\n- a  # one\n- b\n- x: 1\n- c  # three\n- x: 2  # in\n"),
            ("merge", "l:\n- a  # one\n- c  # three\n- x: 2  # in\n"),
        ],
    )
    def test_lists(self, mode, expected):
        bx = Box.from_yaml("l:\n- a  # one\n- b\n- x: 1\n")
        bx.merge_update(Box.from_yaml("l:\n- a  # two\n- c  # three\n- x: 2  # in\n"), box_merge_lists=mode)
        assert bx.to_yaml() == expected

    @pytest.mark.parametrize("mode", [None, "extend", "unique", "merge"])
    def test_lists_without_comments(self, mode):
        bx = Box.from_yaml("l:\n- a  # one\n")
        bx.merge_update(Box(l=["a", "b"]), box_merge_lists=mode)
        bx.merge_update(Box(l=["a", "b"]), box_merge_lists=mode)
        assert bx.l[-1] == "b" and bx.l.get_comment(0) == ({"eol": "one"} if mode else None)

    def test_merging_a_box_into_itself(self):
        bx = Box.from_yaml(PROD)
        text = bx.to_yaml()
        bx |= bx
        bx += bx
        assert bx.to_yaml() == text


@pytest.mark.parametrize(
    "key, expected",
    [
        (slice(1, None), {0: "old 0", 1: "a", 3: "c"}),
        (slice(None), {0: "a", 2: "c"}),
        (slice(0, 0), {0: "a", 2: "c", 3: "old 0", 4: "old 1", 5: "old 2"}),
        (slice(2, 1), {0: "old 0", 1: "old 1", 2: "a", 4: "c", 5: "old 2"}),
        (slice(-1, None, -1), {2: "a", 0: "c"}),
        (slice(9, None), {0: "old 0", 1: "old 1", 2: "old 2", 3: "a", 5: "c"}),
    ],
)
@pytest.mark.parametrize("frozen", [False, True])
def test_slice_assignment_keeps_the_comments_of_the_new_list(key, expected, frozen):
    rows, new = BoxList([0, 1, 2]), BoxList(["a", "b", "c"])
    for index in range(3):
        rows.set_comment(index, f"old {index}")
    new.set_comment(0, "a")
    new.set_comment(2, "c")
    new.set_comment(None, "start")
    assigned = Box(l=list(new), frozen_box=True).l if frozen else new
    if frozen:
        new._comment_copy_to(assigned)  # ty: ignore[missing-attribute]
    plain = list(rows)
    plain[key] = list(new)
    rows[key] = assigned
    assert rows == plain
    comments = {index: rows.get_comment(index) for index in range(len(rows)) if rows.get_comment(index)}
    assert comments == {index: {"eol": text} for index, text in expected.items()}
    assert rows.get_comment(None) is None
    rows.set_comment(key.indices(3)[0], "changed")
    assert new.get_comment(0) == {"eol": "a"}


def test_slice_assignment_of_the_list_itself_keeps_its_comments():
    rows = BoxList([1, 2])
    rows.set_comment(0, "one")
    rows[1:] = rows
    assert rows == [1, 1, 2]
    assert [rows.get_comment(index) for index in range(3)] == [{"eol": "one"}, {"eol": "one"}, None]
    rows[:] = BoxList([3])
    assert rows.get_comment(0) is None


def test_comments_of_a_tuple_in_a_box_that_is_not_frozen():
    bx = Box(Box(l=[1], frozen_box=True))
    with pytest.raises(BoxError, match="comments of a tuple"):
        bx.l.set_comment(0, "one")
