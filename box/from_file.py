#!/usr/bin/env python
# -*- coding: utf-8 -*-
from __future__ import annotations

from collections.abc import Callable
from json import JSONDecodeError
from os import PathLike
from pathlib import Path

from box.box import Box
from box.box_list import BoxList
from box.converters import (
    _not_found,
    msgpack_available,
    ruamel_available,
    toml_decode_error,
    toml_read_library,
    toon_available,
    yaml_available,
)
from box.exceptions import BoxError, BoxNotDictError

# Each name below is False when its parser is missing. The handlers that catch them only run once the
# matching *_available check has passed, so they never see False.
#
# Only a BoxNotDictError means the document may be a list. Any other BoxError is a problem with the data, such as a
# duplicate key, and has to reach the caller. It can also be a ValueError, which is what parsers raise for a value
# they can't convert, such as the date 2024-13-45.
try:
    if ruamel_available:
        from ruamel.yaml import YAMLError
    else:  # pragma: no cover (depends on installed packages, an old ruamel.yaml may be installed but not used)
        from yaml import YAMLError
except ImportError:
    YAMLError = False

try:
    from msgpack import UnpackException
except ImportError:
    UnpackException = False

try:
    from toon_format import ToonDecodeError
except ImportError:
    ToonDecodeError = False


__all__ = ["box_from_file", "box_from_string"]


def _to_json(file, encoding, errors, **kwargs):
    try:
        return Box.from_json(filename=file, encoding=encoding, errors=errors, **kwargs)
    except JSONDecodeError as err:
        raise BoxError(f"File is not JSON as expected: {err}")
    except BoxNotDictError:
        return BoxList.from_json(filename=file, encoding=encoding, errors=errors, **kwargs)


def _to_csv(file, encoding, errors, **kwargs):
    return BoxList.from_csv(filename=file, encoding=encoding, errors=errors, **kwargs)


def _to_yaml(file, encoding, errors, **kwargs):
    if not yaml_available:
        raise BoxError(
            f'File "{file}" is yaml but no package is available to open it. Please install "ruamel.yaml" or "PyYAML"'
        )
    try:
        return Box.from_yaml(filename=file, encoding=encoding, errors=errors, **kwargs)
    except BoxNotDictError:
        return BoxList.from_yaml(filename=file, encoding=encoding, errors=errors, **kwargs)
    except (BoxError, UnicodeDecodeError):
        raise
    except (YAMLError, ValueError) as err:  # ty: ignore[invalid-exception-caught]
        raise BoxError(f"File is not YAML as expected: {err}")


def _to_toml(file, encoding, errors, **kwargs):
    if not toml_read_library:
        raise BoxError(f'File "{file}" is toml but no package is available to open it. Please install "tomli"')
    try:
        return Box.from_toml(filename=file, encoding=encoding, errors=errors, **kwargs)
    except toml_decode_error as err:
        raise BoxError(f"File is not TOML as expected: {err}")


def _to_msgpack(file, _, __, **kwargs):
    if not msgpack_available:
        raise BoxError(f'File "{file}" is msgpack but no package is available to open it. Please install "msgpack"')
    try:
        return Box.from_msgpack(filename=file, **kwargs)
    except BoxNotDictError:
        return BoxList.from_msgpack(filename=file, **kwargs)
    except BoxError:
        raise
    except (UnpackException, ValueError) as err:  # ty: ignore[invalid-exception-caught]
        raise BoxError(f"File is not msgpack as expected: {err}")


def _to_toon(file, encoding, errors, **kwargs):
    if not toon_available:
        raise BoxError(f'File "{file}" is toon but no package is available to open it. Please install "toon_format"')
    try:
        return Box.from_toon(filename=file, encoding=encoding, errors=errors, **kwargs)
    except BoxNotDictError:
        return BoxList.from_toon(filename=file, encoding=encoding, errors=errors, **kwargs)
    except BoxError:
        raise
    except (ToonDecodeError, ValueError) as err:  # ty: ignore[invalid-exception-caught]
        raise BoxError(f"File is not TOON as expected: {err}")


