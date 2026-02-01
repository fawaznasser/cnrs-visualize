import json
from pathlib import Path

from app.tasks import ingest_dataset_asset


def main():
    sources_path = Path(__file__).parent / "sources.json"
    if not sources_path.exists():
        print("No sources.json found")
        return

    payloads = json.loads(sources_path.read_text())
    for payload in payloads:
        ingest_dataset_asset.delay(payload)
        print(f"Queued ingestion for {payload.get('uri')}")


if __name__ == "__main__":
    main()