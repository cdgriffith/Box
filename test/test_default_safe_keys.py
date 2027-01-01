import pytest

from box import Box, ConfigBox, StrictBox
from box.exceptions import BoxError, BoxWarning


class TestDefaultSafeKeys:
    def test_dotted_default_write_registers_safe_key(self):
        bx = Box(box_dots=True, default_box=True)
        bx["my-sec.val"] = 42

        assert bx.my_sec.val == 42
        assert bx.my_sec is bx["my-sec"]
        del bx.my_sec
        assert bx.to_dict() == {}

    def test_dotted_default_list_write_registers_safe_key(self):
        bx = Box(box_dots=True, default_box=True)
        bx["my-list[0].val"] = 42

        assert bx.my_list is bx["my-list"]
        assert bx.my_list.to_list() == [{"val": 42}]

    def test_camel_killer_keep_keys_dotted_write_alias(self):
        bx = Box(camel_killer_box=True, camel_killer_box_keep_keys=True, box_dots=True, default_box=True)
        bx["someKey.innerKey"] = 1

        assert bx.to_dict() == {"someKey": {"innerKey": 1}}
        assert bx.some_key.inner_key == 1

    def test_create_on_get_registers_safe_key_without_duplicate(self):
        bx = Box(default_box=True, default_box_create_on_get=True)
        bx["my-key"]["nested"] = 1

        assert bx.my_key is bx["my-key"]
        assert bx.to_dict() == {"my-key": {"nested": 1}}

    def test_create_on_get_dotted_dict_and_list_register_safe_keys(self):
        bx = Box(default_box=True, default_box_create_on_get=True, box_dots=True)
        assert bx["my-sec.val"] == {}
        assert bx.my_sec is bx["my-sec"]
        assert bx.to_dict() == {"my-sec": {"val": {}}}

        bx_list = Box(default_box=True, default_box_create_on_get=True, box_dots=True)
        assert bx_list["my-list[0].val"] == {}
        assert bx_list.my_list is bx_list["my-list"]
        assert bx_list.to_dict() == {"my-list": [{"val": {}}]}

    def test_config_box_and_strict_box_safe_keys(self):
        cb = ConfigBox(box_dots=True, default_box=True)
        cb["my-sec.val"] = 42
        assert cb.my_sec.val == 42

        cb_keep = ConfigBox(
            default_box=True,
            default_box_create_on_get=True,
            camel_killer_box=True,
            camel_killer_box_keep_keys=True,
        )
        cb_keep["MyKey"]["a"] = 1
        assert cb_keep.my_key is cb_keep["MyKey"]
        assert cb_keep.to_dict() == {"MyKey": {"a": 1}}

        sb = StrictBox(default_box=True, box_dots=True)
        sb["my-sec.val"] = 42
        sb.my_sec = {"val": 99}
        assert sb.to_dict() == {"my-sec": {"val": 99}}

    def test_conversion_box_disabled_does_not_populate_safe_keys(self):
        bx = Box(box_dots=True, default_box=True, conversion_box=False)
        bx["my-sec.val"] = 42
        assert bx._box_config["__safe_keys"] == {}

        bx_get = Box(default_box=True, default_box_create_on_get=True, conversion_box=False)
        assert bx_get["my-key"] == {}
        assert bx_get._box_config["__safe_keys"] == {}

    def test_box_duplicates_error_prevents_mutation(self):
        bx_set = Box({"my sec": 1}, box_dots=True, default_box=True, box_duplicates="error")
        with pytest.raises(BoxError, match="Duplicate conversion attributes exist"):
            bx_set["my-sec.val"] = 42
        assert bx_set.to_dict() == {"my sec": 1}
        assert bx_set.my_sec == 1

        bx_get = Box({"my sec": 1}, default_box=True, default_box_create_on_get=True, box_duplicates="error")
        with pytest.raises(BoxError, match="Duplicate conversion attributes exist"):
            _ = bx_get["my-sec"]
        assert bx_get.to_dict() == {"my sec": 1}
        assert bx_get.my_sec == 1

        bx_dot_get = Box(
            {"my sec": 1}, box_dots=True, default_box=True, default_box_create_on_get=True, box_duplicates="error"
        )
        with pytest.raises(BoxError, match="Duplicate conversion attributes exist"):
            _ = bx_dot_get["my-sec.val"]
        assert bx_dot_get.to_dict() == {"my sec": 1}
        assert bx_dot_get.my_sec == 1

    def test_box_duplicates_warn_on_default_creation(self):
        bx = Box({"my sec": 1}, box_dots=True, default_box=True, box_duplicates="warn")
        with pytest.warns(BoxWarning, match="Duplicate conversion attributes exist"):
            bx["my-sec.val"] = 42
        assert bx.to_dict() == {"my sec": 1, "my-sec": {"val": 42}}
