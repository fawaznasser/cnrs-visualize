# Environmental Model Integration Audit

**Milestone:** 1 - repository audit and scientific specification  
**Audit date:** 2026-07-24 (Asia/Beirut)  
**Runtime changes in this milestone:** none

This document records what is already implemented, what can be reused, and what
must be supplied or approved before additional environmental models are added.
It deliberately does not invent the three model names left as placeholders in
the request, and it does not treat four dashboard products as four independent
scientific models.

## 1. Current Architecture

| Layer | Current implementation | Assessment |
| --- | --- | --- |
| Web client | Next.js 14, React 18, TypeScript, MapLibre GL | Operational. Most dashboard behavior is concentrated in `frontend/pages/index.tsx`, which increases regression risk. |
| API | FastAPI with public catalog/read endpoints and JWT-protected administrative and analytics endpoints | Reusable. Model APIs should follow the existing router and role patterns. |
| Raster delivery | Cloud Optimized GeoTIFFs (COGs) served through TiTiler | Appropriate for dynamic gridded outputs and on-demand tiles. |
| Vector delivery | PostGIS and pg_tileserv | Appropriate for boundaries, detections, incidents, and statistics. |
| Metadata store | PostgreSQL/PostGIS | Operational. Existing model metadata is useful but not sufficient for complete reproducibility. |
| Jobs | Celery, Redis, Celery Beat, and source-specific Docker refreshers | Operational. Source failures are generally isolated, but the RISICO operational cycle still combines several scientific stages in one task. |
| Live updates | Redis-backed WebSocket endpoint | Reusable for job and product freshness events. |
| Deployment | Docker Compose with backend, frontend, worker, scheduler, database, Redis, TiTiler, pg_tileserv, Nginx, and refreshers | Suitable for the present server. Kubernetes is not required until load or availability requirements justify it. |
| Storage | Mounted local data volumes for raw, processed, model, and COG artifacts | Works locally. Production requires immutable object storage, checksums, retention, backup, and disaster recovery. |
| Authentication | JWT with environment-defined users and role checks | Functional, but production hardening is required. CORS and development-bypass settings must be fail-closed. |

The implemented flow is already close to a modern DEWETRA-style separation:

```text
External sources
  -> source adapters and refreshers
  -> normalized raw/processed artifacts
  -> scientific model or deterministic product derivation
  -> COG/PostGIS publication
  -> TiTiler/pg_tileserv
  -> FastAPI catalog and analytics
  -> MapLibre dashboard
```

## 2. Existing Environmental Products

At audit time, the registry reports:

| Registry state | Count |
| --- | ---: |
| Operational | 30 |
| Available on demand | 4 |
| Access required | 17 |
| Planned | 24 |
| Waiting for data | 2 |

The operational catalog includes:

- Precipitation: CHIRPS, GFS, GEFS, ERA5, GSMaP, PERSIANN, SCaMPR, ECMWF Open, GDPS, and ICON.
- Flood: Google Flood Forecasting vector products and gauge forecasts.
- Soil moisture: SMAP root-zone soil moisture.
- Snow: MODIS snow.
- Vegetation: VIIRS FAPAR.
- Drought: ACMAD Combined Drought Indicator.
- Fire: CIMA RISICO IPPF, local RISICO outputs, daily RISICO aggregates, fuel/fire-danger derivatives, and administrative summaries.

IMERG and H SAF remain waiting for data. Other registry entries correctly remain
marked access-required, available-on-demand, or planned rather than being
presented as operational.

The registry is a product catalog. It is not yet a complete model registry:
several entries are observations, upstream forecasts, aggregates, or display
products rather than independently executed scientific models.

## 3. Reusable Components

The following components should be reused rather than rebuilt:

- `backend/app/product_registry.py` for product discovery and availability.
- `backend/app/risico/` for the current RISICO adapter, input preparation,
  execution, publication, validation, parity, and source integration.
- `backend/app/routers/catalog.py` and `backend/app/routers/risico.py` for API
  conventions.
- `backend/app/celery_app.py` and `backend/app/worker.py` for scheduling and job
  execution.
