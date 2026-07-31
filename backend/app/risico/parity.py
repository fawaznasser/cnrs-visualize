from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
import xarray as xr
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject

from app import db
from app.risico.cima_wcs import CIMA_IPPF_DATASET_ID
from app.risico.portrayal import RISICO_FLI_CLASS_BREAKS
from app.risico.publication import LOCAL_IPPF_DATASET_NAME


def _utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamps must include a UTC offset or Z")
    return parsed.astimezone(timezone.utc)


def _finite_stats(values: np.ndarray) -> dict:
    valid = values[np.isfinite(values)]
    if not valid.size:
        return {"valid_cells": 0, "minimum": None, "maximum": None, "mean": None}
    return {
        "valid_cells": int(valid.size),
        "minimum": float(np.min(valid)),
        "maximum": float(np.max(valid)),
        "mean": float(np.mean(valid)),
    }


def _class_counts(values: np.ndarray, breaks: list[float]) -> list[dict]:
    valid = values[np.isfinite(values)]
    counts = []
    for index, start in enumerate(breaks):
        end = breaks[index + 1] if index + 1 < len(breaks) else None
        mask = valid >= start
        if end is not None:
            mask &= valid < end
        counts.append(
            {
                "minimum_inclusive": start,
                "maximum_exclusive": end,
                "count": int(np.count_nonzero(mask)),
            }
        )
    return counts


def _native_frame(path: Path, variable: str, valid_time: datetime) -> tuple[np.ndarray, dict]:
    with xr.open_dataset(path, mask_and_scale=True) as source:
        if variable not in source:
            raise ValueError(f"{path} does not contain {variable}")
        array = source[variable]
        if "time" in array.dims:
            times = np.asarray(source["time"].values).astype("datetime64[s]")
            requested = np.datetime64(valid_time.replace(tzinfo=None), "s")
            matches = np.flatnonzero(times == requested)
            if not matches.size:
                raise ValueError(f"{path} has no exact frame at {valid_time.isoformat()}")
            array = array.isel(time=int(matches[0]))
        values = np.asarray(array.values, dtype="float64").squeeze()
        lats = np.asarray(source["latitude"].values, dtype="float64")
        lons = np.asarray(source["longitude"].values, dtype="float64")
        units = str(array.attrs.get("units") or "")

    if values.ndim != 2 or lats.ndim != 1 or lons.ndim != 1:
        raise ValueError("parity audit requires a regular two-dimensional grid")
    if lons[0] > lons[-1]:
        lons = lons[::-1]
        values = values[:, ::-1]
    if lats[0] < lats[-1]:
        lats = lats[::-1]
        values = values[::-1, :]
    xres = abs(float(np.median(np.diff(lons))))
    yres = abs(float(np.median(np.diff(lats))))
    transform = from_origin(
        float(lons.min()) - xres / 2,
        float(lats.max()) + yres / 2,
        xres,
        yres,
    )
    return values, {
        "crs": "EPSG:4326",
        "transform": transform,
        "width": values.shape[1],
        "height": values.shape[0],
        "resolution": [xres, yres],
        "nodata": None,
        "units": units,
    }


