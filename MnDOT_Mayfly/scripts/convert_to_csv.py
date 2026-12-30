"""Export actual Mayfly bins to one CSV; do not create rows for absent series."""

import argparse
import csv
import json
from datetime import date, datetime, time, timedelta

from download_mndot import BINS, BIN_SECONDS, MAYFLY_METRICS, MAYFLY_SELECTION, METRICS, ROOT, recording_days

COLUMNS = ("timestamp", "detector_id", "traffic_volume", "occupancy", "speed")
OUTPUT = ROOT / "processed" / "mndot_mayfly_30s.csv"
MAYFLY_OUTPUT = ROOT / "processed" / "mndot_mayfly_i94_wb_201604_30s.csv"


def read_series(day: date, detector: str, metric: str) -> list:
    path = ROOT / "raw" / f"{day:%Y%m%d}_{detector}_{metric}.json"
    if not path.is_file():
        return []
    series = json.loads(path.read_bytes())
    if not isinstance(series, list) or len(series) not in (0, BINS) or any(
        value is not None and type(value) not in (int, float) for value in series
    ):
        raise ValueError(f"Unexpected format: {path}")
    return series


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--april-2016", action="store_true")
    args = parser.parse_args()
    selection_path = MAYFLY_SELECTION if args.april_2016 else ROOT / "metadata" / "selection.json"
    metrics = MAYFLY_METRICS if args.april_2016 else METRICS
    columns = COLUMNS[:-1] if args.april_2016 else COLUMNS
    output = MAYFLY_OUTPUT if args.april_2016 else OUTPUT
    if not selection_path.is_file():
        raise SystemExit("No verified detector selection. No CSV was written.")
    selection = json.loads(selection_path.read_bytes())
    days = recording_days(date.fromisoformat(selection["start"]), date.fromisoformat(selection["end"]))
    temporary = output.with_suffix(".part")
    rows = 0
    try:
        with temporary.open("w", encoding="utf-8", newline="") as target:
            writer = csv.writer(target)
            writer.writerow(columns)
            for detector in selection["detectors"]:
                identifier = detector["detector_id"]
                for day in days:
                    series = [read_series(day, identifier, metric) for metric in metrics]
                    if args.april_2016 and any(len(values) != BINS for values in series):
                        raise ValueError(f"Missing full Mayfly arrays for {identifier} on {day}")
                    if not any(series):
                        continue
                    midnight = datetime.combine(day, time.min)
                    for index in range(BINS):
                        timestamp = midnight + timedelta(seconds=index * BIN_SECONDS)
                        writer.writerow([timestamp.isoformat(), identifier,
                                         *(values[index] if values else None for values in series)])
                        rows += 1
        if not rows:
            raise SystemExit("No data bins returned by Mayfly. No CSV was written.")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"{output}: {rows} rows, {len(columns)} columns")


if __name__ == "__main__":
    main()
