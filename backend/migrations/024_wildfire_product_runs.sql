CREATE TABLE IF NOT EXISTS wildfire_product_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    product_key text NOT NULL CHECK (product_key IN (
        'risico-libano',
        'risico-libano-aggr',
        'risicolebanon',
        'risicolebanon-aggr'
    )),
    model_run_time timestamptz NOT NULL,
    execution_mode text NOT NULL CHECK (execution_mode IN (
        'scheduled', 'manual', 'historical', 'forecast'
    )),
    status text NOT NULL CHECK (status IN (
        'pending', 'running', 'complete', 'partial', 'failed', 'blocked', 'skipped'
    )),
    processing_version text NOT NULL,
    configuration_checksum text NOT NULL,
    requested_valid_start timestamptz,
    requested_valid_end timestamptz,
    started_at timestamptz,
    completed_at timestamptz,
    output_count integer NOT NULL DEFAULT 0,
    quality_status text NOT NULL DEFAULT 'grey'
        CHECK (quality_status IN ('green', 'yellow', 'red', 'grey')),
    quality_checks jsonb NOT NULL DEFAULT '[]'::jsonb,
    error_category text,
    error_message text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (
        product_key, model_run_time, execution_mode,
        processing_version, configuration_checksum
    )
);

CREATE INDEX IF NOT EXISTS idx_wildfire_product_runs_latest
    ON wildfire_product_runs (product_key, model_run_time DESC, created_at DESC);

CREATE TABLE IF NOT EXISTS wildfire_product_run_inputs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES wildfire_product_runs(id) ON DELETE CASCADE,
    role text NOT NULL,
    source_uri text NOT NULL,
    source_time timestamptz,
    checksum text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, role, source_uri)
);

CREATE TABLE IF NOT EXISTS wildfire_product_run_outputs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES wildfire_product_runs(id) ON DELETE CASCADE,
    dataset_asset_id uuid REFERENCES dataset_assets(id) ON DELETE SET NULL,
    role text NOT NULL,
    variable_key text NOT NULL,
    valid_time timestamptz NOT NULL,
    uri text NOT NULL,
    checksum text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, role, variable_key, valid_time)
);

CREATE INDEX IF NOT EXISTS idx_wildfire_product_outputs_time
    ON wildfire_product_run_outputs (run_id, valid_time);

CREATE TABLE IF NOT EXISTS wildfire_product_run_events (
    id bigserial PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES wildfire_product_runs(id) ON DELETE CASCADE,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    stage text NOT NULL,
    status text NOT NULL,
    details jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_wildfire_product_events_run
    ON wildfire_product_run_events (run_id, occurred_at);
