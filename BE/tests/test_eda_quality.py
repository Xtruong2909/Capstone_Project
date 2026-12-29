from pathlib import Path
from uuid import uuid4

import pytest

from app.schemas.eda import EdaJob
from app.services.eda_quality_service import _upgrade_binary_flags, aggregate
from app.services.eda_quality_statistics import inspect_file


def analyze(folder: Path, name: str, contents: str) -> dict:
    (folder / name).write_text(contents, encoding="utf-8")
    return inspect_file(name, folder, folder / f"{name}.db", "tumdot", [], {}, 1.5, lambda _: None)


@pytest.mark.parametrize(("filename", "step"), [
    ("Yingtian_20220707_Y1Y2_F1_A.csv", .1),
    ("Yingtian_20220707_Y1Y2_F1_B.csv", 1 / 6),
])
def test_swiftraj_quality_uses_native_vehicle_and_frame_columns(tmp_path: Path, filename: str, step: float) -> None:
    path = tmp_path / "storage-key.csv"
    path.write_text("vehicle_id,frame_index,lane_id,is_imputed\n"
                    "1,0,20,0\n2,0,21,0\n2,1,21,1\n1,2,22,0\n2,2,22,0\n1,4,22,0\n",
                    encoding="utf-8")
    result = inspect_file(path.name, tmp_path, tmp_path / "quality.db", "swiftraj_yingtian",
                          [], {"vehicle_id": "track_id"}, 1.5, lambda _: None, filename=filename)
    assert result["missing_rows"] == 0
    assert result["time"]["step"] == pytest.approx(step)
    assert result["time"]["session"]["count"] == 1
    assert result["time"]["tracks"]["count"] == 2
    assert result["time"]["tracks"]["affected_tracks"] == 1
    assert result["time"]["tracks"]["examples"][0]["track"] == "1"
    assert result["time"]["tracks"]["largest_seconds"] == pytest.approx(2 * step)


def test_quality_cells_flags_and_duplicates(tmp_path: Path) -> None:
    result = analyze(tmp_path, "part.csv",
        "timestamp,category,track_id,velocity_x,interpolated\n"
        "-0.08,1,7,-2,0\n0,1,7,0,1\n0,1,7,0,1\n"
        "0.08,2,8,inf,NaN\n0.24,2,,not-a-number,?\n")
    assert result["rows"] == 5
    assert result["duplicates"] == 1
    assert result["missing_rows"] == 2
    counts = {col["name"]: (col["valid"], col["missing"], col["invalid"]) for col in result["columns"]}
    assert counts["timestamp"] == (5, 0, 0)
    assert counts["velocity_x"] == (3, 0, 2)
    assert counts["interpolated"] == (3, 1, 1)
    assert result["issues"]["infinite"] == 1
    assert result["issues"]["missing_id"] == 1
    flags = result["interpolation"]
    assert (flags["valid"], flags["count"], flags["unknown"], flags["tracks"]) == (3, 2, 0, 1)
    assert {item["value"]: item["count"] for item in flags["values"]} == {"0": 1, "1": 2, "?": 1, "NaN": 1}
    assert result["time"]["step"] == pytest.approx(.08)
    assert result["time"]["session"]["count"] == 1


def test_track_gaps_and_snapshot_boundaries(tmp_path: Path) -> None:
    header = "timestamp,category,track_id,interpolated\n"
    first = analyze(tmp_path, "part_1.csv", header + "".join(
        f"{i * .08:.2f},1,1,0\n" for i in [*range(11), 13]
    ))
    second = analyze(tmp_path, "part_2.csv", header + "10,1,1,1\n10.08,1,1,1\n")
    assert first["time"]["tracks"]["count"] == 1
    assert first["time"]["tracks"]["estimated_missing"] == 2
    assert first["time"]["tracks"]["examples"][0]["track"] == "1"
    assert second["time"]["tracks"]["count"] == 0
    combined = aggregate([first, second], 1.5)
    assert combined["rows"] == 14
    assert combined["interpolation"]["tracks"] is None
    assert sum(file["time"]["session"]["count"] for file in combined["files"]) == 1


def test_malformed_row_and_missing_timestamp(tmp_path: Path) -> None:
    result = analyze(tmp_path, "broken.csv",
        "timestamp,category,track_id,interpolated\n0,1,1,0\n,2,2\nbad,2,3,0\n")
    assert result["issues"]["malformed"] == 1
    assert result["issues"]["missing_time"] == 1
    assert result["issues"]["invalid_time"] == 1


def test_explicit_empty_cells_are_not_dropped(tmp_path: Path) -> None:
    result = analyze(tmp_path, "empty-cells.csv",
        "timestamp,category,track_id,interpolated\n0,1,1,0\n,,,\n")
    assert result["rows"] == 2 and result["missing_rows"] == 1
    assert sum(item["missing"] for item in result["columns"]) == 4


def test_documented_binary_interpolation_codes(tmp_path: Path) -> None:
    result = analyze(tmp_path, "flags.csv", "timestamp,category,track_id,interpolated\n"
        "0,1,1,0\n0.08,1,1,1\n0.16,1,1,0.0\n0.24,1,1,1.0\n"
        "0.32,1,1,NULL\n0.40,1,1,2\n0.48,1,1,true\n0.56,1,1,1.0000000000000000001\n")
    assert result["issues"] == {"unsupported_interpolation_code": 2}
    flags = result["interpolation"]
    assert (flags["valid"], flags["count"], flags["unknown"], flags["missing"], flags["invalid"]) == (4, 2, 1, 1, 2)
    column = next(col for col in result["columns"] if col["name"] == "interpolated")
    assert column == {"name": "interpolated", "valid": 4, "missing": 1, "invalid": 2, "unknown": 1}
    assert {item["value"]: item["count"] for item in flags["values"]} == {
        value: 1 for value in ("0", "1", "0.0", "1.0", "NULL", "2", "true", "1.0000000000000000001")
    }


def test_cached_code_two_moves_only_to_unknown(tmp_path: Path) -> None:
    item = analyze(tmp_path, "source.csv", "timestamp,category,track_id,interpolated\n0,1,1,0\n1,1,1,1\n2,1,1,2\n")
    column = next(col for col in item["columns"] if col["name"] == "interpolated")
    column.update(invalid=1, unknown=0)
    item["issues"]["unsupported_interpolation_code"] = 1
    job = EdaJob(id="old", dataset_id=uuid4(), file_id=uuid4(), version="same", source_identity="same",
                 scope="dataset", session_ids=[], status="COMPLETED", total_sessions=1,
                 result={"files": [item], "multiplier": 1.5})
    upgraded = _upgrade_binary_flags(job, "new")
    assert upgraded is not None and upgraded.id == "new"
    assert upgraded.result["rows"] == 3
    assert upgraded.result["interpolation"]["unknown"] == 1
    assert upgraded.result["interpolation"]["invalid"] == 0
