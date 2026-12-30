"""Check archive cadence, duplicates, coverage, missing cells and sensor codes."""

import argparse
import csv
import json
import math
from collections import Counter
from datetime import date, datetime, timedelta

from convert_to_csv import COLUMNS, MAYFLY_OUTPUT, OUTPUT
from download_mndot import BINS, BIN_SECONDS, MAYFLY_SELECTION, ROOT, write_json


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--umd", action="store_true", help="Validate the UMD archive export")
    source.add_argument("--april-2016", action="store_true", help="Validate the Mayfly I-94 export")
    args = parser.parse_args()
    output = OUTPUT
    selection_path = ROOT / "metadata" / "selection.json"
    report_path = ROOT / "metadata" / "quality_report.json"
    if args.umd:
        from convert_umd_archive import OUTPUT as UMD_OUTPUT, SELECTION
        output = UMD_OUTPUT
        selection_path = SELECTION
        report_path = ROOT / "metadata" / "umd_quality_report.json"
    if args.april_2016:
        output = MAYFLY_OUTPUT
        selection_path = MAYFLY_SELECTION
        report_path = ROOT / "metadata" / "mayfly_201604_quality_report.json"
    columns = COLUMNS[:-1] if args.april_2016 else COLUMNS
    measures = columns[2:]
    if not output.is_file():
        raise SystemExit("Observed CSV not found. Missing rate and record coverage cannot be computed.")
    selection = json.loads(selection_path.read_bytes())
    start = datetime.fromisoformat(selection["start"])
    end = datetime.fromisoformat(selection["end"]) + timedelta(days=1)
    expected = BINS * ((end.date() - start.date()).days)
    detectors = {entry["detector_id"]: Counter() for entry in selection["detectors"]}
    seen: dict[str, set[datetime]] = {identifier: set() for identifier in detectors}
    negative_codes: dict[str, Counter] = {column: Counter() for column in measures}
    with output.open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        if tuple(reader.fieldnames or []) != columns:
            raise ValueError("Unexpected CSV columns")
        for row in reader:
            identifier = row["detector_id"]
            metrics = detectors[identifier]
            stamp = datetime.fromisoformat(row["timestamp"])
            metrics["rows"] += 1
            if stamp in seen[identifier]:
                metrics["duplicate_timestamps"] += 1
                continue
            seen[identifier].add(stamp)
            on_grid = start <= stamp < end and (stamp - start).total_seconds() % BIN_SECONDS == 0
            if not on_grid:
                metrics["out_of_grid_timestamps"] += 1
            valid_pair = on_grid
            for column in measures:
                raw = row[column]
                if raw == "":
                    metrics[f"{column}_missing"] += 1
                    valid = False
                else:
                    value = float(raw)
                    over_range = column == "occupancy" and value > (1800 if args.umd else 100)
                    valid = math.isfinite(value) and value >= 0 and not over_range
                    if value < 0:
                        metrics[f"{column}_negative"] += 1
                        negative_codes[column][raw] += 1
                    elif not math.isfinite(value):
                        metrics[f"{column}_nonfinite"] += 1
                    elif over_range:
                        metrics[f"{column}_out_of_range"] += 1
                if column != "speed":
                    valid_pair = valid_pair and valid
            metrics["valid_volume_and_occupancy"] += valid_pair
    summary = []
    for identifier, metrics in detectors.items():
        stamps = sorted(seen[identifier])
        absent = expected - len(stamps) + metrics["out_of_grid_timestamps"]
        summary.append({
            "detector_id": identifier,
            "expected_bins": expected,
            "first_timestamp": stamps[0].isoformat() if stamps else None,
            "last_timestamp": stamps[-1].isoformat() if stamps else None,
            "absent_timestamps": absent,
            "duplicate_timestamps": metrics["duplicate_timestamps"],
            "out_of_grid_timestamps": metrics["out_of_grid_timestamps"],
            "consecutive_deltas_not_30s": sum(b - a != timedelta(seconds=BIN_SECONDS)
                                              for a, b in zip(stamps, stamps[1:])),
            "valid_volume_and_occupancy_percent": 100 * metrics["valid_volume_and_occupancy"] / expected,
            "missing_or_invalid_percent_by_field": {
                column: 100 * (absent + metrics[f"{column}_missing"] + metrics[f"{column}_negative"]
                               + metrics[f"{column}_nonfinite"] + metrics[f"{column}_out_of_range"]) / expected
                for column in measures
            },
            **metrics,
        })
    report = {"rows": sum(item["rows"] for item in summary), "columns": list(columns),
              "csv_bytes": output.stat().st_size, "start_date": date.fromisoformat(selection["start"]).isoformat(),
              "end_date": selection["end"], "bin_seconds": BIN_SECONDS, "detectors": summary,
              "negative_codes": negative_codes}
    write_json(report_path, report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
