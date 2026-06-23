INSERT INTO datasets (
    id, name, provider, category, data_type, format, license, is_free,
    access_type, base_url, notes
) VALUES
    (
        '12121212-1212-1212-1212-121212121212',
        'HSAF Products',
        'DOOR / EUMETSAT HSAF',
        'observed',
        'raster',
        'COG',
        'Varies by upstream provider',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the HSAF family supported by c-hydro/door.'
    ),
    (
        '13131313-1313-1313-1313-131313131313',
        'MODIS Snow',
        'DOOR / NASA MODIS',
        'observed',
        'raster',
        'COG',
        'Varies by upstream provider',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the MODIS family supported by c-hydro/door.'
    ),
    (
        '14141414-1414-1414-1414-141414141414',
        'VIIRS FAPAR',
        'DOOR / NASA VIIRS',
        'observed',
        'raster',
        'COG',
        'Varies by upstream provider',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the VIIRS FAPAR source supported by c-hydro/door.'
    ),
    (
        '15151515-1515-1515-1515-151515151515',
        'ACMAD CDI',
        'DOOR / ACMAD',
        'observed',
        'raster',
        'COG',
        'Varies by upstream provider',
        true,
        'public',
        'https://github.com/c-hydro/door',
        'Catalog entry for the ACMAD CDI source supported by c-hydro/door.'
    )
ON CONFLICT (id) DO NOTHING;

INSERT INTO dataset_variables (
    id, dataset_id, variable_key, display_name, units, priority, min_value, max_value, style_default
) VALUES
    (
        '12121212-aaaa-aaaa-aaaa-121212121212',
        '12121212-1212-1212-1212-121212121212',
        'index',
        'HSAF Product',
        '',
        'medium',
        0,
        1,
        '{"colormap":"viridis","opacity":0.8,"rescale":[0,1]}'::jsonb
    ),
    (
        '13131313-aaaa-aaaa-aaaa-131313131313',
        '13131313-1313-1313-1313-131313131313',
        'snow',
        'Snow Cover',
        '',
        'medium',
        0,
        100,
        '{"colormap":"blues","opacity":0.8,"rescale":[0,100]}'::jsonb
    ),
    (
        '14141414-aaaa-aaaa-aaaa-141414141414',
        '14141414-1414-1414-1414-141414141414',
        'fapar',
        'FAPAR',
        '',
        'medium',
        0,
        1,
        '{"colormap":"ylgn","opacity":0.8,"rescale":[0,1]}'::jsonb
    ),
    (
        '15151515-aaaa-aaaa-aaaa-151515151515',
        '15151515-1515-1515-1515-151515151515',
        'cdi',
        'Combined Drought Index',
        '',
        'medium',
        0,
        5,
        '{"colormap":"inferno","opacity":0.8,"rescale":[0,5]}'::jsonb
    )
ON CONFLICT (id) DO NOTHING;
