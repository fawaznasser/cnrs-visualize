UPDATE dataset_variables
SET style_default = '{"geometry":"point","color":"#4aa3ff","opacity":0.7,"radius":3}'::jsonb
WHERE dataset_id = '66666666-6666-6666-6666-666666666666'
  AND variable_key = 'precipitation';
