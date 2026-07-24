CREATE TABLE IF NOT EXISTS source_services (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider text NOT NULL,
    layer_name text,
    layer_title text,
    abstract text,
    service_type text NOT NULL,
    base_endpoint text NOT NULL,
    bbox geometry(Polygon, 4326),
    native_crs text,
    supported_crs text[] NOT NULL DEFAULT '{}',
    spatial_resolution text,
    time_dimension boolean NOT NULL DEFAULT false,
    available_timestamps timestamptz[] NOT NULL DEFAULT '{}',
    forecast_initialization timestamptz,
    forecast_valid_time timestamptz,
    lead_time_hours integer,
    unit text,
    style text,
    data_classification text NOT NULL CHECK (data_classification IN ('numerical', 'rendered', 'metadata', 'unknown')),
    license text,
    authentication_required boolean NOT NULL DEFAULT false,
    last_successful_retrieval timestamptz,
    source_checksum text,
    raw_metadata_path text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (service_type, base_endpoint, layer_name)
);

CREATE TABLE IF NOT EXISTS model_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_provider text NOT NULL,
    source_product text NOT NULL,
    model_name text NOT NULL,
    model_run_time timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('pending', 'running', 'complete', 'partial', 'failed', 'blocked', 'stale')),
    processing_version text NOT NULL,
    expected_steps integer,
    available_steps integer NOT NULL DEFAULT 0,
    missing_steps integer NOT NULL DEFAULT 0,
    started_at timestamptz,
    completed_at timestamptz,
    error_category text,
    error_message text,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source_provider, source_product, model_run_time, processing_version)
);

CREATE INDEX IF NOT EXISTS idx_model_runs_latest
    ON model_runs (model_name, model_run_time DESC);

CREATE TABLE IF NOT EXISTS forecast_fields (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES model_runs(id) ON DELETE CASCADE,
    source_provider text NOT NULL,
    source_product text NOT NULL,
    model_name text NOT NULL,
    model_run_time timestamptz NOT NULL,
    valid_time timestamptz NOT NULL,
    lead_time_hours integer NOT NULL,
    variable_name text NOT NULL,
    original_variable_name text NOT NULL,
    unit text NOT NULL,
    original_unit text NOT NULL,
    spatial_resolution text NOT NULL,
    native_crs text NOT NULL,
    processing_crs text NOT NULL,
    bounding_box geometry(Polygon, 4326),
    vertical_level text,
    ensemble_member text,
    processing_version text NOT NULL,
    source_url text NOT NULL,
    checksum text NOT NULL,
    retrieval_time timestamptz NOT NULL,
    license text NOT NULL,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    asset_uri text NOT NULL,
    asset_format text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_forecast_fields_lookup
    ON forecast_fields (variable_name, valid_time DESC);

CREATE UNIQUE INDEX IF NOT EXISTS idx_forecast_fields_unique
    ON forecast_fields (
        run_id,
        valid_time,
        variable_name,
        COALESCE(vertical_level, ''),
        COALESCE(ensemble_member, '')
    );

CREATE TABLE IF NOT EXISTS fire_detections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    fingerprint text NOT NULL UNIQUE,
    source text NOT NULL,
    satellite text NOT NULL,
    acquired_at timestamptz NOT NULL,
    confidence text,
    fire_radiative_power double precision,
    day_night text,
    geom geometry(Point, 4326) NOT NULL,
    source_identifier text,
    raw_properties jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_fire_detections_time_geom
    ON fire_detections USING gist (geom);

CREATE INDEX IF NOT EXISTS idx_fire_detections_acquired
    ON fire_detections (acquired_at DESC);

CREATE TABLE IF NOT EXISTS fire_incidents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_key text NOT NULL UNIQUE,
    first_detected_at timestamptz NOT NULL,
    last_detected_at timestamptz NOT NULL,
    detection_count integer NOT NULL,
    max_fire_radiative_power double precision,
    geom geometry(Point, 4326) NOT NULL,
    status text NOT NULL DEFAULT 'active',
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS risico_area_stats (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES model_runs(id) ON DELETE CASCADE,
    valid_time timestamptz NOT NULL,
    area_layer text NOT NULL,
    area_id text NOT NULL,
    variable_name text NOT NULL,
    unit text NOT NULL,
    mean_value double precision,
    max_value double precision,
    percentile_90 double precision,
    threshold_areas jsonb NOT NULL DEFAULT '{}'::jsonb,
    threshold_percentages jsonb NOT NULL DEFAULT '{}'::jsonb,
    population_exposed double precision,
    critical_facilities_exposed integer,
    aggregation_method jsonb NOT NULL,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, valid_time, area_layer, area_id, variable_name)
);

CREATE TABLE IF NOT EXISTS quality_reports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid REFERENCES model_runs(id) ON DELETE CASCADE,
    component text NOT NULL,
    status text NOT NULL CHECK (status IN ('green', 'yellow', 'red', 'grey')),
    generated_at timestamptz NOT NULL DEFAULT now(),
    last_source_time timestamptz,
    latency_seconds integer,
    missing_timestep_count integer NOT NULL DEFAULT 0,
    corrupt_file_count integer NOT NULL DEFAULT 0,
    published_product_count integer NOT NULL DEFAULT 0,
    checks jsonb NOT NULL DEFAULT '[]'::jsonb,
    details jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_quality_reports_latest
    ON quality_reports (component, generated_at DESC);

CREATE TABLE IF NOT EXISTS pipeline_job_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_name text NOT NULL,
    run_key text NOT NULL,
    status text NOT NULL CHECK (status IN ('pending', 'running', 'complete', 'failed', 'blocked', 'skipped')),
    started_at timestamptz,
    completed_at timestamptz,
    duration_seconds double precision,
    download_bytes bigint NOT NULL DEFAULT 0,
    error_category text,
    error_message text,
    metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (job_name, run_key)
);
