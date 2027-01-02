from collections.abc import Iterable
from os import PathLike as PathLike
from typing import Any, Self, SupportsIndex

import box
from box.converters import (
    BOX_PARAMETERS as BOX_PARAMETERS,
)
from box.converters import (
    msgpack_available as msgpack_available,
)
from box.converters import (
    toml_read_library as toml_read_library,
)
from box.converters import (
    toml_write_library as toml_write_library,
)
from box.converters import (
    yaml_available as yaml_available,
)

class BoxList(list):
    def __new__(cls, *args: Any, **kwargs: Any): ...
    box_options: Any
    box_org_ref: Any
    def __init__(self, iterable: Iterable | None = ..., box_class: type[box.Box] = ..., **box_options: Any) -> None: ...
    def __getitem__(self, item: Any): ...
    def __delitem__(self, key: Any): ...
    def __setitem__(self, key: Any, value: Any): ...
    def __add__(self, other: list[Any]) -> Self: ...
    def __mul__(self, count: SupportsIndex) -> Self: ...
    def __rmul__(self, count: SupportsIndex) -> Self: ...
    def append(self, p_object: Any) -> None: ...
    def extend(self, iterable: Any) -> None: ...
    def insert(self, index: Any, p_object: Any) -> None: ...
    def copy(self) -> Self: ...
    def __copy__(self) -> Self: ...
    def __deepcopy__(self, memo: Any | None = ...) -> Self: ...
    def __hash__(self) -> int: ...  # type: ignore[override]
    def get_comment(self, key: Any = ...) -> dict[str, str] | None: ...
    def set_comment(self, key: Any, text: str | None, position: str | None = ...) -> None: ...
    def del_comment(self, key: Any = ...) -> None: ...
    def to_list(self) -> list: ...
    def _dotted_helper(self) -> list[str]: ...
    def to_json(
        self,
        filename: str | PathLike | None = ...,
        encoding: str = ...,
        errors: str = ...,
        multiline: bool = ...,
        **json_kwargs: Any,
    ) -> Any: ...
    @classmethod
    def from_json(
        cls,
        /,
        json_string: str | bytes | bytearray | None = ...,
        filename: str | PathLike | None = ...,
        encoding: str = ...,
        errors: str = ...,
        multiline: bool = ...,
        **kwargs: Any,
    ) -> Any: ...
    def to_yaml(
        self,
        filename: str | PathLike | None = ...,
        default_flow_style: bool | None = ...,
        encoding: str = ...,
        errors: str = ...,
        width: int = ...,
        **yaml_kwargs: Any,
    ) -> Any: ...
    @classmethod
    def from_yaml(
        cls,
        yaml_string: str | bytes | None = ...,
        filename: str | PathLike | None = ...,
        encoding: str = ...,
        errors: str = ...,
        **kwargs: Any,
    ) -> Any: ...
    def to_toml(
        self, filename: str | PathLike | None = ..., key_name: str = ..., encoding: str = ..., errors: str = ...
    ) -> Any: ...
    @classmethod
    def from_toml(
        cls,
        toml_string: str | None = ...,
        filename: str | PathLike | None = ...,
        key_name: str = ...,
        encoding: str = ...,
        errors: str = ...,
        **kwargs: Any,
    ) -> Any: ...
    def to_msgpack(self, filename: str | PathLike | None = ..., **kwargs: Any) -> Any: ...
    @classmethod
    def from_msgpack(
        cls, msgpack_bytes: bytes | None = ..., filename: str | PathLike | None = ..., **kwargs: Any
    ) -> Any: ...
    def to_toon(
        self, filename: str | PathLike | None = ..., encoding: str = ..., errors: str = ..., **kwargs: Any
    ) -> Any: ...
    @classmethod
    def from_toon(
        cls,
        toon_string: str | None = ...,
        filename: str | PathLike | None = ...,
        encoding: str = ...,
        errors: str = ...,
        **kwargs: Any,
    ) -> Any: ...
    def to_csv(
        self, filename: str | PathLike | None = ..., encoding: str = ..., errors: str = ..., **kwargs: Any
    ) -> Any: ...
    @classmethod
    def from_csv(
        cls,
        csv_string: str | None = ...,
        filename: str | PathLike | None = ...,
        encoding: str = ...,
        errors: str = ...,
        **kwargs: Any,
    ) -> Any: ...
