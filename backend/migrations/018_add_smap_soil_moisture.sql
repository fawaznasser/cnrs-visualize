INSERT INTO datasets (
    id, name, provider, category, data_type, format, license, is_free,
    access_type, base_url, notes
) VALUES (
    'e5e5e5e5-e5e5-e5e5-e5e5-e5e5e5e5e5e5',
    'SMAP Rootzone Soil Moisture',
    'DOOR / NASA SMAP',
    'observed',
    'raster',
    'COG',
    'NASA Earthdata',
    true,
    'key_required',
    'https://github.com/c-hydro/door',
    'Rootzone soil moisture via c-hydro/door and NASA Earthdata.'
)
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_variables (
    id, dataset_id, variable_key, display_name, units, priority, min_value, max_value, style_default
) VALUES (
    'e5e5e5e5-aaaa-aaaa-aaaa-e5e5e5e5e5e5',
    'e5e5e5e5-e5e5-e5e5-e5e5-e5e5e5e5e5e5',
    'soil_moisture',
    'Rootzone Soil Moisture',
    'm3/m3',
    'high',
    0,
    1,
    '{"nodata":-9999,"rescale":[0,0.6],"colormap":"viridis","opacity":0.82}'::jsonb
)
ON CONFLICT (id) DO NOTHING;
