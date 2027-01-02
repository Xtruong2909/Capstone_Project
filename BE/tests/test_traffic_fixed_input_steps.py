import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.eda import EdaJob
from app.schemas.eda_features import FixedInputStepsRequest
from app.services import traffic_fixed_input_steps as features
from app.services.traffic_temporal_aggregation import prepared_path


def window(end: int, width: int, value: float) -> dict:
    return {"start": end - width, "end": end, "flow": value}


@pytest.mark.parametrize("steps", [0, -1, 1.5, "6", True])
def test_only_positive_integer_input_steps(steps: object) -> None:
    with pytest.raises(ValidationError):
        FixedInputStepsRequest.model_validate({"input_steps": steps})


def test_resolution_spacing_missing_windows_and_zero() -> None:
    windows = [window(60, 60, 0), window(90, 60, 99),
               window(120, 60, 12), window(180, 60, 18), window(300, 60, 30)]
    rows, longest = features.session_features(windows, 60, 2)
    assert rows == [
        {"origin": 120, "start": 0, "lags": [12, 0]},
        {"origin": 180, "start": 60, "lags": [18, 12]},
    ]
    assert longest == 3
    audited, _ = features.session_features(windows, 60, 2, [(119.8, 120.1)])
    assert audited == [rows[1]]


def test_saved_sets_and_common_origins_do_not_mix_sessions(tmp_path: Path) -> None:
    ids = [str(uuid4()), str(uuid4())]
    job = EdaJob(id="c" * 64, dataset_id=uuid4(), file_id=uuid4(), version="v", source_identity="test",
                 scope="sessions", session_ids=ids, total_sessions=2, status="COMPLETED",
                 result={"config": {"direction": "both"}})
    with pytest.raises(HTTPException) as missing:
        features.build(job, tmp_path, 2, "run")
    assert missing.value.status_code == 409
    with closing(sqlite3.connect(tmp_path / f"{job.id}.sqlite")) as db:
        db.execute("CREATE TABLE crossing_events(session TEXT,crossing REAL,confirmed REAL,direction TEXT)")
    features.flows._write_json(prepared_path(tmp_path, job), {
        "source_job_id": job.id, "stride": 30,
        "summary": [{"resolution": width} for width in features.RESOLUTIONS],
        "sessions": [
            {"id": sid, "filename": f"s{index}.csv", "windows": {
                str(width): [window(end, width, end / width) for end in range(width, 361, 30)]
                for width in features.RESOLUTIONS
            }} for index, sid in enumerate(ids)
        ],
    })
    preview = features.build(job, tmp_path, 2, "validate")
    assert [row["sample_count"] for row in preview["configurations"]] == [22, 18, 10]
    assert "samples" not in preview["configurations"][0]["sessions"][0]
    result = features.build(job, tmp_path, 2, "run")
    assert result["common_count"] == 10
    assert {row["session_id"] for row in result["common_origins"]} == set(ids)
    assert min(row["origin"] for row in result["common_origins"]) == 240
    assert features.available(job, tmp_path)["saved_steps"] == []
    assert features.build(job, tmp_path, 2, "save")["saved"]
    features.build(job, tmp_path, 3, "save")
    assert features.available(job, tmp_path)["saved_steps"] == [2, 3]
    assert features.build(job, tmp_path, 2, "saved")["common_count"] == 10
    assert features.build(job, tmp_path, 3, "saved")["common_count"] == 2
