#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Comments of YAML documents: read, kept with their keys and written without changing the data."""

import copy
import datetime
import pickle
import time
from collections import OrderedDict, namedtuple
from io import StringIO

import pytest

import box.converters as converters
from box import Box, BoxError, BoxKeyError, BoxList, ConfigBox

pytestmark = pytest.mark.skipif(not converters.ruamel_available, reason="comments need ruamel.yaml")


def round_trip(text, cls=Box, **kwargs):
    """to_yaml of the loaded document, after checking that it still holds the same data and comments."""
    bx = cls.from_yaml(text)
    out = bx.to_yaml(**kwargs)
    again = cls.from_yaml(out)
    assert again == bx
    assert again.to_yaml(**kwargs) == out
    return out


class TestDocumentsAreUnchanged:
    """What a load and save must give back exactly."""

    @pytest.mark.parametrize(
        "text",
        [
            # Comments on the first line of a block scalar
            "script: |  # run on start\n  echo one\n  echo two\nname: x\n",
            "a: >-  # folded\n  text\nb: |+  # kept\n  text\n\nc: 1\n",
            # Below a block scalar, with and without blank lines
            "a: |\n  text\n# about b\nb: 2\n",
            "a: |-\n  text\n\n# about b\nb: 2\n",
            "a: |+\n  text\n\n# about b\nb: 2\n",
            "x:\n  a: >\n    text\n\n  # about b\n  b: 2\n# about c\nc: 1\n",
            # The text of a comment: indentation, banners, no space, an empty comment line
            "a: 1\n# server:\n#   host: x\n#   port: 1\nb: 2\n",
            "##########\n## Title ##\n##########\na: 1\n",
            "#cloud-config\nusers: 1  #:: no space\n",
            "#!/usr/bin/env runner\na: 1\n",
            "# one\n#\n# two\na: 1\n# three\n#\n# four\nb: 2\n",
            # Blank lines
            "a: 1\n\n\n\nb: 2\n# section\n\nc: 3\n",
            # Items without a value of their own
            "a:\n# about b\nb: []\n# about c\nc: {}\n# about d\nd:\n# the end\n",
            "a:\n\n# about b\nb: []\n\n# about c\nc: {}\n\n\n# about d\nd:\n\n# the end\n",
            # On the key of a list and on its first item
            "servers:  # all\n-  # first\n  host: a\n  port: 1\n- host: b\n  port: 2\n",
            "servers:  # all\n-\n  # first\n  host: a\n  port: 1\n- host: b\n  port: 2\n",
            "rows:  # all\n-  # first\n  - x\n  - y\n- - z\n",
        ],
    )
    def test_round_trip(self, text):
        assert round_trip(text) == text

    @pytest.mark.parametrize(
        "text, expected",
        [
            # Flow style is written as block style, comments behind it belong to the key or the next one
            ("a: [1, 2]  # both\n# next\nb: 1\n", "a:  # both\n- 1\n- 2\n# next\nb: 1\n"),
            ("a: {x: 1}  # one\n# next\nb: 1\n", "a:  # one\n  x: 1\n# next\nb: 1\n"),
            (
                "a: [\n  1, # one\n  # before two\n  2 # two\n  ]  # both\n# next\nb: 1\n",
                "a:  # both\n- 1  # one\n# before two\n- 2  # two\n# next\nb: 1\n",
            ),
            (
                "l:  # all\n- {a: x, b: y}  # first\n- z\n",
                "l:  # all\n-  # first\n  a: x\n  b: y\n- z\n",
            ),
            # Aliases are expanded, their own comments stay
            (
                "a: &x\n  k: 1  # k\n# about b\nb: *x  # alias\n# about c\nc: 1\n",
                "a:\n  k: 1  # k\n# about b\nb:  # alias\n  k: 1\n# about c\nc: 1\n",
            ),
            (
                "a: &x # anchor\n  k: 1\nl: &l # list\n  - # first\n    - 1\n",
                "a:  # anchor\n  k: 1\nl:  # list\n-  # first\n  - 1\n",
            ),
            # Merge keys are expanded, comments above the next key stay there
            (
                "d: &d\n  a: 1  # da\ndev:\n  <<: *d  # base\n  # about host\n  host: x  # h\n# after\nend: 1\n",
                "d:\n  a: 1  # da\ndev:\n  # about host\n  host: x  # h\n  a: 1\n# after\nend: 1\n",
            ),
            # Comments around the document markers
            ("# license\n\n---\n# head\na: 1\n...\n# foot\n", "# license\n\n# head\na: 1\n# foot\n"),
            ("%YAML 1.2\n# license\n---\na: 1\n", "# license\na: 1\n"),
            ("\n---\na: 1\n", "a: 1\n"),
            ("{a: 1}  # behind\n# below\n", "a: 1\n# behind\n# below\n"),
            # A list item's lines "...", with a comment below the document
            ("a: |\n  text\n  ...\n# end\n", "a: |\n  text\n  ...\n# end\n"),
            ("a: 1 #\nb: |  #\n  text\n", "a: 1\nb: |\n  text\n"),
            ("a: !!binary |  # bytes\n  YWI=\n", "a: !!binary |  # bytes\n  YWI=\n"),
            ("l: &l\n# above\n\n- # first\n  - 1\n", "l:\n# above\n\n-  # first\n  - 1\n"),
            # ruamel drops the comments above items in flow style that have one behind them
            (
                "l:\n  - {a: 1}\n  # two\n\n  - {b: 2}  # eol\n  # three\n  - [3]  # eol\n# next\nb: 1\n",
                "l:\n- a: 1\n# two\n\n-  # eol\n  b: 2\n# three\n-  # eol\n  - 3\n# next\nb: 1\n",
            ),
        ],
    )
    def test_normalized(self, text, expected):
        assert round_trip(text) == expected

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("- # dash\n  a: 1\n- # other\n  # more\n  b: 1\n", "-  # dash\n  a: 1\n-  # other\n  # more\n  b: 1\n"),
            ("- &x\n  - 1\n- *x\n# about b\n- b\n", "- - 1\n- - 1\n# about b\n- b\n"),
            ("- a\n- # nothing\n", "- a\n-   # nothing\n"),
            ("- |  # text\n  one\n# next\n- >  # more\n  two\n", "- |  # text\n  one\n# next\n- >  # more\n  two\n"),
            # Without a value, and below a list in a list
            ("# one\n- \n# two\n- \n# three\n- 3\n- \n# end\n", "# one\n- \n# two\n- \n# three\n- 3\n- \n# end\n"),
            ("- \n\n# two\n- \n\n\n- 3\n", "- \n\n# two\n- \n\n\n- 3\n"),
            ("-   # one\n\n- \n- 3\n", "-   # one\n\n- \n- 3\n"),
            (
                "- - []\n# two\n- - a\n  - [b]\n# three\n- - \n# end\n",
                "- - []\n# two\n- - a\n  - - b\n# three\n- - \n# end\n",
            ),
            ("- - &x []\n  - *x\n# not text\n- c\n- d\n", "- - []\n  - []\n# not text\n- c\n- d\n"),
            ("[1]\n\n# end\n", "- 1\n\n# end\n"),
            ("# start\n[]\n# end\n", "# start\n[]\n# end\n"),
        ],
    )
    def test_lists(self, text, expected):
        assert round_trip(text, BoxList) == expected

    def test_document_with_only_comments(self, tmp_path):
        text = "# everything is\n#   commented: out\n"
        path = tmp_path / "config.yaml"
        path.write_text(text)
        bx = Box.from_yaml(filename=path)
        assert bx == {}
        assert bx.get_comment() == {"start": "everything is\n  commented: out"}
        bx.added = 1
        assert bx.to_yaml() == text + "added: 1\n"
        assert BoxList.from_yaml("# only\n---\n...\n").get_comment() == {"start": "only"}
        assert Box.from_yaml("~  # null\n").get_comment() is None

    def test_comments_belong_to_the_right_key(self):
        bx = Box.from_yaml("a: |\n  text\n# about b\nb: [1]  # eol b\n# about c\nc: 1\n")
        assert bx.get_comment("a") is None
        assert bx.get_comment("b") == {"before": "about b", "eol": "eol b"}
        assert bx.get_comment("c") == {"before": "about c"}
        del bx.a
        assert bx.to_yaml() == "# about b\nb:  # eol b\n- 1\n# about c\nc: 1\n"

    @pytest.mark.parametrize(
        "convert",
        [
            lambda text: text.replace("\n", "\r\n"),
            lambda text: "\ufeff" + text,
        ],
    )
    def test_other_input(self, convert):
        text = "# head\na: &x |  # text\n  one\n\n# about b\nb: *x\nc: 1  # eol\n"
        assert Box.from_yaml(convert(text)).to_yaml() == Box.from_yaml(text).to_yaml()

    @pytest.mark.parametrize("convert", [str.encode, StringIO])
    def test_input_that_is_not_a_string(self, convert):
        # Only str is documented, but anything the YAML library takes works
        bx = Box.from_yaml(convert("a: 1  # eol\n# next\nb: |\n  text\n# last\nc: 1\n"))
        assert bx.get_comment("a") == {"eol": "eol"}
        assert bx.get_comment("b") == {"before": "next"}
        assert bx.get_comment("c") == {"before": "last"}
        bl = BoxList.from_yaml(convert("- # dash\n  a: 1\n"))
        assert bl.get_comment(0) == {"before": "dash"}

    def test_parser_errors_name_the_file(self, tmp_path):
        path = tmp_path / "broken.yaml"
        path.write_text("a: [1\nb: 2\n")
        with pytest.raises(Exception, match="broken.yaml"):
            Box.from_yaml(filename=path)


