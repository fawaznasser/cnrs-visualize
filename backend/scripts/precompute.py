import json
from pathlib import Path

from app.tasks import compute_zonal_stats


def main():
    config_path = Path(__file__).parent / "precompute.json"
    if not config_path.exists():
        print("No precompute.json found")
        return

    payloads = json.loads(config_path.read_text())
    for payload in payloads:
        compute_zonal_stats.delay(payload)
        print(f"Queued precompute for {payload.get('dataset_id')}:{payload.get('variable_key')}")


if __name__ == "__main__":
    main()
