-- Apply only AFTER deploying code that no longer maps experiment batch_id.
-- Run manually after backup; deliberately excluded from the additive CI allowlist.
-- Refuse populated tables/columns; unexpected dependencies fail without CASCADE.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';

DO $$
DECLARE
    target_name TEXT;
    has_rows BOOLEAN;
    schema_name TEXT := current_schema();
BEGIN
    FOREACH target_name IN ARRAY ARRAY[
        'traffic_aggregation_quality_issues',
        'traffic_aggregation_quality_sessions',
        'traffic_aggregation_quality_checks',
        'experiment_batches'
    ] LOOP
        IF EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = schema_name AND table_name = target_name
        ) THEN
            EXECUTE format('LOCK TABLE %I.%I IN ACCESS EXCLUSIVE MODE', schema_name, target_name);
            EXECUTE format('SELECT EXISTS (SELECT 1 FROM %I.%I)', schema_name, target_name)
                INTO has_rows;
            IF has_rows THEN
                RAISE EXCEPTION 'Cleanup refused: %.% contains data', schema_name, target_name;
            END IF;
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = schema_name AND table_name = 'model_training_experiments'
            AND column_name = 'batch_id'
    ) THEN
        EXECUTE format('LOCK TABLE %I.model_training_experiments IN ACCESS EXCLUSIVE MODE', schema_name);
        EXECUTE format(
            'SELECT EXISTS (SELECT 1 FROM %I.model_training_experiments WHERE batch_id IS NOT NULL)',
            schema_name
        ) INTO has_rows;
        IF has_rows THEN
            RAISE EXCEPTION 'Cleanup refused: model_training_experiments.batch_id contains data';
        END IF;
        EXECUTE format('ALTER TABLE %I.model_training_experiments DROP COLUMN batch_id', schema_name);
    END IF;

    FOREACH target_name IN ARRAY ARRAY[
        'traffic_aggregation_quality_issues',
        'traffic_aggregation_quality_sessions',
        'traffic_aggregation_quality_checks',
        'experiment_batches'
    ] LOOP
        EXECUTE format('DROP TABLE IF EXISTS %I.%I', schema_name, target_name);
    END LOOP;
END;
$$;

COMMIT;