class TestCommentsNeverChangeTheData:
    @pytest.mark.parametrize("before", ["\nsection", "\n\nsection", "\n"])
    @pytest.mark.parametrize("style", ["|+", ">+"])
    def test_blank_line_below_kept_line_breaks(self, style, before):
        bx = Box.from_yaml(f"n:\n  a: {style}\n    text\n\nb: 1\n")
        bx.set_comment("b", before, position="before")
        assert bx.n.a == "text\n\n"
        assert Box.from_yaml(bx.to_yaml()).to_dict() == bx.to_dict()

    def test_deleting_a_key_below_kept_line_breaks(self):
        bx = Box.from_yaml("a: |+\n  text\n\nx: 1\n\n# about b\nb: 2\n")
        del bx.x
        assert bx.to_yaml() == "a: |+\n  text\n\n# about b\nb: 2\n"

    @pytest.mark.parametrize("position", ["eol", "before"])
    def test_comments_on_a_list_and_its_first_item(self, position):
        bx = Box(servers=[{"host": "a", "port": 1}, "b"])
        bx.set_comment("servers", "all")
        if position == "eol":
            bx.servers.set_comment(0, "first")
        else:
            bx.servers[0].set_comment("host", "first", position="before")
        assert Box.from_yaml(bx.to_yaml()) == bx

    def test_nested_lists_keep_their_items(self):
        bx = Box(l=[[1, 2], 3])
        bx.set_comment("l", "all")
        bx["l"][0].set_comment(0, "first", position="before")
        assert Box.from_yaml(bx.to_yaml()) == bx

    @pytest.mark.parametrize("flow_style", [False, None])
    def test_first_item_of_a_list_with_a_comment(self, flow_style):
        bx = Box(sets=[{"a"}, {"b", "c"}], rows=[{"text": "it's " * 30 + "long"}, {"b": 2}])
        bx.set_comment("sets", "all")
        bx.set_comment("rows", "all")
        assert Box.from_yaml(bx.to_yaml(default_flow_style=flow_style)) == bx

    def test_comments_are_level_with_their_keys(self):
        bx = Box(a={"b": [{"c": "x\ny\n", "d": 1}]})
        bx.a["b"][0].set_comment("d", "about d", position="before")
        bx.a["b"].set_comment(0, "item", position="before")
        layout = {"map_indent": 4, "sequence_indent": 4, "sequence_dash_offset": 2}
        out = bx.to_yaml(ruamel_attrs=layout)
        assert out == 'a:\n    b:\n      # item\n      - c: "x\\ny\\n"\n        # about d\n        d: 1\n'

    def test_one_space_indentation(self):
        bx = Box.from_yaml("x:\n  a: |\n    text\n  b: 1\n")
        bx.x.set_comment("b", "not text", position="before")
        bx.x.set_comment("a", "not text either")
        assert Box.from_yaml(bx.to_yaml(ruamel_attrs={"map_indent": 1})) == bx

    @pytest.mark.parametrize(
        "value",
        [datetime.date(2020, 1, 1), datetime.datetime(2020, 1, 1, 2, 3), {1, 2}, frozenset({1, 2}), ("a", "b")],
    )
    def test_same_object_twice(self, value):
        bl = BoxList([value, value, value])
        bl.set_comment(0, "one")
        bl.set_comment(1, "two")
        again = BoxList.from_yaml(bl.to_yaml())
        assert [again.get_comment(i) for i in range(3)] == [{"eol": "one"}, {"eol": "two"}, None]
        bx = Box(a=value, b=value)
        bx.set_comment("a", "first")
        bx.set_comment("b", "second", position="before")
        again = Box.from_yaml(bx.to_yaml())
        assert again.get_comment("a") == {"eol": "first"} and again.get_comment("b") == {"before": "second"}

    @pytest.mark.parametrize("key", [datetime.date(2020, 1, 1), ("a", "b")])
    def test_same_object_as_a_key(self, key):
        bx = Box({key: {"x": 1}, "nested": {key: 2}, "value": key, "list": [(key,)]})
        for owner, name in ((bx, key), (bx.nested, key), (bx, "value")):
            owner.set_comment(name, "about it")
            owner.set_comment(name, "above it", position="before")
        out = bx.to_yaml()
        assert out.count("# about it") == out.count("# above it") == 3
        value = list(key) if isinstance(key, tuple) else key
        expected = {key: {"x": 1}, "nested": {key: 2}, "value": value, "list": [[value]]}
        assert Box.from_yaml(out) == expected
        # Read with the same kind of loader: ruamel.yaml.clib writes "*id001: 2", which only its own parser takes
        assert Box.from_yaml(bx.to_yaml(ruamel_typ="safe"), ruamel_typ="safe") == expected
        assert round_trip(out) == out

    def test_boxes_in_tuples(self):
        pair = namedtuple("pair", "one two")({"a": 1}, ({"b": 2}, 3))
        bx = Box(pair=pair, modify_tuples_box=True)
        bx.pair.one.set_comment("a", "first")
        bx.pair.two[0].set_comment("b", "second")
        bx.plain = (BoxList([4]), 5)
        bx.plain[0].set_comment(0, "third")
        expected = "pair:\n- a: 1  # first\n- - b: 2  # second\n  - 3\nplain:\n- - 4  # third\n- 5\n"
        assert bx.to_yaml() == expected

    def test_alias_of_a_block_scalar(self):
        bx = Box.from_yaml("a: &x |  # text\n  one\nb: *x\n")
        assert bx.get_comment("b") is None
        bx.set_comment("b", "own")
        assert bx.to_yaml() == "a: |  # text\n  one\nb: |  # own\n  one\n"
        bx.del_comment("a")
        bx.del_comment("b")
        assert "#" not in bx.to_yaml()

    def test_deleted_comment_of_a_block_with_a_tag(self):
        bx = Box.from_yaml("a: !x |  # text\n  one\n")
        bx.del_comment("a")
        assert bx.to_yaml() == "a: !x |\n  one\n"

    def test_ordered_dict_keeps_its_tag(self):
        bx = Box(a=OrderedDict(x=1), b=1, box_intact_types=(OrderedDict,))
        plain = bx.to_yaml()
        bx.set_comment("b", "only here")
        assert bx.to_yaml() == plain.replace("b: 1", "b: 1  # only here")

    def test_flow_style_key(self):
        text = "a: 1\n# pair\n? [x, y]\n: 2\nb: 3\n"
        assert round_trip(text) == "a: 1\n# pair\n[x, y]: 2\nb: 3\n"


