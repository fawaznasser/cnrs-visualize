# Lebanon Wildfire Forecasting Pipeline

## Architecture

The wildfire domain extends the existing FastAPI, PostGIS, Celery/Redis, TiTiler,
Next.js, and Docker Compose platform.

```text
Authorized OGC/HAR sources       Public forecast/static sources
             |                                |
             v                                v
    Safe discovery clients          Provider adapters + raw storage
             |                                |
             +--------------+-----------------+
                            v
                 Normalized forecast fields
                            |
              Terrain + validated fuel mapping
                            |
                   Official RISICO adapter
                            |
             COG/NetCDF outputs + PostGIS stats
                            |
             FastAPI + TiTiler + quality status
```

Raw files are immutable. PostGIS stores service metadata, lineage, model runs, fire
observations, incidents, quality reports, and administrative aggregations.

## Sources and licences

| Source | Role | Numerical format |
|---|---|---|
| ECMWF IFS Open Data | Primary deterministic weather | GRIB2 |
| ECMWF ensemble | Primary uncertainty input | GRIB2 |
| NOAA GFS / GEFS | Secondary deterministic and ensemble weather | GRIB2/NetCDF |
| Copernicus DEM GLO-30 | Elevation, slope, aspect | Public COG GeoTIFF |
| ESA WorldCover 2021 v200 | Land cover | Public COG GeoTIFF |
| NASA FIRMS VIIRS/MODIS | Active-fire validation | CSV/JSON |
| Authorized myDEWETRA/RISICO | Existing official products | Prefer WCS/files/API |

ECMWF Open Data is CC BY 4.0 plus ECMWF Terms of Use. The official
`CIMAFoundation/risico-2023` project is EUPL-1.2 and must be pinned by commit or release.

## Scientific limitations

- WMS GetMap is visualization only and cannot be used for numerical calculations.
- WCS, GRIB, NetCDF, GeoTIFF, Zarr, or numerical APIs are required for processing.
- Resampling a 25 km forecast to 1 km does not create 1 km forecast information.
- Lebanon's mountain terrain creates major unresolved weather uncertainty.
- Local stations are necessary for credible high-resolution alerts.
- FIRMS detections validate and monitor fires; they are not weather forecasts.
- The bundled research crosswalk is not a substitute for a locally validated fuel map.
- Public alerts require institutional validation and operational procedures.

## Safe authorized discovery

The connector never automates login bypasses. Credentials and authorized session
material are read only from environment variables or a manually exported cookie file.

To export a HAR safely:

1. Open developer tools while already authorized.
2. Clear unrelated traffic and load the RISICO layer once.
3. Export the HAR and store it outside Git.
4. Run `discover-har`; the report redacts cookies, authorization, tokens, signed
   parameters, API keys, email addresses, and URL user information.
5. Delete the HAR when it is no longer required.

The report ranks numerical downloads/APIs first, then WCS, WFS, GetFeatureInfo, and
finally WMS GetMap as visualization-only.

## Configuration

Copy `backend/.env.example` to `backend/.env`. Do not commit `.env`.

Important values:

- `LEBANON_BBOX=west,south,east,north`
- `PROCESSING_CRS=EPSG:32636`
- `ADMIN_BOUNDARIES_PATH`
- `FIRMS_API_KEY`
- Authorized `DEWETRA_WMS_URL`, `DEWETRA_WCS_URL`, and credentials
- `DEWETRA_LAYER_SEARCH_TERMS` includes the `RISICO World`, `RISICO_WORLD`,
  and legacy `FDI MONDO` aliases used by CIMA catalogues
- `RISICO_RELEASE=v1.0.6`
- `RISICO_COMMIT=7b3dff7ace2f56b2048a8f7e341966f7bdfd3ab5`
- `RISICO_EXECUTABLE=/usr/local/bin/risico-2023`
- `RISICO_VEGETATION_PATH` for the nine-field vegetation table
- `RISICO_FUEL_MAPPING_PATH` for the WorldCover-to-RISICO crosswalk
- `RISICO_PROFILE=research_unvalidated` to label every local output clearly
- `RISICO_WARM_STATE_MODE=cold_start` keeps each model cycle deterministic and
  isolated. `forecast_chain_experimental` may be used only for offline
  validation; it must not be published unless every exact paired CIMA frame
  reduces RMSE and improves fire-intensity class agreement.

### Fuel-moisture initialization

The engine supports persisted dead-fuel moisture state, but a state generated
from an earlier forecast is not equivalent to an analysis state generated from
observed meteorology. Five exact CIMA/local comparisons across two model runs
showed that forecast chaining increased RMSE in every frame. Production
therefore uses an isolated cold start until an observation-driven spin-up
pipeline is available. The loader remains fixed and tested for that future
analysis-state workflow.