converters: dict[str, Callable] = {
    "json": _to_json,
    "jsn": _to_json,
    "yaml": _to_yaml,
    "yml": _to_yaml,
    "toml": _to_toml,
    "tml": _to_toml,
    "toon": _to_toon,
    "msgpack": _to_msgpack,
    "pack": _to_msgpack,
    "csv": _to_csv,
}


def box_from_file(
    file: str | PathLike,
    file_type: str | None = None,
    encoding: str = "utf-8",
    errors: str = "strict",
    **kwargs,
) -> Box | BoxList:
    """
    Loads the provided file and tries to parse it into a Box or BoxList object as appropriate.

    :param file: Location of file
    :param file_type: manually specify file type: csv, json, msgpack, toml, toon or yaml. Taken from the file
        extension if left out
    :param encoding: File encoding, not used for msgpack
    :param errors: How to handle encoding errors, not used for msgpack
    :param kwargs: parameters to pass to the `from_*` method of the file type, such as Box options
    :return: Box or BoxList
    """

    if not isinstance(file, Path):
        file = Path(file)
    if not file.exists():
        raise _not_found(file, f'file "{file}" does not exist')
    file_type = (file_type or file.suffix).lower().lstrip(".")
    if file_type in converters:
        return converters[file_type](file, encoding, errors, **kwargs)
    raise BoxError(f'"{file_type}" is an unknown type. Please use either csv, toon, toml, msgpack, yaml or json')


def box_from_string(content: str, string_type: str = "json", **kwargs) -> Box | BoxList:
    """
    Parse the provided string into a Box or BoxList object as appropriate.

    :param content: String to parse
    :param string_type: type of the string: csv, json, toml, toon or yaml, or another name that `box_from_file` knows
        for these. Not msgpack, as that isn't text
    :param kwargs: parameters to pass to the `from_*` method of the type, such as Box options
    :return: Box or BoxList
    """

    if "filename" in kwargs:
        raise TypeError("box_from_string() got an unexpected keyword argument 'filename'")
    converter = converters.get(str(string_type).lower().lstrip("."))
    if converter is _to_json:
        try:
            return Box.from_json(json_string=content, **kwargs)
        except JSONDecodeError as err:
            raise BoxError(f"File is not JSON as expected: {err}")
        except BoxNotDictError:
            return BoxList.from_json(json_string=content, **kwargs)
    elif converter is _to_toml:
        try:
            return Box.from_toml(toml_string=content, **kwargs)
        except toml_decode_error as err:
            raise BoxError(f"File is not TOML as expected: {err}")
        # A TOML document is always a table, so unlike the other formats it is never a BoxList
    elif converter is _to_yaml:
        if not yaml_available:
            raise BoxError('yaml is unavailable on this system, please install the "ruamel.yaml" or "PyYAML" package')
        try:
            return Box.from_yaml(yaml_string=content, **kwargs)
        except BoxNotDictError:
            return BoxList.from_yaml(yaml_string=content, **kwargs)
        except BoxError:
            raise
        except (YAMLError, ValueError) as err:  # ty: ignore[invalid-exception-caught]
            raise BoxError(f"File is not YAML as expected: {err}")
    elif converter is _to_toon:
        if not toon_available:
            raise BoxError('toon is unavailable on this system, please install the "toon_format" package')
        try:
            return Box.from_toon(toon_string=content, **kwargs)
        except BoxNotDictError:
            return BoxList.from_toon(toon_string=content, **kwargs)
        except BoxError:
            raise
        except (ToonDecodeError, ValueError) as err:  # ty: ignore[invalid-exception-caught]
            raise BoxError(f"String is not TOON as expected: {err}")
    elif converter is _to_csv:
        # from_csv raises for an empty string, an empty file has no rows
        return BoxList.from_csv(csv_string="\n" if content == "" else content, **kwargs)
    else:
        raise BoxError(f"Unsupported string_type of {string_type}. Please use either csv, toon, toml, yaml or json")
