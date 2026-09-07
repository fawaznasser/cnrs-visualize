from pathlib import Path

import numpy as np
import pytest
import xarray as xr
import rasterio
from rasterio.transform import from_origin

from app.risico.official_inputs import (
    OfficialStaticInputs,
    build_official_static_inputs,
    prepare_official_weather,
    resolve_state_prefix,
    write_official_config,
)
from app.risico.errors import ErrorCategory, PipelineError
from app.risico.static_sources import (
    copernicus_dem_urls,
    lri_wildfire_layers,
    worldcover_urls,
)
from app.risico.publication import _repair_internal_grid_gaps, _write_slice


def _runtime_config_path(name: str) -> Path:
    roots = (Path(__file__).resolve().parents[2], Path(__file__).resolve().parents[1])
    return next(
        root / "config" / "risico" / name
        for root in roots
        if (root / "config" / "risico" / name).exists()
    )


def test_public_static_urls_cover_lebanon_bbox():
    bbox = (34.5, 32.8, 37.0, 35.2)
    dem_urls = copernicus_dem_urls(bbox)
    worldcover = worldcover_urls(bbox)
    assert any("N33_00_E035_00" in url for url in dem_urls)
    assert any("N33E033" in url for url in worldcover)
    assert any("N30E036" in url for url in worldcover)


def test_lri_wildfire_layers_expose_exact_public_tile_contract():
    layers = {layer.key: layer for layer in lri_wildfire_layers()}
    fuel = layers["lri_fuel_type"]
    combustibility = layers["lri_combustibility"]

    assert fuel.tile_url.endswith("/tile/{z}/{y}/{x}")
    assert [entry.label for entry in fuel.legend][-2:] == [
        "Fuel Type 5",
        "Fuel Type 6 & 7",
    ]
    assert fuel.legend[2].color == "#FF1F00"
    assert combustibility.legend[-1].color == "#FF2400"
    assert not fuel.model_ready
    assert fuel.license is None


def test_official_config_uses_real_risico_contract(tmp_path):
    static = OfficialStaticInputs(
        cells_path=tmp_path / "cells.txt",
        grid_path=tmp_path / "grid.txt",
        vegetation_path=tmp_path / "vegetation.txt",
        cell_count=1,
    )
    ppf = tmp_path / "ppf.txt"
    ppf.write_text("1 1\n", encoding="ascii")
    path = write_official_config(
        static=static,
        ppf_path=ppf,
        state_prefix=tmp_path / "state" / "state0_",
        output_directory=tmp_path / "output",
        config_path=tmp_path / "config.yml",
        output_variables=("dffm", "V", "I", "meteoIndex2"),
    )
    text = path.read_text(encoding="utf-8")
    assert "type: RISICO" in text
    assert "internal_name: T" in text
    assert "name: temperature_2m" in text
    assert "model_version: v2025" in text
    assert f"ppf_file: {ppf}" in text
    assert "warm_state_hour: 0" in text
    assert "warm_state_lag_days: 1" in text


def test_official_config_rejects_impossible_warm_state_hour(tmp_path):
    static = OfficialStaticInputs(
        cells_path=tmp_path / "cells.txt",
        grid_path=tmp_path / "grid.txt",
        vegetation_path=tmp_path / "vegetation.txt",
        cell_count=1,
    )

    with pytest.raises(PipelineError) as error:
        write_official_config(
            static=static,
            state_prefix=tmp_path / "state" / "state0_",
            output_directory=tmp_path / "output",
            config_path=tmp_path / "config.yml",
            output_variables=("I",),
            warm_state_hour=24,
        )

    assert error.value.category == ErrorCategory.CONFIGURATION_ERROR


def test_cold_start_state_is_isolated_by_model_run(tmp_path):
    first = resolve_state_prefix(
        data_root=tmp_path,
        fuel_profile="fuel-v1",
        run_key="20260721T000000Z",
        mode="cold_start",
    )
    second = resolve_state_prefix(
        data_root=tmp_path,
        fuel_profile="fuel-v1",
        run_key="20260722T000000Z",
        mode="cold_start",
    )

    assert first != second
    assert "risico-cold-start" in str(first)


