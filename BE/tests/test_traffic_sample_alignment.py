import pytest
from fastapi import HTTPException

from app.services.traffic_sample_alignment import align

CONFIG = {"input_steps": 1, "window": 30, "horizons": [30, 60]}
BINS = {"s": set(range(0, 360, 30))}


def samples(width, times, target=0):
    return {"resolution": width, "sessions": [{"id": "s", "samples": [
        {"start": t - width, "origin": t, "lags": [width], "targets": {"30": target, "60": None}}
        for t in times
    ]}]}


def test_aligns_by_keys_not_position_and_keeps_zero_targets():
    result = align(CONFIG, [samples(30, [180, 120]), samples(60, [120, 150]), samples(120, [120, 180])], BINS)
    first, second = result["horizons"]
    assert first["keys"] == [{"session_id": "s", "origin": 120}]
    assert [group["samples"][0]["lags"] for group in first["configurations"]] == [[30], [60], [120]]
    assert first["configurations"][0]["retention"] == 50
    assert first["configurations"][2]["samples"][0]["target"] == 0
    assert second["keys"] == []
    assert second["configurations"][0]["retention"] is None


@pytest.mark.parametrize("source, message", [
    ([samples(30, [120]), samples(60, [120], 1), samples(120, [120])], "Target khác nhau"),
    ([samples(30, [120, 120]), samples(60, [120]), samples(120, [120])], "trùng lặp"),
    ([samples(30, [90]), samples(60, [90]), samples(120, [90])], "vượt vùng"),
])
def test_rejects_invalid_saved_data(source, message):
    with pytest.raises(HTTPException, match=message):
        align(CONFIG, source, BINS)
