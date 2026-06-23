INSERT INTO datasets (
    id, name, provider, category, data_type, format, license, is_free,
    access_type, base_url, notes
) VALUES (
    '55555555-5555-5555-5555-555555555555',
    'Flood Extent (Derived)',
    'Inhouse',
    'static',
    'vector',
    'PostGIS',
    'Internal',
    true,
    'public',
    NULL,
    'Derived flood extent polygons from GloFAS discharge threshold'
)
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_variables (
    id, dataset_id, variable_key, display_name, units, priority, min_value, max_value, style_default
) VALUES (
    'eeee5555-5555-5555-5555-555555555555',
    '55555555-5555-5555-5555-555555555555',
    'flood_extent',
    'Flood Extent',
    'n/a',
    'high',
    NULL,
    NULL,
    '{"color":"#1e88e5","opacity":0.45}'::jsonb
)
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_assets (
    id, dataset_id, variable_key, asset_type, time, uri, checksum
) VALUES (
    'ffff5555-5555-5555-5555-555555555555',
    '55555555-5555-5555-5555-555555555555',
    'flood_extent',
    'vector_table',
    NULL,
    'flood_extent',
    NULL
)
ON CONFLICT (id) DO NOTHING;
