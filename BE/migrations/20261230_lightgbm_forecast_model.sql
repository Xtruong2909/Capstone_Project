BEGIN;
ALTER TABLE model_training_forecast_results DROP CONSTRAINT IF EXISTS ck_training_forecast_model_type;
ALTER TABLE model_training_forecast_results ADD CONSTRAINT ck_training_forecast_model_type
    CHECK (model_type IN ('RANDOM_FOREST', 'XGBOOST', 'LIGHTGBM', 'PERSISTENCE', 'HISTORICAL_AVERAGE'));
COMMIT;
