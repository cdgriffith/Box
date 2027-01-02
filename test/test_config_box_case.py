#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ConfigBox string keys are case-insensitive and the latest write wins (#314)."""

import copy
import enum
import pickle
import time
from typing import Any

import pytest

from box import Box, BoxError, BoxKeyError, ConfigBox, DDBox, StrictBox


class TestConfigBoxCaseInsensitive:
    @pytest.mark.parametrize("outer", [list, iter])
    def test_merge_update_one_shot_pairs(self, outer):
        cb = ConfigBox({"Host": {"port": 80}})
        pairs = outer([iter(("host", {"name": "localhost"})), iter(("timeout", 30))])
        cb.merge_update(pairs)
        assert cb.to_dict() == {"host": {"port": 80, "name": "localhost"}, "timeout": 30}
        assert list(cb) == ["host", "timeout"]
        assert cb.HOST.port == 80

    def test_lookup_any_case(self):
        cb = ConfigBox({"HOST": "localhost", "ServerPort": 8080})
        assert cb["host"] == cb["Host"] == cb.host == cb.HOST == "localhost"
        assert cb.serverport == cb["SERVERPORT"] == 8080
        assert "host" in cb and "serverPORT" in cb and "nope" not in cb
        assert cb.get("host") == "localhost"
        assert cb.get("nope", 5) == 5

    def test_transforms_any_case(self):
        cb = ConfigBox({"Flag": "yes", "Count": "5", "Ratio": "1.5", "Items": "a, b"})
        assert cb.bool("flag") is True
        assert cb.int("COUNT") == 5
        assert cb.getfloat("ratio") == 1.5
        assert cb.list("items") == ["a", "b"]

    def test_latest_write_wins_on_construction(self):
        assert ConfigBox({"Foo": 1, "foo": 2}).to_dict() == {"foo": 2}
        assert ConfigBox({"Foo": 1, "foo": 2, "FOO": 3}).to_dict() == {"FOO": 3}
        assert ConfigBox(A=1, a=2).to_dict() == {"a": 2}
        assert ConfigBox.from_json('{"Foo": 1, "foo": 2}').to_dict() == {"foo": 2}

    def test_latest_write_wins_on_assignment(self):
        cb = ConfigBox({"host": "a", "port": 1})
        cb["HOST"] = "b"
        assert cb.to_dict() == {"port": 1, "HOST": "b"}
        cb.Host = "c"
        assert cb.to_dict() == {"port": 1, "Host": "c"}
        cb.Host = "d"  # same spelling replaces in place
        assert list(cb.keys()) == ["port", "Host"]
        assert cb.host == "d"

    def test_update_and_merge_update_agree(self):
        for method in ("update", "merge_update"):
            cb = ConfigBox({"Host": "h", "port": 1})
            getattr(cb, method)({"HOST": "u"})
            assert cb.to_dict() == {"port": 1, "HOST": "u"}, method
            getattr(cb, method)(host="v")
            assert cb.to_dict() == {"port": 1, "host": "v"}, method
            getattr(cb, method)([("Host", "w")])
            assert cb.to_dict() == {"port": 1, "Host": "w"}, method
        cb = ConfigBox()
        cb.update({"a": 1, "A": 2})
        assert cb.to_dict() == {"A": 2}

    def test_merge_update_merges_nested_and_takes_spelling(self):
        cb = ConfigBox({"Server": {"host": "h", "port": 1}})
        cb.merge_update({"SERVER": {"PORT": 2}})
        assert cb.to_dict() == {"SERVER": {"host": "h", "PORT": 2}}
        assert cb.server.port == 2
        cb.merge_update(iter([("server", {"x": 1})]))  # one-shot iterators are only consumed once
        assert cb.to_dict() == {"server": {"host": "h", "PORT": 2, "x": 1}}

    @pytest.mark.parametrize(
        "merge_type, value, incoming, expected",
        [
            (None, 1, 2, 2),
            (None, {"Keep": 1}, {"New": 2}, {"Keep": 1, "New": 2}),
            ("extend", [1], [2], [1, 2]),
            ("unique", [1], [1, 2], [1, 2]),
            ("merge", [{"Keep": 1}], [{"New": 2}], [{"Keep": 1, "New": 2}]),
        ],
    )
    @pytest.mark.parametrize("conversion_box", [True, False])
    def test_merge_update_applies_case_changes_in_write_order(
        self, merge_type, value, incoming, expected, conversion_box
    ):
        cb = ConfigBox({"Existing": value}, conversion_box=conversion_box)
        cb.set_comment("Existing", "keep the comment")
        cb.merge_update([("New", 3), ("EXISTING", incoming)], box_merge_lists=merge_type)
        assert list(cb.to_dict().items()) == [("New", 3), ("EXISTING", expected)]
        assert cb.get_comment("existing") == {"eol": "keep the comment"}
        assert cb["existing"] == expected

    def test_merge_update_rejected_recast_does_not_rename_keys(self):
        cb = ConfigBox({"Port": 80, "Host": "proxy"}, box_recast={"port": int})
        cb.set_comment("Port", "listen port")
        cb.set_comment("Host", "proxy hostname")
        with pytest.raises(BoxError, match="Cannot convert"):
            cb.merge_update([("port", "invalid"), ("host", "new")])
        assert cb.to_dict() == {"Port": 80, "Host": "proxy"}
        assert cb.get_comment("Port") == {"eol": "listen port"}
        assert cb.get_comment("Host") == {"eol": "proxy hostname"}

    def test_merge_update_invalid_strategy_does_not_rename_keys(self):
        cb = ConfigBox({"Host": "proxy", "Port": 80})
        with pytest.raises(BoxError, match="box_merge_lists"):
            cb.merge_update({"host": "new"}, box_merge_lists="invalid")
        assert list(cb.items()) == [("Host", "proxy"), ("Port", 80)]

    def test_merge_update_partial_failure_does_not_rename_unprocessed_keys(self):
        cb = ConfigBox({"First": 1, "Port": 80, "Host": "proxy"}, box_recast={"port": int})
        with pytest.raises(BoxError, match="Cannot convert"):
            cb.merge_update([("first", 2), ("port", "invalid"), ("host", "new")])
        # merge_update is intentionally not atomic: the successful first write remains.
        assert cb.to_dict() == {"first": 2, "Port": 80, "Host": "proxy"}

    def test_union_right_side_wins(self):
        assert (ConfigBox({"Foo": 1, "bar": 2}) | {"FOO": 3}).to_dict() == {"bar": 2, "FOO": 3}

    def test_delete_and_pop_any_case(self):
        cb = ConfigBox({"HOST": 1, "Port": 2, "user": 3})
        del cb["host"]
        assert cb.pop("PORT") == 2
        del cb.USER
        assert cb.to_dict() == {}
        assert "host" not in cb
        with pytest.raises(KeyError):
            del cb["host"]

    def test_setdefault_keeps_existing(self):
        cb = ConfigBox({"Host": "h"})
        assert cb.setdefault("host", "x") == "h"
        assert cb.to_dict() == {"Host": "h"}

    def test_popitem_and_clear_keep_index_in_sync(self):
        cb = ConfigBox({"A": 1, "B": 2})
        assert cb.popitem() == ("B", 2)
        assert "b" not in cb and "a" in cb
        cb.clear()
        assert "a" not in cb
        cb["A"] = 1
        assert cb.a == 1

    @pytest.mark.parametrize("key", [1, None, (1, 2), 1.5, b"Bytes"])
    def test_non_string_keys_match_exactly(self, key):
        cb = ConfigBox({key: "v"})
        assert cb[key] == "v"
        assert key in cb
        assert 999 not in cb
        del cb[key]
        assert key not in cb
        assert b"bytes" not in ConfigBox({b"Bytes": 1})

    def test_missing_keys_raise_keyerror(self):
        with pytest.raises(KeyError):
            ConfigBox({"a": 1})[5]
        with pytest.raises(KeyError):
            ConfigBox({"a": 1})["b"]
        with pytest.raises(AttributeError):
            ConfigBox({"a": 1}).b

    def test_unhashable_in_raises_typeerror_like_dict(self):
        with pytest.raises(TypeError):
            [] in ConfigBox({"a": 1})

    def test_mixed_str_and_non_str_keys(self):
        cb = ConfigBox({1: "one", "One": "word"})
        cb["ONE"] = "WORD"
        assert cb.to_dict() == {1: "one", "ONE": "WORD"}

    def test_box_duplicates_error_still_raises(self):
        with pytest.raises(BoxError):
            ConfigBox({"a_b": 1, "a b": 2}, box_duplicates="error")
        # A different case is replaced rather than reported as a duplicate
        assert ConfigBox({"A_B": 1, "a_b": 2}, box_duplicates="error").to_dict() == {"a_b": 2}

    def test_conversion_alias_follows_new_spelling(self):
        cb = ConfigBox({"My Key": 1})
        assert cb.My_Key == 1
        cb["my key"] = 2
        assert cb.my_key == 2
        assert cb.to_dict() == {"my key": 2}

    @pytest.mark.parametrize("key", ["max-retries", "Max Retries", "MAX.RETRIES"])
    def test_conversion_alias_any_case(self, key):
        cb = ConfigBox({key: "3"})
        for name in ("max_retries", "Max_Retries", "MAX_RETRIES"):
            assert getattr(cb, name) == "3"
            assert cb.int(name) == cb.int(name, 9) == 3
        cb.MAX_retries = 5
        assert cb.to_dict() == {key: 5}
        del cb.max_RETRIES
        assert cb.to_dict() == {}

    def test_conversion_alias_any_case_default_box(self):
        cb = ConfigBox({"Max-Retries": 3}, default_box=True)
        assert cb.max_retries == 3
        assert cb.max_retry == {}
        assert cb.int("max_retry", 9) == 9

    def test_conversion_alias_any_case_only_for_attributes(self):
        cb = ConfigBox({"max-retries": 3, 1: "one", "To-Dict": 1})
        assert "MAX_RETRIES" not in cb
        assert cb.x1 == "one"
        # Only str keys are matched ignoring case
        for name in ("X1", "MAX_RETRY"):
            with pytest.raises(BoxKeyError):
                getattr(cb, name)
        with pytest.raises(BoxKeyError):
            setattr(cb, "to_dict", 2)

    def test_conversion_alias_exact_case_wins(self):
        cb = ConfigBox({"my-key": 1, "MY KEY": 2})
        assert (cb.my_key, cb.MY_KEY) == (1, 2)
        cb.MY_KEY = 3
        assert cb.to_dict() == {"my-key": 1, "MY KEY": 3}

    def test_conversion_alias_any_case_follows_changes(self):
        cb = ConfigBox({"my-key": 1})
        assert cb.MY_KEY == 1
        cb["new-key"] = 2
        assert cb.NEW_KEY == 2
        del cb["my-key"]
        assert cb.get("my-key") is None
        with pytest.raises(BoxKeyError):
            cb.MY_KEY
        cb["My Key"] = 3
        assert cb.MY_KEY == 3
        assert cb.to_dict() == {"new-key": 2, "My Key": 3}

    def test_conversion_alias_any_case_keeps_property_setter(self):
        class LogBox(ConfigBox):
            @property
            def LOG_LEVEL(self):
                return self["log-level"].upper()

            @LOG_LEVEL.setter
            def LOG_LEVEL(self, value):
                self["log-level"] = value.lower()

        cb = LogBox({"log-level": "info"})
        cb.LOG_LEVEL = "DEBUG"
        assert cb.to_dict() == {"log-level": "debug"}
        assert cb.LOG_LEVEL == "DEBUG"

    def test_conversion_alias_any_case_strict_box(self):
        class StrictConfigBox(StrictBox, ConfigBox):
            pass

        cb = StrictConfigBox({"max-retries": 3})
        cb.MAX_RETRIES = 5
        assert cb.to_dict() == {"max-retries": 5}
        with pytest.raises(BoxKeyError):
            cb.MAX_RETRY = 5

    @pytest.mark.parametrize("mode", ["setitem", "update"])
    def test_rejected_recast_keeps_existing_value(self, mode):
        # A failing box_recast must not drop the differently-cased key it would replace (#377)
        cb = ConfigBox({"Port": 80}, box_recast={"port": int})
        with pytest.raises(BoxError):
            if mode == "setitem":
                cb["port"] = "invalid"
            else:
                cb.update({"port": "invalid"})
        assert cb.to_dict() == {"Port": 80}
        # A later valid replacement still wins and adopts the new spelling
        if mode == "setitem":
            cb["port"] = "443"
        else:
            cb.update({"port": "443"})
        assert cb.to_dict() == {"port": 443}

    @pytest.mark.parametrize("mode", ["setitem", "update"])
    def test_rejected_recast_keeps_existing_comment(self, mode):
        # The comment moved to the new spelling goes back with the restored key (#377)
        cb = ConfigBox({"Port": 80}, box_recast={"port": int})
        cb.set_comment("Port", "listen port")
        with pytest.raises(BoxError):
            if mode == "setitem":
                cb["port"] = "invalid"
            else:
                cb.update({"port": "invalid"})
        assert cb.to_dict() == {"Port": 80}
        assert cb.get_comment("Port") == {"eol": "listen port"}

    def test_rejected_recast_keeps_existing_value_without_conversion_box(self):
        cb = ConfigBox({"Port": 80}, box_recast={"port": int}, conversion_box=False)
        with pytest.raises(BoxError):
            cb["port"] = "invalid"
        assert cb.to_dict() == {"Port": 80}
        assert cb.Port == 80

    def test_rejected_update_of_new_key_leaves_box_unchanged(self):
        # Nothing was taken over, so there is nothing to put back
        cb = ConfigBox({"host": "h"}, box_recast={"port": int})
        with pytest.raises(BoxError):
            cb.update({"port": "invalid"})
        assert cb.to_dict() == {"host": "h"}

    def test_nested_boxes_are_case_insensitive(self):
        cb = ConfigBox({"Database": {"Host": "h"}})
        assert isinstance(cb.database, ConfigBox)
        assert cb.DATABASE.host == "h"
        cb.database.HOST = "x"
        assert cb.to_dict() == {"Database": {"HOST": "x"}}

    def test_box_dots_any_case(self):
        cb = ConfigBox({"Server": {"Host": "h", "Ports": [1, 2]}}, box_dots=True)
        assert cb["server.host"] == "h"
        assert cb["SERVER.ports[1]"] == 2
        assert "server.HOST" in cb
        cb["server.host"] = "x"
        assert cb.to_dict() == {"Server": {"host": "x", "Ports": [1, 2]}}
        del cb["SERVER.HOST"]
        assert cb.to_dict() == {"Server": {"Ports": [1, 2]}}

    def test_box_dots_literal_dotted_key(self):
        cb = ConfigBox({"A.B": 1}, box_dots=True, box_dots_exclude=r"(?i)a\.b")
        assert cb["a.b"] == 1
        cb["a.b"] = 2
        assert cb.to_dict() == {"a.b": 2}

    def test_default_box_any_case(self):
        cb = ConfigBox({"Host": "h"}, default_box=True)
        assert cb.host == "h"
        cb.HOST = "x"
        assert cb.to_dict() == {"HOST": "x"}

    def test_default_box_created_key_found_any_case(self):
        cb = ConfigBox(default_box=True)
        cb.Section.Key = 1
        assert cb.section.key == 1
        assert cb.to_dict() == {"Section": {"Key": 1}}

    def test_stale_ephemeral_child_is_not_attached(self):
        cb = ConfigBox(default_box=True, default_box_create_on_get=False)
        child = cb.Section
        cb["SECTION"] = {"a": 1}
        child.b = 2
        assert cb.to_dict() == {"SECTION": {"a": 1}}

    def test_frozen(self):
        cb = ConfigBox({"Host": "h", "host": "x"}, frozen_box=True)
        assert cb.to_dict() == {"host": "x"}
        assert cb.HOST == "x"
        for action in (
            lambda: cb.__setitem__("HOST", 1),
            lambda: cb.update(HOST=1),
            lambda: cb.merge_update(HOST=1),
            lambda: cb.__delitem__("HOST"),
        ):
            with pytest.raises(BoxError):
                action()
        assert cb.to_dict() == {"host": "x"}

    def test_copy_pickle_round_trip(self):
        cb = ConfigBox({"Host": "h", "Nested": {"Key": 1}})
        for other in (cb.copy(), copy.deepcopy(cb), pickle.loads(pickle.dumps(cb))):
            assert type(other) is ConfigBox
            assert other.host == "h" and other.nested.key == 1
            other["HOST"] = "x"
            assert other.to_dict() == {"Nested": {"Key": 1}, "HOST": "x"}
        assert cb.to_dict() == {"Host": "h", "Nested": {"Key": 1}}

    def test_plain_box_unchanged(self):
        bx = Box({"Foo": 1, "foo": 2})
        assert bx.to_dict() == {"Foo": 1, "foo": 2}
        with pytest.raises(KeyError):
            bx["FOO"]

    def test_index_survives_direct_dict_writes(self):
        cb = ConfigBox({"a": 1})
        assert "A" in cb
        dict.__setitem__(cb, "New", 2)  # bypasses ConfigBox, as some Box internals do
        assert cb.new == 2

    def test_large_box_misses_and_construction_are_fast(self):
        start = time.perf_counter()
        cb = ConfigBox({f"Key{i}": i for i in range(20000)})
        built = time.perf_counter() - start
        start = time.perf_counter()
        for _ in range(2000):
            assert "nope" not in cb
            assert cb.get("KEY19999") == 19999
        lookups = time.perf_counter() - start
        # Generous limits: a scan of every key per miss takes seconds here, quadratic construction minutes
        assert built < 5
        assert lookups < 1


