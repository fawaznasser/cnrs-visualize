UPDATE dataset_variables
SET style_default = '{"colormap":"blues","opacity":1.0,"rescale":[500,5000],"bidx":1,"nodata":9999}'::jsonb
WHERE dataset_id = '44444444-4444-4444-4444-444444444444'
  AND variable_key = 'river_discharge_24h';
