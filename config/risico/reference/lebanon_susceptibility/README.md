# Lebanon susceptibility fuel-map reference package

This directory contains selected inputs supplied from the QGIS project
`15_susc_plugin_lebabon`. They are retained as reference and validation inputs;
they are not enabled as operational RISICO inputs until their provenance and
fuel-class crosswalk are reviewed.

## Selected inputs

- `vegetation_classes_epsg3035.tif`: Lebanon categorical land-cover raster,
  100 m, EPSG:3035, source classes 100 through 6900.
- `vegetation_to_fuel_lebanon.xlsx`: source-class lookup used by the QGIS
  susceptibility workflow. It aggregates vegetation classes into four fuel
  susceptibility classes and marks non-burnable classes.
- `dem_epsg3035_float32.tif`: 100 m Float32 elevation model used by the QGIS
  project.
- `historical_fires/fires.*`: 148 historical fire polygons. All shapefile
  sidecar files must remain together.
- `hazard_map_project.qgz`: original QGIS project retained for workflow and
  portrayal inspection.

## Deliberately excluded

- The duplicate Int32 DEM.
- Archived RAR distributions and duplicate land-cover vectors.
- Generated `Hazard_output*` rasters, which can be reproduced from the selected
  source raster and mapping.
- Climate normal rasters, which are susceptibility-model inputs rather than
  fuel-map inputs.

## Operational restriction

The lookup's aggregate classes mean grassland, low-flammability forest,
shrubland, and high-flammability forest. They are not RISICO vegetation IDs and
do not carry the physical fuel parameters required by the RISICO-2023 model.
Before operational use, each source class must be mapped to a reviewed RISICO
fuel class and parameter-table entry. Categorical rasters must always use
nearest-neighbour resampling.
