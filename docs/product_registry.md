# Product Registry

The product registry is the operational layer that sits between source datasets and the dashboard.

It answers:

- what products exist
- whether they are raw or derived
- how often they update
- what they depend on
- how they should be visualized by default

## API

### `GET /products`

Returns:

- product definitions
- runtime registration state where applicable
- architecture blueprint summary

### `GET /products/{product_key}`

Returns a single product definition.

### `GET /system/architecture`

Returns the machine-readable architecture blueprint used by the product layer.

## Product Types

### Raw products

Examples:

- CHIRPS
- GFS
- GEFS
- ERA5
- IMERG
- GSMaP
- PERSIANN
- SCaMPR
- ECMWF Open
- GDPS
- ICON
- SMAP
- MODIS Snow
- VIIRS FAPAR
- ACMAD CDI
- Google Flood Status

### Derived products

Examples:

- precipitation cumulative windows
- classified zones
- filled contours
- zonal statistics
- point time series
- raster math products

## Why this matters

Without a product layer, a system tends to mix:

- raw source assets
- analytical products
- alert outputs
- UI-specific visual layers

The registry keeps those concerns explicit and lets the platform evolve toward a national operational system instead of a collection of datasets and ad hoc scripts.
