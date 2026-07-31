UPDATE datasets
SET name = 'RISICOLEBANON Local PPF Reconstruction',
    notes = CONCAT(
        'Local RISICO-2023 IPPF research reconstruction. This dataset is not ',
        'the authoritative CIMA RISICO LIBANO product and must not be labelled as such.'
    ),
    updated_at = now()
WHERE id = 'ffe04f21-714c-5c94-9d4f-7fd95a48d653';

UPDATE datasets
SET name = 'RISICOLEBANON Local Mohafaza P75-V Reconstruction',
    notes = CONCAT(
        'Local research aggregation of local VPPF by Mohafaza. This dataset is ',
        'not the authoritative CIMA RISICO LIBANO AGGR product.'
    ),
    updated_at = now()
WHERE id = '50f800c6-01a2-59e1-b1f1-7b96dd0a9e5c';

UPDATE datasets
SET name = 'RISICO LIBANO',
    notes = CONCAT(
        'Authoritative CIMA RISICOLIBANO IPPF numeric coverage ingested from ',
        'the public DDS WCS with provider values and valid-cell coverage preserved.'
    ),
    updated_at = now()
WHERE id = '4fcdeee4-887a-5f28-b5d5-c7eadc34e877'
  AND provider ILIKE 'CIMA%';

UPDATE datasets
SET name = 'RISICO LIBANO AGGR',
    notes = CONCAT(
        'Authoritative CIMA RISICOLIBANO_AGGR GEN-PERC75-V values ingested from ',
        'the public DDS WFS and rasterized at Mohafaza resolution without interpolation.'
    ),
    updated_at = now()
WHERE id = '8de54645-4e1e-5f30-8c83-0e7bedffd6f3'
  AND provider ILIKE 'CIMA%';

UPDATE wildfire_product_runs
SET metadata = metadata || jsonb_build_object(
        'role', 'local_reconstruction',
        'superseded_product_contract', true,
        'scientific_equivalence', 'not_cima_equivalent'
    )
WHERE product_key = 'risico-libano'
  AND processing_version LIKE 'risico-%';
