from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from app.risico.adapter import OfficialRisicoAdapter
from app.risico.config import get_risico_settings
from app.risico.official_inputs import (
    OfficialStaticInputs,
    prepare_official_weather,
    write_official_config,
)
from app.risico.storage import sha256_file


def _cell_count(path: Path) -> int:
    return sum(
        1
        for line in path.read_text(encoding="ascii").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Replay one archived RISICO cycle with an isolated weather-grid "
            "sampling method. Canonical outputs and published COGs are untouched."
        )
    )
    parser.add_argument("--run-key", required=True)
    parser.add_argument(
        "--spatial-mode",
        choices=("bilinear", "engine_nearest"),
        required=True,
    )
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()

    settings = get_risico_settings()
    run_time = datetime.strptime(args.run_key, "%Y%m%dT%H%M%SZ").replace(
        tzinfo=timezone.utc
    )
    canonical = settings.data_root / "processed" / "risico" / args.run_key
    source_weather = canonical / "inputs" / "weather.nc"
    source_ppf = canonical / "inputs" / "ppf" / "risico-ppf.txt"
    static_root = settings.data_root / "processed" / "static" / "default"
    official_root = static_root / "official"
    target_grid = (
        settings.data_root
        / "interim"
        / "static"
        / "default"
        / "esa-worldcover.tif"
    )
    required = (
        source_weather,
        source_ppf,
        official_root / "risico-cells.txt",
        official_root / "risico-grid.txt",
        settings.risico_vegetation_path,
        target_grid,
    )
    missing = [str(path) for path in required if path is None or not path.is_file()]
    if missing:
        raise SystemExit("Missing experiment input(s): " + ", ".join(missing))

    experiment_root = (
        settings.data_root
        / "processed"
        / "risico-experiments"
        / "weather-sampling"
        / args.spatial_mode
        / args.run_key
    )
    if experiment_root.exists():
        if not args.replace:
            raise SystemExit(
                f"Experiment already exists: {experiment_root}. Use --replace."
            )
        shutil.rmtree(experiment_root)

    static = OfficialStaticInputs(
        cells_path=official_root / "risico-cells.txt",
        grid_path=official_root / "risico-grid.txt",
        vegetation_path=settings.risico_vegetation_path,
        cell_count=_cell_count(official_root / "risico-cells.txt"),
    )
    prepared_weather = experiment_root / "inputs" / "weather.nc"
    preprocessing_mode = (
        "engine_nearest"
        if args.spatial_mode in {"engine_nearest", "bilinear"}
        else args.spatial_mode
    )
    first_time = prepare_official_weather(
        source_weather,
        prepared_weather,
        target_grid_path=target_grid,
        spatial_mode=preprocessing_mode,
    )
    if first_time != run_time:
        raise SystemExit(
            f"Weather starts at {first_time.isoformat()}, expected {run_time.isoformat()}"
        )

    output_directory = experiment_root / "outputs"
    config_path = experiment_root / "configuration.yml"
    write_official_config(
        static=static,
        ppf_path=source_ppf,
        state_prefix=(
            settings.data_root
            / "state"
            / "risico-experiments"
            / "weather-sampling"
            / args.spatial_mode
            / args.run_key
            / "state0RISICO_"
        ),
        output_directory=output_directory,
        config_path=config_path,
        output_variables=settings.risico_output_variables,
        model_version=settings.risico_model_version,
        weather_spatial_sampling=(
            "bilinear" if args.spatial_mode == "bilinear" else "nearest"
        ),
    )
    result = OfficialRisicoAdapter(settings).run(
        prepared_weather,
        output_directory,
        run_time=run_time,
        config_path=config_path,
    )
    manifest = {
        "schema_version": 1,
        "status": "complete",
        "run_key": args.run_key,
        "spatial_mode": args.spatial_mode,
        "experiment_root": str(experiment_root),
        "engine": {
            "repository": settings.risico_repository_url,
            "release": settings.risico_release,
            "commit": settings.risico_commit,
            "model_version": settings.risico_model_version,
        },
        "inputs": {
            "weather": {
                "source_path": str(source_weather),
                "source_checksum": sha256_file(source_weather),
                "prepared_path": str(prepared_weather),
                "prepared_checksum": sha256_file(prepared_weather),
            },
            "ppf": {
                "path": str(source_ppf),
                "checksum": sha256_file(source_ppf),
            },
            "cells": {
                "path": str(static.cells_path),
                "checksum": sha256_file(static.cells_path),
                "count": static.cell_count,
            },
            "grid": {
                "path": str(static.grid_path),
                "checksum": sha256_file(static.grid_path),
            },
            "vegetation": {
                "path": str(static.vegetation_path),
                "checksum": sha256_file(static.vegetation_path),
            },
        },
        "configuration": {
            "path": str(config_path),
            "checksum": sha256_file(config_path),
            "weather_spatial_sampling": (
                "bilinear" if args.spatial_mode == "bilinear" else "nearest"
            ),
            "canonical_outputs_untouched": True,
        },
        "outputs": [
            {"path": str(path), "checksum": sha256_file(path)}
            for path in result.output_files
        ],
    }
    manifest_path = experiment_root / "experiment-manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                **manifest,
                "manifest_path": str(manifest_path),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
