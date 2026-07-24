# Target Architecture

The wildfire/RISICO extension is documented in
[`docs/risico_pipeline.md`](risico_pipeline.md).

This repository is evolving toward a DEWETRA-style operational architecture with a modern implementation stack.

## Design Principles

- Keep raw source products separate from derived operational products.
- Treat static reference layers independently from dynamic hazard products.
- Compute heavy analytical layers on demand when storage cost is higher than recomputation cost.
- Let ingestion, processing, serving, and client rendering scale independently.

## Operational Layers

### 1. Ingestion Workers

Responsibilities:

- poll upstream providers on source-specific cadence
- download or crop source products
- convert or register assets in the catalog
- publish availability updates

Current components:

- `door_*_refresher` services in `infra/docker-compose.yml`
- `google_flood_refresher`
- `backend/scripts/run_refresh.py`

### 2. Processing and Derived Products

Responsibilities:

- cumulative precipitation windows
- product-owned raster and vector portrayals
- raster math
- zonal and point analytics
- future alert products

Current components:

- `GET /datasets/{dataset_id}/cumulative`
- `GET /datasets/{dataset_id}/zones`
- Celery analytics tasks in `backend/app/tasks.py`

### 3. Catalog and Metadata API

Responsibilities:

- datasets, variables, assets
- product registry
- readiness, cadence, and latest availability
- job status and derived product discovery

Current components:

- FastAPI routers under `backend/app/routers`
- PostGIS catalog tables
- new `/products` and `/system/architecture` endpoints

### 4. Map Serving

Responsibilities:

- serve raster COGs
- serve vector layers
- keep map delivery independent from ingestion cadence

Current components:

- TiTiler
- pg_tileserv
- nginx reverse proxy

### 5. Operational Client

Responsibilities:

- multi-hazard map interface
- raw vs derived products with authoritative per-product styling
- accumulation, analytics, and alert workflows
- real-time update subscription

Current components:

- Next.js frontend
- MapLibre rendering
- WebSocket update channel

## Recommended Next Steps

### Product Layer

- keep expanding the explicit product registry
- distinguish raw, derived, and alert products
- define per-product retention and default visualization

### Derived Product Pipeline

- add product execution metadata to Celery jobs
- persist derived product lineage
- cache expensive derived outputs with invalidation on new source arrivals

### Alert Layer

- define threshold-driven alert products
- separate hazard intensity from exposure and impact
- publish operational alert objects as first-class vector products

### Storage Evolution

- keep local `/data` for now
- move to object storage when deployment requires it
- retain only the necessary rolling archives for high-frequency products

### Operational UI

- separate reference layers, observations, forecasts, risk, and alerts
- surface owner cadence and latest availability for every product
- add derived product legends as first-class controls
