INSERT INTO datasets (
    id, name, provider, category, data_type, format, license, is_free,
    access_type, base_url, notes
) VALUES
    (
        '11111111-1111-1111-1111-111111111111',
        'CHIRPS Daily Precipitation',
        'CHIRPS',
        'observed',
        'raster',
        'COG',
        'Open Data',
        true,
        'public',
        'https://data.chc.ucsb.edu/products/CHIRPS-2.0/',
        'Seed example dataset'
    ),
    (
        '22222222-2222-2222-2222-222222222222',
        'GFS Forecast Precipitation',
        'NOAA',
        'forecast',
        'raster',
        'COG',
        'Public Domain',
        true,
        'public',
        'https://www.ncei.noaa.gov/products/weather-climate-models/global-forecast',
        'Seed example dataset'
    ),
    (
        '33333333-3333-3333-3333-333333333333',
        'Administrative Boundaries',
        'Inhouse',
        'static',
        'vector',
        'PostGIS',
        'Internal',
        true,
        'public',
        NULL,
        'Seed example dataset'
    ),
    (
        '99999999-9999-9999-9999-999999999999',
        'Derived Layers',
        'Inhouse',
        'static',
        'raster',
        'COG',
        'Internal',
        true,
        'public',
        NULL,
        'Derived outputs'
    )
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_variables (
    id, dataset_id, variable_key, display_name, units, priority, min_value, max_value, style_default
) VALUES
    (
        'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
        '11111111-1111-1111-1111-111111111111',
        'precip',
        'Precipitation',
        'mm',
        'high',
        0,
        200,
        '{"colormap":"turbo","opacity":0.8,"rescale":[0,200]}'::jsonb
    ),
    (
        'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
        '22222222-2222-2222-2222-222222222222',
        'precip',
        'Precipitation Forecast',
        'mm',
        'high',
        0,
        200,
        '{"colormap":"turbo","opacity":0.8,"rescale":[0,200]}'::jsonb
    ),
    (
        'cccccccc-1111-1111-1111-111111111111',
        '33333333-3333-3333-3333-333333333333',
        'admin',
        'Administrative Areas',
        'n/a',
        'high',
        NULL,
        NULL,
        '{"color":"#2ec4b6","opacity":0.4}'::jsonb
    )
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_assets (
    id, dataset_id, variable_key, asset_type, time, uri, checksum
) VALUES
    (
        'cccccccc-cccc-cccc-cccc-cccccccccccc',
        '11111111-1111-1111-1111-111111111111',
        'precip',
        'raster_cog',
        '2025-01-01T00:00:00Z',
        's3://example-bucket/chirps/2025-01-01.tif',
        NULL
    ),
    (
        'dddddddd-dddd-dddd-dddd-dddddddddddd',
        '22222222-2222-2222-2222-222222222222',
        'precip',
        'raster_cog',
        '2025-01-01T00:00:00Z',
        's3://example-bucket/gfs/2025-01-01.tif',
        NULL
    ),
    (
        'eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee',
        '33333333-3333-3333-3333-333333333333',
        'admin',
        'vector_table',
        NULL,
        'admin_boundaries',
        NULL
    )
ON CONFLICT (id) DO NOTHING;

INSERT INTO admin_boundaries (id, level, name, geom)
VALUES (
    'f0f0f0f0-f0f0-f0f0-f0f0-f0f0f0f0f0f0',
    0,
    'Sample Region',
    ST_GeomFromText('POLYGON((-5 10, 5 10, 5 20, -5 20, -5 10))', 4326)
)
ON CONFLICT (id) DO NOTHING;
