Place your OpenMapTiles-compatible `.mbtiles` file(s) in this directory.

Examples:
- `lebanon.mbtiles`
- `region.mbtiles`

Then run:

```powershell
docker compose -f infra\docker-compose.yml up -d --build openmaptiles frontend nginx
```

Service URL:
- `http://localhost:8083`

Style URL for the app dropdown:
- `http://localhost:8083/styles/basic-preview/style.json`