class TestDottedParentInAnotherCase:
    """A dict that follows a box_dots path through its key in another spelling, while the ConfigBox is built"""

    OPTIONS: dict[str, Any] = {"box_dots": True, "default_box": True}

    @pytest.mark.parametrize("frozen", [False, True])
    def test_merged_as_for_the_same_spelling(self, frozen):
        data = {"srv.x": 1, "srv.sub.a": 1, "other": 0, "SRV": {"y": 2, "SUB": {"b": 2}, "X": 3}}
        box = ConfigBox(data, frozen_box=frozen, **self.OPTIONS)
        assert box.to_dict() == {"other": 0, "SRV": {"SUB": {"a": 1, "b": 2}, "y": 2, "X": 3}}
        assert list(box) == ["other", "SRV"]
        assert box.srv is box["Srv"]
        assert box["srv.sub.B"] == 2
        for copied in (box.copy(), copy.deepcopy(box), pickle.loads(pickle.dumps(box))):
            assert copied.to_dict() == box.to_dict()
        nested = ConfigBox({"n": data}, rows=[data], **self.OPTIONS)
        assert nested.n == nested.rows[0] == ConfigBox(data, **self.OPTIONS)

    def test_pairs_keywords_and_camel_killer(self):
        pairs = [("srv.x", 1), ("SRV", {"y": 2})]
        assert ConfigBox(pairs, **self.OPTIONS).to_dict() == {"SRV": {"x": 1, "y": 2}}
        assert ConfigBox({"srv.x": 1}, SRV={"y": 2}, **self.OPTIONS).to_dict() == {"SRV": {"x": 1, "y": 2}}
        camel: dict[str, Any] = {"camel_killer_box": True, **self.OPTIONS}
        assert ConfigBox(pairs, **camel).to_dict() == {"srv": {"x": 1, "y": 2}}
        assert ConfigBox({"srvname.x": 1, "SrvName": {"y": 2}}, **camel).to_dict() == {"srv_name": {"x": 1, "y": 2}}

    def test_other_values_and_later_writes_replace(self):
        for value in (1, "text", [1]):
            assert ConfigBox({"srv.x": 1, "SRV": value}, **self.OPTIONS).to_dict() == {"SRV": value}
        assert ConfigBox({"srv": 1, "SRV": {"y": 2}}, **self.OPTIONS).to_dict() == {"SRV": {"y": 2}}
        box = ConfigBox({"srv.x": 1}, **self.OPTIONS)
        box["SRV"] = {"y": 2}
        assert box.to_dict() == {"SRV": {"y": 2}}
        assert ConfigBox({"srv": {"x": 1}, "SRV": {"y": 2}}).to_dict() == {"SRV": {"y": 2}}


