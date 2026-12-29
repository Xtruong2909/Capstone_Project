"""Recognize the original CSV recording names for review without normalization."""

import re
from datetime import date
from typing import NamedTuple


class RawRecording(NamedTuple):
    source: str
    dataset_name: str
    recording_date: date | None
    sensor: str
    location: str


YINGTIAN_FILENAME = re.compile(r"Yingtian_(\d{8})_(Y1Y2)_(F[1-9]\d*)_([AB])\.csv", re.IGNORECASE)


def yingtian_frame_interval(filename: str) -> float:
    """Frame cadence from the SWIFTraj-Yingtian v2 recording metadata (Zenodo 23884061)."""
    match = YINGTIAN_FILENAME.fullmatch(filename)
    if match is None:
        raise ValueError("Unrecognized SWIFTraj-Yingtian recording filename")
    day, _, flight, group = match.groups()
    if group.upper() == "B" and flight.upper() in {"F1", "F2"}:
        if day == "20220707":
            return 1 / 6
        if day in {"20220708", "20220711"}:
            return 1 / 12
    return 0.1


def is_raw_recording_sensor(sensor: str | None) -> bool:
    return sensor == "muc" or (sensor or "").startswith(
        ("songdo-", "cityartery-", "continuous-timelines-", "swiftraj-yingtian-"),
    )


def parse_raw_recording(filename: str) -> RawRecording | None:
    yingtian = YINGTIAN_FILENAME.fullmatch(filename)
    if yingtian:
        try:
            day = date(int(yingtian[1][:4]), int(yingtian[1][4:6]), int(yingtian[1][6:]))
        except ValueError:
            return None
        return RawRecording(
            "SWIFTraj-Yingtian", f"SWIFTraj-Yingtian - {day}", day,
            "swiftraj-yingtian-y1y2", "Yingtian Expressway, Y1–Y2",
        )
    continuous = re.fullmatch(
        r"intersection_([1-9]\d*)_pool-d[1-9]\d*_(?:\d{2}_){4}\d+\.csv",
        filename, re.IGNORECASE,
    )
    if continuous:
        intersection = f"Intersection {continuous[1]}"
        return RawRecording("TUMDOT-ING", f"TUMDOT-ING - {intersection}", None,
                            f"continuous-timelines-{continuous[1]}", intersection)
    if re.fullmatch(r"tumdot_muc_part_[1-9][0-9]*\.csv", filename, re.IGNORECASE):
        return RawRecording("TUMDOT-MUC", "TUMDOT-MUC", None, "muc", "Munich, Germany")
    songdo = re.fullmatch(r"(\d{4}-\d{2}-\d{2})_([A-Z])_(?:AM|PM)[1-9]\d*\.csv", filename, re.IGNORECASE)
    if songdo:
        try:
            day = date.fromisoformat(songdo[1])
        except ValueError:
            return None
        site = songdo[2].upper()
        return RawRecording("Songdo", f"Songdo-{day}-{site}", day, f"songdo-{site.lower()}", "Songdo")
    city = re.fullmatch(r"intersection([1-9]\d*)_[1-9]\d*\.csv", filename, re.IGNORECASE)
    if city:
        intersection = f"Intersection{city[1]}"
        return RawRecording("CityArtery", f"CityArtery-{intersection}", None,
                            f"cityartery-{city[1]}", intersection)
    return None
