CREATE TABLE IF NOT EXISTS google_flood_status_points (
    id bigserial PRIMARY KEY,
    gauge_id text NOT NULL,
    issued_time timestamptz NOT NULL,
    forecast_start timestamptz,
    forecast_end timestamptz,
    forecast_trend text,
    severity text,
    source text,
    quality_verified boolean,
    region_code text,
    geom geometry(Point, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS google_flood_status_points_geom_idx
    ON google_flood_status_points USING GIST (geom);

CREATE INDEX IF NOT EXISTS google_flood_status_points_issued_idx
    ON google_flood_status_points (issued_time DESC);

CREATE UNIQUE INDEX IF NOT EXISTS google_flood_status_points_gauge_unique
    ON google_flood_status_points (gauge_id, issued_time);

INSERT INTO datasets (
    id, name, provider, category, data_type, format, license, is_free,
    access_type, base_url, notes
) VALUES (
    '88888888-8888-8888-8888-888888888888',
    'Google Flood Status',
    'Google Flood Forecasting API',
    'forecast',
    'vector',
    'PostGIS',
    'Google',
    true,
    'key_required',
    'https://floodforecasting.googleapis.com/v1/floodStatus:searchLatestFloodStatusByArea',
    'Latest gauge flood statuses by region from Google Flood Forecasting API'
)
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_variables (
    id, dataset_id, variable_key, display_name, units, priority, style_default
) VALUES (
    '88888888-aaaa-aaaa-aaaa-888888888888',
    '88888888-8888-8888-8888-888888888888',
    'flood_status',
    'Flood Status',
    'category',
    'high',
    '{"geometry":"point","theme":"flood_status","opacity":0.9,"radius":4}'::jsonb
)
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_assets (
    id, dataset_id, variable_key, asset_type, time, uri
) VALUES (
    '88888888-bbbb-bbbb-bbbb-888888888888',
    '88888888-8888-8888-8888-888888888888',
    'flood_status',
    'vector_table',
    NULL,
    'public.google_flood_status_points'
)
ON CONFLICT (id) DO NOTHING;