def test_forecast_chain_state_is_explicitly_experimental(tmp_path):
    state = resolve_state_prefix(
        data_root=tmp_path,
        fuel_profile="fuel-v1",
        run_key="20260721T000000Z",
        mode="forecast_chain_experimental",
    )

    assert "risico-experimental" in str(state)
    assert "20260721T000000Z" not in str(state)


def test_prepare_weather_rejects_missing_precipitation(tmp_path):
    source = tmp_path / "normalized.nc"
    destination = tmp_path / "official.nc"
    time = [np.datetime64("2026-07-16T00:00:00")]
    dataset = xr.Dataset(
        {
            "temperature_2m": (("time", "latitude", "longitude"), [[[30.0]]]),
            "relative_humidity_2m": (("time", "latitude", "longitude"), [[[40.0]]]),
            "u_wind_10m": (("time", "latitude", "longitude"), [[[2.0]]]),
            "v_wind_10m": (("time", "latitude", "longitude"), [[[1.0]]]),
        },
        coords={"time": time, "latitude": [33.9], "longitude": [35.5]},
    )
    dataset.to_netcdf(source)
    with pytest.raises(PipelineError, match="total_precipitation"):
        prepare_official_weather(source, destination)


def test_prepare_weather_uses_date_only_epoch_for_12z_cycle(tmp_path):
    source = tmp_path / "normalized-12z.nc"
    destination = tmp_path / "official-12z.nc"
    dataset = xr.Dataset(
        {
            "temperature_2m": (("time", "latitude", "longitude"), [[[30.0]]]),
            "relative_humidity_2m": (("time", "latitude", "longitude"), [[[40.0]]]),
            "u_wind_10m": (("time", "latitude", "longitude"), [[[2.0]]]),
            "v_wind_10m": (("time", "latitude", "longitude"), [[[1.0]]]),
            "total_precipitation": (("time", "latitude", "longitude"), [[[0.0]]]),
        },
        coords={
            "time": [np.datetime64("2026-07-19T12:00:00")],
            "latitude": [33.9],
            "longitude": [35.5],
        },
    )
    dataset.to_netcdf(source)

    run_time = prepare_official_weather(source, destination)

    assert run_time.hour == 12
    with xr.open_dataset(destination, decode_times=False) as prepared:
        assert prepared["time"].attrs["units"] == "hours since 2026-07-19"
        assert prepared["time"].values.tolist() == [12]


def test_prepare_weather_interpolates_continuous_fields_to_risico_grid(tmp_path):
    source = tmp_path / "normalized-grid.nc"
    destination = tmp_path / "official-grid.nc"
    target_grid = tmp_path / "target-grid.tif"
    values = np.asarray([[[0.0, 10.0], [20.0, 30.0]]], dtype="float32")
    dataset = xr.Dataset(
        {
            "temperature_2m": (("time", "latitude", "longitude"), values),
            "relative_humidity_2m": (("time", "latitude", "longitude"), values + 30),
            "u_wind_10m": (("time", "latitude", "longitude"), values + 1),
            "v_wind_10m": (("time", "latitude", "longitude"), values + 2),
            "total_precipitation": (
                ("time", "latitude", "longitude"),
                np.zeros_like(values),
            ),
        },
        coords={
            "time": [np.datetime64("2026-07-21T00:00:00")],
            "latitude": [33.5, 34.5],
            "longitude": [35.0, 36.0],
        },
    )
    dataset.to_netcdf(source)
    with rasterio.open(
        target_grid,
        "w",
        driver="GTiff",
        height=3,
        width=3,
        count=1,
        dtype="uint8",
        crs="EPSG:4326",
        transform=from_origin(34.75, 34.75, 0.5, 0.5),
        nodata=0,
    ) as target:
        target.write(np.ones((3, 3), dtype="uint8"), 1)

    prepare_official_weather(source, destination, target_grid_path=target_grid)

    with xr.open_dataset(destination) as prepared:
        assert prepared.sizes["y"] == 3
        assert prepared.sizes["x"] == 3
        assert prepared.attrs["risico_spatial_interpolation"] == "bilinear"
        assert prepared["temperature_2m"].isel(time=0, y=1, x=1).item() == 15.0


