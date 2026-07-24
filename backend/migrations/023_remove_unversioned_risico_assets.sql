DELETE FROM dataset_assets AS asset
USING datasets AS dataset
WHERE asset.dataset_id = dataset.id
  AND dataset.name LIKE 'RISICO Local %'
  AND asset.model_run_time IS NULL;
