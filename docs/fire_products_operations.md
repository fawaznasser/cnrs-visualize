# Four RISICO Fire Products

The dashboard exposes four operational products through one shared execution,
lineage, quality, publication, and monitoring framework.

| Product | Key | Source | Execution |
| --- | --- | --- | --- |
| RISICO LIBANO | `risico-libano` | Authoritative CIMA DDS numeric WCS IPPF | Synchronize exact upstream run and valid-time range |
| RISICO LIBANO AGGR | `risico-libano-aggr` | RISICO LIBANO COGs | Daily upper-tail persistence, Asia/Beirut |
| RISICOLEBANON | `risicolebanon` | Official `risico-2023` v1.0.6 at pinned commit | Local forecast execution using normalized weather and versioned static inputs |
| RISICOLEBANON_AGGR | `risicolebanon-aggr` | Exact RISICOLEBANON model run | Daily upper-tail persistence, Asia/Beirut |

The upstream interface never substitutes local or synthetic values when CIMA is
unavailable. A failed synchronization is recorded as a failed product run with
the source error and no output.

## Operational commands

Run migrations before starting workers:

```powershell
docker compose -f infra/docker-compose.yml run --rm migrate
```

Queue the latest authoritative synchronization:

```powershell
docker compose -f infra/docker-compose.yml exec backend python -m app.cli execute-fire-product --product risico-libano
```

Queue an exact historical authoritative run:

```powershell
docker compose -f infra/docker-compose.yml exec backend python -m app.cli execute-fire-product --product risico-libano --run-time 2026-07-24T00:00:00Z --valid-start 2026-07-24T00:00:00Z --valid-end 2026-07-27T00:00:00Z --historical
```

Queue the authoritative daily aggregate:

```powershell
docker compose -f infra/docker-compose.yml exec backend python -m app.cli execute-fire-product --product risico-libano-aggr --run-time 2026-07-24T00:00:00Z --local-day 2026-07-25
```

Queue a local model execution. The manifest must be below `DATA_DIR`:

```powershell
docker compose -f infra/docker-compose.yml exec backend python -m app.cli execute-fire-product --product risicolebanon --run-time 2026-07-24T00:00:00Z --manifest /data/processed/weather/20260724T000000Z/weather.nc
```

Queue the matching local aggregate:

```powershell
docker compose -f infra/docker-compose.yml exec backend python -m app.cli execute-fire-product --product risicolebanon-aggr --run-time 2026-07-24T00:00:00Z --local-day 2026-07-25
```

## API and monitoring

- `GET /risico/fire-products` returns the four contracts, catalog availability,
  latest execution state, quality, version, and cadence.
- `GET /risico/fire-products/{product_key}/runs` returns historical executions.
- `GET /risico/fire-products/runs/{run_id}/lineage` returns immutable inputs,
  outputs, checksums, and stage events.
- `POST /admin/risico/fire-products/{product_key}/run` queues a manual or
  historical execution and requires an admin role.
- `GET /metrics/prometheus` exports product run counts labelled by product,
  status, and quality.

Celery schedules source synchronization and source-derived aggregation
independently. Aggregation is retryable when source slices are incomplete.
Historical outputs are never deleted when a newer model run arrives.

## Scientific behavior

Both aggregate products use the same deterministic pixel-wise algorithm:

1. Select source slices from one exact model run and one Asia/Beirut calendar day.
2. Reject mismatched grids; no reprojection or spatial interpolation occurs.
3. Compute the pixel-wise 75th percentile.
4. Average only values greater than or equal to that threshold.
5. Publish a nearest-neighbour COG with source count, statistics, checksums,
   run identity, configuration hash, and quality status.

The local product remains research-grade until its fuel, vegetation, weather,
state initialization, and outputs are independently calibrated against
authoritative observations. The API communicates this provenance explicitly.
