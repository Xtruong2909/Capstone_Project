-- Idempotent multi-dataset trajectory pipeline metadata migration.
-- Adds dynamic timezone, coordinate system, dataset profile, session file_format,
-- and semantic column mapping configuration without altering existing row semantics.

BEGIN;

ALTER TABLE dataset_groups
    ADD COLUMN IF NOT EXISTS timezone VARCHAR(64) NOT NULL DEFAULT 'UTC',
    ADD COLUMN IF NOT EXISTS coordinate_system VARCHAR(32) NOT NULL DEFAULT 'wgs84',
    ADD COLUMN IF NOT EXISTS dataset_profile VARCHAR(32) NOT NULL DEFAULT 'generic';

ALTER TABLE datasets
    ADD COLUMN IF NOT EXISTS timezone VARCHAR(64) NULL,
    ADD COLUMN IF NOT EXISTS coordinate_system VARCHAR(32) NULL;

ALTER TABLE recording_sessions
    ADD COLUMN IF NOT EXISTS file_format VARCHAR(16) NOT NULL DEFAULT 'CSV',
    ADD COLUMN IF NOT EXISTS timezone VARCHAR(64) NULL;

ALTER TABLE dataset_column_mappings
    ADD COLUMN IF NOT EXISTS config JSONB NULL;

-- Backfill known pNEUMA groups and datasets with Europe/Athens WGS84 metadata.
UPDATE dataset_groups
SET timezone = 'Europe/Athens',
    coordinate_system = 'wgs84',
    dataset_profile = 'pneuma'
WHERE dataset_profile = 'generic'
  AND LOWER(source) IN ('pneuma', 'pneuam', 'pneuma uav swarm');

UPDATE datasets
SET timezone = 'Europe/Athens',
    coordinate_system = 'wgs84'
WHERE timezone IS NULL
  AND LOWER(source) IN ('pneuma', 'pneuam', 'pneuma uav swarm');

-- Backfill known TUMDOT-MUC groups and datasets with Europe/Berlin local_meters metadata.
UPDATE dataset_groups
SET timezone = 'Europe/Berlin',
    coordinate_system = 'local_meters',
    dataset_profile = 'tumdot'
WHERE dataset_profile = 'generic'
  AND (LOWER(source) = 'tumdot-muc' OR LOWER(drone_id) = 'muc');

UPDATE datasets
SET timezone = 'Europe/Berlin',
    coordinate_system = 'local_meters'
WHERE timezone IS NULL
  AND (LOWER(source) = 'tumdot-muc' OR LOWER(drone_id) = 'muc');

-- Backfill session file_format from stored extension where discernible.
UPDATE recording_sessions
SET file_format = 'PARQUET'
WHERE file_format = 'CSV'
  AND RIGHT(LOWER(original_filename), 8) = '.parquet';

UPDATE recording_sessions
SET file_format = 'TSV'
WHERE file_format = 'CSV'
  AND RIGHT(LOWER(original_filename), 4) = '.tsv';

COMMIT;
