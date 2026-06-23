INSERT INTO datasets (
    id, name, provider, category, data_type, format, license, is_free,
    access_type, base_url, notes
) VALUES (
    '44444444-4444-4444-4444-444444444444',
    'GloFAS Forecast River Discharge',
    'CEMS',
    'forecast',
    'raster',
    'COG',
    'CEMS',
    true,
    'public',
    'https://ewds.climate.copernicus.eu/datasets/cems-glofas-forecast',
    'Ingested from EWDS API'
)
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_variables (
    id, dataset_id, variable_key, display_name, units, priority, min_value, max_value, style_default
) VALUES (
    'dddd4444-4444-4444-4444-444444444444',
    '44444444-4444-4444-4444-444444444444',
    'river_discharge_24h',
    'River Discharge (24h)',
    'm3 s-1',
    'high',
    0,
    5000,
    '{"colormap":"turbo","opacity":0.8,"rescale":[0,5000]}'::jsonb
)
ON CONFLICT (id) DO NOTHING;