def test_prepare_weather_accepts_an_already_aligned_risico_grid(tmp_path):
    source = tmp_path / "stored-official-grid.nc"
    destination = tmp_path / "prepared-official-grid.nc"
    target_grid = tmp_path / "target-grid.tif"
    transform = from_origin(34.75, 34.75, 0.5, 0.5)
    with rasterio.open(
        target_grid,
        "w",
        driver="GTiff",
        height=3,
        width=3,
        count=1,
        dtype="uint8",
        crs="EPSG:4326",
        transform=transform,
        nodata=0,
    ) as target:
        target.write(np.ones((3, 3), dtype="uint8"), 1)
    longitudes = np.asarray([35.0, 35.5, 36.0], dtype="float32")
    latitudes = np.asarray([34.5, 34.0, 33.5], dtype="float32")
    longitude_grid, latitude_grid = np.meshgrid(longitudes, latitudes)
    values = np.ones((1, 3, 3), dtype="float32")
    dataset = xr.Dataset(
        {
            "temperature_2m": (("time", "y", "x"), values * 30),
            "relative_humidity_2m": (("time", "y", "x"), values * 40),
            "u_wind_10m": (("time", "y", "x"), values * 2),
            "v_wind_10m": (("time", "y", "x"), values),
            "total_precipitation": (
                ("time", "y", "x"),
                np.zeros_like(values),
            ),
        },
        coords={
            "time": [np.datetime64("2026-07-21T00:00:00")],
            "latitude": (("y", "x"), latitude_grid),
            "longitude": (("y", "x"), longitude_grid),
        },
    )
    dataset.to_netcdf(source)

    prepare_official_weather(source, destination, target_grid_path=target_grid)

    with xr.open_dataset(destination) as prepared:
        assert prepared.attrs["risico_spatial_interpolation"] == "already_aligned"
        assert prepared["temperature_2m"].shape == (1, 3, 3)


def test_prepare_weather_interpolates_a_stored_rectilinear_mesh(tmp_path):
    source = tmp_path / "stored-coarse-grid.nc"
    destination = tmp_path / "prepared-grid.nc"
    target_grid = tmp_path / "target-grid.tif"
    source_latitudes = np.asarray([33.5, 34.5], dtype="float32")
    source_longitudes = np.asarray([35.0, 36.0], dtype="float32")
    longitude_grid, latitude_grid = np.meshgrid(
        source_longitudes,
        source_latitudes,
    )
    values = np.asarray([[[0.0, 10.0], [20.0, 30.0]]], dtype="float32")
    dataset = xr.Dataset(
        {
            "temperature_2m": (("time", "y", "x"), values),
            "relative_humidity_2m": (("time", "y", "x"), values + 30),
            "u_wind_10m": (("time", "y", "x"), values + 1),
            "v_wind_10m": (("time", "y", "x"), values + 2),
            "total_precipitation": (
                ("time", "y", "x"),
                np.zeros_like(values),
            ),
        },
        coords={
            "time": [np.datetime64("2026-07-21T00:00:00")],
            "latitude": (("y", "x"), latitude_grid),
            "longitude": (("y", "x"), longitude_grid),
        },
    )
    dataset.to_netcdf(source)
    with rasterio.open(
        target_grid,
        "w",
        driver="GTiff",
        height=3,
        width=3,
        count=1,
        dtype="uint8",
        crs="EPSG:4326",
        transform=from_origin(34.75, 34.75, 0.5, 0.5),
        nodata=0,
    ) as target:
        target.write(np.ones((3, 3), dtype="uint8"), 1)

    prepare_official_weather(source, destination, target_grid_path=target_grid)

    with xr.open_dataset(destination) as prepared:
        assert prepared.attrs["risico_spatial_interpolation"] == "bilinear"
        assert prepared["temperature_2m"].shape == (1, 3, 3)
        assert prepared["temperature_2m"].isel(time=0, y=1, x=1).item() == 15.0


