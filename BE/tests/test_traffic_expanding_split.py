import pytest
from fastapi import HTTPException

from app.schemas.eda_features import TrafficExpandingSplitRequest
from app.services.traffic_expanding_split import schedule

DAYS = ["2018-10-24", "2018-10-29", "2018-10-30", "2018-11-01"]


def test_default_expands_training_without_using_test_in_validation():
    assert schedule(DAYS, TrafficExpandingSplitRequest()) == [
        {"name": "Fold 1", "train": DAYS[:1], "validation": DAYS[1:2]},
        {"name": "Fold 2", "train": DAYS[:2], "validation": DAYS[2:3]},
        {"name": "Final", "train": DAYS[:3], "test": DAYS[3:]},
    ]


def test_validation_and_expansion_lengths_are_configurable():
    days = [str(day) for day in range(9)]
    result = schedule(days, TrafficExpandingSplitRequest(validation_days=2, test_days=2, expansion_step=2))
    assert [len(row["train"]) for row in result] == [1, 3, 5, 7]
    assert result[-2]["validation"] == ["5", "6"]
    assert result[-1]["test"] == ["7", "8"]


def test_rejects_insufficient_days():
    with pytest.raises(HTTPException, match="Không đủ ngày"):
        schedule(DAYS, TrafficExpandingSplitRequest(initial_train_days=3))
