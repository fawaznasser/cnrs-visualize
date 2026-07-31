-- The third DEWETRA-style fire product is the locally executed
-- RISICOLEBANON Rate of Spread (V), not the external CIMA I coverage.
UPDATE datasets
SET name = 'RISICOLEBANON CIMA Reference Fireline Intensity',
    notes = CONCAT(
        'External CIMA RISICOLEBANON fireline-intensity coverage retained ',
        'only for numerical validation. It is not the locally executed ',
        'RISICOLEBANON Rate of Spread product.'
    ),
    updated_at = now()
WHERE id = '67ae3c5e-679a-5ded-8b7c-aef8d6287dbb';

UPDATE datasets
SET name = 'RISICOLEBANON',
    notes = CONCAT(
        'Rate of Spread generated locally from the pinned open-source ',
        'RISICO-2023 engine using versioned Lebanon fuel, terrain and ',
        'forecast-weather inputs. Requires external scientific validation.'
    ),
    updated_at = now()
WHERE id = '3d9e085e-f099-5b06-a4fb-341931b371a6';

UPDATE dataset_variables
SET display_name = 'Rate of Spread',
    units = 'm/h',
    min_value = 0,
    max_value = 500,
    style_default = '{
      "rescale": [0, 500],
      "colormap": [
        [[0.0, 21.42], [0, 255, 255, 255]],
        [[21.42, 45.39], [0, 238, 238, 255]],
        [[45.39, 84.66], [0, 255, 0, 255]],
        [[84.66, 149.43], [255, 255, 0, 255]],
        [[149.43, 201.45], [255, 153, 0, 255]],
        [[201.45, 255.0], [255, 0, 0, 255]],
        [[255.0, 256.0], [255, 0, 255, 255]]
      ],
      "class_breaks": [0, 42, 89, 166, 293, 395, 500],
      "class_labels": ["0 m/h", "42 m/h", "89 m/h", "166 m/h", "293 m/h", "395 m/h", ">= 500 m/h"],
      "legend_mode": "risico-classified",
      "legend_subtitle": "RISICOLEBANON Rate of Spread classes",
      "interpolation": "nearest",
      "nodata": -9999
    }'::jsonb,
    updated_at = now()
WHERE dataset_id = '3d9e085e-f099-5b06-a4fb-341931b371a6'
  AND variable_key = 'V';

UPDATE wildfire_product_runs
SET quality_status = 'yellow',
    metadata = metadata || jsonb_build_object(
        'output_variable', 'V',
        'output_units', 'm/h',
        'scientific_equivalence', 'requires_external_validation'
    )
WHERE product_key = 'risicolebanon';
