# Local counting line preview

Use the authenticated per-batch workspace described below for normal operation.
It does not need a preview-specific Docker Compose configuration.

The older Batch 01-only page at `/local/traffic-flow` is a development tool,
not part of the server deployment. Its backend API is disabled by default
(`LOCAL_FLOW_PREVIEW_ENABLED=false`), and its UI route is available only in
the Vite development build.

The preview reads approved Batch 01 Parquet files from the local database and
uses persisted source session order and row counts to isolate each session.
It never saves aggregations, changes experiments, or trains a model.
Missing or inconsistent session provenance prevents the preview from running.
It reads at most twelve million points per session and caches one session.

## Batch training workflow

Each accessible batch now has an authenticated workspace at
`/scientist/datasets/groups/:groupId/train/traffic-flow`. The preparation page's
Step 1 opens this workspace instead of the old regional vehicle-count aggregation.
Select and confirm a common A–B cross-section, then choose
"Chốt đường đếm và tạo Traffic Flow cho batch". Preview calculations alone do
not save training data. The save action starts a background run for all sessions
in that batch and returns to preparation, where progress and saved flow are shown.

The authenticated `/api/v1/ds/traffic-flow/groups/{group_id}` source, calculate,
and audit endpoints enforce dataset permissions and approved-file provenance.
They do not depend on the development preview flag. Session IDs from other
batches are rejected. A counting line is saved in aggregation job metadata with
the measurement `line_crossings_per_minute`, both directions, and algorithm version.
The worker calculates crossings from the source files; it never accepts browser
counts as training data. Incomplete minutes are excluded, and out-of-extent
sessions fail instead of becoming zero flow. Every session must succeed before
generating features. Lag features and subsequent prediction use the saved
`traffic_flow`, while legacy models continue using their original area counts.

The latest-run lookup for this UI explicitly filters by measurement. It does not
reuse an old area-count run or fall back to an older line after a new run fails.
Changing the line starts a new run and requires fresh features, validation and
training. Existing research histories are retained.

The local integration check in [check_batch_flow_integration.py](../scripts/check_batch_flow_integration.py)
uses PostgreSQL savepoints and rolls back all test writes. It checks persistence
and feature generation for all available Batch 01 sessions and reads the largest
Batch 03 session. This is software verification using file data, not confirmation
that an illustrative line represents the intended physical road cross-section.

The displayed coordinate plot samples up to 100 tracks, with up to 100 points
per track. The calculation uses every valid point in the selected session.
The automatically proposed 30 metre line is illustrative. Draw a finite line
across a single road section, confirm observation coverage, and validate it
against trajectories before using this method in research.

The prototype interpolates the time of intersection with the finite line.
It ignores points within 0.5 metres of the line, rejects gaps over two seconds
or implied speeds over 80 m/s. Version `finite-crossings-v2` counts every
confirmed crossing, including a vehicle returning in the same direction later.
The dead band reduces small near-line jitter but is not a guarantee of tracking
accuracy; slow motion inside the band or rejected gaps can still miss crossings.

Negative-to-positive and positive-to-negative directions refer to the signed
sides of the oriented line A to B. They are not named geographical directions.
Session-local track IDs are never joined across sessions. Vehicle counts are
distinct observed tracks per minute, whereas flow is counted line crossings
per minute. No rate is returned for an incomplete minute. Completeness here
uses the observed timestamp cadence; it cannot establish that every vehicle
was detected or that every road section had uninterrupted visual coverage.

The A–B coordinates remain fixed when changing sessions. Use "Tính tất cả
20 phiên" to process all available sessions sequentially using a snapshot of
that line. Progress, per-session errors, total crossings, usable minute counts,
and mean flow appear in a session table. The mean uses only complete minutes;
total crossings also include partial minutes. The UI combines both directions
and has no direction selector. Stop preserves completed results;
editing the line clears them. Results are held only in browser memory.

A finite-line/envelope intersection check marks sessions where the counting
line lies outside observed coordinates. Their flow rates are missing, not zero.
Envelope overlap alone does not verify camera coverage, a common road section,
or detection quality. A final cross-day experiment must verify these for the
identical geographical counting line across compatible sessions, then regenerate
features and repeat validation and Test.
Existing Vehicle Count MAE/RMSE values are not Traffic Flow results.

## Mean crossing speed

The normalized pNEUMA `speed` field retains its source unit of km/h, as described
in the [official data format](https://open-traffic.epfl.ch/index.php/downloads/).
The preview reads it directly without multiplying by 3.6. It does not use the
whole-track `avg_speed` field or previously aggregated database speed values.

For every accepted crossing, linearly interpolate `speed` between the same two
confirmed positions used for the geometric intersection. Both endpoint speeds
must be finite and nonnegative. Missing/invalid speed does not discard a crossing;
it contributes no speed sample. Zero speed remains a valid measurement.

Each minute exposes the arithmetic mean of these passage speeds for both directions
and separately per direction, plus their valid sample counts. Session summaries
weight the minute means by these counts, rather than averaging minute means equally.
Speed summaries include observed crossings in partial minutes; they are distinct
from flow rates which require full minutes. No passage or no valid speed yields
null, rendered as a dash. The UI combines both directions for flow and speed.

## Audit a selected minute

The UI section "Kiểm chứng số đếm" replays all raw observations of candidate
segments near the finite line, including tracks that never trigger the counter.
It does not downsample audit observations. It has two seconds of boundary context
and never interpolates across gaps over two seconds. Automatic events are listed
directly, with actions to inspect the crossing track and timestamp. No external
media is required: this workflow verifies calculations on pNEUMA trajectory files.

The `/audit` API independently recomputes geometry with a scalar signed-distance
method and checks identities, directions and crossing times against production
events and minute totals. The primary result is agreement of file-based geometric
counting under a fixed line and rules. It cannot recover observations missing from
the input or establish whether recorded coordinates themselves were accurate.

Human counts start empty and are never filled from model output. The form records
reviewer, file-review notes, direction counts and a coordinate/time-gap attestation. Counts are compared
per direction as well as in total. Equal totals can hide direction mistakes and do
not establish event-level precision/recall. No percentage accuracy is invented when
the human count is zero. Counts matching one minute do not validate other minutes
or all sessions. This optional manual trajectory review does not block the automatic
file-based checks. Preserve mismatches and investigate boundary events and time gaps.

Manual reviews are stored only in browser storage, keyed by session, source metadata
revision token, line, algorithm and minute. The revision token uses file size/mtime
and session slice metadata; it is NOT a content checksum. An export includes raw
audit observations, automatic events, parameters and any human review. Before human
review, the JSON explicitly has a null human review. An empty optional review does
not invalidate an otherwise completed automatic geometric consistency check.

`BE/scripts/check_local_flow_counting.py` performs a read-only differential check
over all points in all Batch 01 sessions. Run it inside the opt-in local backend:

```powershell
Get-Content -Raw BE/scripts/check_local_flow_counting.py | docker compose exec -T backend /app/.venv/bin/python -
```

Its JSON report records `verification_scope` as counting on the supplied pNEUMA
file trajectories. Do not interpret it as proving correctness of missing or
incorrect original observations.

Focused checks:

```sh
cd BE
uv run pytest tests/test_traffic_flow_preview.py tests/test_traffic_flow_audit.py -q
uv run ruff check app/schemas/traffic_flow_preview.py app/crud/crud_traffic_flow_preview.py app/services/traffic_flow_preview_service.py app/api/v1/endpoints/traffic_flow_preview.py tests/test_traffic_flow_preview.py
```
