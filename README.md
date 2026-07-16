# Climate + Flood Data Dashboard

## Quick start

```powershell
docker compose -f infra/docker-compose.yml up --build
```

Open:
- App: http://localhost:8080
- API health: http://localhost:8080/api/health
- Firewatch Lebanon microservice: http://localhost:4174
- TiTiler: http://localhost:8080/titiler
- Vector tiles: http://localhost:8080/tiles
- Product registry: http://localhost:8080/api/products
- Architecture blueprint: http://localhost:8080/api/system/architecture

## Default dev auth

Auth is bypassed in docker-compose via `DEV_AUTH_BYPASS=true`. To enforce auth, remove it and use:

```
POST /api/auth/login
```

Default users (from `APP_USERS`):
- admin / admin (role: admin)
- analyst / analyst (role: analyst)
- viewer / viewer (role: viewer)

## Firewatch Lebanon microservice

The Firewatch Lebanon app lives in `services/firewatch-lebanon` as an independent Node/Vite/Express microservice.

Docker Compose starts it on `http://localhost:4174` with demo-safe defaults:

- `FIREWATCH_APP_LOGIN_USER=firewatch`
- `FIREWATCH_APP_LOGIN_PASSWORD=firewatch`
- `FIREWATCH_FIRMS_MAP_KEY=` empty, so NASA FIRMS data is disabled and the app can fall back to demo/MTG data

Set those variables in your shell or root `.env` before running Compose to use real credentials and a FIRMS map key.
Set `FIREWATCH_HTTP_PORT` if you want to publish it on a different host port.

## Batch ingestion (cron-style)

Update `backend/scripts/sources.json`, then run:

```powershell
docker compose -f infra/docker-compose.yml exec backend python scripts/run_refresh.py
```

This enqueues ingestion jobs on Celery and publishes dataset updates over Redis.

## Precompute analytics (optional)

Edit `backend/scripts/precompute.json`, then run:

```powershell
docker compose -f infra/docker-compose.yml exec backend python scripts/precompute.py
```

## Data storage

Raster assets are downloaded/converted to COGs under `/data` inside the containers
(`DATA_DIR=/data` in `docker-compose.yml`). The `titiler` container mounts the same
volume to serve local COGs via file URLs.

## Source readiness

See `docs/source_readiness.md` for the current source triage.

## Architecture and product layer

See:

- `docs/architecture.md`
- `docs/product_registry.md`

The platform now exposes a machine-readable product layer through:

- `GET /api/products`
- `GET /api/products/{product_key}`
- `GET /api/system/architecture`
## GloFAS ingestion

1) Put your EWDS credentials in a backend-only config (never in frontend):

`C:\Users\Fawaz Nasser\.cdsapirc`
```
url: https://ewds.climate.copernicus.eu/api
key: <YOUR_KEY>
```

2) Edit the request file:

`backend/scripts/glofas_request.json`

3) Run the fetch script (inside the backend container):

```powershell
docker compose -f infra/docker-compose.yml exec backend python scripts/fetch_glofas.py
```

This downloads the GRIB2 archive, converts the first GRIB to a COG, and registers it as a dataset asset.

## Open-Meteo Climate API (daily precipitation points)

1) Optional env vars in `backend/.env`:
```
OPEN_METEO_CLIMATE_BASE_URL=https://climate-api.open-meteo.com/v1/climate
OPEN_METEO_CLIMATE_VARIABLE=precipitation_sum
OPEN_METEO_CLIMATE_START_DATE=2020-01-01
OPEN_METEO_CLIMATE_END_DATE=2020-12-31
OPEN_METEO_CLIMATE_BBOX=90,-180,-90,180
OPEN_METEO_CLIMATE_SPACING=5.0
```

2) Apply migration:
```powershell
docker compose -f infra/docker-compose.yml run --rm migrate
```

3) Fetch and load points:
```powershell
docker compose -f infra/docker-compose.yml exec backend python scripts/fetch_open_meteo_climate_precip.py
```
## Flood extent polygons

This creates a vector polygon layer from the GloFAS discharge raster using a threshold (default 500 m3/s).

1) Apply migration:

```powershell
docker compose -f infra/docker-compose.yml run --rm migrate
```

2) Build polygons (uses gdal_calc + gdal_polygonize):

```powershell
docker compose -f infra/docker-compose.yml exec backend python scripts/build_flood_extent.py
```

Optional threshold override:

```powershell
$env:FLOOD_THRESHOLD="500"
```

Result: a new vector layer named **Flood Extent (Derived)** in the Layers panel.
