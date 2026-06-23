CREATE TABLE IF NOT EXISTS nasa_power_precip_points (
    id bigserial PRIMARY KEY,
    time timestamptz NOT NULL,
    value double precision NOT NULL,
    geom geometry(Point, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS nasa_power_precip_points_geom_idx
    ON nasa_power_precip_points USING GIST (geom);

CREATE INDEX IF NOT EXISTS nasa_power_precip_points_time_idx
    ON nasa_power_precip_points (time);

INSERT INTO datasets (
    id, name, provider, category, data_type, format, license, is_free,
    access_type, base_url, notes
) VALUES (
    '13131313-1313-1313-1313-131313131313',
    'NASA POWER Daily Precipitation',
    'NASA POWER',
    'observed',
    'vector',
    'PostGIS',
    'Open Data',
    true,
    'public',
    'https://power.larc.nasa.gov/',
    'Daily precipitation sampled from NASA POWER over Lebanon.'
)
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_variables (
    id, dataset_id, variable_key, display_name, units, priority, style_default
) VALUES (
    '13131313-aaaa-aaaa-aaaa-131313131313',
    '13131313-1313-1313-1313-131313131313',
    'precipitation_daily',
    'Precipitation (NASA POWER)',
    'mm/day',
    'high',
    '{"geometry":"point","theme":"precip_points","color":"#4aa3ff","opacity":0.75,"radius":3}'::jsonb
)
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_assets (
    id, dataset_id, variable_key, asset_type, time, uri
) VALUES (
    '13131313-bbbb-bbbb-bbbb-131313131313',
    '13131313-1313-1313-1313-131313131313',
    'precipitation_daily',
    'vector_table',
    NULL,
    'public.nasa_power_precip_points'
)
ON CONFLICT (id) DO NOTHING;