def test_prepare_weather_reuses_a_stored_mesh_for_engine_sampling(tmp_path):
    source = tmp_path / "stored-coarse-grid.nc"
    destination = tmp_path / "prepared-grid.nc"
    target_grid = tmp_path / "target-grid.tif"
    source_latitudes = np.asarray([33.0, 34.0, 35.0], dtype="float32")
    source_longitudes = np.asarray([34.5, 35.5, 36.5], dtype="float32")
    longitude_grid, latitude_grid = np.meshgrid(
        source_longitudes,
        source_latitudes,
    )
    values = np.ones((1, 3, 3), dtype="float32")
    xr.Dataset(
        {
            "temperature_2m": (("time", "y", "x"), values * 30),
            "relative_humidity_2m": (("time", "y", "x"), values * 40),
            "u_wind_10m": (("time", "y", "x"), values * 2),
            "v_wind_10m": (("time", "y", "x"), values),
            "total_precipitation": (
                ("time", "y", "x"),
                np.zeros_like(values),
            ),
        },
        coords={
            "time": [np.datetime64("2026-07-21T00:00:00")],
            "latitude": (("y", "x"), latitude_grid),
            "longitude": (("y", "x"), longitude_grid),
        },
    ).to_netcdf(source)
    with rasterio.open(
        target_grid,
        "w",
        driver="GTiff",
        height=2,
        width=2,
        count=1,
        dtype="uint8",
        crs="EPSG:4326",
        transform=from_origin(34.75, 34.75, 0.5, 0.5),
        nodata=0,
    ) as target:
        target.write(np.ones((2, 2), dtype="uint8"), 1)

    prepare_official_weather(
        source,
        destination,
        target_grid_path=target_grid,
        spatial_mode="engine_nearest",
    )

    with xr.open_dataset(destination) as prepared:
        assert prepared.attrs["risico_spatial_sampling"] == "engine_nearest_neighbor"
        assert prepared["temperature_2m"].shape == (1, 3, 3)


def test_prepare_weather_keeps_native_grid_for_engine_sampling(tmp_path):
    source = tmp_path / "normalized-native-grid.nc"
    destination = tmp_path / "official-native-grid.nc"
    target_grid = tmp_path / "target-grid.tif"
    latitudes = np.arange(30.0, 39.0, dtype="float32")
    longitudes = np.arange(31.0, 41.0, dtype="float32")
    values = np.arange(
        len(latitudes) * len(longitudes), dtype="float32"
    ).reshape(1, len(latitudes), len(longitudes))
    dataset = xr.Dataset(
        {
            "temperature_2m": (("time", "latitude", "longitude"), values),
            "relative_humidity_2m": (
                ("time", "latitude", "longitude"),
                values + 30,
            ),
            "u_wind_10m": (("time", "latitude", "longitude"), values + 1),
            "v_wind_10m": (("time", "latitude", "longitude"), values + 2),
            "total_precipitation": (
                ("time", "latitude", "longitude"),
                np.zeros_like(values),
            ),
            "unused_field": (("time", "latitude", "longitude"), values + 3),
        },
        coords={
            "time": [np.datetime64("2026-07-21T00:00:00")],
            "latitude": latitudes,
            "longitude": longitudes,
        },
    )
    dataset.to_netcdf(source)
    with rasterio.open(
        target_grid,
        "w",
        driver="GTiff",
        height=6,
        width=6,
        count=1,
        dtype="uint8",
        crs="EPSG:4326",
        transform=from_origin(34.5, 35.5, 0.25, 0.25),
        nodata=0,
    ) as target:
        target.write(np.ones((6, 6), dtype="uint8"), 1)

    prepare_official_weather(
        source,
        destination,
        target_grid_path=target_grid,
        spatial_mode="engine_nearest",
    )

    with xr.open_dataset(destination) as prepared:
        assert prepared.attrs["risico_spatial_sampling"] == "engine_nearest_neighbor"
        assert prepared.attrs["risico_target_grid_shape"] == "6x6"
        assert prepared.attrs["risico_weather_grid_shape"] == "3x3"
        assert prepared["temperature_2m"].shape == (1, 3, 3)
        assert prepared["latitude"].dims == ("y", "x")
        assert "unused_field" not in prepared