class TestText:
    def test_hash_after_spaces_is_optional_too(self):
        bx = Box(a=1)
        bx.set_comment("a", "  # one\n    # two\n  # ", position="before")
        assert bx.get_comment("a") == {"before": "one\ntwo\n"}

    def test_get_comment_leaves_out_the_hash(self):
        bx = Box.from_yaml("## Title\n#\n#tag\n#   indented\n#\ttab\na: 1  ## two\n")
        assert bx.get_comment() == {"start": "# Title\n\ntag\n  indented\ntab"}
        assert bx.get_comment("a") == {"eol": "# two"}

    def test_comments_pickled_by_earlier_versions(self):
        bx = Box(a=1)
        bx._comment_store()["a"] = {"before": ["# Title", "text", ""], "eol": "x"}
        assert pickle.loads(pickle.dumps(bx)).to_yaml() == "# Title\n# text\n\na: 1  # x\n"


class TestCopies:
    def test_camel_killer_renames(self):
        bx = Box.from_yaml("HostName: x  # host\nNested:\n  PortNumber: 1  # port\nl:\n- SomeKey: 1  # key\n")
        expected = "host_name: x  # host\nnested:\n  port_number: 1  # port\nl:\n- some_key: 1  # key\n"
        assert Box(bx, camel_killer_box=True).to_yaml() == expected
        assert Box(n=bx, camel_killer_box=True).n.to_yaml() == expected
        assert ConfigBox(Box.from_yaml("HOST: x  # host\n")).get_comment("host") == {"eol": "host"}

    def test_frozen_lists(self):
        text = "# head\nl:\n- a  # one\n- - b  # two\n"
        for modify_tuples in (False, True):
            bx = Box.from_yaml(text, frozen_box=True, modify_tuples_box=modify_tuples)
            for other in (bx.copy(), copy.deepcopy(bx), Box(bx, modify_tuples_box=True), bx | {}, bx + {}):
                assert other.to_yaml() == text
            assert BoxList(bx.l).get_comment(0) == {"eol": "one"}
            bl = BoxList([0])
            bl.extend(bx.l)
            assert bl.get_comment(1) == {"eol": "one"}

    def test_slices_and_differences(self):
        text = "# head\na: 1  # one\n# two\nb:\n  c: 2  # c\n  d: 3\n"
        bx = Box.from_yaml(text)
        assert bx[:].to_yaml() == text
        assert bx[1:].to_yaml() == "# head\n# two\nb:\n  c: 2  # c\n  d: 3\n"
        assert (bx - {}).to_yaml() == text
        assert (bx - {"a": 1, "b": {"d": 3}}).to_yaml() == "# head\n# two\nb:\n  c: 2  # c\n"
        assert (Box(bx, frozen_box=True) - {"b": 1}).to_yaml() == "# head\na: 1  # one\n"
        bx[:].set_comment("a", "changed")
        assert bx.get_comment("a") == {"eol": "one"}


