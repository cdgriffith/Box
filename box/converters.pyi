import tomllib
from io import StringIO
from os import PathLike
from typing import Any

from box.exceptions import BoxFileNotFoundError

yaml_available: bool
ruamel_available: bool
pyyaml_available: bool
msgpack_available: bool
toon_available: bool
BOX_PARAMETERS: Any
_BoxEmitter: Any
_PLAIN_TYPES: frozenset[type]
MAX_ALIAS_ITEMS: int
toml_read_library: Any | None
toml_write_library: Any | None
toml_decode_error: type[tomllib.TOMLDecodeError]

def _pop_box_args(kwargs: dict[str, Any]) -> dict[str, Any]: ...
def _not_found(filename: str | PathLike, message: str) -> BoxFileNotFoundError: ...
def _exists(filename: str | PathLike, create: bool = ...) -> Any: ...
def _encode_text(text: str, encoding: str, errors: str, newline: str | None = ...) -> bytes: ...
def _write_file(filename: str | PathLike, data: bytes) -> None: ...
def _ruamel_to_builtin(obj: Any, _parents: dict | None = ..., _merged: dict | None = ...) -> Any: ...
def _frozen_value(value: Any, intact_types: tuple[type, ...] | None = ...) -> Any: ...
def _read_yaml(filename: str | PathLike, encoding: str, errors: str) -> StringIO: ...
def _load_yaml(*args: Any, **kwargs: Any) -> Any: ...
def _from_yaml_with_comments(
    yaml_string: str | bytes | None = ...,
    filename: str | PathLike | None = ...,
    encoding: str = ...,
    errors: str = ...,
    **kwargs: Any,
) -> tuple[Any, dict | None]: ...
def _to_json(obj, filename: str | PathLike | None = ..., encoding: str = ..., errors: str = ..., **json_kwargs): ...
def _from_json(
    json_string: str | bytes | bytearray | None = ...,
    filename: str | PathLike | None = ...,
    encoding: str = ...,
    errors: str = ...,
    multiline: bool = ...,
    **kwargs,
): ...
def _to_yaml(
    obj,
    filename: str | PathLike | None = ...,
    default_flow_style: bool | None = ...,
    encoding: str = ...,
    errors: str = ...,
    ruamel_typ: str = ...,
    ruamel_attrs: dict | None = ...,
    width: int = ...,
    sort_keys: bool = ...,
    **yaml_kwargs,
): ...
def _from_yaml(
    yaml_string: str | bytes | None = ...,
    filename: str | PathLike | None = ...,
    encoding: str = ...,
    errors: str = ...,
    ruamel_typ: str = ...,
    ruamel_attrs: dict | None = ...,
    **kwargs,
): ...
def _to_toml(obj, filename: str | PathLike | None = ..., encoding: str = ..., errors: str = ...): ...
def _from_toml(
    toml_string: str | None = ...,
    filename: str | PathLike | None = ...,
    encoding: str = ...,
    errors: str = ...,
    **kwargs,
): ...
def _to_msgpack(obj, filename: str | PathLike | None = ..., **kwargs): ...
def _from_msgpack(msgpack_bytes: bytes | None = ..., filename: str | PathLike | None = ..., **kwargs): ...
def _to_toon(obj, filename: str | PathLike | None = ..., encoding: str = ..., errors: str = ..., **kwargs): ...
def _from_toon(
    toon_string: str | None = ...,
    filename: str | PathLike | None = ...,
    encoding: str = ...,
    errors: str = ...,
    **kwargs,
): ...
def _to_csv(box_list, filename: str | PathLike | None = ..., encoding: str = ..., errors: str = ..., **kwargs): ...
def _from_csv(
    csv_string: str | None = ...,
    filename: str | PathLike | None = ...,
    encoding: str = ...,
    errors: str = ...,
    **kwargs,
): ...
