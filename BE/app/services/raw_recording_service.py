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


def is_raw_recording_sensor(sensor: str | None) -> bool:
    return sensor == "muc" or (sensor or "").startswith(("songdo-", "cityartery-"))


def parse_raw_recording(filename: str) -> RawRecording | None:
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
