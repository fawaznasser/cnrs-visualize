UPDATE dataset_variables
SET style_default = '{"colormap":"blues","opacity":0.85,"rescale":[0,5000]}'::jsonb
WHERE dataset_id = '44444444-4444-4444-4444-444444444444'
  AND variable_key = 'river_discharge_24h';
