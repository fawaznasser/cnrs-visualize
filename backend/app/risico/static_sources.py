import math
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse

import numpy as np
import rasterio
import requests
from rasterio.warp import Resampling, calculate_default_transform, reproject

from app.risico.errors import ErrorCategory, PipelineError


WORLDCOVER_BASE_URL = (
    "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map"
)
COPERNICUS_DEM_BASE_URL = (
    "https://copernicus-dem-30m.s3.eu-central-1.amazonaws.com"
)
JRC_GSW_BASE_URL = (
    "https://storage.googleapis.com/global-surface-water/"
    "downloads2021/occurrence"
)
JRC_GSW_VERSION = "v1_4_2021"
LRI_ARCGIS_OWNER = "Lebanon Reforestation Initiative"
LRI_WILDFIRE_WEBMAP_URL = (
    "https://www.arcgis.com/apps/mapviewer/index.html"
    "?webmap=2246cb8d0b024e74856f734b5d41400b"
)


@dataclass(frozen=True)
class StaticLegendClass:
    label: str
    color: str
    values: tuple[str, ...]


@dataclass(frozen=True)
class PublicStaticLayer:
    key: str
    title: str
    provider: str
    service_url: str
    tile_url: str
    item_id: str
    extent: tuple[float, float, float, float]
    min_zoom: int
    max_zoom: int
    legend: tuple[StaticLegendClass, ...]
    usage: str
    model_ready: bool
    license: str | None
    source_page: str
    notes: str

    def as_dict(self) -> dict:
        return asdict(self)


LRI_FUEL_TYPE_LAYER = PublicStaticLayer(
    key="lri_fuel_type",
    title="Lebanon Prometheus Fuel Type Map",
    provider=LRI_ARCGIS_OWNER,
    service_url=(
        "https://tiles.arcgis.com/tiles/goJndOT13cHtL5ZO/arcgis/rest/services/"
        "FuelTypeMap/MapServer"
    ),
    tile_url=(
        "https://tiles.arcgis.com/tiles/goJndOT13cHtL5ZO/arcgis/rest/services/"
        "FuelTypeMap/MapServer/tile/{z}/{y}/{x}"
    ),
    item_id="5e89461a3e434dbbb0a5b727469c6074",
    extent=(35.1038686195295, 33.0546847167341, 36.6166322811306, 34.6913528157525),
    min_zoom=9,
    max_zoom=16,
    legend=(
        StaticLegendClass("Agricultural Land", "#006000", ("Agricultural land",)),
        StaticLegendClass("No Fuel", "#FFEBBE", ("No Fuel",)),
        StaticLegendClass("Fuel Type 1", "#FF1F00", ("Fuel type 1",)),
        StaticLegendClass("Fuel Type 2", "#FF6E00", ("Fuel type 2",)),
        StaticLegendClass("Fuel Type 3", "#FFA600", ("Fuel type 3",)),
        StaticLegendClass("Fuel Type 4", "#FFE600", ("Fuel type 4",)),
        StaticLegendClass("Fuel Type 5", "#D6E600", ("Fuel type 5",)),
        StaticLegendClass("Fuel Type 6 & 7", "#8AB500", ("Fuel type 6&7",)),
    ),
    usage="visualization_only",
    model_ready=False,
    license=None,
    source_page=LRI_WILDFIRE_WEBMAP_URL,
    notes=(
        "Public cached ArcGIS tiles. Bulk export is disabled and no reuse license "
        "or raw categorical raster is published. Obtain written authorization and "
        "the original GIS dataset before using this layer as a RISICO model input."
    ),
)