class TestRecastInAnyCase:
    RECAST: dict[str, Any] = {"box_recast": {"port": int, "id_num": int, "exact": float, "Exact": int, 5: str}}

    def test_every_write(self):
        assert ConfigBox({"PORT": "80", "Id_Num": "1", 5: 1}, **self.RECAST) == {"PORT": 80, "Id_Num": 1, 5: "1"}
        box = ConfigBox({"port": "80", "n": {"Port": "1"}, "rows": [{"pOrt": "2"}]}, **self.RECAST)
        assert box == {"port": 80, "n": {"Port": 1}, "rows": [{"pOrt": 2}]}
        box["PORT"] = "90"
        assert box.port == 90
        box.Port = "91"
        assert box.port == 91
        box.update({"PoRT": "92"})
        assert box.port == 92
        box.merge_update({"PORT": "93", "N": {"PORT": "94"}})
        assert (box.port, box.n.port) == (93, 94)
        assert (box | {"POrT": "95"}).port == (box + {"POrT": "95"}).port == 95
        assert ConfigBox(**self.RECAST).setdefault("PORT", "7") == 7
        assert ConfigBox([("PORT", "7")], **self.RECAST).port == 7
        for copied in (box.copy(), copy.deepcopy(box), pickle.loads(pickle.dumps(box))):
            copied["PORT"] = "8"
            assert copied.port == 8
        with pytest.raises(BoxError, match="Cannot convert x"):
            box["PORT"] = "x"
        assert box.port == 93
        assert Box({"PORT": "80"}, **self.RECAST) == {"PORT": "80"}

    def test_an_exact_match_goes_first(self):
        box = ConfigBox({"Exact": "1"}, **self.RECAST)
        assert type(box.exact) is int
        box["exact"] = "1"
        assert type(box.exact) is float
        box["EXACT"] = "1"  # the first one in box_recast
        assert type(box.exact) is float

    def test_camel_killer_box_and_added_recasts(self):
        box = ConfigBox({"IDNum": "1", "IdNum": "2", "PORT": "3"}, camel_killer_box=True, **self.RECAST)
        assert box == {"id_num": 2, "port": 3}
        recasts: dict[Any, Any] = {"PORT": int}
        box = ConfigBox({"port": "1", "late": "1"}, box_recast=recasts)
        recasts["Late"] = int
        box["LATE"] = "2"
        assert box == {"port": 1, "LATE": 2}