def _raster_frame(path: Path, target: dict | None = None) -> tuple[np.ndarray, dict]:
    if not path.is_file():
        raise ValueError(f"reference raster does not exist: {path}")
    with rasterio.open(path) as source:
        if source.count != 1:
            raise ValueError("scientific parity requires a single-band numerical raster, not an RGB WMS image")
        source_values = source.read(1).astype("float64")
        source_values[~np.isfinite(source_values)] = np.nan
        if source.nodata is not None:
            source_values[source_values == source.nodata] = np.nan
        # DDS WCS fireline coverages use negative sentinel values (for example
        # -8999) without declaring a GeoTIFF NoData tag. Fireline intensity is
        # physically non-negative, so these cells must not enter the audit.
        inferred_nodata_cells = int(np.count_nonzero(source_values < 0))
        source_values[source_values < 0] = np.nan
        metadata = {
            "crs": str(source.crs),
            "transform": source.transform,
            "width": source.width,
            "height": source.height,
            "resolution": [abs(source.transform.a), abs(source.transform.e)],
            "nodata": source.nodata,
            "inferred_negative_nodata_cells": inferred_nodata_cells,
            "units": source.tags(1).get("units") or source.tags().get("units") or "",
        }
        if target is None:
            return source_values, metadata
        aligned = np.full((target["height"], target["width"]), np.nan, dtype="float64")
        reproject(
            source=source_values,
            destination=aligned,
            src_transform=source.transform,
            src_crs=source.crs,
            dst_transform=target["transform"],
            dst_crs=target["crs"],
            src_nodata=np.nan,
            dst_nodata=np.nan,
            resampling=Resampling.nearest,
        )
        return aligned, metadata


def _comparison(reference: np.ndarray, candidate: np.ndarray, breaks: list[float]) -> dict:
    reference_valid = np.isfinite(reference)
    candidate_valid = np.isfinite(candidate)
    common = reference_valid & candidate_valid
    extra = ~reference_valid & candidate_valid
    missing = reference_valid & ~candidate_valid
    result = {
        "common_valid_cells": int(np.count_nonzero(common)),
        "candidate_extra_cells": int(np.count_nonzero(extra)),
        "candidate_missing_cells": int(np.count_nonzero(missing)),
        "coverage_jaccard": None,
        "bias": None,
        "mae": None,
        "rmse": None,
        "correlation": None,
        "exact_value_agreement": None,
        "class_agreement": None,
    }
    union_count = int(np.count_nonzero(reference_valid | candidate_valid))
    if union_count:
        result["coverage_jaccard"] = float(np.count_nonzero(common) / union_count)
    if not np.any(common):
        return result
    expected = reference[common]
    actual = candidate[common]
    difference = actual - expected
    result.update(
        {
            "bias": float(np.mean(difference)),
            "mae": float(np.mean(np.abs(difference))),
            "rmse": float(np.sqrt(np.mean(np.square(difference)))),
            "exact_value_agreement": float(np.mean(np.isclose(expected, actual, rtol=0, atol=1e-6))),
        }
    )
    if expected.size > 1 and np.std(expected) > 0 and np.std(actual) > 0:
        result["correlation"] = float(np.corrcoef(expected, actual)[0, 1])
    reference_classes = np.digitize(expected, breaks[1:], right=False)
    candidate_classes = np.digitize(actual, breaks[1:], right=False)
    result["class_agreement"] = float(np.mean(reference_classes == candidate_classes))
    return result


def _write_difference(
    path: Path,
    reference: np.ndarray,
    candidate: np.ndarray,
    metadata: dict,
) -> None:
    common = np.isfinite(reference) & np.isfinite(candidate)
    difference = np.full(reference.shape, -9999.0, dtype="float32")
    difference[common] = (candidate[common] - reference[common]).astype("float32")
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=metadata["width"],
        height=metadata["height"],
        count=1,
        dtype="float32",
        crs=metadata["crs"],
        transform=metadata["transform"],
        nodata=-9999,
        compress="deflate",
    ) as target:
        target.write(difference, 1)


def _serializable_metadata(metadata: dict) -> dict:
    result = dict(metadata)
    if "transform" in result:
        result["transform"] = list(result["transform"])
    return result