def test_risico_slice_writer_orients_north_up(tmp_path):
    path = tmp_path / "slice.tif"
    _write_slice(
        np.asarray([[1.0, 2.0], [3.0, 4.0]]),
        np.asarray([33.0, 34.0]),
        np.asarray([35.0, 36.0]),
        path,
    )
    with rasterio.open(path) as source:
        assert source.crs.to_string() == "EPSG:4326"
        assert source.transform.e < 0
        assert source.read(1).tolist() == [[3.0, 4.0], [1.0, 2.0]]


def test_risico_publication_repairs_narrow_seams_only():
    values = np.full((7, 7), np.nan, dtype="float32")
    values[1:6, 1:6] = 100
    values[1:6, 3] = np.nan
    values[3:5, 1:3] = np.nan

    repaired = _repair_internal_grid_gaps(values, iterations=1)

    assert np.isfinite(repaired[2, 3])
    assert repaired[2, 3] == 100
    assert np.isnan(repaired[3, 1])
    assert np.isnan(repaired[0, 3])


def test_risico_fireline_portrayal_distinguishes_non_burnable_land_from_water(tmp_path):
    path = tmp_path / "fireline.tif"
    fuel_map_path = tmp_path / "fuel-map.tif"
    water_mask_path = tmp_path / "water-mask.tif"
    cover_profile = {
        "driver": "GTiff",
        "height": 3,
        "width": 3,
        "count": 1,
        "dtype": "uint8",
        "crs": "EPSG:4326",
        "transform": from_origin(34, 35, 1, 1),
        "nodata": 255,
    }
    fuel = np.ones((3, 3), dtype="uint8")
    fuel[1, 1:] = 0
    with rasterio.open(fuel_map_path, "w", **cover_profile) as target:
        target.write(fuel, 1)
        target.update_tags(1, class_0="NON_FUEL", class_1="B2")
    water_profile = {**cover_profile, "nodata": 0}
    water = np.zeros((3, 3), dtype="uint8")
    water[1, 2] = 1
    with rasterio.open(water_mask_path, "w", **water_profile) as target:
        target.write(water, 1)
    boundary = [{
        "type": "Feature",
        "properties": {},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[34, 32], [37, 32], [37, 35], [34, 35], [34, 32]]],
        },
    }]
    _write_slice(
        np.asarray(
            [[np.nan, 10, 10], [10, np.nan, np.nan], [10, 10, 10]],
            dtype="float32",
        ),
        np.asarray([32.5, 33.5, 34.5]),
        np.asarray([34.5, 35.5, 36.5]),
        path,
        boundary_features=boundary,
        fuel_map_path=fuel_map_path,
        water_mask_path=water_mask_path,
        portrayal_enhancements=True,
        maximum_combustible_gap_fraction=1.0,
    )

    with rasterio.open(path) as source:
        values = source.read(1)
        # Source latitudes are ascending; publication writes a north-up raster.
        assert values[2, 0] == source.nodata
        assert values[1, 1] == 0
        assert values[1, 2] == source.nodata
        assert source.transform == cover_profile["transform"]