def test_lookup_while_another_thread_builds_the_index():
    """A deep copy has no index yet. A thread could find one that was still empty, and miss every key"""
    looking_up = False

    class Config(dict):
        """Looks a key up once the index is stored, as another thread can"""

        def __setitem__(self, name, value):
            nonlocal looking_up
            super().__setitem__(name, value)
            if name == "__ci_index" and not looking_up:
                looking_up = True
                assert cb["HOST"] == 1 and cb["port"] == 2

        def update(self, values=(), /, **kwargs):
            for name, value in dict(values, **kwargs).items():
                self[name] = value

    cb = copy.deepcopy(ConfigBox({"Host": 1, "Port": 2, 3: 4}))
    cb._box_config = Config(cb._box_config)
    assert cb["PORT"] == 2 and looking_up
    dict.pop(cb, "Host")  # the size changes, as it does for some Box internals
    assert "host" not in cb and cb["port"] == 2


def test_box_recast_with_other_keys():
    """The lower case form of its keys was only read again when their number changed"""
    recast: dict = {"port": int}
    assert ConfigBox(PORT="1", box_recast=recast) == {"PORT": 1}
    del recast["port"]
    recast["host"] = str.upper
    assert ConfigBox(PORT="1", HOST="a", box_recast=recast) == {"PORT": "1", "HOST": "A"}


@pytest.mark.parametrize("box_class", [None, Box, DDBox])
def test_config_box_never_holds_two_spellings(box_class):
    config = ConfigBox(default_box=True, box_class=box_class)
    one, two, three = config.Section, config.SECTION, config.Other
    one.a = 1
    two.b = 2
    config["OTHER"] = {"c": 3}
    three.d = 4
    assert config == {"Section": {"a": 1}, "OTHER": {"c": 3}}


def test_config_box_path_through_an_enum_key():
    class Section(str, enum.Enum):
        SERVER = "Server"

    config = ConfigBox({Section.SERVER: {"Port": 80}}, box_dots=True, default_box=True)
    assert config["server.port"] == config.get("SERVER.PORT") == 80
    assert "server.port" in config
    config["server.port"] = 81
    assert config.to_dict() == {"Server": {"port": 81}}