LRI_COMBUSTIBILITY_LAYER = PublicStaticLayer(
    key="lri_combustibility",
    title="Lebanon Combustibility Map",
    provider=LRI_ARCGIS_OWNER,
    service_url=(
        "https://tiles.arcgis.com/tiles/goJndOT13cHtL5ZO/arcgis/rest/services/"
        "Combustibility_map/MapServer"
    ),
    tile_url=(
        "https://tiles.arcgis.com/tiles/goJndOT13cHtL5ZO/arcgis/rest/services/"
        "Combustibility_map/MapServer/tile/{z}/{y}/{x}"
    ),
    item_id="476164be91414a198d1d9e262be5a3d3",
    extent=(35.1039381203864, 33.0547530249197, 36.616727241141, 34.6912743526676),
    min_zoom=9,
    max_zoom=16,
    legend=(
        StaticLegendClass("Agriculture", "#006000", ("Agriculture",)),
        StaticLegendClass("No Combustibility", "#FFEBBE", ("No combustibility",)),
        StaticLegendClass("Low Combustibility", "#C5DC00", ("Low combustibility",)),
        StaticLegendClass(
            "Moderate Combustibility",
            "#FFD900",
            ("Moderate combustibility",),
        ),
        StaticLegendClass("High Combustibility", "#FF8400", ("High combustibility",)),
        StaticLegendClass(
            "Very High Combustibility",
            "#FF2400",
            ("Very high combustibility",),
        ),
    ),
    usage="visualization_only",
    model_ready=False,
    license=None,
    source_page=LRI_WILDFIRE_WEBMAP_URL,
    notes=(
        "Public cached ArcGIS tiles. This is a susceptibility/combustibility layer, "
        "not a substitute for the categorical fuel raster required by RISICO."
    ),
)


def lri_wildfire_layers() -> tuple[PublicStaticLayer, ...]:
    return LRI_FUEL_TYPE_LAYER, LRI_COMBUSTIBILITY_LAYER


def _local_cog_tile_url(path: Path, **style) -> str:
    params = {"url": f"file://{path.as_posix()}", **style}
    return (
        "/titiler/cog/tiles/WebMercatorQuad/{z}/{x}/{y}.png?"
        + urlencode(params, quote_via=quote)
    )


def cnrs_local_wildfire_layers(data_root: Path) -> tuple[PublicStaticLayer, ...]:
    """Return locally generated, renderable static layers that currently exist."""
    fuel_path = data_root / "cog" / "cnrs-lebanon-fuel-classes.tif"
    elevation_path = data_root / "cog" / "cnrs-lebanon-elevation.tif"
    layers: list[PublicStaticLayer] = []
    if fuel_path.exists():
        colormap = {
            "0": [0, 0, 0, 0],
            "1": [46, 125, 50, 230],
            "2": [11, 102, 35, 235],
            "3": [242, 207, 69, 225],
            "4": [217, 121, 37, 235],
            "255": [0, 0, 0, 0],
        }
        layers.append(
            PublicStaticLayer(
                key="cnrs_lebanon_fuel_classes",
                title="CNRS Lebanon Fuel Classes",
                provider="CNRS Lebanon susceptibility project",
                service_url="/titiler",
                tile_url=_local_cog_tile_url(
                    fuel_path,
                    colormap=json.dumps(colormap, separators=(",", ":")),
                    resampling="nearest",
                ),
                item_id="cnrs-lebanon-fuel-classes",
                extent=(34.9, 33.0, 36.7, 34.8),
                min_zoom=6,
                max_zoom=16,
                legend=(
                    StaticLegendClass("Non-fuel / excluded", "transparent", ("0",)),
                    StaticLegendClass("Broadleaf fuel (B2)", "#2e7d32", ("1",)),
                    StaticLegendClass("Conifer fuel (C2)", "#0b6623", ("2",)),
                    StaticLegendClass("Grass and crop fuel (G2)", "#f2cf45", ("3",)),
                    StaticLegendClass("Shrub fuel (S2)", "#d97925", ("4",)),
                ),
                usage="research_model_input",
                model_ready=False,
                license=None,
                source_page="/api/risico/static/wildfire-layers",
                notes=(
                    "Generated from the supplied 2022 Lebanon vegetation classes "
                    "using the explicit CNRS research crosswalk. Nearest-neighbour "
                    "resampling preserves categorical fuel classes."
                ),
            )
        )
    if elevation_path.exists():
        layers.append(
            PublicStaticLayer(
                key="cnrs_lebanon_elevation",
                title="CNRS Lebanon Terrain Baseline",
                provider="CNRS Lebanon susceptibility project",
                service_url="/titiler",
                tile_url=_local_cog_tile_url(
                    elevation_path,
                    colormap_name="terrain",
                    rescale="-25,3100",
                    resampling="bilinear",
                ),
                item_id="cnrs-lebanon-elevation",
                extent=(34.9, 33.0, 36.7, 34.8),
                min_zoom=6,
                max_zoom=16,
                legend=(
                    StaticLegendClass("Low terrain", "#2c7bb6", ("-25-500 m",)),
                    StaticLegendClass("Mid elevation", "#abd9e9", ("500-1500 m",)),
                    StaticLegendClass("High terrain", "#fdae61", ("1500-2500 m",)),
                    StaticLegendClass("Mountain summits", "#7f3b08", (">2500 m",)),
                ),
                usage="terrain_model_input",
                model_ready=True,
                license=None,
                source_page="/api/risico/static/wildfire-layers",
                notes=(
                    "Supplied 100 m Float32 DEM. The model derives metric slope and "
                    "aspect from this raster; map rendering is continuous only."
                ),
            )
        )
    return tuple(layers)


