"""Download the public MnDOT Mayfly archive without filling missing bins."""

import argparse
import gzip
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
HOSTS = ("https://data.dot.state.mn.us", "https://iris.dot.state.mn.us")
METRICS = ("counts", "occupancy", "speed")
MAYFLY_SELECTION = ROOT / "metadata" / "mayfly_201604_selection.json"
MAYFLY_METRICS = METRICS[:2]
BIN_SECONDS = 30
BINS = 86400 // BIN_SECONDS


def write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_url(url: str, timeout: float) -> bytes:
    with urlopen(Request(url, headers={"User-Agent": "MnDOT-Mayfly-research/1.0"}), timeout=timeout) as response:
        return response.read()


class Mayfly:
    def __init__(self, timeout: float, attempts: int) -> None:
        self.timeout = timeout
        self.attempts = attempts
        self.hosts = HOSTS

    def fetch(self, endpoint: str, path: Path, **params: object) -> tuple[list[Any], str]:
        query = urlencode(params)
        if path.is_file():
            data = json.loads(path.read_bytes())
            if isinstance(data, list):
                return data, "cached"
        errors = []
        for host in self.hosts:
            url = f"{host}/mayfly/{endpoint}" + (f"?{query}" if query else "")
            for attempt in range(self.attempts):
                try:
                    body = read_url(url, self.timeout)
                    data = json.loads(body)
                    if not isinstance(data, list):
                        raise ValueError("Expected a JSON array")
                    temporary = path.with_suffix(".part")
                    temporary.write_bytes(body)
                    temporary.replace(path)
                    return data, url
                except (URLError, OSError, HTTPException, ValueError) as error:
                    errors.append(f"{url} attempt {attempt + 1}: {error}")
                    if isinstance(error, HTTPError) and error.code < 500 and error.code not in (408, 429):
                        break
                    if attempt + 1 < self.attempts:
                        time.sleep(2 ** attempt)
        raise RuntimeError("\n".join(errors))


def recording_days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]


def available_window(available: set[date], start: date | None) -> list[date]:
    for candidate in ([start] if start else sorted(available, reverse=True)):
        window = recording_days(candidate, candidate + timedelta(days=29))
        if set(window) <= available:
            return window
    raise RuntimeError("No verified 30-day contiguous window in the Mayfly date catalog")


def fetch_catalog(client: Mayfly, start: date | None) -> list[date]:
    years, source = client.fetch("years", ROOT / "metadata" / "years.json")
    if source != "cached":
        client.hosts = tuple(sorted(HOSTS, key=lambda host: not source.startswith(host + "/")))
    print(f"Available years: {years}", flush=True)
    candidates = [start.year, (start + timedelta(days=29)).year] if start else sorted(map(int, years), reverse=True)
    available: set[date] = set()
    for year in dict.fromkeys(candidates):
        values, _ = client.fetch("dates", ROOT / "metadata" / f"dates_{year}.json", year=year)
        available.update(date.fromisoformat(str(value)) for value in values)
        try:
            return available_window(available, start)
        except RuntimeError:
            continue
    return available_window(available, start)


def configuration(client: Mayfly) -> ElementTree.Element:
    path = ROOT / "metadata" / "metro_config.xml.gz"
    if path.is_file():
        return ElementTree.fromstring(gzip.decompress(path.read_bytes()))
    errors = []
    for host in client.hosts:
        try:
            body = read_url(f"{host}/iris_xml/metro_config.xml.gz", client.timeout)
            root = ElementTree.fromstring(gzip.decompress(body))
            path.write_bytes(body)
            return root
        except (OSError, ElementTree.ParseError) as error:
            errors.append(str(error))
    raise RuntimeError("IRIS detector configuration unavailable: " + "; ".join(errors))


def select_detectors(root: ElementTree.Element, ids: set[str]) -> list[dict[str, str]]:
    routes: dict[tuple[str, str], list[dict[str, str]]] = {}
    for corridor in root.iter("corridor"):
        route, direction = corridor.get("route", ""), corridor.get("dir", "")
        if not route or not direction:
            continue
        for node in corridor.iter("r_node"):
            for detector in node.iter("detector"):
                identifier = detector.get("name", "")
                if (identifier in ids and not detector.get("category", "").strip()
                        and detector.get("abandoned", "").lower() not in {"true", "1", "yes"}):
                    entry = {"detector_id": identifier, "route": route, "direction": direction,
                             "latitude": node.get("lat", ""), "longitude": node.get("lon", ""),
                             "station_id": node.get("station_id", ""), "label": detector.get("label", ""),
                             "lane": detector.get("lane", "")}
                    routes.setdefault((route, direction), []).append(entry)
    groups = [group for group in routes.values() if len({item["detector_id"] for item in group}) >= 5]
    if not groups:
        raise RuntimeError("No corridor has five shared mainline detector IDs in the IRIS configuration")
    group = max(groups, key=lambda entries: len({item["detector_id"] for item in entries}))
    return list({item["detector_id"]: item for item in group}.values())[:5]


