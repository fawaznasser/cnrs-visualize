ALTER TABLE dataset_assets
    ADD COLUMN IF NOT EXISTS model_run_time timestamptz,
    ADD COLUMN IF NOT EXISTS lead_time_hours integer;

CREATE INDEX IF NOT EXISTS idx_dataset_assets_forecast_provenance
    ON dataset_assets (dataset_id, variable_key, time DESC, model_run_time DESC);