Before publishing any initialization change, replay it without publication and
run:

```bash
python scripts/evaluate_risico_lead_calibration.py \
  --native-root /data/processed/risico
```

The evaluator rejects the candidate unless every exact CIMA/local pair reduces
RMSE and improves operational fire-intensity class agreement.

### Weather-grid sampling validation

Weather interpolation is an explicit, versioned model choice. Production keeps
the engine's nearest-cell sampling because a controlled bilinear-at-cell replay
was rejected against five exact numerical CIMA/local pairs across the
2026-07-21 and 2026-07-28 model runs. Bilinear sampling improved RMSE on three
frames and class agreement on two, but degraded both metrics on the two
coarse-weather frames. It must therefore remain experimental.

Experiments run below `/data/processed/risico-experiments/weather-sampling` and
write `experiment-manifest.json` with engine, input, configuration, and output
checksums. They never overwrite canonical NetCDF outputs or published COGs.

```powershell
docker compose -f infra/docker-compose.yml run --rm --no-deps worker `
  python scripts/run_risico_weather_sampling_experiment.py `
  --run-key 20260728T000000Z --spatial-mode bilinear --replace

docker compose -f infra/docker-compose.yml run --rm --no-deps worker `
  python scripts/evaluate_risico_lead_calibration.py `
  --native-root /data/processed/risico-experiments/weather-sampling/bilinear `
  --candidate-name cell_bilinear_weather `
  --output /data/processed/risico-experiments/weather-sampling/bilinear/acceptance-report.json
```

The bilinear reader preserves NoData when any required neighbour is missing;
it does not invent weather values across source gaps. Full-grid interpolation
to the 10 m fuel grid is intentionally avoided because it is memory-heavy and
adds no scientific information beyond cell-level sampling.

`config/fuel_mapping.yaml` remains the strict, unmapped production template.
`config/risico/fuel_mapping_worldcover_research.yaml` is a separate research profile.
It assigns broad semantic classes for tree, shrub, grass, and crop cover and explicitly
excludes non-fuel classes. Every assumption records its source and confidence.

The repository includes
`config/risico/vegetation_risico_2025_research.txt`, which transcribes the 12
fuel-class parameters published by Perello et al. (2025). It is a research
baseline only. It does not remove the need for a validated Lebanon crosswalk
distinguishing grass/crop, broadleaf, shrub, and conifer vegetation and assigning
low, medium, or high wildfire susceptibility.

The worker image compiles the official EUPL-1.2 Rust source at the pinned commit.
The upstream source at that pin contains an embedded `version.rs` string reporting
commit `6d0cee1cdd0992258f19ec10f0dcb8e34b423cf5`. `SOURCE_PINS` records both the
checked source revision and this upstream-provided embedded release metadata so the
distinction remains explicit in operational lineage.
The binary contract is:

```text
risico-2023 YYYYMMDDHHMM configuration.yml weather.nc
```

The generated configuration uses the official `RISICO` model, `v2023` algorithm,
NetCDF variable mapping, NetCDF outputs, and timestamped warm-state files.

## Storage and lineage

```text
data/raw/{provider}/{product}/{run_time}/
data/interim/{provider}/{product}/{run_time}/
data/processed/risico/{run_time}/
data/published/{product}/{valid_time}/
```

Downloads use `.part` files, atomic rename, checksums, content validation, and explicit
errors. UTC model initialization, valid time, lead time, units, CRS, source resolution,
licence, URLs, and quality flags are retained.

Cataloged local-model COGs preserve the native RISICO grid, mask, geotransform,
and values. Gap repair, mask expansion, and injected zero classes are display
transformations and must not be applied to scientific assets or analytics.
Any enhanced portrayal must be published as a separately named derivative with
explicit lineage.

## Commands

```powershell
docker compose -f infra/docker-compose.yml run --rm backend python -m app.cli inspect-repository
docker compose -f infra/docker-compose.yml run --rm backend python -m app.cli discover-har /data/private/dewetra.har
docker compose -f infra/docker-compose.yml run --rm backend python -m app.cli discover-ogc --url "$env:DEWETRA_WCS_URL" --service WCS
docker compose -f infra/docker-compose.yml run --rm backend python -m app.cli list-layers --search RISICO
docker compose -f infra/docker-compose.yml run --rm backend python -m app.cli ingest-ecmwf --run latest
docker compose -f infra/docker-compose.yml run --rm backend python -m app.cli ingest-gfs --run latest
docker compose -f infra/docker-compose.yml run --rm backend python -m app.cli ingest-gefs --run latest
docker compose -f infra/docker-compose.yml run --rm backend python -m app.cli ingest-firms --hours 24
docker compose -f infra/docker-compose.yml run --rm backend python -m app.cli prepare-static-data
docker compose -f infra/docker-compose.yml run --rm worker python -m app.cli run-risico --run-time 2026-07-16T00:00:00Z --weather /data/interim/ecmwf/ifs/RUN/wildfire-inputs.nc
docker compose -f infra/docker-compose.yml run --rm backend python -m app.cli quality-report
```