- `dataset_assets`, `model_runs`, `forecast_fields`, `source_services`,
  `quality_reports`, and `pipeline_job_runs` as the starting database schema.
- The COG writer, TiTiler URL generation, raster identify, time selection,
  opacity, legend, and map layer controls already used by the frontend.
- Existing RISICO tests, native-versus-published parity checks, fuel-map
  manifests, checksums, and deterministic processing helpers.
- Source-specific Docker services for isolation, health checks, and restart
  policy.

## 4. Four Model Names Found

Only one of the four requested scientific names is present:

1. **RISICO Wildfire Risk Model**
2. **Unresolved placeholder: `[SECOND MODEL NAME]`**
3. **Unresolved placeholder: `[THIRD MODEL NAME]`**
4. **Unresolved placeholder: `[FOURTH MODEL NAME]`**

The four current fire menu entries are four products, not four independent
models:

| Dashboard product | Scientific identity | Authority |
| --- | --- | --- |
| RISICO LIBANO | Authoritative CIMA DDS WCS `RISICOLIBANO_IPPF` numeric coverage | Provider values, mask, run, valid time, and grid are preserved |
| RISICO LIBANO AGGR | Authoritative CIMA DDS WFS `GEN-PERC75-V` by Mohafaza | Provider features are validated and rasterized categorically |
| RISICOLEBANON | Local pinned `risico-2023` native `V` rate-of-spread forecast | Reproducible local output; external scientific validation is still required |
| RISICOLEBANON_AGGR (2024) | Daily persistence aggregate derived from the local run | Derived research product, not an independent model |

The CIMA `RISICOLEBANON_I` coverage is retained separately as
`RISICOLEBANON CIMA Reference Fireline Intensity` for numerical comparison.
The visible `RISICOLEBANON` card is the local model and is never labelled as
authoritative CIMA output.

No implementation should begin for models 2-4 until their names, methods,
owners, inputs, outputs, licenses, and operational purpose are supplied and
approved.

## 5. Gap Analysis Per Model

### Model 1: RISICO

Already implemented:

- The pinned CIMA `risico-2023` executable is called as the scientific engine;
  the equations are not reimplemented in application code.
- Static-cell generation, weather normalization, warm-state handling, model
  execution, COG publication, quality reports, and parity tooling exist.
- Native outputs include dead fine fuel moisture, rate of spread, fireline
  intensity, wind/topography contribution, and meteorological index fields.
- Local IPPF and VPPF publication, PPF lineage, and Mohafaza P75 aggregation
  are implemented.
- CIMA WCS/WFS authoritative ingestion and local execution are separate product
  paths; a local output cannot replace a provider output.

Production gaps:

- The authoritative Lebanon fuel map, vegetation parameter table, seasonal PPF
  fields, and their versions are unavailable.
- When no reviewed PPF table is configured, the engine uses an explicit unity
  PPF and marks the local PPF reconstruction as unvalidated. It is not exposed
  as `RISICO LIBANO`.
- The local fuel crosswalk is explicitly `research_unvalidated`; burnable
  classes are currently mapped to medium-susceptibility fuel classes. That
  cannot reproduce an operational low/medium/high susceptibility map.
- The exact CIMA operational grid, terrain preprocessing, weather cycle,
  interpolation, bias correction, precipitation handling, snow handling, and
  initialized model state are not available.
- The local weather source is ECMWF Open. It is a valid meteorological source,
  but it is not evidence that CIMA used the same forcing or preprocessing.
- The current CNRS weighted fire composite and its breaks are research
  configuration, not part of the published RISICO model.
- Public CIMA numeric frames are only available for the run/valid combinations
  advertised by DDS. Private myDEWETRA frames cannot be inferred from a WMS PNG
  or screenshot.
- Current portrayal thresholds and colors need a cited owner-approved
  specification. Display similarity does not establish numeric equivalence.

### Models 2-4

Gap analysis is blocked because the requested names are placeholders. Creating
formulas, classes, or pipelines for unnamed models would violate the scientific
requirements. The minimum intake contract for each is:

