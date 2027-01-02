from datetime import UTC, datetime

from app.schemas.eda_features import TrafficExpandingSplitRequest
from app.services.recording_time_service import (
    saved_traffic_recording_start,
    traffic_recording_start,
)
from app.services.traffic_expanding_split import schedule


def test_tumdot_uses_three_local_survey_days():
    recordings = [traffic_recording_start(
        "continuous_timelines", f"Intersection_1_pool-d{day}_15_54_47_16_1.csv", None,
    ) for day in (1, 2, 3)]
    days = [value.date().isoformat() for value in recordings]
    assert days == ["2023-07-04", "2023-07-05", "2023-07-06"]
    assert schedule(days, TrafficExpandingSplitRequest()) == [
        {"name": "Fold 1", "train": days[:1], "validation": days[1:2]},
        {"name": "Final", "train": days[:2], "test": days[2:]},
    ]


def test_yingtian_uses_local_date_when_utc_is_previous_day():
    origin = traffic_recording_start(
        "swiftraj_yingtian", "Yingtian_20220707_Y1Y2_F1_A.csv", datetime(2022, 7, 6, 23, tzinfo=UTC),
    )
    restored = saved_traffic_recording_start({
        "recording_start": origin.isoformat(), "recording_profile": "swiftraj_yingtian",
    })
    assert restored.isoformat() == "2022-07-07T07:00:00+08:00"
