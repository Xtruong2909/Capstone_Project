# Manual Traffic Flow Prediction

Only completed experiments from the manual Train/Test workflow (`STANDARD` split purpose) are available for prediction. Validation candidates and the refitted final Test models from validation studies remain in their study history and are excluded from prediction selection. Direct forecast requests using either validation workflow model are also rejected.

The Data Scientist selects a completed Traffic Flow experiment and recording session. The backend reads the latest five consecutive, eligible 60-second `traffic_flow` bins from the experiment's saved aggregation, calls the shared `latest_lags` function, loads its three saved Random Forest estimators, and persists the forecasts. Values count passages across the saved A–B line in both directions, in vehicles/minute. Vehicle Count aggregations and models are rejected, even if submitted directly to the API. Prediction never fits a model.

The session preview follows the selected experiment's aggregation and counting line, which can differ from the latest aggregation for that session. Responses identify `measurement = line_crossings_per_minute` and `unit = vehicles/minute`. Forecasts expose `predicted_traffic_flow` and `actual_traffic_flow`; the legacy `predicted_vehicle_count` and `actual_vehicle_count` fields remain as compatibility aliases for these same flow values. Session snapshots retain the aggregation ID and counting line. After removing old Vehicle Count experiments, a new Traffic Flow experiment must finish before prediction is available.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/prediction/experiments` | Eligible completed experiments and their saved Test metrics |
| GET | `/api/prediction/sessions` | Session eligibility, with optional filters and pagination |
| POST | `/api/prediction/forecasts` | Generate and save a manual forecast |
| GET | `/api/prediction/forecasts` | Paginated forecast history |
| GET | `/api/prediction/forecasts/{forecast_id}` | Saved request, models and lag snapshots |
| GET | `/api/prediction/forecasts/{forecast_id}/results` | Paginated forecasts, filtered by session/horizon |
| GET | `/api/prediction/forecasts/{forecast_id}/chart?session_id=...` | Five observed points and selected forecasts |

Apply `migrations/20261128_manual_prediction.sql` to PostgreSQL before starting the new API. The existing experiment, aggregation and legacy prediction APIs remain available.

The origin timestamp is the timestamp of the last observed aggregation bin, matching the timestamp convention in Lag Feature Generation. Forecasts are at origin plus 1, 3 or 5 minutes. PostgreSQL retains UTC instants. Prediction API timestamps are serialized in `Europe/Athens` with the correct UTC offset for the recording date (for example, `2018-11-01T06:14:00Z` is returned as `2018-11-01T08:14:00+02:00`). The `timestamp_timezone` response field identifies the API timezone; no stored timestamps are rewritten.

The forecast is a demonstration on selected sessions. If a selected session appeared in training, its forecast must not be interpreted as independent evaluation. Actual counts and forecast errors stay null until a separate, source-verified reconciliation process supplies real observations.

Repeated requests with the same user, experiment, session IDs, current lag values, model artifact checksum and horizons return the saved forecast. A request with some invalid sessions returns `PARTIAL` and per-session errors if at least one session succeeds. If every session fails, the API returns an error and saves no completed run. Negative model outputs are clipped to zero, matching the existing vehicle prediction service; Random Forest regressors trained on nonnegative counts normally cannot emit negative values.
