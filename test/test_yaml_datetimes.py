#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""to_yaml writes a datetime with a T, whichever YAML library is in use"""

from datetime import date, datetime, timedelta, timezone

import pytest

from box import Box, BoxList
from box.converters import _ruamel_to_builtin, pyyaml_available, ruamel_available
from test.common import MissingTime

WHEN = datetime(2024, 1, 2, 3, 4, 5)


class Moment(datetime):
    pass


@pytest.fixture(params=["ruamel", "pyyaml"])
def library(request, monkeypatch):
    if not (ruamel_available if request.param == "ruamel" else pyyaml_available):
        pytest.skip(f"{request.param} is not installed")
    monkeypatch.setattr("box.converters.ruamel_available", request.param == "ruamel")
    return request.param


@pytest.mark.parametrize("options", [{}, {"box_intact_types": (datetime,)}, {"frozen_box": True}])
@pytest.mark.parametrize(
    "value, text",
    [
        (WHEN, "2024-01-02T03:04:05"),
        (WHEN.replace(microsecond=120), "2024-01-02T03:04:05.000120"),
        (WHEN.replace(tzinfo=timezone.utc), "2024-01-02T03:04:05+00:00"),
        (WHEN.replace(tzinfo=timezone(timedelta(hours=-5, minutes=-30))), "2024-01-02T03:04:05-05:30"),
        (Moment(2024, 1, 2, 3, 4, 5), "2024-01-02T03:04:05"),
        (date(2024, 1, 2), "2024-01-02"),
    ],
)
def test_t_between_date_and_time(library, options, value, text):
    bx = Box({"a": value, "l": [value], value: 1}, **options)
    assert bx.to_yaml(default_flow_style=True, width=1000).count(text) >= 1
    assert f"a: {text}\n" in Box(a=value, **options).to_yaml()
    assert f"- {text}\n" in BoxList([value], **options).to_yaml()
    loaded = Box.from_yaml(bx.to_yaml())
    assert loaded.a == loaded.l[0] == value and loaded[value] == 1
    assert type(loaded.a) is (datetime if isinstance(value, datetime) else date)


def test_missing_times_are_null(library):
    missing = MissingTime(1, 1, 1)  # one object, so with an anchor
    rows = BoxList([{"when": WHEN}, {"when": missing}, {"when": missing}])
    assert BoxList.from_yaml(rows.to_yaml()) == [{"when": WHEN}, {"when": None}, {"when": None}]


def test_loaded_timestamps(library):
    text = "a: 2024-01-02T03:04:05Z\nb: 2024-01-02 03:04:05\n"
    assert Box.from_yaml(text).to_yaml() == "a: 2024-01-02T03:04:05+00:00\nb: 2024-01-02T03:04:05\n"


@pytest.mark.skipif(not ruamel_available, reason="ruamel.yaml is not installed")
@pytest.mark.parametrize("typ", ["rt", "safe"])
def test_ruamel_types(typ):
    from ruamel.yaml import YAML

    assert Box(a=WHEN, b=WHEN.date()).to_yaml(ruamel_typ=typ) == "a: 2024-01-02T03:04:05\nb: 2024-01-02\n"
    data = YAML().load("a: 2024-01-02 03:04:05\n")
    assert Box(data).to_yaml() == "a: 2024-01-02T03:04:05\n" and str(data["a"]) == "2024-01-02 03:04:05"


@pytest.mark.skipif(not ruamel_available, reason="ruamel.yaml is not installed")
@pytest.mark.parametrize(
    "zone, delta, expected",
    [
        ("Z", 0, WHEN.replace(tzinfo=timezone.utc)),
        (
            "-05:30",
            timedelta(hours=-5, minutes=-30),
            datetime(2024, 1, 1, 21, 34, 5, tzinfo=timezone(timedelta(hours=-5.5))),
        ),
        (None, 0, WHEN),
    ],
)
def test_time_zone_with_ruamel_before_0_18_6(zone, delta, expected):
    """These versions gave the time in UTC and the zone only in an internal attribute, so to_toml lost it"""
    from ruamel.yaml.timestamp import TimeStamp

    loaded = TimeStamp(2024, 1, 2, 3, 4, 5)
    loaded._yaml.update(t=True, tz=zone, delta=delta)
    plain = _ruamel_to_builtin(loaded)
    assert type(plain) is datetime and plain.isoformat() == expected.isoformat()


@pytest.mark.skipif(not pyyaml_available, reason="PyYAML is not installed")
def test_dumper_passed_by_the_user(monkeypatch):
    import yaml

    class OwnDumper(yaml.SafeDumper):
        pass

    monkeypatch.setattr("box.converters.ruamel_available", False)
    assert Box(a=WHEN).to_yaml(Dumper=OwnDumper) == "a: 2024-01-02T03:04:05\n"
    OwnDumper.add_representer(datetime, lambda dumper, data: dumper.represent_str("own"))
    assert Box(a=WHEN).to_yaml(Dumper=OwnDumper) == "a: own\n"