def _catalog_asset(
    *,
    dataset_id: str | None = None,
    dataset_name: str | None = None,
    run_time: datetime,
    valid_time: datetime,
) -> dict | None:
    return db.fetch_one(
        """
        SELECT d.id AS dataset_id, d.name AS dataset_name, d.provider,
               a.uri, a.checksum, a.model_run_time, a.time AS valid_time,
               a.lead_time_hours
        FROM datasets d
        JOIN dataset_assets a ON a.dataset_id = d.id
        WHERE (%(dataset_id)s::uuid IS NULL OR d.id = %(dataset_id)s::uuid)
          AND (%(dataset_name)s::text IS NULL OR d.name = %(dataset_name)s::text)
          AND a.variable_key = 'IPPF'
          AND a.model_run_time = %(run_time)s
          AND a.time = %(valid_time)s
        ORDER BY a.created_at DESC
        LIMIT 1
        """,
        {
            "dataset_id": dataset_id,
            "dataset_name": dataset_name,
            "run_time": run_time,
            "valid_time": valid_time,
        },
    )


def _available_catalog_frames(*, dataset_id: str | None, dataset_name: str | None) -> list[dict]:
    return db.fetch_all(
        """
        SELECT DISTINCT a.model_run_time, a.time AS valid_time
        FROM datasets d
        JOIN dataset_assets a ON a.dataset_id = d.id
        WHERE (%(dataset_id)s::uuid IS NULL OR d.id = %(dataset_id)s::uuid)
          AND (%(dataset_name)s::text IS NULL OR d.name = %(dataset_name)s::text)
          AND a.variable_key = 'IPPF'
          AND a.model_run_time IS NOT NULL
        ORDER BY a.model_run_time DESC, a.time DESC
        LIMIT 20
        """,
        {"dataset_id": dataset_id, "dataset_name": dataset_name},
    )


def _ratio_summary(reference: np.ndarray, candidate: np.ndarray) -> dict | None:
    common = np.isfinite(reference) & np.isfinite(candidate) & (candidate != 0)
    if not np.any(common):
        return None
    ratio = reference[common] / candidate[common]
    percentiles = np.percentile(ratio, [1, 5, 25, 50, 75, 95, 99])
    return {
        "minimum": float(np.min(ratio)),
        "p01": float(percentiles[0]),
        "p05": float(percentiles[1]),
        "p25": float(percentiles[2]),
        "median": float(percentiles[3]),
        "p75": float(percentiles[4]),
        "p95": float(percentiles[5]),
        "p99": float(percentiles[6]),
        "maximum": float(np.max(ratio)),
    }


