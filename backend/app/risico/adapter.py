import json
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.risico.config import RisicoSettings
from app.risico.errors import ErrorCategory, PipelineError


@dataclass(frozen=True)
class RisicoExecutionResult:
    command: list[str]
    output_directory: Path
    output_files: tuple[Path, ...]
    stdout: str


class OfficialRisicoAdapter:
    """Isolated execution boundary for CIMA Foundation's EUPL-1.2 model."""

    def __init__(self, settings: RisicoSettings):
        self.settings = settings

    def availability(self) -> dict:
        executable = self.settings.risico_executable
        config = self.settings.risico_config_path
        runtime_inputs_ready = bool(
            self.settings.risico_vegetation_path
            and self.settings.risico_vegetation_path.exists()
            and self.settings.risico_fuel_mapping_path.exists()
        )
        return {
            "repository_url": self.settings.risico_repository_url,
            "release": self.settings.risico_release,
            "commit": self.settings.risico_commit,
            "license": "EUPL-1.2",
            "executable_configured": bool(executable),
            "executable_exists": bool(executable and executable.exists()),
            "config_exists": bool(config and config.exists()),
            "config_mode": "fixed" if config else "generated-per-run",
            "runtime_inputs_ready": runtime_inputs_ready,
            "profile": self.settings.risico_profile,
            "ready": bool(
                executable
                and executable.exists()
                and runtime_inputs_ready
                and (not config or config.exists())
                and self.settings.risico_commit
            ),
        }

    def run(
        self,
        input_path: Path,
        output_directory: Path,
        *,
        run_time: datetime,
        config_path: Path | None = None,
    ) -> RisicoExecutionResult:
        availability = self.availability()
        effective_config = config_path or self.settings.risico_config_path
        if not availability["ready"] and not (
            self.settings.risico_executable
            and self.settings.risico_executable.exists()
            and effective_config
            and effective_config.exists()
        ):
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                "Official RISICO executable, pinned commit, and configuration are required",
            )
        if run_time.tzinfo is None:
            raise PipelineError(
                ErrorCategory.CONFIGURATION_ERROR,
                "RISICO run_time must be timezone-aware",
            )
        if not input_path.exists():
            raise PipelineError(
                ErrorCategory.PRODUCT_NOT_FOUND,
                f"RISICO input does not exist: {input_path}",
            )
        output_directory.mkdir(parents=True, exist_ok=True)
        # The pinned RISICO CLI selects its NetCDF reader only when this
        # argument is a directory; file paths are treated as legacy binary input.
        model_input_path = input_path.parent if input_path.is_file() else input_path
        command = [
            str(self.settings.risico_executable),
            run_time.astimezone(timezone.utc).strftime("%Y%m%d%H%M"),
            str(effective_config),
            str(model_input_path),
        ]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=3600,
            check=False,
        )
        if result.returncode != 0:
            raise PipelineError(
                ErrorCategory.MODEL_EXECUTION_FAILED,
                f"RISICO exited with code {result.returncode}: {result.stderr[-2000:]}",
            )
        output_files = tuple(
            path for path in output_directory.rglob("*") if path.is_file()
        )
        available_names = {path.stem for path in output_files if path.suffix == ".nc"}
        missing = sorted(
            expected
            for expected in self.settings.risico_output_variables
            if expected not in available_names
        )
        if missing:
            diagnostics = (result.stderr or result.stdout)[-2000:]
            raise PipelineError(
                ErrorCategory.OUTPUT_VALIDATION_FAILED,
                f"RISICO outputs are missing required fields: {', '.join(missing)}. "
                f"Model diagnostics: {diagnostics}",
            )
        (output_directory / "execution-lineage.json").write_text(
            json.dumps(
                {
                    "repository_url": self.settings.risico_repository_url,
                    "release": self.settings.risico_release,
                    "commit": self.settings.risico_commit,
                    "license": "EUPL-1.2",
                    "command": command,
                    "input_path": str(input_path),
                    "config_path": str(effective_config),
                    "run_time_utc": run_time.astimezone(timezone.utc).isoformat(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return RisicoExecutionResult(command, output_directory, output_files, result.stdout)