Small offline test, never registered as operational data:

```powershell
docker compose -f infra/docker-compose.yml run --rm backend python -m app.cli small-e2e --output /tmp/risico-e2e
docker compose -f infra/docker-compose.yml run --rm backend pytest tests -q
```

## API

- `GET /api/data-sources` and `/api/data-sources/{id}`
- `GET /api/model-runs` and `/api/model-runs/{run_id}`
- `GET /api/risico/latest`, `/api/risico/times`, `/api/risico/point`
- `GET /api/risico/areas/{area_id}`
- `GET /api/fires/active`
- `GET /api/quality/latest`
- `POST /api/admin/discovery/har`
- `POST /api/admin/ingestion/run`
- `GET /api/metrics/prometheus`

Admin endpoints require an admin JWT when `DEV_AUTH_BYPASS=false`.

## Providers, backfills, and failures

New providers must write immutable raw files, normalize to the common data model,
validate expected steps, and record lineage. Backfills use distinct run times and
processing versions. Inspect `quality_reports`, `pipeline_job_runs`, or
`/api/quality/latest` for stale, partial, corrupt, failed, and blocked inputs.

## External blockers

- Authorized myDEWETRA endpoints or a safely handled HAR export.
- FIRMS API key.
- Boundaries, watersheds, population, and facilities data.
- Institutionally approved fuel parameters and danger thresholds.
- Local weather stations and historical observations for validation.

## Operational scheduling

- ECMWF + RISICO: every six hours at minute 30.
- FIRMS active fires: hourly.
- DEM/WorldCover static refresh: weekly, with immutable tile caching.
- Quality status: hourly.

The six-hour task is fail-closed for unknown classes. The bundled research profile can
publish local evaluation forecasts, but all resulting datasets carry the
`research_unvalidated` quality flag and state that they are not official CIMA,
RISICO World, or DEWETRA warnings. Replace the research crosswalk with a locally
validated fuel map before using outputs for public alerts.

Each successful run publishes independent COG time series to the normal catalog.
The native `V` rate-of-spread output is the visible `RISICOLEBANON` product and
uses the DEWETRA classes `0, 42, 89, 166, 293, 395, 500 m/h`. Dead fine fuel
moisture, potential fireline intensity, PPF intermediates, wind/topography, and
meteorological danger remain versioned model outputs rather than additional
top-level fire cards.

### Lebanon LRI fuel and combustibility maps

Research identified the original public Lebanon Reforestation Initiative ArcGIS
services used by the national wildfire-prevention web map:

- Fuel Type Map item `5e89461a3e434dbbb0a5b727469c6074`
- Combustibility Map item `476164be91414a198d1d9e262be5a3d3`
- Wildfire web map `2246cb8d0b024e74856f734b5d41400b`

The backend exposes their direct tile templates, national extents, and exact
published legend classes at:

`GET /api/risico/static/wildfire-layers`

The fuel map contains agriculture, no-fuel, Prometheus fuel types 1 through 5,
and a combined class for types 6 and 7. The combustibility map contains
agriculture, no, low, moderate, high, and very-high combustibility.

Both services are public cached `TilesOnly` ArcGIS services. Bulk export is
disabled, no raw categorical raster is linked, and the item metadata contains no
reuse license. They may therefore be displayed for source comparison, but they
are deliberately marked `visualization_only` and are not converted into RISICO
model inputs. CNRS should request the original raster/vector dataset and written
reuse authorization from LRI or the University of Balamand before operational
model use.
# CNRS fire-danger products

The operational cycle publishes four independently branded CNRS research products after each successful RISICO-2023 run:

| Product | Resolution | Method |
| --- | --- | --- |
| CNRS Lebanon Fire Danger | 3-hourly | Weighted `0-100` composite of fuel dryness, rate of spread, fireline intensity, and meteorological danger |
| CNRS Lebanon Operational Fire Danger Class | 3-hourly | Five classes using versioned research thresholds (`Low` through `Extreme`) |
| CNRS Lebanon Governorate Fire Danger | 3-hourly | 90th percentile of the composite within public-domain Lebanon ADM1 boundaries |
| CNRS Lebanon Daily Maximum Fire Danger | Daily | Pixel-wise maximum for each `Asia/Beirut` calendar day |

