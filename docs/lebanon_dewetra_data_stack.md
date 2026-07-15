# Lebanon DEWETRA Data Stack

The operational product catalogue is sourced from `Lebanon_DEWETRA_Data_Stack.xlsx` and stored in
`backend/scripts/dewetra_data_stack.json`. The JSON file is the machine-readable source manifest;
the workbook remains the planning and review artifact.

## Status Semantics

- `operational`: a registered dataset has at least one catalogued asset.
- `waiting_for_data`: the dataset exists but currently has no assets.
- `pipeline_not_registered`: a runtime service is mapped, but its dataset is not registered.
- `access_required`: the product requires an account, token, agreement, or national data feed.
- `planned`: the product is in the approved stack but has no implemented pipeline yet.
- `available_on_demand`: an implemented derived endpoint computes the product when requested.

Catalogue inclusion is not evidence that a source is live. Availability is derived from PostGIS
dataset and asset state on every `/products` request.

## V1 Source Stack

| Group | Product | Runtime mapping |
| --- | --- | --- |
| Observation | IMERG Late | `door_imerg_refresher` |
| Observation | H SAF H61B | Access and product-specific ingestion required |
| Climatology | CHIRPS Daily | `door_chirps_refresher` |
| Reanalysis | ERA5-Land | Planned; current `door_era5_refresher` is ERA5 precipitation |
| Soil moisture | SMAP SPL4SMGP | `door_smap_refresher` |
| Forecast | ECMWF IFS | `door_ecmwf_open_refresher` |
| Forecast | ECMWF ENS | Planned ensemble pipeline |
| Forecast | GFS | `door_gfs_refresher` |
| Forecast | GEFS | `door_gefs_refresher` |
| Fire | VIIRS 375 m Active Fire | FIRMS API access and incident pipeline required |
| Snow | MOD10A1 / MYD10A1 | `door_modis_refresher` currently implements Terra snow |
| Static | MCD12 Land Cover | Planned Earthdata pipeline |
| Static | DEM, basins and rivers | Planned conditioned terrain baseline |
| Exposure | Population, roads and facilities | Planned WorldPop/OSM/national baseline |
| Local sensors | Rain and river gauges | National/partner feed required |

## Derived Stack

The registry includes rolling precipitation, basin rainfall, return periods, product disagreement,
soil saturation, ensemble exceedance probability, forecast confidence, SPI, SPEI, vegetation
condition, fire weather, fire incident scoring, snow fraction, snowmelt risk, and exposure summaries.
Only existing cumulative, raster-math, zonal-statistics, and point-series paths are reported as
available. Generated zone and contour render products are retired from the dashboard; source and
derived layers use their registry-owned product portrayal. Remaining indicators stay `planned`
until their calculations and validation tests are implemented.

## API

- `GET /products` returns all source and derived definitions plus current runtime state.
- `GET /products/stack/summary` returns catalogue and readiness counts.
- `GET /products/{product_key}` returns one source or derived product definition.

## Operational Rule

Do not trigger a public warning from one raw satellite pixel. Alert logic must combine observed
intensity, antecedent conditions, forecast probability, basin or susceptibility context, exposure,
and at least one quality-control or ground-validation signal.