def test_risico_publication_rejects_excessive_combustible_coverage_loss(tmp_path):
    fuel_map_path = tmp_path / "fuel-map.tif"
    profile = {
        "driver": "GTiff",
        "height": 5,
        "width": 5,
        "count": 1,
        "dtype": "uint8",
        "crs": "EPSG:4326",
        "transform": from_origin(34, 35, 0.2, 0.2),
        "nodata": 255,
    }
    with rasterio.open(fuel_map_path, "w", **profile) as target:
        target.write(np.ones((5, 5), dtype="uint8"), 1)
    boundary = [{
        "type": "Feature",
        "properties": {},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[34, 34], [35, 34], [35, 35], [34, 35], [34, 34]]],
        },
    }]

    with pytest.raises(
        ValueError,
        match="combustible-cell coverage loss exceeds the production limit",
    ):
        _write_slice(
            np.full((5, 5), np.nan, dtype="float32"),
            np.linspace(34.1, 34.9, 5),
            np.linspace(34.1, 34.9, 5),
            tmp_path / "invalid.tif",
            boundary_features=boundary,
            fuel_map_path=fuel_map_path,
            portrayal_enhancements=True,
        )


def test_static_cells_are_clipped_to_supplied_country_boundary(tmp_path):
    profile = {
        "driver": "GTiff",
        "height": 2,
        "width": 2,
        "count": 1,
        "dtype": "float32",
        "crs": "EPSG:4326",
        "transform": from_origin(35, 34, 1, 1),
        "nodata": -9999,
    }
    slope_path = tmp_path / "slope.tif"
    aspect_path = tmp_path / "aspect.tif"
    cover_path = tmp_path / "cover.tif"
    for path, values in (
        (slope_path, np.ones((2, 2), dtype="float32")),
        (aspect_path, np.full((2, 2), 180, dtype="float32")),
        (cover_path, np.full((2, 2), 10, dtype="float32")),
    ):
        with rasterio.open(path, "w", **profile) as target:
            target.write(values, 1)

    config_directory = Path(__file__).resolve().parent / "fixtures"
    result = build_official_static_inputs(
        slope_path=slope_path,
        aspect_path=aspect_path,
        land_cover_path=cover_path,
        fuel_mapping_path=config_directory / "worldcover_fuel_mapping.yaml",
        vegetation_path=_runtime_config_path("vegetation_risico_2025_research.txt"),
        output_directory=tmp_path / "official",
        boundary_features=[
            {
                "type": "Feature",
                "properties": {},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[35, 32], [36, 32], [36, 34], [35, 34], [35, 32]]],
                },
            }
        ],
    )

    assert result.cell_count == 2


def test_static_grid_follows_geographic_land_cover_not_projected_terrain(tmp_path):
    terrain_profile = {
        "driver": "GTiff",
        "height": 3,
        "width": 2,
        "count": 1,
        "dtype": "float32",
        "crs": "EPSG:32636",
        "transform": from_origin(680000, 3765000, 1000, 1000),
        "nodata": -9999,
    }
    cover_profile = {
        "driver": "GTiff",
        "height": 4,
        "width": 5,
        "count": 1,
        "dtype": "float32",
        "crs": "EPSG:4326",
        "transform": from_origin(34.94, 34.02, 0.01, 0.01),
        "nodata": 0,
    }
    slope_path = tmp_path / "slope-projected.tif"
    aspect_path = tmp_path / "aspect-projected.tif"
    cover_path = tmp_path / "cover-geographic.tif"
    for path, value in ((slope_path, 5), (aspect_path, 180)):
        with rasterio.open(path, "w", **terrain_profile) as target:
            target.write(np.full((3, 2), value, dtype="float32"), 1)
    with rasterio.open(cover_path, "w", **cover_profile) as target:
        target.write(np.full((4, 5), 10, dtype="float32"), 1)

    config_directory = Path(__file__).resolve().parent / "fixtures"
    result = build_official_static_inputs(
        slope_path=slope_path,
        aspect_path=aspect_path,
        land_cover_path=cover_path,
        fuel_mapping_path=config_directory / "worldcover_fuel_mapping.yaml",
        vegetation_path=_runtime_config_path("vegetation_risico_2025_research.txt"),
        output_directory=tmp_path / "official-geographic",
    )

    grid = result.grid_path.read_text(encoding="ascii")
    assert "GRIDNROWS=4" in grid
    assert "GRIDNCOLS=5" in grid