def audit_risico_libano_parity(
    *,
    run_time: str,
    valid_time: str,
    cima_run_time: str | None = None,
    local_run_time: str | None = None,
    difference_output: Path | None = None,
) -> dict:
    """Compare a local IPPF frame with authoritative CIMA numerical coverage."""
    run = _utc(run_time)
    cima_run = _utc(cima_run_time) if cima_run_time else run
    local_run = _utc(local_run_time) if local_run_time else run
    valid = _utc(valid_time)
    reference_asset = _catalog_asset(
        dataset_id=CIMA_IPPF_DATASET_ID,
        run_time=cima_run,
        valid_time=valid,
    )
    local_asset = _catalog_asset(
        dataset_name=LOCAL_IPPF_DATASET_NAME,
        run_time=local_run,
        valid_time=valid,
    )
    missing = []
    if reference_asset is None:
        missing.append("authoritative_cima_frame")
    if local_asset is None:
        missing.append("local_reconstruction_frame")
    if missing:
        return {
            "status": "red",
            "reason": "exact_frame_is_unavailable",
            "missing": missing,
            "requested_cima_model_run": cima_run.isoformat(),
            "requested_local_model_run": local_run.isoformat(),
            "requested_valid_time": valid.isoformat(),
            "available_cima_frames": _available_catalog_frames(
                dataset_id=CIMA_IPPF_DATASET_ID,
                dataset_name=None,
            ),
            "available_local_frames": _available_catalog_frames(
                dataset_id=None,
                dataset_name=LOCAL_IPPF_DATASET_NAME,
            ),
        }

    reference_path = Path(reference_asset["uri"].removeprefix("file://"))
    local_path = Path(local_asset["uri"].removeprefix("file://"))
    reference, reference_grid = _raster_frame(reference_path)
    candidate, local_grid = _raster_frame(local_path, target=reference_grid)
    breaks = list(RISICO_FLI_CLASS_BREAKS)
    metrics = _comparison(reference, candidate, breaks)
    ppf_row = db.fetch_one(
        """
        SELECT metadata->'ppf'->>'profile' AS ppf_profile
        FROM wildfire_product_runs
        WHERE model_run_time = %(run_time)s
          AND metadata ? 'ppf'
        ORDER BY completed_at DESC NULLS LAST, created_at DESC
        LIMIT 1
        """,
        {"run_time": local_run},
    )
    ppf_profile = ppf_row["ppf_profile"] if ppf_row else None
    grid_mismatch = (
        reference_grid["width"] != local_grid["width"]
        or reference_grid["height"] != local_grid["height"]
        or reference_grid["crs"] != local_grid["crs"]
        or not np.allclose(reference_grid["resolution"], local_grid["resolution"])
    )
    root_causes = []
    same_model_run = cima_run == local_run
    if not same_model_run:
        root_causes.append(
            {
                "code": "forecast_cycle_mismatch",
                "detail": (
                    "The products have the same valid time but use different model runs; "
                    "this is a screening comparison, not a strict same-cycle parity test."
                ),
            }
        )
    if ppf_profile == "neutral_unity_reconstruction":
        root_causes.append(
            {
                "code": "neutral_ppf",
                "detail": "Local IPPF uses PPF=1; CIMA uses a calibrated seasonal spatial PPF field.",
            }
        )
    if grid_mismatch:
        root_causes.append(
            {
                "code": "grid_mismatch",
                "detail": "CIMA and local outputs use different source grids, extents, and/or resolutions.",
            }
        )
    if (metrics["coverage_jaccard"] or 0) < 0.995:
        root_causes.append(
            {
                "code": "coverage_mismatch",
                "detail": "The local combustible/NoData mask does not reproduce CIMA valid-cell coverage.",
            }
        )
    if (metrics["correlation"] or 0) < 0.99 or (metrics["class_agreement"] or 0) < 0.99:
        root_causes.append(
            {
                "code": "scientific_input_mismatch",
                "detail": (
                    "Weather forcing, fuel parameters, initial state, or calibration differ "
                    "from the CIMA operational chain."
                ),
            }
        )

    exact = (
        same_model_run
        and metrics["coverage_jaccard"] == 1.0
        and metrics["exact_value_agreement"] == 1.0
        and metrics["class_agreement"] == 1.0
    )
    report = {
        "status": "green" if exact else "red",
        "scientific_equivalence": "exact" if exact else "not_cima_equivalent",
        "requested_cima_model_run": cima_run.isoformat(),
        "requested_local_model_run": local_run.isoformat(),
        "requested_valid_time": valid.isoformat(),
        "model_run_match": same_model_run,
        "authoritative_cima": {
            **reference_asset,
            "path": str(reference_path),
            **_serializable_metadata(reference_grid),
            **_finite_stats(reference),
            "class_counts": _class_counts(reference, breaks),
        },
        "local_reconstruction": {
            **local_asset,
            "path": str(local_path),
            "ppf_profile": ppf_profile,
            **_serializable_metadata(local_grid),
            **_finite_stats(candidate),
            "class_counts": _class_counts(candidate, breaks),
        },
        "comparison": metrics,
        "cima_to_local_ratio": _ratio_summary(reference, candidate),
        "root_causes": root_causes,
        "warning": None if exact else (
            "Do not present the local reconstruction as RISICO LIBANO. "
            "Use the authoritative CIMA coverage for that product name."
        ),
    }
    if difference_output is not None:
        _write_difference(difference_output, reference, candidate, reference_grid)
        report["difference_raster"] = str(difference_output)
    return report


