import { useEffect, useMemo, useRef, useState } from "react";

type Dataset = {
  id: string;
  name: string;
  provider: string;
  category: string;
  data_type: string;
  format: string;
  variables?: Variable[];
};

type Variable = {
  id: string;
  dataset_id: string;
  variable_key: string;
  display_name: string;
  units: string;
  priority: string;
  style_default?: any;
};

type Asset = {
  id: string;
  dataset_id: string;
  variable_key: string;
  asset_type: string;
  time: string | null;
  uri: string;
};

type RasterSelection = {
  dataset: Dataset;
  variable: Variable;
  assets: Asset[];
  selectedIndex: number;
};

type VectorLayer = {
  key: string;
  dataset: Dataset;
  variable: Variable;
  layerName: string;
};

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8080/api";
const TITILER_BASE =
  process.env.NEXT_PUBLIC_TITILER_BASE_URL ||
  "http://localhost:8080/titiler";
const TILESERVER_BASE =
  process.env.NEXT_PUBLIC_TILESERVER_BASE_URL ||
  "http://localhost:8080/tiles";
const WS_URL =
  process.env.NEXT_PUBLIC_WS_URL || "ws://localhost:8080/ws/updates";

const categoryLabels: Record<string, string> = {
  observed: "Observed",
  nowcast: "Nowcast",
  forecast: "Forecast",
  reanalysis: "Reanalysis",
  static: "Static",
};

const seriesColors = ["#ffb703", "#2ec4b6", "#ef476f", "#8ecae6"];

function parseStyle(style: any) {
  if (!style) return {};
  if (typeof style === "string") {
    try {
      return JSON.parse(style);
    } catch {
      return {};
    }
  }
  return style;
}

function formatTime(value: string | null) {
  if (!value) return "static";
  try {
    return new Date(value).toLocaleString();
  } catch {
    return value;
  }
}

function buildTileUrl(uri: string, style: any) {
  const params = new URLSearchParams();
  params.set("url", uri);
  if (style?.rescale?.length === 2) {
    params.set("rescale", `${style.rescale[0]},${style.rescale[1]}`);
  }
  if (style?.colormap) {
    params.set("colormap", style.colormap);
  }
  return `${TITILER_BASE}/tiles/WebMercatorQuad/{z}/{x}/{y}.png?${params.toString()}`;
}

function computePolylinePoints(values: { time: string; value: number }[], width: number, height: number) {
  if (!values.length) return "";
  const allValues = values.map((v) => v.value);
  const min = Math.min(...allValues);
  const max = Math.max(...allValues);
  const range = max - min || 1;

  return values
    .map((v, idx) => {
      const x = (idx / (values.length - 1 || 1)) * width;
      const y = height - ((v.value - min) / range) * height;
      return `${x},${y}`;
    })
    .join(" ");
}

function LineChart({
  series,
}: {
  series: { label: string; values: { time: string; value: number }[] }[];
}) {
  const width = 240;
  const height = 80;
  return (
    <svg width={width} height={height} className="chart">
      {series.map((item, index) => (
        <polyline
          key={item.label}
          fill="none"
          stroke={seriesColors[index % seriesColors.length]}
          strokeWidth={2}
          points={computePolylinePoints(item.values, width, height)}
        />
      ))}
    </svg>
  );
}

