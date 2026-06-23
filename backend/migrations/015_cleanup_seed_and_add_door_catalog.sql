DELETE FROM dataset_assets
WHERE uri IN (
    's3://example-bucket/chirps/2025-01-01.tif',
    's3://example-bucket/gfs/2025-01-01.tif'
);

UPDATE datasets
SET provider = 'DOOR / CHIRPS',
    base_url = 'https://github.com/c-hydro/door',
    notes = 'Catalog entry aligned with c-hydro/door CHIRPS support. Hidden from dashboard until real assets are ingested.'
WHERE id = '11111111-1111-1111-1111-111111111111';

UPDATE datasets
SET provider = 'DOOR / NOAA GFS',
    base_url = 'https://github.com/c-hydro/door',
    notes = 'Catalog entry aligned with c-hydro/door GFS support. Hidden from dashboard until real assets are ingested.'
WHERE id = '22222222-2222-2222-2222-222222222222';

INSERT INTO datasets (
    id, name, provider, category, data_type, format, license, is_free,
    access_type, base_url, notes
) VALUES
    (
        '51515151-5151-5151-5151-515151515151',
        'ERA5 Reanalysis Precipitation',
        'DOOR / ECMWF ERA5',
        'reanalysis',
        'raster',
        'COG',
        'Varies by upstream provider',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the ERA5 source supported by c-hydro/door.'
    ),
    (
        '61616161-6161-6161-6161-616161616161',
        'GEFS Forecast Precipitation',
        'DOOR / NOAA GEFS',
        'forecast',
        'raster',
        'COG',
        'Public Domain',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the GEFS source supported by c-hydro/door.'
    ),
    (
        '71717171-7171-7171-7171-717171717171',
        'IMERG Half-Hourly Precipitation',
        'DOOR / NASA IMERG',
        'observed',
        'raster',
        'COG',
        'Open Data',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the IMERG source supported by c-hydro/door.'
    ),
    (
        '81818181-8181-8181-8181-818181818181',
        'GSMaP Precipitation',
        'DOOR / JAXA GSMaP',
        'observed',
        'raster',
        'COG',
        'Varies by upstream provider',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the GSMaP source supported by c-hydro/door.'
    ),
    (
        '91919191-9191-9191-9191-919191919191',
        'PERSIANN Monthly Precipitation',
        'DOOR / UCI-CHRS PERSIANN',
        'observed',
        'raster',
        'COG',
        'Varies by upstream provider',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the PERSIANN source supported by c-hydro/door.'
    ),
    (
        'a1a1a1a1-a1a1-a1a1-a1a1-a1a1a1a1a1a1',
        'SCaMPR Precipitation',
        'DOOR / NOAA SCaMPR',
        'observed',
        'raster',
        'COG',
        'Varies by upstream provider',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the SCaMPR source supported by c-hydro/door.'
    ),
    (
        'b2b2b2b2-b2b2-b2b2-b2b2-b2b2b2b2b2b2',
        'ECMWF Open Forecast',
        'DOOR / ECMWF OpenData',
        'forecast',
        'raster',
        'COG',
        'Varies by upstream provider',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the ECMWF forecast source supported by c-hydro/door.'
    ),
    (
        'c3c3c3c3-c3c3-c3c3-c3c3-c3c3c3c3c3c3',
        'GDPS Forecast',
        'DOOR / CMC GDPS',
        'forecast',
        'raster',
        'COG',
        'Varies by upstream provider',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the GDPS source supported by c-hydro/door.'
    ),
    (
        'd4d4d4d4-d4d4-d4d4-d4d4-d4d4d4d4d4d4',
        'ICON Forecast',
        'DOOR / DWD ICON',
        'forecast',
        'raster',
        'COG',
        'Varies by upstream provider',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the ICON source supported by c-hydro/door.'
    )
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_variables (
    id, dataset_id, variable_key, display_name, units, priority, min_value, max_value, style_default
) VALUES
    (
        '51515151-aaaa-aaaa-aaaa-515151515151',
        '51515151-5151-5151-5151-515151515151',
        'precip',
        'Precipitation',
        'mm',
        'high',
        0,
        200,
        '{"colormap":"turbo","opacity":0.8,"rescale":[0,200]}'::jsonb
    ),
    (
        '61616161-aaaa-aaaa-aaaa-616161616161',
        '61616161-6161-6161-6161-616161616161',
        'precip',
        'Precipitation Forecast',
        'mm',
        'high',
        0,
        200,
        '{"colormap":"turbo","opacity":0.8,"rescale":[0,200]}'::jsonb
    ),
    (
        '71717171-aaaa-aaaa-aaaa-717171717171',
        '71717171-7171-7171-7171-717171717171',
        'precip',
        'Precipitation',
        'mm',
        'high',
        0,
        200,
        '{"colormap":"turbo","opacity":0.8,"rescale":[0,200]}'::jsonb
    ),
    (
        '81818181-aaaa-aaaa-aaaa-818181818181',
        '81818181-8181-8181-8181-818181818181',
        'precip',
        'Precipitation',
        'mm',
        'high',
        0,
        200,
        '{"colormap":"turbo","opacity":0.8,"rescale":[0,200]}'::jsonb
    ),
    (
        '91919191-aaaa-aaaa-aaaa-919191919191',
        '91919191-9191-9191-9191-919191919191',
        'precip',
        'Precipitation',
        'mm',
        'high',
        0,
        200,
        '{"colormap":"turbo","opacity":0.8,"rescale":[0,200]}'::jsonb
    ),
    (
        'a1a1a1a1-aaaa-aaaa-aaaa-a1a1a1a1a1a1',
        'a1a1a1a1-a1a1-a1a1-a1a1-a1a1a1a1a1a1',
        'precip',
        'Precipitation',
        'mm',
        'high',
        0,
        200,
        '{"colormap":"turbo","opacity":0.8,"rescale":[0,200]}'::jsonb
    ),
    (
        'b2b2b2b2-aaaa-aaaa-aaaa-b2b2b2b2b2b2',
        'b2b2b2b2-b2b2-b2b2-b2b2-b2b2b2b2b2b2',
        'precip',
        'Precipitation Forecast',
        'mm',
        'high',
        0,
        200,
        '{"colormap":"turbo","opacity":0.8,"rescale":[0,200]}'::jsonb
    ),
    (
        'c3c3c3c3-aaaa-aaaa-aaaa-c3c3c3c3c3c3',
        'c3c3c3c3-c3c3-c3c3-c3c3-c3c3c3c3c3c3',
        'precip',
        'Precipitation Forecast',
        'mm',
        'high',
        0,
        200,
        '{"colormap":"turbo","opacity":0.8,"rescale":[0,200]}'::jsonb
    ),
    (
        'd4d4d4d4-aaaa-aaaa-aaaa-d4d4d4d4d4d4',
        'd4d4d4d4-d4d4-d4d4-d4d4-d4d4d4d4d4d4',
        'precip',
        'Precipitation Forecast',
        'mm',
        'high',
        0,
        200,
        '{"colormap":"turbo","opacity":0.8,"rescale":[0,200]}'::jsonb
    )
ON CONFLICT (id) DO NOTHING;
