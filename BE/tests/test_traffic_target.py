from app.services.traffic_target import _merge, target_values


def test_horizon_counts_only_its_half_open_target_window():
    result = target_values(0, 180, 60, {120, 150}, [0, 119.9, 120, 179.99, 180])
    assert result == {"volume": 2, "flow": 2}


def test_observed_zero_is_not_interchangeable_with_missing_coverage():
    assert target_values(0, 45, 30, {0, 30}, []) == {"volume": 0, "flow": 0}
    assert target_values(0, 45, 30, {30}, []) == {"volume": None, "flow": None}
    assert target_values(0, 90, 90, {0, 60}, [1])["flow"] is None


def test_join_keeps_partial_horizons_and_intersects_by_session():
    features = {"configurations": [
        {"resolution": width, "sessions": [
            {"id": "s", "samples": [{"origin": 0, "lags": [2]}]},
            {"id": str(width), "samples": [{"origin": 0, "lags": [1]}]},
        ]} for width in [30, 60, 120]
    ]}
    targets = {"sessions": {sid: [{"origin": 0, "values": {"60": {"flow": 0}, "180": {"flow": None}}}]
                            for sid in ["s", "30", "60", "120"]}}
    result = _merge(features, targets, [60, 180])
    assert result["common"] == {60: [{"session_id": "s", "origin": 0}], 180: []}
    assert result["configurations"][0]["valid"] == {60: 2, 180: 0}