def audit_fireline_parity(
    *,
    run_time: str,
    valid_time: str,
    reference_path: Path | None = None,
    difference_output: Path | None = None,
) -> dict:
    run = _utc(run_time)
    valid = _utc(valid_time)
    fields = db.fetch_all(
        """
        SELECT model_run_time, valid_time, lead_time_hours, asset_uri
        FROM forecast_fields
        WHERE model_name = 'RISICO' AND variable_name = 'I'
          AND valid_time = %(valid)s
        ORDER BY model_run_time DESC
        """,
        {"valid": valid},
    )
    exact = next((field for field in fields if field["model_run_time"] == run), None)
    if exact is None:
        return {
            "status": "red",
            "reason": "requested_model_run_is_unavailable",
            "requested_model_run": run.isoformat(),
            "requested_valid_time": valid.isoformat(),
            "available_model_runs": [field["model_run_time"].isoformat() for field in fields],
        }

    asset = db.fetch_one(
        """
        SELECT da.uri, da.time, da.checksum
        FROM dataset_assets da
        JOIN datasets d ON d.id = da.dataset_id
        WHERE d.name = 'RISICO Local Potential Fireline Intensity'
          AND da.variable_key = 'I' AND da.time = %(valid)s
          AND (da.model_run_time = %(run)s OR da.model_run_time IS NULL)
        ORDER BY (da.model_run_time = %(run)s) DESC NULLS LAST, da.created_at DESC
        LIMIT 1
        """,
        {"valid": valid, "run": run},
    )
    if asset is None:
        return {
            "status": "red",
            "reason": "published_frame_is_unavailable",
            "requested_model_run": run.isoformat(),
            "requested_valid_time": valid.isoformat(),
        }

    native_path = Path(exact["asset_uri"].removeprefix("file://"))
    published_path = Path(asset["uri"].removeprefix("file://"))
    native, grid = _native_frame(native_path, "I", valid)
    published, published_metadata = _raster_frame(published_path, target=grid)
    breaks = list(RISICO_FLI_CLASS_BREAKS)
    report = {
        "status": "green",
        "requested_model_run": run.isoformat(),
        "requested_valid_time": valid.isoformat(),
        "lead_time_hours": exact["lead_time_hours"],
        "native_path": str(native_path),
        "published_path": str(published_path),
        "native": {**grid, **_finite_stats(native), "class_counts": _class_counts(native, breaks)},
        "published_source": {
            **published_metadata,
            **_finite_stats(published),
            "class_counts": _class_counts(published, breaks),
        },
        "native_vs_published": _comparison(native, published, breaks),
    }
    fidelity = report["native_vs_published"]
    if fidelity["exact_value_agreement"] != 1.0 or fidelity["coverage_jaccard"] != 1.0:
        report["status"] = "yellow"
        report["publication_warning"] = "Published COG does not preserve the native model frame exactly"

    if reference_path is not None:
        reference, reference_metadata = _raster_frame(reference_path, target=grid)
        report["external_reference"] = {
            "path": str(reference_path),
            **reference_metadata,
            **_finite_stats(reference),
            "class_counts": _class_counts(reference, breaks),
        }
        report["native_vs_external_reference"] = _comparison(reference, native, breaks)
        report["published_vs_external_reference"] = _comparison(reference, published, breaks)
        external_fidelity = report["native_vs_external_reference"]
        external_exact = (
            external_fidelity["coverage_jaccard"] == 1.0
            and external_fidelity["exact_value_agreement"] == 1.0
            and external_fidelity["class_agreement"] == 1.0
        )
        report["external_parity_status"] = "green" if external_exact else "red"
        if not external_exact:
            report["status"] = "red"
            report["external_reference_warning"] = (
                "Local output does not exactly reproduce the numerical external reference"
            )
        if difference_output is not None:
            _write_difference(difference_output, reference, published, grid)
            report["difference_raster"] = str(difference_output)
    else:
        report["external_reference"] = {
            "status": "not_run",
            "reason": "Provide a numerical GeoTIFF/WCS coverage; rendered WMS PNGs are not scientifically comparable",
        }
    return report
