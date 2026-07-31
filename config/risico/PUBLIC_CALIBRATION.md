# Public RISICO calibration profile

The local RISICO engine is the public `CIMAFoundation/risico-2023` code, but the
Lebanon operational calibration used by CIMA is not published with that code.
The local product must therefore remain distinct from authoritative
`RISICO LIBANO`.

## Public inputs

- CIMA DDS WCS: numerical authoritative `RISICOLIBANO IPPF` frames used as
  calibration targets and withheld validation references.
- ECMWF Open Data: operational meteorological forcing.
- ESA WorldCover 2021: public fallback land cover.
- Copernicus DEM GLO-30: public elevation, slope, and aspect.
- NASA FIRMS: independent active-fire observations for event validation.
- CNRS Lebanon susceptibility inputs: local fuel/terrain source where their
  provenance and reuse conditions permit operational use.

## Fitted PPF workflow

`calibrate-risico-ppf` joins exact CIMA and local model frames by model run and
valid time. For stable summer and winter months it calculates:

```text
PPF proxy = authoritative CIMA IPPF / local unadjusted I
```

Factors are clipped to configured safety limits and reduced with the median
across runs. Unsupported cells use a median from the same local fuel class,
then the national median. A season without reference evidence remains at the
neutral multiplier `1`.

Spring and autumn frames are not fitted directly because the RISICO engine
linearly interpolates between the two stable seasonal fields.

```powershell
docker compose -f infra/docker-compose.yml run --rm --no-deps backend `
  python -m app.cli calibrate-risico-ppf
```

The command writes:

- `/data/processed/risico/calibration/public-reference-fitted/ppf.tif`
- `/data/processed/risico/calibration/public-reference-fitted/ppf.json`

Set `RISICO_PPF_PATH` to the TIFF only after reviewing the manifest and
validating on model runs excluded from calibration.

## Scientific status

This profile is a reproducible proxy and is **not CIMA-equivalent**. It can
reduce systematic spatial bias but cannot recover unpublished vegetation
parameters, initial state, weather preprocessing, or operational calibration.
Promotion requires multiple independent summer and winter runs, withheld-frame
parity reports, and FIRMS-based event validation.