export default function Home() {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<any>(null);
  const activeVectorsRef = useRef<VectorLayer[]>([]);
  const pointPickModeRef = useRef(false);

  const [apiStatus, setApiStatus] = useState("checking");
  const [wsStatus, setWsStatus] = useState("disconnected");
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [activeRaster, setActiveRaster] = useState<RasterSelection | null>(null);
  const [activeVectors, setActiveVectors] = useState<VectorLayer[]>([]);
  const [opacity, setOpacity] = useState(0.8);
  const [mapReady, setMapReady] = useState(false);
  const [identifyResult, setIdentifyResult] = useState<any>(null);
  const [notifications, setNotifications] = useState<string[]>([]);
  const [zonalResult, setZonalResult] = useState<any>(null);
  const [pointResult, setPointResult] = useState<any>(null);
  const [rasterMathResult, setRasterMathResult] = useState<any>(null);
  const [zonalForm, setZonalForm] = useState({
    zoneLayer: "admin_boundaries",
    zoneIds: "",
    reducer: "mean",
    start: "",
    end: "",
  });
  const [pointForm, setPointForm] = useState({
    reducer: "mean",
    start: "",
    end: "",
  });
  const [rasterMathForm, setRasterMathForm] = useState({
    expression: "A + B",
    outputName: "derived",
  });
  const [points, setPoints] = useState<{ lng: number; lat: number }[]>([]);
  const [pointPickMode, setPointPickMode] = useState(false);

  activeVectorsRef.current = activeVectors;
  pointPickModeRef.current = pointPickMode;

  useEffect(() => {
    fetch(`${API_BASE}/health`)
      .then((response) => {
        if (!response.ok) {
          throw new Error("Health check failed");
        }
        return response.json();
      })
      .then(() => setApiStatus("ok"))
      .catch(() => setApiStatus("error"));
  }, []);

  useEffect(() => {
    fetch(`${API_BASE}/datasets?include=variables`)
      .then((response) => response.json())
      .then((data) => setDatasets(data))
      .catch(() => setDatasets([]));
  }, []);

  useEffect(() => {
    let isMounted = true;
    const initMap = async () => {
      if (!mapContainerRef.current || mapRef.current) {
        return;
      }

      const maplibreModule = await import("maplibre-gl");
      const maplibregl = maplibreModule.default ?? maplibreModule;
      if (!isMounted || !mapContainerRef.current) {
        return;
      }

      const map = new maplibregl.Map({
        container: mapContainerRef.current,
        style: "https://demotiles.maplibre.org/style.json",
        center: [0, 18],
        zoom: 2,
      });

      map.addControl(new maplibregl.NavigationControl(), "top-right");
      map.on("load", () => setMapReady(true));

      map.on("click", (event: any) => {
        const { lng, lat } = event.lngLat;
        if (pointPickModeRef.current) {
          setPoints((prev) => [...prev, { lng, lat }]);
          setPointPickMode(false);
          return;
        }

        const layers = activeVectorsRef.current;
        if (!layers.length) {
          return;
        }

        Promise.all(
          layers.map((layer) =>
            fetch(`${API_BASE}/identify/vector`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                layer: layer.layerName,
                lng,
                lat,
                tolerance_px: 6,
              }),
            }).then((res) => res.json())
          )
        ).then((responses) => {
          const features = responses.flatMap((res) => res.features || []);
          if (features.length) {
            setIdentifyResult({
              lng,
              lat,
              features,
            });
          }
        });
      });

      mapRef.current = map;
    };

    initMap();

    return () => {
      isMounted = false;
      if (mapRef.current) {
        mapRef.current.remove();
        mapRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    const socket = new WebSocket(WS_URL);
    socket.onopen = () => setWsStatus("connected");
    socket.onclose = () => setWsStatus("disconnected");
    socket.onmessage = (event) => {
      setNotifications((prev) => [event.data, ...prev].slice(0, 5));
    };
    return () => {
      socket.close();
    };
  }, []);

  const datasetsByCategory = useMemo(() => {
    return datasets.reduce<Record<string, Dataset[]>>((acc, dataset) => {
      acc[dataset.category] = acc[dataset.category] || [];
      acc[dataset.category].push(dataset);
      return acc;
    }, {});
  }, [datasets]);

  const rasterStyle = useMemo(() => {
    if (!activeRaster) return {};
    return parseStyle(activeRaster.variable.style_default);
  }, [activeRaster]);

  useEffect(() => {
    if (!activeRaster) {
      return;
    }
    const style = parseStyle(activeRaster.variable.style_default);
    if (typeof style.opacity === "number") {
      setOpacity(style.opacity);
    } else {
      setOpacity(0.8);
    }
  }, [activeRaster]);

  useEffect(() => {
    if (!activeRaster) return;
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const currentAsset = activeRaster.assets[activeRaster.selectedIndex];
    if (!currentAsset) return;

    const tileUrl = buildTileUrl(currentAsset.uri, rasterStyle);
    const sourceId = "active-raster";
    const layerId = "active-raster";

    if (map.getLayer(layerId)) {
      map.removeLayer(layerId);
    }
    if (map.getSource(sourceId)) {
      map.removeSource(sourceId);
    }

    map.addSource(sourceId, {
      type: "raster",
      tiles: [tileUrl],
      tileSize: 256,
    });

    map.addLayer({
      id: layerId,
      type: "raster",
      source: sourceId,
      paint: {
        "raster-opacity": opacity,
      },
    });
  }, [activeRaster, rasterStyle, opacity, mapReady]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    const existingSources = activeVectors.map((layer) => layer.key);
    existingSources.forEach((key) => {
      const layerId = `vector-${key}`;
      const outlineId = `vector-${key}-outline`;
      const sourceId = `vector-${key}`;
      if (!map.getSource(sourceId)) {
        const vectorLayer = activeVectors.find((item) => item.key === key);
        if (!vectorLayer) return;
        map.addSource(sourceId, {
          type: "vector",
          tiles: [`${TILESERVER_BASE}/${vectorLayer.layerName}/{z}/{x}/{y}.pbf`],
        });
        map.addLayer({
          id: layerId,
          type: "fill",
          source: sourceId,
          "source-layer": vectorLayer.layerName,
          paint: {
            "fill-color": "#2ec4b6",
            "fill-opacity": 0.25,
          },
        });
        map.addLayer({
          id: outlineId,
          type: "line",
          source: sourceId,
          "source-layer": vectorLayer.layerName,
          paint: {
            "line-color": "#8ecae6",
            "line-width": 1,
          },
        });
      }
    });

    const allVectorSources = map
      .getStyle()
      ?.layers?.filter((layer: any) => layer.id.startsWith("vector-"))
      ?.map((layer: any) => layer.id.replace(/^vector-/, "").replace(/-outline$/, ""))
      ?.filter((value: string, index: number, arr: string[]) => arr.indexOf(value) === index);

    if (allVectorSources) {
      allVectorSources.forEach((key: string) => {
        if (!existingSources.includes(key)) {
          const layerId = `vector-${key}`;
          const outlineId = `vector-${key}-outline`;
          const sourceId = `vector-${key}`;
          if (map.getLayer(outlineId)) map.removeLayer(outlineId);
          if (map.getLayer(layerId)) map.removeLayer(layerId);
          if (map.getSource(sourceId)) map.removeSource(sourceId);
        }
      });
    }
  }, [activeVectors, mapReady]);

  const toggleRaster = async (dataset: Dataset, variable: Variable) => {
    const response = await fetch(
      `${API_BASE}/datasets/${dataset.id}/assets?variable_key=${encodeURIComponent(
        variable.variable_key
      )}`
    );
    const assets = (await response.json()) as Asset[];
    const sorted = [...assets].sort((a, b) => {
      if (!a.time || !b.time) return 0;
      return new Date(a.time).getTime() - new Date(b.time).getTime();
    });
    const selectedIndex = sorted.length ? sorted.length - 1 : 0;
    setActiveRaster({ dataset, variable, assets: sorted, selectedIndex });
  };

  const toggleVector = async (dataset: Dataset, variable: Variable) => {
    const key = `${dataset.id}:${variable.variable_key}`;
    if (activeVectors.find((item) => item.key === key)) {
      setActiveVectors((prev) => prev.filter((item) => item.key !== key));
      return;
    }

    const response = await fetch(`${API_BASE}/datasets/${dataset.id}/assets`);
    const assets = (await response.json()) as Asset[];
    const vectorAsset = assets.find((asset) => asset.asset_type === "vector_table");
    if (!vectorAsset) return;

    setActiveVectors((prev) => [
      ...prev,
      {
        key,
        dataset,
        variable,
        layerName: vectorAsset.uri,
      },
    ]);
  };

  const submitZonal = async () => {
    if (!activeRaster) return;
    const zoneIds = zonalForm.zoneIds
      .split(",")
      .map((id) => id.trim())
      .filter(Boolean);

    const response = await fetch(`${API_BASE}/analytics/zonal`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        dataset_id: activeRaster.dataset.id,
        variable_key: activeRaster.variable.variable_key,
        zone_layer: zonalForm.zoneLayer,
        zone_ids: zoneIds,
        reducer: zonalForm.reducer,
        time_range: {
          start: zonalForm.start || null,
          end: zonalForm.end || null,
        },
      }),
    });
    const data = await response.json();
    pollJob(data.job_id, setZonalResult);
  };

  const submitPoint = async () => {
    if (!activeRaster) return;
    const response = await fetch(`${API_BASE}/analytics/point_timeseries`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        dataset_id: activeRaster.dataset.id,
        variable_key: activeRaster.variable.variable_key,
        points,
        reducer: pointForm.reducer,
        time_range: {
          start: pointForm.start || null,
          end: pointForm.end || null,
        },
      }),
    });
    const data = await response.json();
    pollJob(data.job_id, setPointResult);
  };

  const submitRasterMath = async () => {
    if (!activeRaster) return;
    const response = await fetch(`${API_BASE}/analytics/raster_math`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        expression: rasterMathForm.expression,
        output_name: rasterMathForm.outputName,
        inputs: [
          {
            label: "A",
            dataset_id: activeRaster.dataset.id,
            variable_key: activeRaster.variable.variable_key,
            time: activeRaster.assets[activeRaster.selectedIndex]?.time,
          },
        ],
      }),
    });
    const data = await response.json();
    pollJob(data.job_id, setRasterMathResult);
  };

  const pollJob = (jobId: string, setter: (value: any) => void) => {
    const interval = setInterval(async () => {
      const response = await fetch(`${API_BASE}/jobs/${jobId}/result`);
      if (response.status === 202) return;
      const data = await response.json();
      setter(data.result);
      clearInterval(interval);
    }, 2000);
  };

  const activeRasterTime = activeRaster?.assets[activeRaster.selectedIndex]?.time || null;

  return (
    <div className="page">
      <header className="header">
        <h1>Climate + Flood Data Dashboard</h1>
        <span className={`status ${apiStatus}`}>API: {apiStatus}</span>
        <span className={`status ${wsStatus}`}>WS: {wsStatus}</span>
      </header>

      <aside className="sidebar">
        <div className="section">
          <h2>Layers</h2>
          <p className="hint">Pick a raster layer or toggle vectors.</p>
          {Object.entries(datasetsByCategory).map(([category, items]) => (
            <div key={category} className="category">
              <h3>{categoryLabels[category] || category}</h3>
              {items.map((dataset) => (
                <div key={dataset.id} className="dataset">
                  <div className="dataset-title">{dataset.name}</div>
                  {dataset.variables?.map((variable) => (
                    <button
                      key={variable.id}
                      className={
                        dataset.data_type === "vector"
                          ? activeVectors.find(
                              (item) =>
                                item.dataset.id === dataset.id &&
                                item.variable.variable_key === variable.variable_key
                            )
                            ? "layer-button active"
                            : "layer-button"
                          : activeRaster?.dataset.id === dataset.id &&
                            activeRaster.variable.variable_key === variable.variable_key
                          ? "layer-button active"
                          : "layer-button"
                      }
                      onClick={() =>
                        dataset.data_type === "vector"
                          ? toggleVector(dataset, variable)
                          : toggleRaster(dataset, variable)
                      }
                    >
                      <span>{variable.display_name}</span>
                      <span className="meta">{dataset.data_type}</span>
                    </button>
                  ))}
                </div>
              ))}
            </div>
          ))}
        </div>
      </aside>

      <section className="panel">
        <div className="section">
          <h2>Active Raster</h2>
          {activeRaster ? (
            <>
              <div className="active-row">
                <div>
                  <strong>{activeRaster.dataset.name}</strong>
                  <div className="meta">
                    {activeRaster.variable.display_name} ? {activeRaster.variable.units}
                  </div>
                </div>
                <div className="meta">{formatTime(activeRasterTime)}</div>
              </div>
              {activeRaster.assets.length > 1 && (
                <div className="slider">
                  <input
                    type="range"
                    min={0}
                    max={activeRaster.assets.length - 1}
                    value={activeRaster.selectedIndex}
                    onChange={(event) =>
                      setActiveRaster((prev) =>
                        prev
                          ? { ...prev, selectedIndex: Number(event.target.value) }
                          : prev
                      )
                    }
                  />
                  <div className="slider-labels">
                    <span>{formatTime(activeRaster.assets[0].time)}</span>
                    <span>{formatTime(activeRaster.assets[activeRaster.assets.length - 1].time)}</span>
                  </div>
                </div>
              )}
              <div className="control">
                <label>Opacity</label>
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={opacity}
                  onChange={(event) => setOpacity(Number(event.target.value))}
                />
              </div>
            </>
          ) : (
            <p className="hint">Select a raster dataset to see controls.</p>
          )}
        </div>

        <div className="section">
          <h2>Identify</h2>
          {identifyResult ? (
            <div className="identify">
              <div className="meta">
                {identifyResult.features.length} feature(s) @ {identifyResult.lng.toFixed(4)},
                {identifyResult.lat.toFixed(4)}
              </div>
              <pre>{JSON.stringify(identifyResult.features[0]?.properties, null, 2)}</pre>
            </div>
          ) : (
            <p className="hint">Click a vector layer to inspect attributes.</p>
          )}
        </div>

        <div className="section">
          <h2>Analytics</h2>
          <div className="tabs">
            <div className="tab">
              <h3>Zonal Stats</h3>
              <label>Zone layer</label>
              <input
                value={zonalForm.zoneLayer}
                onChange={(event) =>
                  setZonalForm({ ...zonalForm, zoneLayer: event.target.value })
                }
              />
              <label>Zone IDs (comma)</label>
              <input
                value={zonalForm.zoneIds}
                onChange={(event) =>
                  setZonalForm({ ...zonalForm, zoneIds: event.target.value })
                }
              />
              <label>Reducer</label>
              <select
                value={zonalForm.reducer}
                onChange={(event) =>
                  setZonalForm({ ...zonalForm, reducer: event.target.value })
                }
              >
                <option value="mean">mean</option>
                <option value="sum">sum</option>
                <option value="min">min</option>
                <option value="max">max</option>
              </select>
              <div className="row">
                <input
                  placeholder="start (YYYY-MM-DD)"
                  value={zonalForm.start}
                  onChange={(event) =>
                    setZonalForm({ ...zonalForm, start: event.target.value })
                  }
                />
                <input
                  placeholder="end (YYYY-MM-DD)"
                  value={zonalForm.end}
                  onChange={(event) =>
                    setZonalForm({ ...zonalForm, end: event.target.value })
                  }
                />
              </div>
              <button onClick={submitZonal} disabled={!activeRaster}>Run zonal</button>
              {zonalResult && (
                <div className="result">
                  <LineChart
                    series={(zonalResult.series || []).map((item: any, index: number) => ({
                      label: `Zone ${item.zone_id || index + 1}`,
                      values: item.values || [],
                    }))}
                  />
                  <pre>{JSON.stringify(zonalResult.series?.[0], null, 2)}</pre>
                </div>
              )}
            </div>

            <div className="tab">
              <h3>Point Stats</h3>
              <div className="row">
                <button
                  className={pointPickMode ? "layer-button active" : "layer-button"}
                  onClick={() => setPointPickMode((prev) => !prev)}
                >
                  {pointPickMode ? "Click map to add point" : "Add point from map"}
                </button>
                <button onClick={() => setPoints([])}>Clear points</button>
              </div>
              <div className="meta">{points.length} point(s) selected</div>
              <label>Reducer</label>
              <select
                value={pointForm.reducer}
                onChange={(event) =>
                  setPointForm({ ...pointForm, reducer: event.target.value })
                }
              >
                <option value="mean">mean</option>
                <option value="sum">sum</option>
                <option value="min">min</option>
                <option value="max">max</option>
              </select>
              <div className="row">
                <input
                  placeholder="start (YYYY-MM-DD)"
                  value={pointForm.start}
                  onChange={(event) =>
                    setPointForm({ ...pointForm, start: event.target.value })
                  }
                />
                <input
                  placeholder="end (YYYY-MM-DD)"
                  value={pointForm.end}
                  onChange={(event) =>
                    setPointForm({ ...pointForm, end: event.target.value })
                  }
                />
              </div>
              <button onClick={submitPoint} disabled={!activeRaster || !points.length}>
                Run point series
              </button>
              {pointResult && (
                <div className="result">
                  <LineChart
                    series={(pointResult.series || []).map((item: any, index: number) => ({
                      label: `Point ${item.point_id || index + 1}`,
                      values: item.values || [],
                    }))}
                  />
                  <pre>{JSON.stringify(pointResult.series?.[0], null, 2)}</pre>
                </div>
              )}
            </div>

            <div className="tab">
              <h3>Raster Math</h3>
              <label>Expression</label>
              <input
                value={rasterMathForm.expression}
                onChange={(event) =>
                  setRasterMathForm({ ...rasterMathForm, expression: event.target.value })
                }
              />
              <label>Output name</label>
              <input
                value={rasterMathForm.outputName}
                onChange={(event) =>
                  setRasterMathForm({ ...rasterMathForm, outputName: event.target.value })
                }
              />
              <button onClick={submitRasterMath} disabled={!activeRaster}>
                Compute raster math
              </button>
              {rasterMathResult && (
                <pre>{JSON.stringify(rasterMathResult, null, 2)}</pre>
              )}
            </div>
          </div>
        </div>
      </section>

      {activeRaster && (
        <div className="legend">
          <div className="legend-title">Legend</div>
          <div className="legend-bar" />
          <div className="legend-labels">
            <span>{rasterStyle?.rescale?.[0] ?? 0}</span>
            <span>{rasterStyle?.rescale?.[1] ?? 100}</span>
          </div>
        </div>
      )}

      <div className="notifications">
        <div className="legend-title">Realtime</div>
        {notifications.length === 0 && <div className="hint">No updates yet.</div>}
        {notifications.map((note, index) => (
          <div key={index} className="meta">
            {note}
          </div>
        ))}
      </div>

      <div ref={mapContainerRef} className="map" />
    </div>
  );
}
