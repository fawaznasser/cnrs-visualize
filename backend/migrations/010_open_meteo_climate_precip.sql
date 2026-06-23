CREATE TABLE IF NOT EXISTS open_meteo_climate_precip_points (
    id bigserial PRIMARY KEY,
    time timestamptz NOT NULL,
    value double precision NOT NULL,
    geom geometry(Point, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS open_meteo_climate_precip_points_geom_idx
    ON open_meteo_climate_precip_points USING GIST (geom);

CREATE INDEX IF NOT EXISTS open_meteo_climate_precip_points_time_idx
    ON open_meteo_climate_precip_points (time);

INSERT INTO datasets (
    id, name, provider, category, data_type, format, license, is_free,
    access_type, base_url, notes
) VALUES (
    '77777777-7777-7777-7777-777777777777',
    'Open-Meteo Climate Precipitation',
    'Open-Meteo',
    'reanalysis',
    'vector',
    'PostGIS',
    'Open',
    true,
    'public',
    'https://climate-api.open-meteo.com/v1/climate',
    'Daily climate precipitation points from Open-Meteo Climate API'
)
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_variables (
    id, dataset_id, variable_key, display_name, units, priority, style_default
) VALUES (
    '77777777-aaaa-aaaa-aaaa-777777777777',
    '77777777-7777-7777-7777-777777777777',
    'precipitation_sum',
    'Climate Precipitation (daily sum)',
    'mm',
    'high',
    '{"geometry":"point","color":"#4aa3ff","opacity":0.75,"radius":3}'::jsonb
)
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_assets (
    id, dataset_id, variable_key, asset_type, time, uri
) VALUES (
    '77777777-bbbb-bbbb-bbbb-777777777777',
    '77777777-7777-7777-7777-777777777777',
    'precipitation_sum',
    'vector_table',
    NULL,
    'public.open_meteo_climate_precip_points'
)
ON CONFLICT (id) DO NOTHING;
