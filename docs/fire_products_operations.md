# Four RISICO Fire Products

The dashboard exposes four products through one shared execution, lineage,
quality, publication, and monitoring framework.

| Product | Key | Scientific source | Execution |
| --- | --- | --- | --- |
| RISICO LIBANO | `risico-libano` | Authoritative CIMA DDS WCS `RISICOLIBANO_IPPF` numeric coverage | Synchronized after CIMA publication |
| RISICO LIBANO AGGR | `risico-libano-aggr` | Authoritative CIMA DDS WFS `GEN-PERC75-V` Mohafaza features | Synchronized after CIMA publication |
| RISICOLEBANON | `risicolebanon` | Local pinned `risico-2023` native `V` rate-of-spread forecast | Every 6 hours after weather availability |
| RISICOLEBANON_AGGR | `risicolebanon-aggr` | Exact local RISICOLEBANON model run | Daily upper-tail persistence in Asia/Beirut |

`RISICO LIBANO` and `RISICO LIBANO AGGR` preserve authoritative CIMA provider
outputs. `RISICOLEBANON` is the locally executed model product and publishes
native rate of spread in m/h. It is marked as requiring external scientific
validation and must never be represented as authoritative CIMA output.

## Scientific contract

`RISICO LIBANO` preserves the numerical IPPF values, valid-cell mask, model run,
valid time, and provider grid returned by CIMA's public DDS WCS. The dashboard
archives those coverages as COGs using nearest-neighbour rendering and the
provider class thresholds.

`RISICO LIBANO AGGR` preserves the eight Mohafaza `GEN-PERC75-V` values
returned by CIMA's DDS WFS. The features are validated, then rasterized
categorically without interpolation. The local service does not recompute or
replace CIMA's operational aggregate.

`RISICOLEBANON CIMA Reference Fireline Intensity` preserves the numerical `I`
values, valid-cell mask, model run, valid time, and provider grid returned by
CIMA's public DDS WCS. It remains cataloged only as a numerical validation
reference and is not one of the four visible operational cards.

`RISICOLEBANON` is the independent local execution of the pinned open
`risico-2023` engine. Its visible field is native rate of spread (`V`, m/h).
Optional PPF-adjusted intermediate fields compute:

```text
VPPF = V * local_seasonal_PPF
IPPF = I * local_seasonal_PPF
```

Those local intermediate fields are cataloged as reconstructions, not as
`RISICO LIBANO`. A neutral PPF, different grid, different fuels, different
forcing, or different warm state prevents CIMA equivalence.

## Operational commands

Run migrations:

```powershell
docker compose -f infra/docker-compose.yml run --rm migrate
```

Synchronize the authoritative CIMA IPPF product:

```powershell
docker compose -f infra/docker-compose.yml exec backend python -m app.cli execute-fire-product --product risico-libano --run-time 2026-07-21T00:00:00Z --valid-start 2026-07-21T00:00:00Z --valid-end 2026-07-24T00:00:00Z
```

Synchronize the authoritative CIMA Mohafaza product:

```powershell
docker compose -f infra/docker-compose.yml exec backend python -m app.cli execute-fire-product --product risico-libano-aggr --run-time 2026-07-24T00:00:00Z
```

Synchronize the CIMA `RISICOLEBANON_I` validation reference:

```powershell
docker compose -f infra/docker-compose.yml exec backend python -m app.cli ingest-cima-risicolebanon
```

Run the independent local model:

```powershell
docker compose -f infra/docker-compose.yml exec backend python -m app.cli execute-fire-product --product risicolebanon --run-time 2026-07-24T00:00:00Z --manifest /data/processed/weather/20260724T000000Z/weather.nc
```

Compare one exact CIMA and local IPPF frame numerically:

```powershell
docker compose -f infra/docker-compose.yml exec backend python -m app.cli audit-risico-libano-parity --run-time 2026-07-21T00:00:00Z --valid-time 2026-07-21T09:00:00Z --difference-output /data/validation/risico-libano-difference.tif
```

When only the valid time overlaps, provide each model run explicitly. This is
reported as a screening comparison rather than strict same-cycle parity:

```powershell
docker compose -f infra/docker-compose.yml run --rm --no-deps backend python -m app.cli audit-risico-libano-parity --run-time 2026-07-27T00:00:00Z --cima-run-time 2026-07-24T00:00:00Z --local-run-time 2026-07-26T12:00:00Z --valid-time 2026-07-27T00:00:00Z --difference-output /data/validation/risico-libano-difference.tif
```

## API and monitoring

- `GET /risico/fire-products` returns contracts, catalog availability, latest
  execution, quality, version, and cadence.
- `GET /risico/fire-products/{product_key}/runs` returns execution history.
- `GET /risico/fire-products/runs/{run_id}/lineage` returns inputs, outputs,
  checksums, PPF profile, and stage events.
- `POST /admin/risico/fire-products/{product_key}/run` queues manual or
  historical execution and requires an admin role.
- `GET /metrics/prometheus` exports runs by product, status, and quality.

Celery executes the local model every six hours after weather availability.
CIMA IPPF, aggregate, and `RISICOLEBANON_I` reference products are synchronized
independently and retain separate catalog lineage. The reference synchronization
runs daily at 03:20 UTC and retries transient source failures with exponential
backoff.

## Equivalence limits

The authoritative `LIBANO` products are provider outputs, so no claim is made
that a local model recreates them. Exact local/CIMA numerical parity requires:

- the owner-approved seasonal PPF table;
- the same fuel and vegetation parameters;
- the same terrain grid and preprocessing;
- the same weather forcing, interpolation, and bias corrections;
- the same warm-state initialization;
- numeric IPPF and `GEN-PERC75-V` reference coverages for identical run and
  valid times.

A rendered screenshot or WMS PNG is not a scientific reference. Until numeric
parity tests pass, the dashboard identifies these products as independent local
executions rather than official CIMA warning products.
### Local PPF promotion gate

The archived local IPPF intermediate defaults to a neutral seasonal PPF of `1.0`. A
public-reference-fitted PPF must not be configured in `RISICO_PPF_PATH` unless
leave-one-model-run-out validation improves RMSE for every withheld frame and
does not reduce fire-intensity class agreement for any withheld frame.

The July 2026 five-frame calibration set spans only two model runs and one
season. Its fitted static PPF fails this gate, so it remains a research
artifact and is not used by the operational local pipeline. CIMA's
`RISICO LIBANO` remains the authoritative fireline-intensity product.

The exact-cycle audit for the `2026-07-28T00:00:00Z` run confirms why the
failed fit must stay disabled:

- At `+9 h`, neutral PPF achieved RMSE `572.06 kW/m`, class agreement
  `0.5714`, and coverage Jaccard `0.9792`.
- At `+45 h`, neutral PPF achieved RMSE `698.80 kW/m`, class agreement
  `0.5476`, and coverage Jaccard `0.9792`.
- The rejected static fitted PPF produced RMSE values of approximately
  `715.51 kW/m` and `1640.83 kW/m` at those same lead times.

This evidence indicates that the remaining discrepancy is dynamic. A future
correction must account for model run, lead time, weather regime, fuel state,
and season rather than applying one static spatial multiplier.