def reproject_local_raster(
    source_path: Path,
    destination: Path,
    *,
    destination_crs: str = "EPSG:4326",
    resampling: Resampling = Resampling.nearest,
) -> Path:
    """Normalize a local raster while preserving its native approximate resolution."""
    with rasterio.open(source_path) as source:
        if source.crs is None:
            raise PipelineError(
                ErrorCategory.CRS_TRANSFORM_FAILED,
                f"Local raster has no CRS: {source_path}",
            )
        transform, width, height = calculate_default_transform(
            source.crs,
            destination_crs,
            source.width,
            source.height,
            *source.bounds,
        )
        profile = source.profile.copy()
        profile.update(
            crs=destination_crs,
            transform=transform,
            width=width,
            height=height,
            compress="deflate",
            tiled=True,
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(destination, "w", **profile) as target:
            for band_index in range(1, source.count + 1):
                reproject(
                    source=rasterio.band(source, band_index),
                    destination=rasterio.band(target, band_index),
                    src_transform=source.transform,
                    src_crs=source.crs,
                    src_nodata=source.nodata,
                    dst_transform=transform,
                    dst_crs=destination_crs,
                    dst_nodata=source.nodata,
                    resampling=resampling,
                )
            target.update_tags(
                source_path=str(source_path),
                categorical=str(resampling == Resampling.nearest).lower(),
                resampling=resampling.name,
            )
    return destination


def _hemisphere(value: int, positive: str, negative: str, width: int) -> str:
    return f"{positive if value >= 0 else negative}{abs(value):0{width}d}"


def _integer_tiles(
    bbox: tuple[float, float, float, float],
) -> list[tuple[int, int]]:
    west, south, east, north = bbox
    return [
        (lat, lon)
        for lat in range(math.floor(south), math.ceil(north))
        for lon in range(math.floor(west), math.ceil(east))
    ]


def copernicus_dem_urls(
    bbox: tuple[float, float, float, float],
) -> list[str]:
    urls = []
    for lat, lon in _integer_tiles(bbox):
        lat_id = _hemisphere(lat, "N", "S", 2)
        lon_id = _hemisphere(lon, "E", "W", 3)
        name = f"Copernicus_DSM_COG_10_{lat_id}_00_{lon_id}_00_DEM"
        urls.append(f"{COPERNICUS_DEM_BASE_URL}/{name}/{name}.tif")
    return urls


def worldcover_urls(
    bbox: tuple[float, float, float, float],
) -> list[str]:
    west, south, east, north = bbox
    tiles: set[tuple[int, int]] = set()
    for lat, lon in _integer_tiles(bbox):
        tiles.add((math.floor(lat / 3) * 3, math.floor(lon / 3) * 3))
    return [
        (
            f"{WORLDCOVER_BASE_URL}/ESA_WorldCover_10m_2021_v200_"
            f"{_hemisphere(lat, 'N', 'S', 2)}"
            f"{_hemisphere(lon, 'E', 'W', 3)}_Map.tif"
        )
        for lat, lon in sorted(tiles)
    ]


def jrc_surface_water_urls(
    bbox: tuple[float, float, float, float],
) -> list[str]:
    """Return the version-pinned 10-degree JRC occurrence tiles for a bbox."""
    def coordinate(value: int, positive: str, negative: str) -> str:
        return f"{abs(value)}{positive if value >= 0 else negative}"

    west, south, east, north = bbox
    lon_starts = range(
        math.floor(west / 10) * 10,
        math.ceil(east / 10) * 10,
        10,
    )
    lat_bottoms = range(
        math.floor(south / 10) * 10,
        math.ceil(north / 10) * 10,
        10,
    )
    return [
        (
            f"{JRC_GSW_BASE_URL}/occurrence_"
            f"{coordinate(lon, 'E', 'W')}_"
            f"{coordinate(lat_bottom + 10, 'N', 'S')}"
            f"{JRC_GSW_VERSION}.tif"
        )
        for lat_bottom in lat_bottoms
        for lon in lon_starts
    ]


def build_jrc_surface_water_mask(
    *,
    tile_paths: list[Path],
    reference_path: Path,
    destination: Path,
    occurrence_threshold: int = 50,
) -> Path:
    """Align JRC occurrence to a reference grid and classify persistent water."""
    if not 1 <= occurrence_threshold <= 100:
        raise ValueError("occurrence_threshold must be between 1 and 100")
    if not tile_paths:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            "No JRC Global Surface Water tiles were provided",
        )

    with rasterio.open(reference_path) as reference:
        profile = reference.profile.copy()
        shape = (reference.height, reference.width)
        maximum_occurrence = np.zeros(shape, dtype=np.uint8)
        observed = np.zeros(shape, dtype=bool)

        for tile_path in tile_paths:
            with rasterio.open(tile_path) as source:
                aligned = np.full(shape, 255, dtype=np.uint8)
                reproject(
                    source=rasterio.band(source, 1),
                    destination=aligned,
                    src_transform=source.transform,
                    src_crs=source.crs,
                    src_nodata=255,
                    dst_transform=reference.transform,
                    dst_crs=reference.crs,
                    dst_nodata=255,
                    resampling=Resampling.nearest,
                )
                valid = aligned <= 100
                maximum_occurrence[valid] = np.maximum(
                    maximum_occurrence[valid],
                    aligned[valid],
                )
                observed |= valid

        water_mask = (
            observed & (maximum_occurrence >= occurrence_threshold)
        ).astype(np.uint8)
        profile.update(
            count=1,
            dtype="uint8",
            nodata=0,
            compress="deflate",
            tiled=True,
            photometric="minisblack",
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(destination, "w", **profile) as target:
            target.write(water_mask, 1)
            target.update_tags(
                source="EC JRC/Google Global Surface Water",
                source_version=JRC_GSW_VERSION,
                source_variable="occurrence",
                occurrence_threshold_percent=occurrence_threshold,
                categorical="true",
                resampling="nearest",
            )
    return destination


def download_public_tiles(
    urls: list[str],
    output_directory: Path,
    *,
    timeout_seconds: int = 120,
) -> list[Path]:
    output_directory.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for url in urls:
        destination = output_directory / Path(urlparse(url).path).name
        if destination.exists() and destination.stat().st_size > 1024:
            paths.append(destination)
            continue
        partial = destination.with_suffix(destination.suffix + ".part")
        try:
            with requests.get(url, stream=True, timeout=timeout_seconds) as response:
                if response.status_code == 404:
                    continue
                response.raise_for_status()
                with partial.open("wb") as target:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            target.write(chunk)
        except requests.RequestException as exc:
            partial.unlink(missing_ok=True)
            raise PipelineError(
                ErrorCategory.SOURCE_UNAVAILABLE,
                f"Public static tile download failed for {url}: {exc}",
                retryable=True,
            ) from exc
        if partial.stat().st_size <= 1024:
            partial.unlink(missing_ok=True)
            raise PipelineError(
                ErrorCategory.CORRUPT_FILE,
                f"Downloaded static tile is empty: {url}",
            )
        partial.replace(destination)
        paths.append(destination)
    if not paths:
        raise PipelineError(
            ErrorCategory.PRODUCT_NOT_FOUND,
            "No public static tiles intersect the configured area",
        )
    return paths