- official model name, owner, version, and license;
- peer-reviewed method or authoritative technical manual;
- exact static and dynamic inputs, units, CRS, grid, and temporal cadence;
- state initialization and update behavior, if stateful;
- outputs, units, valid ranges, NoData rules, and approved portrayal;
- reference cases and acceptance metrics;
- data access method and credentials stored only as secrets.

## 6. Required Datasets Per Model

### RISICO verified input contract

| Input | Scientific role | Current source | Status |
| --- | --- | --- | --- |
| Model grid/cell coordinates | Defines homogeneous calculation cells | Locally generated grid | Reproducible locally, not confirmed equal to CIMA operations |
| DEM, slope, and aspect | Topographic contribution to spread | Supplied Lebanon DEM and local preprocessing | Available; provenance and parity with CIMA terrain remain unverified |
| Fuel class | Selects vegetation/fuel parameters | Supplied Lebanon vegetation map and research crosswalk, with WorldCover fallback | Available for research; not operationally calibrated |
| Vegetation parameters | Nominal spread, moisture response, saturation, fuel loads, and heating values | Pinned `risico-2023` profile plus local table | Published defaults available; exact Lebanon operational table missing |
| Seasonal PPF fields | Seasonal potential-fire behavior adjustment | Local/default generated fields | Exact operational Lebanon fields missing |
| Air temperature | Dynamic moisture input | ECMWF Open | Available |
| Relative humidity | Dynamic moisture input | Derived/read from ECMWF weather fields | Available; derivation must remain versioned |
| Wind speed and direction | Spread and terrain interaction | ECMWF Open | Available |
| Precipitation | Wetting and moisture-state update | ECMWF Open | Available; accumulation conversion must remain explicit |
| Snow | Moisture saturation/state behavior | ECMWF Open where available | Availability and fallback behavior require run-level reporting |
| Previous warm state | Stateful dead-fuel moisture continuity | Prior successful local model state | Implemented; cold starts and state gaps must be flagged |
| Active-fire observations | Independent monitoring and validation, not a RISICO forcing field | NASA FIRMS VIIRS/MODIS | Available; NRT gaps and confidence flags must be retained |
| Reference fire history | Calibration and retrospective validation | Local fire shapefile and future authoritative incident/burned-area archives | Partial; spatial and temporal completeness not established |
| Numerical reference output | Pixel-level parity against operational CIMA output | None supplied | Blocking exact parity |

Processing must record native CRS, processing CRS, transform, resolution,
resampling method, units, scale/offset, NoData, checksums, source timestamps,
model run, valid time, and lead time. Fuel classes and classified products must
use nearest-neighbor resampling. Continuous meteorological interpolation must be
defined per variable and never applied implicitly.

### Models 2-4

No dataset list can be scientifically specified until the model identities are
resolved. The intake contract in Section 5 is the approval gate.

## 7. Scientific References

Verified primary sources:

