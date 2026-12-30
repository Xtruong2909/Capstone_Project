"""Read original UMD daily ZIP members at their stored 30-second resolution."""

import csv
import json
import struct
from datetime import date, datetime, time, timedelta
from zipfile import ZipFile

from convert_to_csv import COLUMNS
from download_mndot import BINS, BIN_SECONDS, ROOT, recording_days, write_json

SELECTION = ROOT / "metadata" / "umd_selection.json"
OUTPUT = ROOT / "processed" / "mndot_umd_30s.csv"
METRICS = (("v30", "b"), ("c30", "h"), ("s30", "b"))


def decode(archive: ZipFile, identifier: str, suffix: str, code: str) -> tuple:
    member = f"{identifier}.{suffix}"
    try:
        body = archive.read(member)
    except KeyError:
        if suffix == "s30":
            return (None,) * BINS
        raise ValueError(f"{archive.filename}: missing required member {member}") from None
    expected = BINS * struct.calcsize(code)
    if len(body) != expected:
        raise ValueError(f"{member}: expected {expected} bytes, got {len(body)}")
    return struct.unpack(f">{BINS}{code}", body)


def main() -> None:
    selection = json.loads(SELECTION.read_bytes())
    days = recording_days(date.fromisoformat(selection["start"]), date.fromisoformat(selection["end"]))
    ids = {detector["detector_id"] for detector in selection["detectors"]}
    if len(ids) != 5 or len(days) != 30:
        raise ValueError("Expected five distinct detectors and 30 contiguous archive days")
    files = []
    temporary = OUTPUT.with_suffix(".part")
    try:
        with temporary.open("w", encoding="utf-8", newline="") as target:
            writer = csv.writer(target)
            writer.writerow(COLUMNS)
            for day in days:
                path = ROOT / "raw" / f"{day:%Y%m%d}.traffic"
                midnight = datetime.combine(day, time.min)
                files.append({"file": path.name, "bytes": path.stat().st_size,
                              "source": f"https://www.d.umn.edu/tdrl/traffic/{path.name}"})
                with ZipFile(path) as archive:
                    for identifier in sorted(ids, key=int):
                        series = [decode(archive, identifier, suffix, code) for suffix, code in METRICS]
                        writer.writerows(
                            ((midnight + timedelta(seconds=index * BIN_SECONDS)).isoformat(),
                             identifier, *values)
                            for index, values in enumerate(zip(*series, strict=True))
                        )
        temporary.replace(OUTPUT)
    finally:
        temporary.unlink(missing_ok=True)
    write_json(ROOT / "metadata" / "umd_manifest.json", {
        "files": files, "archive_bytes": sum(item["bytes"] for item in files),
        "rows": len(ids) * len(days) * BINS,
        "columns": list(COLUMNS), "csv_bytes": OUTPUT.stat().st_size,
    })
    print(f"{OUTPUT}: {len(ids) * len(days) * BINS} rows, {len(COLUMNS)} columns")


if __name__ == "__main__":
    main()
