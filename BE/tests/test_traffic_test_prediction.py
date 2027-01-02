from datetime import datetime
from zoneinfo import ZoneInfo

from app.services.traffic_test_prediction import (
    _ha_lookup,
    _ha_prediction,
    _offset,
    _persistence_prediction,
)


def test_ha_uses_exact_window_and_keeps_zero_without_fallback():
    config = {"window": 60, "line": {"a": [1, 2], "b": [3, 4]}, "direction": "both"}
    site = {"site": config["line"], "direction": "both", "count": 2}
    table = {"window": 60, "unit": "veh/min", "fallback": {**site, "mean": 7}, "rows": [
        {**site, "start": "08:32:00", "end": "08:33:00", "mean": 0},
    ]}
    by_clock, fallback = _ha_lookup(table, config)
    recording = datetime(2018, 11, 1, 8, 30, tzinfo=ZoneInfo("Europe/Athens"))
    start, end = _offset(0, 120, recording), _offset(0, 180, recording)
    assert _ha_prediction(by_clock, fallback, start, end) == (0, "history")
    assert _ha_prediction(by_clock, fallback, end, start) == (7, "fallback")
    assert _ha_prediction(by_clock, None, end, start) == (None, "missing_history")


def test_persistence_obeys_boundaries_confirmation_and_missingness():
    assert _persistence_prediction(120, {60, 90}, [59, 60, 119, 120], [59, 60, 119, 120]) == (2, "observed")
    assert _persistence_prediction(120, {60, 90}, [119], [120]) == (None, "missing_observation")
    assert _persistence_prediction(120, {60, 90}, [], []) == (0, "observed")
    assert _persistence_prediction(120, {60}, [], []) == (None, "missing_observation")
