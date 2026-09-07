# Lebanon administrative boundaries

Local administrative polygons used by the independently generated
`RISICOLEBANON_AGGR` product.

| Dashboard resolution | Source layer | Features | CRS |
| --- | --- | ---: | --- |
| Mohafaza | `Mohafaza` | 8 | EPSG:32636 |
| Caza | `Caza` | 28 | EPSG:32636 |
| Cadast | `CF_Arabic`, stored as `Cadast` | 1,568 | EPSG:32636 |

Source package supplied by CNRS as `Administrative_UTM.zip` on 2026-08-03.
Only the portable shapefile components are retained. ArcGIS lock and spatial
index files are excluded because they are machine-specific or reproducible.

The pipeline reads these files directly, transforms geometries to EPSG:4326
for its internal boundary contract, records the source checksum in lineage,
and uses the configured Lebanon Atlas GeoJSON endpoints only if a local file
is absent.
