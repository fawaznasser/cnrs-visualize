# RISICO Lebanon model parity

## Scope

myDEWETRA is the visualization and dissemination platform. RISICO is the
stateful wildfire danger model. Matching a WMS image from myDEWETRA is not model
parity: the numerical engine, inputs, state, aggregation, and portrayal must all
match.

The local pipeline executes CIMA Foundation's open-source `risico-2023` release
`v1.0.6` at pinned commit `7b3dff7ace2f56b2048a8f7e341966f7bdfd3ab5`.
The generated model configuration selects its published `v2025` profile.

## Reproduced public components

1. The territory is divided into homogeneous cells with longitude, latitude,
   slope, aspect, and a fuel identifier.
2. Dynamic forcing includes air temperature, relative humidity, precipitation,
   10 m wind components, and snow cover.
3. Dead fine-fuel moisture is a state variable. In dry conditions it approaches
   equilibrium moisture at a fuel-dependent response rate. Rain increases it up
   to fuel-dependent saturation.
4. Potential rate of spread is computed from nominal fuel spread rate, the
   moisture response, and the maximum combined wind-topography contribution.
5. Potential fire-line intensity combines rate of spread, dead/live fuel load,
   heating value, and dead/live moisture.
6. Native products remain separate: DFMC (`dffm`), ROS (`V`), FLI (`I`), and
   wind-topography effect (`W`).
7. Native daily summaries use eight tri-hourly fields. DFFM P50 averages each
   pixel's 12 driest hours, ROS P50 averages its 12 highest-danger hours, and
   the MEAN variants average all 24 hours.
8. Administrative AGGR products pool the eight tri-hourly zone-cell values.
   P50, P75, and P90 average the highest 50%, 25%, and 10% respectively; MEAN
   averages the complete pool. This is distinct from averaging percentile
   cutoffs calculated independently for each frame.

## Inputs that are not authoritative yet

The following inputs are required before the output can be called an exact
`RISICO LIBANO` operational reproduction:

- the Lebanon fuel map used by CIMA/CNRS, including vegetation family and
  low/medium/high susceptibility for every model cell;
- the operational vegetation parameter table if it differs from the published
  2025 table;
- the model grid, DEM source and processing rules used by the operational run;
- the weather model, run/cycle selection, interpolation, bias correction, and
  precipitation accumulation rules;
- the initialized and continuously persisted DFMC/snow state;
- any seasonal probability-of-ignition (PPF) grids;
- the exact model release/profile used by the current Lebanon service;
- operational class thresholds, palettes, daily aggregation timezone, and
  administrative aggregation rules;
- numerical reference rasters for parity testing. WMS PNG tiles are not enough
  because styling destroys the original values.

## Current research substitutions

- ESA WorldCover is mapped to medium-susceptibility fuel classes. WorldCover
  does not distinguish broadleaf from conifer trees and cannot derive the three
  susceptibility levels.
- ECMWF Open is used as meteorological forcing.
- Published 2025 fuel parameters are used.
- The legacy CNRS weighted 0-100 composite is retained for compatibility but is
  explicitly labeled research/unvalidated. It is not a native RISICO index.

## Acceptance test for exact parity

For a shared model cycle and valid time, obtain authorized numerical reference
rasters for DFMC, ROS, FLI, and W. Reproject the local and reference rasters to
the same grid and compare valid cells using bias, MAE, RMSE, correlation, class
agreement, and spatial coverage. Exact operational-equivalence labels must not
be enabled until input provenance matches and agreed tolerances pass over both
fire and non-fire seasons.

## Primary references

- CIMA Foundation, `risico-2023`: https://github.com/CIMAFoundation/risico-2023
- Perello et al. (2025), DOI `10.1071/WF25023`:
  https://unige.iris.cineca.it/retrieve/d6ed05ab-0704-4b59-9940-1cd9a1bab07f/WF25023.pdf
- CIMA SEALACOM project:
  https://www.cimafoundation.org/progetto/sealacom/
