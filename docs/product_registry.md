# Product Registry

The product registry is the operational layer that sits between source datasets and the dashboard.

The approved source catalogue is maintained in
`backend/scripts/dewetra_data_stack.json`; see `docs/lebanon_dewetra_data_stack.md` for source-to-pipeline
mapping and status semantics.

It answers:

- what products exist
- whether they are raw or derived
- how often they update
- what they depend on
- which authoritative portrayal and legend apply to each product

## API

### `GET /products`

Returns:

- product definitions
- runtime registration state where applicable
- a DEWETRA-compatible portrayal profile (`layer_type`, `legend_type`, and interpolation)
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
- zonal statistics
- point time series
- raster math products

## Product Portrayal

The client does not expose generic Native, Smooth, Surface, Zones, or Contour modes. Each product
has one registry-owned portrayal, following the DEWETRA pattern of product-specific layer types and
legends. Continuous fields use bilinear interpolation; categorical products use nearest-neighbor
interpolation so class values are not invented between cells.

## Why this matters

Without a product layer, a system tends to mix:

- raw source assets
- analytical products
- alert outputs
- UI-specific visual layers

The registry keeps those concerns explicit and lets the platform evolve toward a national operational system instead of a collection of datasets and ad hoc scripts.