Calibration is versioned in `config/risico/cnrs_fire_calibration_research.yaml`. The ADM1 source is the pinned geoBoundaries Lebanon release and is cached under `/data/raw/boundaries`.

These products are not replicas of the proprietary DEWETRA configurations and must not be represented as official CIMA, DEWETRA, RISICO World, or civil-protection warnings. Their metadata remains `research_unvalidated` until thresholds and fuel mappings are validated against Lebanese field observations and historical fire perimeters.

## Local RISICOLEBANON aggregate product

`RISICOLEBANON_AGGR` is computed locally from complete UTC days of `V` Rate of
Spread rasters produced by the pinned `risico-2023` engine. It does not ingest
CIMA aggregate values. Eight tri-hourly fields are pooled within each zone, and
the processing chain calculates four statistics for every administrative level:

| Statistic | Variable suffix |
| --- | --- |
| Mean Rate of Spread | `MEAN_V` |
| Mean of highest 50% Rate of Spread values | `P50_MEAN_V` |
| Mean of highest 25% Rate of Spread values | `P75_MEAN_V` |
| Mean of highest 10% Rate of Spread values | `P90_MEAN_V` |

The supported resolutions are Mohafaza, Caza, and Cadast. Their boundaries come
from the public Lebanon Atlas administrative boundary service configured by
`CNRS_ADM1_GEOJSON_URL`, `CNRS_ADM2_GEOJSON_URL`, and
`CNRS_ADM3_GEOJSON_URL`. Exact boundary files and checksums are registered as
run inputs, and all 12 statistic/resolution combinations are published as COGs
for every complete forecast day.

This is a pooled spatial-temporal aggregation: selecting P75 at Caza resolution
averages the highest 25% of valid local model values across all Caza cells and
all eight tri-hourly fields. Caza/P75 is the default dashboard view to support
like-for-like spatial comparisons with the corresponding DEWETRA view.
The dashboard selectors switch between real catalog variables. Technical
validation checks coverage and output ranges; scientific status remains yellow
until the provider's temporal aggregation and calibration contract is confirmed
using authoritative numerical reference rasters and Lebanese fire observations.
# Lebanon fuel-map workflow

The local RISICO chain keeps the authoritative CIMA product separate from the
CNRS research reconstruction. The research reconstruction uses a versioned,
categorical fuel-map build; it must not be presented as an operational CIMA or
DEWETRA fuel map until it has been calibrated and institutionally approved.

## Inputs

- Baseline land cover: ESA WorldCover 2021 v200 by default. A downloaded
  Copernicus LCFM 10 m raster can be supplied with `--land-cover`, but it must
  use a matching, reviewed class crosswalk supplied with `--mapping`.
- Fuel crosswalk: `config/risico/fuel_mapping_worldcover_research.yaml`.
- Optional masks: local water, urban, and bare-ground rasters. Any positive
  mask value takes precedence and becomes non-fuel.
- Validation observations: archived NASA FIRMS detections already stored in
  `fire_detections` by the hourly ingestion task.

All categorical reprojection uses nearest-neighbour resampling. Unknown source
classes remain NoData (`255`); they are never silently converted to non-fuel or
to a combustible class.

## Build and validate

Prepare the public static inputs and build the default research map:

```powershell
docker compose -f infra/docker-compose.yml run --rm --no-deps backend python -m app.cli prepare-static-data
docker compose -f infra/docker-compose.yml run --rm --no-deps backend python -m app.cli build-fuel-map
```

To apply reviewed local masks:

```powershell
docker compose -f infra/docker-compose.yml run --rm --no-deps backend python -m app.cli build-fuel-map `
  --water-mask /data/reference/lebanon-water-mask.tif `
  --urban-mask /data/reference/lebanon-urban-mask.tif `
  --bare-mask /data/reference/lebanon-bare-mask.tif
```

The build writes a GeoTIFF and JSON provenance manifest under
`/data/processed/static/default/fuel-map`. Validate it against stored FIRMS
detections with:

```powershell
docker compose -f infra/docker-compose.yml run --rm --no-deps backend python -m app.cli validate-fuel-map `
  --fuel-map /data/processed/static/default/fuel-map/lebanon-fuel-map-worldcover_research_v1.tif `
  --days 3650 `
  --output /data/processed/static/default/fuel-map/firms-validation.json
```

The combustible-hit rate is a screening metric, not scientific validation by
itself. Production acceptance also requires background/non-fire sampling,
class-specific skill metrics, historical-event hindcasts, field review, and a
signed version of the fuel parameter table.
