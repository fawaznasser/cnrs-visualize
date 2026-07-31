from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform

from app.risico.errors import ErrorCategory, PipelineError
from app.risico.official_inputs import OfficialStaticInputs
from app.risico.storage import sha256_file


@dataclass(frozen=True)
class PreparedPpf:
    path: Path
    source: str
    profile: str
    cell_count: int
    checksum: str
    summer_minimum: float
    summer_maximum: float
    winter_minimum: float
    winter_maximum: float

    def metadata(self) -> dict:
        value = asdict(self)
        value["path"] = str(self.path)
        return value


def _cell_centres(static: OfficialStaticInputs) -> tuple[np.ndarray, np.ndarray]:
    coordinates: list[tuple[float, float]] = []
    for line_number, raw_line in enumerate(
        static.cells_path.read_text(encoding="ascii").splitlines(),
        start=1,
    ):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                f"Invalid RISICO cell row at line {line_number}",
            )
        try:
            coordinates.append((float(parts[0]), float(parts[1])))
        except ValueError as exc:
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                f"Invalid RISICO cell coordinate at line {line_number}",
            ) from exc
    if len(coordinates) != static.cell_count:
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            "RISICO cell count does not match the generated static-input contract",
        )
    values = np.asarray(coordinates, dtype="float64")
    return values[:, 0], values[:, 1]


def _validate(values: np.ndarray, expected_count: int, source: Path) -> np.ndarray:
    result = np.asarray(values, dtype="float64")
    if result.shape != (expected_count, 2):
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            f"PPF input {source} must contain exactly {expected_count} summer/winter rows",
        )
    if not np.all(np.isfinite(result)):
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            f"PPF input {source} contains missing or non-finite factors",
        )
    if np.any(result < 0):
        raise PipelineError(
            ErrorCategory.CONFIGURATION_ERROR,
            f"PPF input {source} contains negative factors",
        )
    return result


def _read_text(source: Path, expected_count: int) -> np.ndarray:
    rows: list[tuple[float, float]] = []
    for line_number, raw_line in enumerate(
        source.read_text(encoding="utf-8-sig").splitlines(),
        start=1,
    ):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.replace(",", " ").split()
        if len(parts) != 2:
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                f"PPF row {line_number} must contain summer and winter factors",
            )
        try:
            rows.append((float(parts[0]), float(parts[1])))
        except ValueError as exc:
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                f"PPF row {line_number} contains a non-numeric factor",
            ) from exc
    return _validate(np.asarray(rows), expected_count, source)


def _read_raster(source: Path, static: OfficialStaticInputs) -> np.ndarray:
    longitudes, latitudes = _cell_centres(static)
    with rasterio.open(source) as raster:
        if raster.count < 2:
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                "A raster PPF input requires band 1=summer and band 2=winter",
            )
        if raster.crs is None:
            raise PipelineError(
                ErrorCategory.CRS_TRANSFORM_FAILED,
                f"PPF raster {source} has no CRS",
            )
        if raster.crs.to_epsg() == 4326:
            xs, ys = longitudes.tolist(), latitudes.tolist()
        else:
            xs, ys = transform(
                "EPSG:4326",
                raster.crs,
                longitudes.tolist(),
                latitudes.tolist(),
            )
        for index, (x, y) in enumerate(zip(xs, ys)):
            row, col = raster.index(x, y)
            if row < 0 or col < 0 or row >= raster.height or col >= raster.width:
                raise PipelineError(
                    ErrorCategory.CONFIGURATION_ERROR,
                    f"PPF raster does not cover RISICO cell {index}",
                )
        samples: list[tuple[float, float]] = []
        for index, sample in enumerate(
            raster.sample(zip(xs, ys), indexes=[1, 2], masked=True)
        ):
            if np.any(np.ma.getmaskarray(sample)):
                raise PipelineError(
                    ErrorCategory.CONFIGURATION_ERROR,
                    f"PPF raster has NoData at RISICO cell {index}",
                )
            samples.append((float(sample[0]), float(sample[1])))
    return _validate(np.asarray(samples), static.cell_count, source)


def prepare_ppf_input(
    *,
    static: OfficialStaticInputs,
    output_directory: Path,
    source_path: Path | None = None,
) -> PreparedPpf:
    output_directory.mkdir(parents=True, exist_ok=True)
    destination = output_directory / "risico-ppf.txt"
    if source_path is None:
        factors = np.ones((static.cell_count, 2), dtype="float64")
        source = "generated://neutral-unity"
        profile = "neutral_unity_reconstruction"
    else:
        source_path = source_path.resolve()
        if not source_path.is_file():
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                f"RISICO_PPF_PATH does not exist: {source_path}",
            )
        if source_path.suffix.lower() in {".tif", ".tiff"}:
            factors = _read_raster(source_path, static)
            with rasterio.open(source_path) as source_raster:
                profile = (
                    source_raster.tags().get("ppf_profile")
                    or "reviewed_two_season_raster"
                )
        else:
            factors = _read_text(source_path, static.cell_count)
            profile = "reviewed_two_season_table"
        source = str(source_path)

    # The pinned Rust reader parses every line as two floats and does not
    # support headers or comments.
    with destination.open("w", encoding="ascii", newline="\n") as target:
        for summer, winter in factors:
            target.write(f"{summer:.10g} {winter:.10g}\n")

    return PreparedPpf(
        path=destination,
        source=source,
        profile=profile,
        cell_count=static.cell_count,
        checksum=sha256_file(destination),
        summer_minimum=float(np.min(factors[:, 0])),
        summer_maximum=float(np.max(factors[:, 0])),
        winter_minimum=float(np.min(factors[:, 1])),
        winter_maximum=float(np.max(factors[:, 1])),
    )