def fetch_metric(client: Mayfly, day: date, detector: str, metric: str) -> dict[str, Any]:
    path = ROOT / "raw" / f"{day:%Y%m%d}_{detector}_{metric}.json"
    values, source = client.fetch(metric, path, date=f"{day:%Y%m%d}", detector=detector)
    if len(values) not in (0, BINS) or any(
        value is not None and type(value) not in (int, float) for value in values
    ):
        raise ValueError(f"{path.name}: expected an empty array or {BINS} numeric or null bins, got {len(values)}")
    return {"date": day.isoformat(), "detector_id": detector, "metric": metric,
            "file": path.name, "source": source,
            "request_url": f"{HOSTS[0]}/mayfly/{metric}?date={day:%Y%m%d}&detector={detector}",
            "bytes": path.stat().st_size, "bins": len(values)}


def run(client: Mayfly, start: date | None, *, use_selection: bool = False) -> None:
    if use_selection:
        selection = json.loads(MAYFLY_SELECTION.read_bytes())
        days = recording_days(date.fromisoformat(selection["start"]), date.fromisoformat(selection["end"]))
        detectors = selection["detectors"]
        if len(days) != 30 or len({item["detector_id"] for item in detectors}) != 5:
            raise ValueError("Expected 30 days and five distinct detectors")
        download_selected(client, days, detectors, MAYFLY_METRICS, "mayfly_201604_manifest.json")
        return
    days = fetch_catalog(client, start)
    first, last = days[0], days[-1]
    ids = []
    for day in (first, last):
        values, _ = client.fetch("detectors", ROOT / "metadata" / f"detectors_{day:%Y%m%d}.json",
                                 date=f"{day:%Y%m%d}")
        ids.append({str(value) for value in values if re.fullmatch(r"[0-9]+", str(value))})
    detectors = select_detectors(configuration(client), ids[0] & ids[1])
    one = detectors[0]["detector_id"]
    pilot = [fetch_metric(client, first, one, metric) for metric in METRICS[:2]]
    if any(item["bins"] != BINS for item in pilot):
        raise RuntimeError(f"Pilot rejected: detector {one} did not return two complete arrays of 30-second bins")
    print(f"Pilot OK: {one} on {first}, {BINS} bins per day; starting 30 days × 5 detectors", flush=True)
    write_json(ROOT / "metadata" / "selection.json", {
        "start": first.isoformat(), "end": last.isoformat(), "bin_seconds": BIN_SECONDS,
        "timestamp_convention": "local archive clock, start of bin, no offset inferred",
        "detectors": detectors,
    })
    download_selected(client, days, detectors, METRICS, "download_manifest.json")


def download_selected(client: Mayfly, days: list[date], detectors: list[dict],
                      metrics: tuple[str, ...], manifest_name: str) -> None:
    def fetch_day(task: tuple[date, str]) -> tuple[list[dict], list[dict]]:
        day, detector = task
        files, errors = [], []
        for metric in metrics:
            try:
                files.append(fetch_metric(client, day, detector, metric))
            except (RuntimeError, ValueError) as error:
                errors.append({"date": day.isoformat(), "detector_id": detector, "metric": metric, "error": str(error)})
        return files, errors

    tasks = [(day, detector["detector_id"]) for day in days for detector in detectors]
    files, errors = [], []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for downloaded, failures in pool.map(fetch_day, tasks):
            files.extend(downloaded)
            errors.extend(failures)
    write_json(ROOT / "metadata" / manifest_name, {"files": files, "errors": errors})
    print(f"Downloaded or reused {len(files)} arrays; {len(errors)} failed requests", flush=True)
    if any(item["metric"] != "speed" for item in errors):
        raise RuntimeError("Some required metric requests failed; rerun to resume from the saved original JSON")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, help="First archive date, YYYY-MM-DD")
    parser.add_argument("--april-2016", action="store_true", help="Reuse the verified I-94 April 2016 selection")
    parser.add_argument("--timeout", type=float, default=10)
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    if args.timeout <= 0 or args.attempts <= 0:
        parser.error("--timeout and --attempts must be positive")
    for folder in ("raw", "processed", "metadata"):
        (ROOT / folder).mkdir(exist_ok=True)
    try:
        run(Mayfly(args.timeout, args.attempts), args.start, use_selection=args.april_2016)
    except (RuntimeError, ValueError, OSError) as error:
        write_json(ROOT / "metadata" / "last_download_status.json", {
            "status": "blocked", "error": str(error), "hosts": HOSTS,
            "last_attempt_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        })
        raise SystemExit(str(error)) from error
    write_json(ROOT / "metadata" / "last_download_status.json", {"status": "downloaded", "hosts": HOSTS})


if __name__ == "__main__":
    main()
