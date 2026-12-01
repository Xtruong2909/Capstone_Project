"""Differential geometry and audit boundaries on supplied file trajectories."""

from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.traffic_flow_preview import CountingLine, FlowAuditRequest, GeoPoint
from app.services import traffic_flow_audit_service as audit
from app.services import traffic_flow_preview_service as preview

LAT, LNG = 38., 23.7
LINE = CountingLine(a=GeoPoint(lat=LAT, lng=LNG-.0001), b=GeoPoint(lat=LAT, lng=LNG+.0001))


def test_reference_matches_random_trajectories_with_gaps_and_return_crossings() -> None:
    rng = np.random.default_rng(42)
    data = pd.DataFrame({"track_id": np.repeat(np.arange(20), 150),
        "time": np.tile(np.arange(150)*.1, 20),
        "lat": LAT+rng.normal(0, .000025, 3000),
        "lon": LNG+rng.normal(0, .0001, 3000)})
    data.loc[(data.track_id == 3) & (data.time > 5), "time"] += 3
    production, _ = preview.crossing_events(data, LINE)
    expected = audit.reference_crossings(data, LINE)
    actual = sorted([(str(row.track_id), float(row.time), row.direction)
        for row in production.itertuples()], key=lambda item: (item[1], item[0]))
    assert len(expected) == len(actual) > 50
    for left, right in zip(expected, actual, strict=True):
        assert left[0] == right[0]
        assert left[1] == pytest.approx(right[1], abs=1e-8)
        assert left[2] == right[2]


@pytest.mark.parametrize("points, expected", [
    ([(0, -.00001, 0), (1, .00001, 0), (2, -.00001, 0), (3, .00001, 0)], 3),
    ([(0, -.000001, 0), (1, .000001, 0)], 0),
    ([(0, -.00001, .001), (1, .00001, .001)], 0),
    ([(0, -.00001, 0), (3, .00001, 0)], 0),
    ([(0, -.00001, 0), (.5, 0, 0), (1, .00001, 0)], 1),
])
def test_reference_adversarial_examples(points: list[tuple[float, float, float]], expected: int) -> None:
    data = pd.DataFrame([(1, stamp, LAT+lat, LNG+lng) for stamp, lat, lng in points],
        columns=["track_id", "time", "lat", "lon"])
    assert len(audit.reference_crossings(data, LINE)) == expected


def test_audit_contract_requires_aware_minute_boundary() -> None:
    with pytest.raises(ValidationError):
        FlowAuditRequest(session_id=uuid4(), line=LINE, minute="2018-10-24T08:30:00")
    with pytest.raises(ValidationError):
        FlowAuditRequest(session_id=uuid4(), line=LINE, minute="2018-10-24T08:30:10+03:00")


def test_audit_includes_uncounted_tracks_and_every_repeated_event(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    session_id = uuid4()
    file = tmp_path / "source.parquet"
    file.write_bytes(b"metadata fixture")
    source = preview.SessionSource(session_id, "local", "20181024_d1_0830_0900.csv", str(file), 0, 120)
    # Track 1 crosses three times; track 2 never crosses but must be reviewable.
    records = [(1, stamp, LAT+(-.00001 if stamp % 2 == 0 else .00001), LNG) for stamp in range(4)]
    records += [(2, stamp, LAT+.00005, LNG) for stamp in range(60)]
    data = pd.DataFrame(records, columns=["track_id", "time", "lat", "lon"])
    for module in [audit, preview]:
        monkeypatch.setattr(module, "_source", lambda db, sid: ([source], source))
        monkeypatch.setattr(module, "_data", lambda src: (data, 0))
    monkeypatch.setattr(audit, "resolve_stored_file_path", lambda path: file)
    payload = FlowAuditRequest(session_id=session_id, line=LINE, minute="2018-10-24T08:30:00+03:00")
    result = audit.get_flow_audit(None, payload)
    assert result.reference_matches
    assert result.reference_a_to_b == 2
    assert result.reference_b_to_a == 1
    assert len(result.events) == 3
    assert {item.track_id for item in result.trajectories} == {"1", "2"}
    assert len(result.source_revision) == 64


def test_audit_rejects_minute_from_another_session(monkeypatch: pytest.MonkeyPatch) -> None:
    session_id = uuid4()
    source = preview.SessionSource(session_id, "local", "20181024_d1_0830_0900.csv", "unused", 0, 2)
    data = pd.DataFrame([(1, 0, LAT-.00001, LNG), (1, 1, LAT+.00001, LNG)], columns=["track_id", "time", "lat", "lon"])
    for module in [audit, preview]:
        monkeypatch.setattr(module, "_source", lambda db, sid: ([source], source))
        monkeypatch.setattr(module, "_data", lambda src: (data, 0))
    with pytest.raises(HTTPException) as exc:
        audit.get_flow_audit(None, FlowAuditRequest(session_id=session_id, line=LINE, minute="2018-10-25T08:30:00+03:00"))
    assert exc.value.status_code == 404
