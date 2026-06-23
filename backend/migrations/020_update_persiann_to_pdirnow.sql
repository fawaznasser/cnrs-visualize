UPDATE datasets
SET name = 'PERSIANN PDIRNow Hourly Precipitation',
    provider = 'UCI-CHRS PDIRNow',
    notes = 'Direct hourly PDIRNow precipitation from the public CHRS source.',
    updated_at = now()
WHERE id = '91919191-9191-9191-9191-919191919191';

UPDATE dataset_variables
SET display_name = 'Hourly Precipitation',
    units = 'mm',
    min_value = 0,
    max_value = 25,
    style_default = '{"colormap":"turbo","opacity":0.82,"rescale":[0.1,25]}'::jsonb
WHERE dataset_id = '91919191-9191-9191-9191-919191919191'
  AND variable_key = 'precip';