- [CIMA Foundation `risico-2023` source repository](https://github.com/CIMAFoundation/risico-2023):
  official executable source, configuration behavior, model state, and EUPL-1.2
  licensing.
- [Perello et al. (2025), Fuel-aware forest fire danger rating system RISICO](https://unige.iris.cineca.it/retrieve/d6ed05ab-0704-4b59-9940-1cd9a1bab07f/WF25023.pdf):
  peer-reviewed description of hourly DFMC, ROS, and FLI; static fuel and
  topography inputs; dynamic weather inputs; fuel classes; state behavior; and
  operational aggregation concepts.
- [ECMWF Open Data](https://www.ecmwf.int/en/forecasts/datasets/open-data):
  official availability, parameters, 0.25-degree GRIB2 specification, forecast
  steps, rolling retention, licensing, and replicated cloud sources.
- [ESA WorldCover data access](https://esa-worldcover.org/en/data-access):
  official 10 m land-cover COGs, class product documentation, license, and
  warning that WMS/WMTS RGB portrayals are not analysis data.
- [Copernicus DEM product description](https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM):
  official DSM resolutions, CRS, formats, accuracy, license, and product
  handbook.
- [NASA FIRMS service description](https://wiki.earthdata.nasa.gov/spaces/FIRMS/pages/32079892/Fire%2BInformation%2Bfor%2BResource%2BManagement%2BSystem%2BFIRMS)
  and [VIIRS Collection 2 active-fire guide](https://www.earthdata.nasa.gov/s3fs-public/2024-07/VIIRS_C2_AF-375m_User_Guide_1.0.pdf):
  official NRT active-fire algorithms, 375 m VIIRS product behavior, intended
  use, and NRT continuity limitations.

myDEWETRA is useful for product discovery and portrayal comparison, but a
rendered DEWETRA map is not a numerical scientific reference. Exact parity
requires an authorized numerical GeoTIFF, NetCDF, GRIB, or WCS coverage with
matching run time, valid time, variable, units, grid, and NoData semantics.

## 8. Proposed Backend Changes

No backend code is changed in Milestone 1.

After approval:

1. Add a shared model contract for identity, version, configuration, required
   inputs, outputs, units, state behavior, validation, and publication.
2. Register the existing RISICO adapter through that contract without moving or
   duplicating its scientific implementation.
3. Split acquisition, normalization, static preparation, model execution,
   validation, publication, and notification into idempotent job stages.
4. Give every stage bounded retries, timeouts, checksums, structured errors,
   and independent job status so one failed model cannot block other products.
5. Add an API that exposes model authority, version, run time, valid time,
   lead time, input lineage, quality status, and data age.
6. Reject publication when required inputs, units, grid metadata, model state,
   or validation gates are absent.
7. Keep research reconstructions and authoritative upstream products under
   distinct identifiers and labels.

## 9. Proposed Frontend Changes

No frontend code is changed in Milestone 1.

After approval, reuse the current product navigation, map, timeline, legend,
identify, and analytics components. Add:

- explicit `authoritative`, `derived`, `research`, and `unvalidated` badges;
- separate model-run and valid-time selectors with UTC and Lebanon time shown;
- input freshness, model version, lead time, quality status, and source
  attribution;
- a validation details drawer with metrics and failed checks;
- approved variable-specific legends, units, ranges, and NoData display;
- responsive controls that do not reduce the map below a usable width;
- accessibility checks for keyboard navigation, contrast, and color-vision
  deficiencies.

The client must never infer scientific status from product availability alone.

## 10. Proposed Database Changes

No migration is applied in Milestone 1.

The existing tables should be extended rather than replaced:

- `model_definitions`: stable model identity, owner, scientific references,
  license, statefulness, and operational status.
- `model_versions`: executable/container digest, upstream commit or release,
  approved configuration schema, and effective dates.
- `processing_configs`: immutable serialized configuration plus checksum.
- `model_run_inputs`: one row per run input with source service, asset,
  variable, unit, checksum, acquisition time, and role.
- `model_run_outputs`: one row per output linking `model_runs`,
  `forecast_fields`, and `dataset_assets`.
- `model_state_artifacts`: warm-state origin, time coverage, checksum, and cold
  start reason.
- `validation_runs` and `validation_metrics`: reference identity, comparison
  grid, sample counts, bias, MAE, RMSE, correlation, coverage, class agreement,
  and pass/fail criteria.

Foreign keys and uniqueness constraints must prevent an output from being
published without a model version, immutable configuration, valid time, and
input lineage.

## 11. Risks

| Severity | Risk | Required control |
| --- | --- | --- |
| Critical | Models 2-4 are unnamed | Do not implement until approved scientific definitions are provided |
| Critical | Local RISICO may be mistaken for CIMA operational output | Separate identifiers, authority badges, and API metadata |
| Critical | Exact Lebanon operational fuel and PPF inputs are missing | Obtain licensed numerical inputs or complete local calibration and validation |
| High | Screenshots/WMS tiles can create false parity confidence | Validate numerical coverages only |
| High | Warm-state gaps can invalidate DFMC and downstream outputs | Persist state lineage, detect gaps, and label cold starts |
| High | Research fuel crosswalk collapses susceptibility classes | Replace only with a documented, reviewed, and validated crosswalk |
| High | Local-volume storage is a single-host failure domain | Add versioned object storage, backup, restore tests, and retention |
| High | Combined operational-cycle task limits stage isolation | Split into idempotent stages with independent status |
| High | Development auth/CORS defaults may be unsafe in production | Fail closed, restrict origins, rotate secrets, and audit administrative actions |
| Medium | ECMWF rolling retention can prevent later reproducibility | Archive every used input with checksum and license metadata |
| Medium | NRT FIRMS data can contain temporary gaps | Retain confidence/source flags and use it as observation, not model truth |
| Medium | Large single-page frontend increases regression risk | Extract tested model/timeline/legend components incrementally |
| Medium | Dependency warnings indicate future compatibility work | Pin tested binary wheels and schedule dependency upgrades |

## 12. Phased Implementation Plan

### Milestone 1: audit and specification - complete

- Repository, services, schema, products, pipelines, UI, tests, and deployment
  inspected.
- RISICO authority boundaries and input gaps documented.
- Models 2-4 identified as unresolved placeholders.
- No scientific calculations or runtime behavior changed.
- Baseline verification: backend `51 passed`; frontend production build passed.

### Milestone 2: shared model foundation

- Approval gate: names and official methods for models 2-4 are supplied.
- Add immutable model/version/config/input/output/state lineage.
- Add stage-level jobs, validation records, and model-status API.
- Add frontend authority, provenance, freshness, and quality indicators.

### Milestone 3: RISICO production calibration

- Obtain or formally replace the authoritative Lebanon fuel, vegetation, PPF,
  grid, state, and forcing specifications.
- Freeze one reference cycle and valid time.
- Compare native and published outputs, then compare against an authorized
  numerical reference at identical coordinates and grid.
- Run retrospective validation against quality-controlled fire observations.
- Promote only after documented acceptance thresholds pass.

### Milestones 4-6: one approved model at a time

- Implement model 2, validate, and release independently.
- Implement model 3, validate, and release independently.
- Implement model 4, validate, and release independently.

Each model receives its own source adapters, preprocessing contract, versioned
configuration, execution image, tests, quality gates, and rollback path. No
model is allowed to block another model's schedule.

### Milestone 7: production hardening

- Object storage, backups, retention, monitoring, alerting, secret rotation,
  load tests, restore drills, runbooks, and operational ownership.

## 13. Exact Files Expected

Milestone 1 adds only:

- `docs/environmental_models_audit.md`

Expected shared-foundation files after approval:

- `backend/app/models/__init__.py`
- `backend/app/models/contracts.py`
- `backend/app/models/registry.py`
- `backend/app/models/lineage.py`
- `backend/app/models/validation.py`
- `backend/app/routers/models.py`
- `backend/app/product_registry.py`
- `backend/app/main.py`
- `backend/app/celery_app.py`
- `backend/app/worker.py`
- `backend/app/cli.py`
- `backend/migrations/024_model_registry_lineage.sql`
- `backend/tests/test_model_contracts.py`
- `backend/tests/test_model_lineage.py`
- `backend/tests/test_model_validation.py`
- `frontend/components/models/ModelRunSelector.tsx`
- `frontend/components/models/ModelStatusBadge.tsx`
- `frontend/components/models/ModelValidationDrawer.tsx`
- `frontend/pages/index.tsx`
- `frontend/styles/globals.css`
- `infra/docker-compose.yml`
- `backend/.env.example`
- `docs/model_integration_contract.md`
- `docs/operations/model_runbook.md`

Expected RISICO files to be modified, not duplicated:

- `backend/app/risico/adapter.py`
- `backend/app/risico/config.py`
- `backend/app/risico/fuel_map.py`
- `backend/app/risico/models.py`
- `backend/app/risico/official_inputs.py`
- `backend/app/risico/publication.py`
- `backend/app/risico/tasks.py`
- `backend/app/risico/validation.py`
- `backend/app/risico/parity.py`
- `backend/tests/test_official_risico_adapter.py`
- `backend/tests/test_official_risico_inputs.py`
- `backend/tests/test_risico_fuel_map.py`
- `backend/tests/test_risico_parity.py`
- `docs/risico_pipeline.md`
- `docs/risico_dewetra_parity.md`

Model-specific directories for models 2-4 will be named only after the model
identities are approved. Placeholder code directories will not be created.
