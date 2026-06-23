UPDATE datasets
SET data_type = 'raster',
    format = 'COG',
    notes = 'Global daily precipitation raster from NASA POWER'
WHERE id = '13131313-1313-1313-1313-131313131313';

UPDATE dataset_variables
SET style_default = '{"nodata":-9999,"rescale":[0,50],"colormap":"blues","opacity":0.82}'::jsonb
WHERE dataset_id = '13131313-1313-1313-1313-131313131313'
  AND variable_key = 'precipitation_daily';

DELETE FROM dataset_assets
WHERE dataset_id = '13131313-1313-1313-1313-131313131313'
  AND variable_key = 'precipitation_daily';
