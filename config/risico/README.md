# RISICO vegetation research baseline

`vegetation_risico_2025_research.txt` transcribes the fuel parameters published in:

Perello et al. (2025), "Fuel-aware forest fire danger rating system RISICO:
a comparative study for Italy", International Journal of Wildland Fire 34,
WF25023, DOI `10.1071/WF25023`.

Source:
https://unige.iris.cineca.it/retrieve/d6ed05ab-0704-4b59-9940-1cd9a1bab07f/WF25023.pdf

The table contains the 12 RISICO fuel classes:

- `G1-G3`: grasslands and croplands
- `B1-B3`: broadleaf vegetation
- `S1-S3`: shrubs
- `C1-C3`: conifers

The numeric suffix denotes low, medium, or high wildfire susceptibility. Values
missing from the publication are represented with the official executable's
`NODATAVAL` value, `-9999`. `use_ndvi` is false because the paper describes
satellite vegetation-index integration as future work.

## Operational restriction

This file is a research baseline, not a validated Lebanon configuration. The
paper's fuel parameters can be parsed by the official RISICO executable, but the
Lebanon spatial crosswalk is still required.

ESA WorldCover alone is insufficient because:

- class 10 combines broadleaf and conifer tree cover;
- it does not assign low, medium, or high wildfire susceptibility;
- its shrub and crop classes do not describe fuel height, density, or understory.

Do not set `RISICO_VEGETATION_PATH` to this file for public operational forecasts
until the spatial mapping is reviewed against Lebanon's national Prometheus fuel
map, combustibility map, historical burned areas, and local expert knowledge.

Relevant Lebanon sources:

- University of Balamand / Lebanon Reforestation Initiative national fuel and
  combustibility mapping, 2013-2015.
- Mitri, Jazi, and McWethy (2015), "Assessment of Wildfire Risk in Lebanon Using
  Geographic Object-Based Image Analysis".
- Firewise Lebanon guidelines describing Prometheus fuel classes 1-7.

The production mapping remains in `config/fuel_mapping.yaml` and deliberately
fails closed until each encountered land-cover class has a validated RISICO ID.
