from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.risico.adapter import OfficialRisicoAdapter


def test_netcdf_file_is_passed_to_risico_as_parent_directory(tmp_path: Path):
    executable = tmp_path / "risico-2023"
    executable.touch()
    config = tmp_path / "configuration.yml"
    config.touch()
    input_directory = tmp_path / "inputs"
    input_directory.mkdir()
    input_path = input_directory / "weather.nc"
    input_path.touch()
    output_directory = tmp_path / "outputs"

    settings = SimpleNamespace(
        risico_executable=executable,
        risico_config_path=None,
        risico_fuel_mapping_path=tmp_path / "mapping.yaml",
        risico_vegetation_path=tmp_path / "vegetation.txt",
        risico_profile="test",
        risico_commit="test",
        risico_repository_url="https://example.test/risico",
        risico_release="test",
        risico_output_variables=("dffm", "V", "I", "meteoIndex2"),
    )

    def fake_run(command, **_kwargs):
        for variable in settings.risico_output_variables:
            (output_directory / f"{variable}.nc").touch()
        assert command[3] == str(input_directory)
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    adapter = OfficialRisicoAdapter(settings)
    with patch.object(adapter, "availability", return_value={"ready": True}), patch(
        "app.risico.adapter.subprocess.run", side_effect=fake_run
    ):
        result = adapter.run(
            input_path,
            output_directory,
            run_time=datetime(2026, 7, 17, tzinfo=timezone.utc),
            config_path=config,
        )

    assert len(result.output_files) == 4