@pytest.mark.parametrize(
    "text, expected",
    [
        ("- - &a\n    x: 1\n- <<: *a\n  y: 2\n", {"x": 1, "y": 2}),
        ("- - &a\n    x: 1\n  - &b\n    x: 3\n    w: 4\n- <<: [*a, *b]\n  y: 2\n", {"x": 1, "w": 4, "y": 2}),
        ("- - &a\n    x: 1\n  - &b\n    <<: *a\n- <<: *b\n  y: 2\n", {"x": 1, "y": 2}),
    ],
)
def test_merge_key_of_an_anchor_in_a_nested_list(text, expected):
    assert BoxList.from_yaml(text)[1] == expected == BoxList.from_yaml(text, ruamel_typ="safe")[1]


class TestListIndexes:
    def test_objects_with_index(self):
        class Index:
            def __index__(self):
                return -1

        bl = BoxList([1, 2])
        bl.set_comment(Index(), "last")
        assert bl.get_comment(1) == bl.get_comment(Index()) == {"eol": "last"}
        assert Box(l=bl, frozen_box=True).l.get_comment(Index()) == {"eol": "last"}
        frozen = Box.from_yaml("l:\n- 1\n- 2  # last\n", frozen_box=True).l
        assert frozen.get_comment(Index()) == {"eol": "last"}
        with pytest.raises(BoxError, match="frozen"):
            frozen.set_comment(Index(), "x")
        for key in (True, 1.0, 2):
            with pytest.raises(BoxKeyError):
                bl.get_comment(key)

    def test_changes_at_the_end_do_not_visit_every_comment(self):
        def seconds(size):
            bl = BoxList(range(size))
            for index in range(size):
                bl.set_comment(index, str(index))
            start = time.perf_counter()
            for _ in range(size):
                bl.insert(len(bl), 0)
                bl.pop()
                bl.pop()
            assert bl == [] and not bl._comment_store(create=False)  # ty: ignore[missing-attribute]
            return time.perf_counter() - start

        seconds(100)
        assert seconds(4000) < 1  # took several seconds


