"""Read-only full-session differential check for local Batch 01.

Run inside the opted-in local Docker backend by piping this script to Python.
Writes only /tmp/local-traffic-flow-software-check.json. Never marks human review.
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import app.models  # noqa: F401 -- register SQLAlchemy relationships before queries
from app.core import config
from app.crud.crud_traffic_flow_preview import list_batch_one_sources
from app.database.database import SessionLocal
from app.services.traffic_flow_audit_service import reference_crossings
from app.services.traffic_flow_preview_service import (
    FLOW_ALGORITHM_VERSION,
    _data,
    crossing_events,
    get_preview_source,
    line_intersects_extent,
)


def main() -> None:
    if not config.LOCAL_FLOW_PREVIEW_ENABLED:
        raise SystemExit("Local preview is disabled; refusing to run outside this workflow")
    report: dict = {"format": "traffic-flow-software-check/v1", "created_at": datetime.now(UTC).isoformat(),
        "algorithm_version": FLOW_ALGORITHM_VERSION, "batch": "Batch 01",
        "scope": "All valid observations of all listed sessions, using one fixed illustrative A–B line",
        "verification_scope": "counting_on_supplied_pneuma_file_trajectories",
        "limitation": "Agreement verifies geometric counting under the selected line and rules; it cannot recover missing or incorrect input observations.",
        "sessions": []}
    with SessionLocal() as db:
        sources = list_batch_one_sources(db)
        line = get_preview_source(db, None).suggested_line
        report["line"] = line.model_dump()
        for index, source in enumerate(sources):
            data, invalid = _data(source)
            production, rejected = crossing_events(data, line)
            expected = reference_crossings(data, line)
            actual = sorted([(str(row.track_id), float(row.time), row.direction)
                for row in production.itertuples()], key=lambda item: (item[1], item[0]))
            matches = len(expected) == len(actual) and all(
                left[0] == right[0] and abs(left[1]-right[1]) < 1e-6 and left[2] == right[2]
                for left, right in zip(expected, actual, strict=False))
            report["sessions"].append({"session_id": str(source.session_id), "filename": source.filename,
                "observation_count": len(data), "invalid_observations": invalid,
                "automatic_crossings": len(actual), "reference_crossings": len(expected),
                "forward": sum(item[2] == "negative_to_positive" for item in actual),
                "reverse": sum(item[2] == "positive_to_negative" for item in actual),
                "rejected_segments": rejected, "line_intersects_extent": line_intersects_extent(data, line),
                "events_times_and_directions_match": matches})
            print(f"{index+1}/{len(sources)} {source.filename}: {len(actual)} crossings; match={matches}", file=sys.stderr, flush=True)
    report["session_count"] = len(report["sessions"])
    report["all_software_checks_match"] = bool(report["sessions"]) and all(
        row["events_times_and_directions_match"] for row in report["sessions"])
    target = Path("/tmp/local-traffic-flow-software-check.json")
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"report": str(target), "sessions": report["session_count"],
        "all_software_checks_match": report["all_software_checks_match"], "verification_scope": report["verification_scope"]}))


if __name__ == "__main__":
    main()
