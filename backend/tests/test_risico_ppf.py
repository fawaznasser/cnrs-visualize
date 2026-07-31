from pathlib import Path

import pytest

from app.risico.errors import PipelineError
from app.risico.official_inputs import OfficialStaticInputs
from app.risico.ppf import prepare_ppf_input


def _static(tmp_path: Path) -> OfficialStaticInputs:
    cells = tmp_path / "cells.txt"
    cells.write_text(
        "# lon lat slope aspect vegetation\n"
        "35.0 33.0 0 0 grass\n"
        "36.0 34.0 0 0 shrub\n",
        encoding="ascii",
    )
    return OfficialStaticInputs(
        cells_path=cells,
        grid_path=tmp_path / "grid.txt",
        vegetation_path=tmp_path / "vegetation.txt",
        cell_count=2,
    )


def test_neutral_ppf_is_explicit_and_deterministic(tmp_path):
    prepared = prepare_ppf_input(
        static=_static(tmp_path),
        output_directory=tmp_path / "output",
    )

    assert prepared.profile == "neutral_unity_reconstruction"
    assert prepared.source == "generated://neutral-unity"
    assert prepared.summer_minimum == prepared.summer_maximum == 1.0
    assert prepared.winter_minimum == prepared.winter_maximum == 1.0
    assert prepared.path.read_text(encoding="ascii").splitlines() == [
        "1 1",
        "1 1",
    ]


def test_reviewed_ppf_table_preserves_engine_cell_order(tmp_path):
    source = tmp_path / "reviewed-ppf.txt"
    source.write_text("0.8 1.2\n1.5 0.7\n", encoding="ascii")

    prepared = prepare_ppf_input(
        static=_static(tmp_path),
        output_directory=tmp_path / "output",
        source_path=source,
    )

    assert prepared.profile == "reviewed_two_season_table"
    assert prepared.summer_minimum == 0.8
    assert prepared.summer_maximum == 1.5
    assert prepared.winter_minimum == 0.7
    assert prepared.winter_maximum == 1.2


def test_ppf_table_rejects_incomplete_cell_coverage(tmp_path):
    source = tmp_path / "incomplete.txt"
    source.write_text("1 1\n", encoding="ascii")

    with pytest.raises(PipelineError, match="exactly 2"):
        prepare_ppf_input(
            static=_static(tmp_path),
            output_directory=tmp_path / "output",
            source_path=source,
        )