@pytest.mark.parametrize(
    "text,comments",
    [
        ("- # one\n  a: 1\n- # two\n  - 1\n", [{"eol": "one"}, {"eol": "two"}]),
        ("- # one\n- # two\n  a: 1\n", [{"eol": "one"}, {"eol": "two"}]),
        ("- # one\n- 1\n", [{"eol": "one"}, None]),
        ("- # one\n-\n- 1\n", [{"eol": "one"}, None]),
        ("-\n- # two\n- 1\n", [None, {"eol": "two"}]),
    ],
)
def test_comment_after_the_dash(text, comments):
    bx = BoxList.from_yaml(text)
    assert [bx.get_comment(i) for i in range(2)] == comments
    again = BoxList.from_yaml(bx.to_yaml())
    assert [again.get_comment(i) for i in range(2)] == comments


def test_lines_below_it_belong_to_the_first_key():
    bx = BoxList.from_yaml("- # one\n  # below\n  a: 1\n")
    assert bx.get_comment(0) == {"eol": "one"}
    assert bx[0].get_comment("a") == {"before": "below"}


@pytest.mark.parametrize(
    "text, expected",
    [
        ("a: !If\n- k: 1  # one\n- null\n- !Ref y\n", "a:\n- k: 1  # one\n- \n- !Ref y\n"),
        ("a: !ENV [A, null]  # one\n", "a:  # one\n- A\n- \n"),
        ("- !Join\n  -\n  - b\n- c  # one\n", "- - \n  - b\n- c  # one\n"),
        ("a: !If\n# one\n- k: 1\n  l: 2\n# two\n- k: 1\n", "a:\n# one\n- k: 1\n  l: 2\n# two\n- k: 1\n"),
        ("a: !If\n- k: 1\n# one\n- {k: 1}  # two\n", "a:\n- k: 1\n# one\n-  # two\n  k: 1\n"),
        ("a: !Sub\n- |  # one\n  text\n  # text\n- {k: 1}\n", "a:\n- |  # one\n  text\n  # text\n- k: 1\n"),
        ("a: !Sub\n- !x >-  # one\n  text\n- k: 1  # two\n", "a:\n- !x >-  # one\n  text\n- k: 1  # two\n"),
    ],
)
def test_list_with_a_tag(text, expected):
    """ruamel.yaml doesn't know the lines and comments of the items there"""
    assert (BoxList if text[0] == "-" else Box).from_yaml(text).to_yaml() == expected


def test_ruamel_before_0_17_5(monkeypatch):
    from ruamel.yaml.tokens import CommentToken

    class OldCommentToken(CommentToken):
        def __init__(self, value, start_mark, end_mark):  # the end mark had no default
            super().__init__(value, start_mark, end_mark)

    monkeypatch.setattr("box.comments.CommentToken", OldCommentToken)
    text = "a: 1  # behind\n# above\nb: 2\n"
    assert Box.from_yaml(text).to_yaml() == text
