ALTER TABLE wildfire_product_runs
    DROP CONSTRAINT IF EXISTS wildfire_product_runs_product_key_check;

ALTER TABLE wildfire_product_runs
    ADD CONSTRAINT wildfire_product_runs_product_key_check
    CHECK (product_key IN (
        'risico-libano',
        'risico-libano-aggr',
        'risicolebanon',
        'risicolebanon-local-ppf',
        'risicolebanon-aggr'
    ));
