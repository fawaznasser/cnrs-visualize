import { useEffect, useMemo, useRef, useState } from "react";

import type { CSSProperties } from "react";

type Dataset = {
  id: string;
  name: string;
  provider: string;
  category: string;
  data_type: string;
  format: string;
  min_time?: string | null;
  max_time?: string | null;
  time_step_seconds?: number | null;
  created_at?: string | null;
  updated_at?: string | null;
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

type CumulativeDirection = "past" | "future";
type RasterViewMode = "native" | "smooth" | "surface" | "zones" | "contour";

type CumulativeRaster = {
  dataset_id: string;
  variable_key: string;
  dataset_name: string;
  direction: CumulativeDirection;
  window_hours: number;
  asset_count: number;
  start_time: string;
  end_time: string;
  anchor_time: string;
  uri: string;
  label: string;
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

type GoogleFloodForecastRange = {
  value: number;
  start_time?: string | null;
  end_time?: string | null;
};

type GoogleFloodForecast = {
  gauge_id: string;
  issued_time?: string | null;
  unit?: string | null;
  unit_label?: string | null;
  quality_verified?: boolean | null;
  gauge_model_id?: string | null;
  thresholds?: {
    warning?: number | null;
    danger?: number | null;
    extreme?: number | null;
  };
  forecast_ranges: GoogleFloodForecastRange[];
};

type ZonesOverlayResponse = {
  dataset_id: string;
  variable_key: string;
  dataset_name: string;
  threshold: number;
  class_breaks: number[];
  feature_count: number;
  halo_zones?: GeoJSON.FeatureCollection;
  zones: GeoJSON.FeatureCollection;
};

type ProductDefinition = {
  product_key: string;
  name: string;
  provider?: string;
  category?: string;
  hazard_family?: string;
  pipeline_type?: "raw" | "derived" | string;
  generation_mode?: string;
  update_cadence?: string;
  retention_policy?: string;
  default_render_mode?: string;
  processing_chain?: string[];
  depends_on?: string[];
  registered?: boolean;
  dataset_id?: string | null;
  data_type?: string | null;
  latest_time?: string | null;
  asset_count?: number;
};

type ArchitectureLayer = {
  name: string;
  responsibilities: string[];
  current_components: string[];
};

type ArchitectureBlueprint = {
  layers: ArchitectureLayer[];
  design_principles: string[];
};

function resolveServiceUrl(
  envValue: string | undefined,
  proxyPath: string,
  localPort: number,
  localPath: string = proxyPath
) {
  const path = envValue || proxyPath;
  const isAbsolute = /^https?:\/\//i.test(path);
  if (isAbsolute) return path;
  if (typeof window === "undefined") {
    return `http://localhost:${localPort}${localPath}`;
  }

  const protocol = window.location.protocol;
  const hostname = window.location.hostname;
  if (window.location.port === "3000") {
    return `${protocol}//${hostname}:${localPort}${localPath}`;
  }
  return path;
}

function resolveWebSocketUrl(envValue: string | undefined) {
  const path = envValue || "/ws/updates";
  if (/^wss?:\/\//i.test(path)) return path;
  if (typeof window === "undefined") {
    return `ws://localhost:8001${path}`;
  }

  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const hostname = window.location.hostname;
  if (window.location.port === "3000") {
    return `${protocol}//${hostname}:8001${path}`;
  }
  return `${protocol}//${window.location.host}${path}`;
}

const API_BASE = resolveServiceUrl(process.env.NEXT_PUBLIC_API_BASE_URL, "/api", 8001, "");
const TITILER_BASE = resolveServiceUrl(
  process.env.NEXT_PUBLIC_TITILER_BASE_URL,
  "/titiler",
  8081,
  ""
);
const TILESERVER_BASE = resolveServiceUrl(
  process.env.NEXT_PUBLIC_TILESERVER_BASE_URL,
  "/tiles",
  8082,
  ""
);
const WS_URL = resolveWebSocketUrl(process.env.NEXT_PUBLIC_WS_URL);
const OSM_POSITRON_STYLE = "https://tiles.basemaps.cartocdn.com/gl/positron-gl-style/style.json";
const HYBRID_IMAGERY_TILES = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";

type BaseMap = "carto" | "google-maps" | "google-satellite";
const BASEMAP_LABELS: Record<BaseMap, string> = {
  "carto": "Map",
  "google-maps": "Google",
  "google-satellite": "Satellite",
};
const BASEMAP_ICONS: Record<BaseMap, string> = {
  "carto": "Map",
  "google-maps": "G",
  "google-satellite": "Sat",
};
// Google tile URLs - no API key needed for public raster tiles
const GOOGLE_MAPS_TILES = "https://mt1.google.com/vt/lyrs=r&x={x}&y={y}&z={z}";
const GOOGLE_SATELLITE_TILES = "https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}";

const categoryLabels: Record<string, string> = {
  observed: "Observed",
  nowcast: "Nowcast",
  forecast: "Forecast",
  reanalysis: "Reanalysis",
  static: "Static",
};

const seriesColors = ["#ffb703", "#2ec4b6", "#ef476f", "#8ecae6"];
const LEBANON_TIMEZONE = "Asia/Beirut";
const LEBANON_DATE_TIME_FORMATTER = new Intl.DateTimeFormat("en-GB", {
  timeZone: LEBANON_TIMEZONE,
  year: "numeric",
  month: "numeric",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
  second: "2-digit",
});
const MIDDLE_EAST_BOUNDS: [[number, number], [number, number]] = [
  [25.0, 10.0],
  [65.0, 43.0],
];
const RASTER_LOOKBACK_DAYS = 5;
const RASTER_LOOKAHEAD_DAYS = 10;
const CUMULATIVE_WINDOW_OPTIONS: Array<{
  key: string;
  label: string;
  shortLabel: string;
  direction: CumulativeDirection;
  hours: number;
}> = [
  { key: "past-3h", label: "Last 3 hours", shortLabel: "3h", direction: "past", hours: 3 },
  { key: "past-6h", label: "Last 6 hours", shortLabel: "6h", direction: "past", hours: 6 },
  { key: "past-9h", label: "Last 9 hours", shortLabel: "9h", direction: "past", hours: 9 },
  { key: "past-12h", label: "Last 12 hours", shortLabel: "12h", direction: "past", hours: 12 },
  { key: "past-24h", label: "Last 24 hours", shortLabel: "24h", direction: "past", hours: 24 },
  { key: "past-48h", label: "Last 2 days", shortLabel: "2d", direction: "past", hours: 48 },
  { key: "past-72h", label: "Last 3 days", shortLabel: "3d", direction: "past", hours: 72 },
  { key: "future-3h", label: "Coming 3 hours", shortLabel: "3h", direction: "future", hours: 3 },
  { key: "future-6h", label: "Coming 6 hours", shortLabel: "6h", direction: "future", hours: 6 },
  { key: "future-9h", label: "Coming 9 hours", shortLabel: "9h", direction: "future", hours: 9 },
  { key: "future-12h", label: "Coming 12 hours", shortLabel: "12h", direction: "future", hours: 12 },
  { key: "future-24h", label: "Coming 24 hours", shortLabel: "24h", direction: "future", hours: 24 },
  { key: "future-48h", label: "Coming 2 days", shortLabel: "2d", direction: "future", hours: 48 },
  { key: "future-72h", label: "Coming 3 days", shortLabel: "3d", direction: "future", hours: 72 },
];

const sourceOwnerCadence: Record<string, string> = {
  "google-flood": "near real-time",
  chirps: "daily, with publication lag",
  imerg: "30 min, near real-time",
  smap: "3-hourly, with latency",
  gfs: "every 6 h",
  gefs: "every 6 h",
  era5: "hourly, reanalysis lag of days",
  gsmap: "hourly, near real-time",
  persiann: "hourly, near real-time",
  scampr: "hourly",
  "ecmwf-open": "every 6 h",
  gdps: "every 12 h",
  icon: "every 6 h",
  hsaf: "product dependent",
  modis: "product dependent",
  viirs: "every 8 days",
  acmad: "every 10 days",
};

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

function formatInLebanonTime(value: string | null | undefined, emptyValue: string) {
  if (!value) return emptyValue;
  try {
    return LEBANON_DATE_TIME_FORMATTER.format(new Date(value));
  } catch {
    return value;
  }
}

function datasetLatestUpdate(dataset: Dataset | undefined) {
  if (!dataset) return "Pending";
  const latest = dataset.max_time || dataset.updated_at || dataset.created_at || null;
  return latest ? formatInLebanonTime(latest, "Pending") : "Pending";
}

function datasetFreshnessNote(dataset: Dataset | undefined) {
  if (!dataset) return "";
  if (dataset.name === "VIIRS FAPAR") {
    return "8-day vegetation composite, not live";
  }
  if (dataset.name === "MODIS Snow") {
    return "daily snow product, published with upstream lag";
  }
  return "";
}

function datasetLatestLabel(dataset: Dataset | undefined) {
  if (!dataset) return "Latest: Pending";
  if (dataset.name === "VIIRS FAPAR") {
    return `Latest published composite: ${datasetLatestUpdate(dataset)}`;
  }
  return `Latest: ${datasetLatestUpdate(dataset)}`;
}

function productCadenceLabel(product: ProductDefinition | undefined) {
  if (!product?.update_cadence) return "";
  return `Owner updates: ${product.update_cadence}`;
}

function productPipelineLabel(product: ProductDefinition | undefined) {
  if (!product?.pipeline_type && !product?.default_render_mode) return "";
  const left = product.pipeline_type || "raw";
  const right = product.default_render_mode || "native";
  return `${left} -> ${right}`;
}

function sourceStatusLabel(dataset: Dataset | undefined, variable: Variable | undefined, isActive: boolean) {
  if (!dataset || !variable) return "Pending";
  return isActive ? "Hide" : "Show";
}

function preferredDatasetBounds(datasetName: string | undefined): [[number, number], [number, number]] | null {
  if (!datasetName) return null;
  if (
    datasetName === "GFS Forecast Precipitation" ||
    datasetName === "GEFS Forecast Precipitation" ||
    datasetName === "ECMWF Open Forecast" ||
    datasetName === "GDPS Forecast" ||
    datasetName === "ICON Forecast" ||
    datasetName === "CHIRPS Daily Precipitation" ||
    datasetName === "ERA5 Reanalysis Precipitation" ||
    datasetName === "PERSIANN PDIRNow Hourly Precipitation" ||
    datasetName === "SCaMPR Precipitation" ||
    datasetName === "SMAP Rootzone Soil Moisture" ||
    datasetName === "GSMaP Precipitation" ||
    datasetName === "MODIS Snow" ||
    datasetName === "VIIRS FAPAR"
  ) {
    return MIDDLE_EAST_BOUNDS;
  }
  if (datasetName === "ACMAD CDI") {
    return [
      [-18.0, -35.0],
      [66.0, 40.0],
    ];
  }
  return null;
}

function displayDatasetName(dataset: Dataset | undefined) {
  if (!dataset) return "";
  if (dataset.name === "GSMaP Precipitation") {
    return "GSMaP 24h Accumulation";
  }
  return dataset.name;
}

function displayVariableName(dataset: Dataset | undefined, variable: Variable | undefined) {
  if (!dataset || !variable) return "";
  if (dataset.name === "GSMaP Precipitation") {
    return "24h Accumulated Precipitation";
  }
  return variable.display_name;
}

function displayVariableUnits(dataset: Dataset | undefined, variable: Variable | undefined) {
  if (!dataset || !variable) return "";
  if (dataset.name === "SMAP Rootzone Soil Moisture") {
    return "m3/m3";
  }
  return variable.units;
}

function isPrecipitationSelection(selection: RasterSelection | null) {
  if (!selection) return false;
  const datasetName = (selection.dataset.name || "").toLowerCase();
  const variableName = (selection.variable.display_name || "").toLowerCase();
  const variableKey = (selection.variable.variable_key || "").toLowerCase();
  const units = (selection.variable.units || "").toLowerCase();

  if (datasetName.includes("precip") || variableName.includes("precip") || variableKey.includes("precip")) {
    return true;
  }

  return units === "mm" || units === "mm/h" || units === "mm/day";
}

function isForecastPrecipitationSelection(selection: RasterSelection | null) {
  return Boolean(
    selection &&
    selection.dataset.category === "forecast" &&
    isPrecipitationSelection(selection)
  );
}

function defaultRasterViewMode(selection: RasterSelection | null): RasterViewMode {
  if (!selection) return "native";
  const datasetName = selection.dataset.name || "";
  if (
    datasetName === "ACMAD CDI" ||
    datasetName === "MODIS Snow" ||
    datasetName === "VIIRS FAPAR"
  ) {
    return "zones";
  }
  if (isForecastPrecipitationSelection(selection)) {
    return "surface";
  }
  return "native";
}

function rasterViewModeNote(mode: RasterViewMode) {
  if (mode === "zones") {
    return "Merges active raster cells into filled zones for sparse products.";
  }
  if (mode === "contour") {
    return "Renders classed filled contours with soft color bands and isolines.";
  }
  if (mode === "smooth") {
    return "Interpolates the source grid to soften block edges.";
  }
  if (mode === "surface") {
    return "Uses stronger smoothing and color lift for coarse rasters.";
  }
  return "Shows the source grid as published.";
}

function zonesThreshold(selection: RasterSelection | null, style: any) {
  if (!selection) return 0;
  if (selection.dataset.name === "MODIS Snow") return 1;
  if (selection.dataset.name === "VIIRS FAPAR") return 0.08;
  if (selection.dataset.name === "ACMAD CDI") return 0.5;
  const min = Number(style?.rescale?.[0] ?? 0);
  if (isPrecipitationSelection(selection)) {
    return Math.max(1, min);
  }
  return Math.max(0, min);
}

function rgbaToCss(rgba: [number, number, number, number]) {
  return `rgba(${rgba[0]}, ${rgba[1]}, ${rgba[2]}, ${(rgba[3] / 255).toFixed(3)})`;
}

function lightenCssColor(color: string, blend = 0.62) {
  const normalized = color.trim();
  if (normalized.startsWith("#")) {
    const rgba = hexToRgba(normalized);
    const mix = Math.max(0, Math.min(1, blend));
    const r = Math.round(rgba[0] + (255 - rgba[0]) * mix);
    const g = Math.round(rgba[1] + (255 - rgba[1]) * mix);
    const b = Math.round(rgba[2] + (255 - rgba[2]) * mix);
    return `rgba(${r}, ${g}, ${b}, ${(rgba[3] / 255).toFixed(3)})`;
  }

  const match = normalized.match(/rgba?\(([^)]+)\)/i);
  if (!match) return color;
  const parts = match[1].split(",").map((part) => part.trim());
  const r = Number(parts[0]);
  const g = Number(parts[1]);
  const b = Number(parts[2]);
  const a = parts[3] !== undefined ? Number(parts[3]) : 1;
  if (![r, g, b].every(Number.isFinite)) return color;
  const mix = Math.max(0, Math.min(1, blend));
  const lr = Math.round(r + (255 - r) * mix);
  const lg = Math.round(g + (255 - g) * mix);
  const lb = Math.round(b + (255 - b) * mix);
  const alpha = Number.isFinite(a) ? Math.max(0, Math.min(1, a)) : 1;
  return `rgba(${lr}, ${lg}, ${lb}, ${alpha.toFixed(3)})`;
}

function zonePaletteFromColorMap(colorMap: TitilerColorMap) {
  const entries = Object.entries(colorMap)
    .map(([key, rgba]) => ({ idx: Number(key), rgba }))
    .filter(
      (entry): entry is { idx: number; rgba: [number, number, number, number] } =>
        Number.isFinite(entry.idx) && Array.isArray(entry.rgba) && entry.rgba.length === 4
    )
    .sort((a, b) => a.idx - b.idx);

  if (entries.length === 0) return null;

  const fillEntry = entries[Math.min(entries.length - 1, Math.max(0, Math.floor(entries.length * 0.72)))];
  const lineEntry = entries[Math.min(entries.length - 1, Math.max(0, Math.floor(entries.length * 0.9)))];
  return {
    fill: rgbaToCss(fillEntry.rgba),
    line: rgbaToCss(lineEntry.rgba),
    fillOpacity: 0.3,
  };
}

function zoneColorsFromColorMap(colorMap: TitilerColorMap) {
  const entries = Object.entries(colorMap)
    .map(([key, rgba]) => ({ idx: Number(key), rgba }))
    .filter(
      (entry): entry is { idx: number; rgba: [number, number, number, number] } =>
        Number.isFinite(entry.idx) && Array.isArray(entry.rgba) && entry.rgba.length === 4
    )
    .sort((a, b) => a.idx - b.idx);
  const colors: string[] = [];
  let lastColor = "";
  entries.forEach(({ rgba }) => {
    const color = rgbaToCss(rgba);
    if (color !== lastColor) {
      colors.push(color);
      lastColor = color;
    }
  });
  return colors;
}

function zonePalette(selection: RasterSelection | null, style: any) {
  if (!selection) {
    return { fill: "#2563eb", line: "#1d4ed8", fillOpacity: 0.32 };
  }
  if (style?.colormap && typeof style.colormap === "object") {
    const derived = zonePaletteFromColorMap(style.colormap as TitilerColorMap);
    if (derived) return derived;
  }
  switch (style?.colormap) {
    case "blues":
      return { fill: "#60a5fa", line: "#1d4ed8", fillOpacity: 0.34 };
    case "inferno":
      return { fill: "#f97316", line: "#7c2d12", fillOpacity: 0.3 };
    case "ylgn":
      return { fill: "#84cc16", line: "#3f6212", fillOpacity: 0.3 };
    case "ylgnbu":
      return { fill: "#14b8a6", line: "#155e75", fillOpacity: 0.3 };
    case "viridis":
      return { fill: "#22c55e", line: "#166534", fillOpacity: 0.3 };
    case "turbo":
      return { fill: "#f97316", line: "#1d4ed8", fillOpacity: 0.3 };
    default:
      break;
  }
  if (selection.dataset.name === "MODIS Snow") {
    return { fill: "#7dd3fc", line: "#0ea5e9", fillOpacity: 0.34 };
  }
  if (selection.dataset.name === "ACMAD CDI") {
    return { fill: "#2563eb", line: "#1d4ed8", fillOpacity: 0.3 };
  }
  return { fill: "#2563eb", line: "#1d4ed8", fillOpacity: 0.28 };
}

function zoneColors(selection: RasterSelection | null, style: any) {
  if (style?.colormap && typeof style.colormap === "object") {
    const derived = zoneColorsFromColorMap(style.colormap as TitilerColorMap);
    if (derived.length > 0) return derived;
  }
  switch (style?.colormap) {
    case "blues":
      return ["#dbeafe", "#93c5fd", "#60a5fa", "#3b82f6", "#2563eb", "#1d4ed8"];
    case "inferno":
      return ["#fef3c7", "#fdba74", "#fb923c", "#f97316", "#ea580c", "#7c2d12"];
    case "ylgn":
      return ["#ecfccb", "#bef264", "#84cc16", "#65a30d", "#4d7c0f", "#365314"];
    case "ylgnbu":
      return ["#d9f99d", "#86efac", "#2dd4bf", "#14b8a6", "#0891b2", "#155e75"];
    case "viridis":
      return ["#a7f3d0", "#4ade80", "#22c55e", "#16a34a", "#15803d", "#166534"];
    case "turbo":
      return ["#fde68a", "#fb923c", "#f97316", "#ef4444", "#8b5cf6", "#1d4ed8"];
    default:
      break;
  }
  if (selection?.dataset.name === "MODIS Snow") {
    return ["#e0f2fe", "#bae6fd", "#7dd3fc", "#38bdf8", "#0ea5e9", "#0369a1"];
  }
  if (selection?.dataset.name === "ACMAD CDI") {
    return ["#bfdbfe", "#93c5fd", "#60a5fa", "#3b82f6", "#2563eb", "#1d4ed8"];
  }
  return ["#bfdbfe", "#93c5fd", "#60a5fa", "#3b82f6", "#2563eb", "#1d4ed8"];
}

function zoneClassBreaks(selection: RasterSelection | null, style: any) {
  const min = Number(style?.rescale?.[0] ?? zonesThreshold(selection, style));
  const max = Number(style?.rescale?.[1] ?? Math.max(min + 1, min + 5));
  const colors = zoneColors(selection, style);
  const classCount = Math.max(2, Math.min(colors.length, 8));
  const lower = Number.isFinite(min) ? min : 0;
  const upper = Number.isFinite(max) && max > lower ? max : lower + 1;
  return Array.from({ length: classCount + 1 }, (_, index) =>
    Number((lower + ((upper - lower) * index) / classCount).toFixed(4))
  );
}

function effectivePrecipPaletteKey(selection: RasterSelection | null, settings: PrecipLegendSettings, viewMode: RasterViewMode) {
  const darkPalettes = new Set(["mono-white", "charcoal-frost", "violet-white-wine", "peach-magenta-night"]);
  if (isForecastPrecipitationSelection(selection) && viewMode !== "native" && darkPalettes.has(settings.paletteKey)) {
    return "current";
  }
  return settings.paletteKey;
}

function effectivePrecipScale(selection: RasterSelection | null, settings: PrecipLegendSettings, viewMode: RasterViewMode) {
  if (!isForecastPrecipitationSelection(selection) || viewMode === "native") {
    return [settings.min, settings.max] as [number, number];
  }

  const safeMin = Math.max(0, settings.min);
  const compressedMax = Math.min(settings.max, 120);
  return [safeMin, Math.max(safeMin + 1, compressedMax)] as [number, number];
}

function cumulativeOptionByKey(value: string) {
  return CUMULATIVE_WINDOW_OPTIONS.find((option) => option.key === value) || null;
}

function cumulativeModeLabel(cumulativeRaster: CumulativeRaster | null, selectedKey: string) {
  if (!cumulativeRaster) {
    if (selectedKey === "instant") return "Instant snapshot";
    const pendingOption = cumulativeOptionByKey(selectedKey);
    return pendingOption ? pendingOption.label : "Instant snapshot";
  }
  return cumulativeRaster.label;
}

function hasAssetsInWindow(
  assets: Asset[],
  anchorTime: string | null,
  direction: CumulativeDirection,
  hours: number
) {
  if (!anchorTime) return false;
  const anchorMs = new Date(anchorTime).getTime();
  if (!Number.isFinite(anchorMs)) return false;
  const startMs = direction === "past" ? anchorMs - hours * 60 * 60 * 1000 : anchorMs;
  const endMs = direction === "past" ? anchorMs : anchorMs + hours * 60 * 60 * 1000;

  return assets.some((asset) => {
    if (!asset.time) return false;
    const ts = new Date(asset.time).getTime();
    if (!Number.isFinite(ts)) return false;
    if (direction === "past") {
      return ts >= startMs && ts < anchorMs;
    }
    return ts > anchorMs && ts <= endMs;
  });
}

function effectiveRasterStyle(
  selection: RasterSelection | null,
  precipSettings?: PrecipLegendSettings,
  viewMode: RasterViewMode = "native"
) {
  if (!selection) return {};
  const base = parseStyle(selection.variable.style_default);
  const isPrecipitationDataset = isPrecipitationSelection(selection);

  if (isPrecipitationDataset) {
    const baseSettings = precipSettings || {
      min: PRECIP_DEFAULT_MIN,
      max: PRECIP_DEFAULT_MAX,
      paletteKey: PRECIP_PALETTE_PRESETS[0].key,
    };
    const settings = {
      ...baseSettings,
      paletteKey: effectivePrecipPaletteKey(selection, baseSettings, viewMode),
    };
    const rescale = effectivePrecipScale(selection, settings, viewMode);
    const forecastSurface = isForecastPrecipitationSelection(selection) && viewMode === "surface";
    const forecastSmooth = isForecastPrecipitationSelection(selection) && viewMode === "smooth";
    return {
      ...base,
      // Unified precipitation rendering across sources for direct visual comparison.
      nodata: -9999,
      rescale,
      colormap: buildPrecipColorMap(settings),
      legendMode: "precipitation-unified",
      precipSettings: settings,
      opacity: forecastSurface ? 0.76 : forecastSmooth ? 0.8 : 0.84,
      resampling: viewMode === "native" ? "bilinear" : "cubic",
      brightnessMin: forecastSurface ? 0.08 : viewMode === "surface" ? 0.02 : 0,
      brightnessMax: forecastSurface ? 1.08 : viewMode === "surface" ? 1.02 : 1,
      contrast: forecastSurface ? 0.18 : viewMode === "surface" ? 0.08 : viewMode === "smooth" ? 0.04 : 0,
      saturation: forecastSurface ? 0.28 : forecastSmooth ? 0.12 : viewMode === "surface" ? 0.1 : 0,
    };
  }

  if (selection.dataset.name === "SMAP Rootzone Soil Moisture") {
    return {
      ...base,
      // Dry-to-wet ramp with smoothing; SMAP values are volumetric water content.
      nodata: -9999,
      rescale: [0.03, 0.5],
      colormap: "ylgnbu",
      opacity: 0.88,
      resampling: viewMode === "native" ? "bilinear" : "cubic",
      contrast: viewMode === "surface" ? 0.12 : viewMode === "smooth" ? 0.06 : 0,
      saturation: viewMode === "surface" ? 0.16 : viewMode === "smooth" ? 0.08 : 0,
      brightnessMin: viewMode === "surface" ? 0.02 : 0,
      brightnessMax: viewMode === "surface" ? 1.04 : 1,
    };
  }

  if (selection.dataset.name === "ACMAD CDI") {
    return {
      ...base,
      // CDI is categorical drought intensity; allow an optional softened view for readability.
      resampling: viewMode === "native" ? "nearest" : "cubic",
      opacity: 0.82,
      rescale: [0, 5],
      colormap: "inferno",
      contrast: viewMode === "surface" ? 0.16 : viewMode === "smooth" ? 0.08 : 0,
      saturation: viewMode === "surface" ? 0.18 : viewMode === "smooth" ? 0.1 : 0,
      brightnessMin: viewMode === "surface" ? 0.03 : 0,
      brightnessMax: viewMode === "surface" ? 1.05 : 1,
    };
  }

  if (selection.dataset.name === "MODIS Snow") {
    return {
      ...base,
      nodata: -9999,
      rescale: [1, 100],
      colormap: "blues",
      opacity: 0.86,
      resampling: viewMode === "native" ? "nearest" : "cubic",
      contrast: viewMode === "surface" ? 0.14 : viewMode === "smooth" ? 0.08 : 0,
      saturation: viewMode === "surface" ? 0.06 : 0,
      brightnessMin: viewMode === "surface" ? 0.02 : 0,
      brightnessMax: viewMode === "surface" ? 1.05 : 1,
    };
  }

  if (selection.dataset.name === "VIIRS FAPAR") {
    return {
      ...base,
      nodata: -9999,
      rescale: [0.05, 0.9],
      colormap: "ylgn",
      opacity: 0.84,
      resampling: viewMode === "native" ? "bilinear" : "cubic",
      contrast: viewMode === "surface" ? 0.12 : viewMode === "smooth" ? 0.06 : 0,
      saturation: viewMode === "surface" ? 0.18 : viewMode === "smooth" ? 0.1 : 0,
      brightnessMin: viewMode === "surface" ? 0.02 : 0,
      brightnessMax: viewMode === "surface" ? 1.03 : 1,
    };
  }

  return {
    ...base,
    resampling:
      viewMode === "native"
        ? base?.resampling || "bilinear"
        : "cubic",
    contrast: viewMode === "surface" ? 0.12 : viewMode === "smooth" ? 0.06 : base?.contrast ?? 0,
    saturation: viewMode === "surface" ? 0.12 : viewMode === "smooth" ? 0.06 : base?.saturation ?? 0,
    brightnessMin: viewMode === "surface" ? 0.02 : base?.brightnessMin ?? 0,
    brightnessMax: viewMode === "surface" ? 1.03 : base?.brightnessMax ?? 1,
  };
}

function formatTime(value: string | null) {
  return formatInLebanonTime(value, "static");
}

function buildTileUrl(uri: string, style: any, cacheBust?: string) {
  const params = new URLSearchParams();
  params.set("url", uri);
  const normalizedResampling =
    style?.resampling === "linear" ? "bilinear" : style?.resampling;
  if (typeof style?.bidx === "number") {
    params.set("bidx", String(style.bidx));
  }
  if (style?.nodata !== undefined && style?.nodata !== null) {
    params.set("nodata", String(style.nodata));
  }
  if (style?.rescale?.length === 2) {
    params.set("rescale", `${style.rescale[0]},${style.rescale[1]}`);
  }
  if (typeof style?.colormap === "string") {
    params.set("colormap_name", style.colormap);
  } else if (style?.colormap && typeof style.colormap === "object") {
    params.set("colormap", JSON.stringify(style.colormap));
  }
  if (normalizedResampling) {
    params.set("resampling", String(normalizedResampling));
  }
  if (cacheBust) {
    params.set("_v", cacheBust);
  }
  return `${TITILER_BASE}/cog/tiles/WebMercatorQuad/{z}/{x}/{y}.png?${params.toString()}`;
}

type TitilerColorMap = Record<string, [number, number, number, number]>;
type PrecipPalettePreset = {
  key: string;
  label: string;
  colors: string[];
};
type PrecipLegendSettings = {
  min: number;
  max: number;
  paletteKey: string;
};

const PRECIP_DEFAULT_MIN = 0;
const PRECIP_DEFAULT_MAX = 300;
const PRECIP_CAP_MAX = 1000;
const PRECIP_LEGEND_STOP_PCTS = [0, 0.08, 0.18, 0.3, 0.44, 0.58, 0.72, 0.86, 1];
const PRECIP_VALUE_TICK_PCTS = [0, 0.08, 0.18, 0.3, 0.44, 0.58, 0.72, 0.86, 1];

const PRECIP_PALETTE_PRESETS: PrecipPalettePreset[] = [
  {
    key: "current",
    label: "Current",
    colors: ["#fff0cc", "#e6d55e", "#caf147", "#54dc25", "#14a024", "#0885f6", "#447bf6", "#751bec", "#d010c0"],
  },
  {
    key: "violet-lime",
    label: "Violet Lime",
    colors: ["#5b1a9b", "#5035b1", "#3567c5", "#2496c2", "#1cb8a7", "#3fd27e", "#7fe14e", "#c8ed2a", "#fff11a"],
  },
  {
    key: "gray-blue-green",
    label: "Gray Blue Green",
    colors: ["#555555", "#7a7a7a", "#b4b4b4", "#ececec", "#d7dd3c", "#1323d4", "#1130ff", "#1b47ff", "#25d941"],
  },
  {
    key: "ice-heat-burgundy",
    label: "Ice Heat Burgundy",
    colors: ["#eefeff", "#c9f5f7", "#89e4e8", "#f3dc7a", "#f6bf78", "#ee9e96", "#d97978", "#9a3e46", "#6f141a"],
  },
  {
    key: "mono-white",
    label: "Mono White",
    colors: ["#050505", "#1f1f1f", "#444444", "#737373", "#9b9b9b", "#c0c0c0", "#d9d9d9", "#ededed", "#ffffff"],
  },
  {
    key: "deep-blue-white",
    label: "Deep Blue White",
    colors: ["#0b4aa7", "#1661b6", "#2c7ac7", "#4994d5", "#69adda", "#8dc1e5", "#b6d4ee", "#d8e5f4", "#f4f8ff"],
  },
  {
    key: "indigo-cyan-cream",
    label: "Indigo Cyan Cream",
    colors: ["#2431b3", "#274ac0", "#236cca", "#2396ca", "#4ec1cf", "#80d7c7", "#b7e7b8", "#e2f1b7", "#f7f5c9"],
  },
  {
    key: "cream-cyan-indigo",
    label: "Cream Cyan Indigo",
    colors: ["#f7f6b3", "#dcefb1", "#bce2b7", "#8fd4c0", "#5ac1cb", "#2da3cb", "#2574c4", "#3342be", "#1f2e97"],
  },
  {
    key: "blue-white-red",
    label: "Blue White Red",
    colors: ["#5668f0", "#788cf6", "#a9bbfb", "#dbe4ff", "#f3efec", "#ffc4aa", "#ff8f6a", "#f24f44", "#d61c2c"],
  },
  {
    key: "neon-spectrum",
    label: "Neon Spectrum",
    colors: ["#19e6e6", "#25b0ff", "#1e4dff", "#2800ff", "#be00ff", "#f000ff", "#ff00d4", "#ff7a00", "#ff0c0c"],
  },
  {
    key: "violet-white-wine",
    label: "Violet White Wine",
    colors: ["#5d1796", "#62289d", "#7660b5", "#c2bcdc", "#f2f2f2", "#c79d87", "#a24659", "#7f145b", "#5d0d6b"],
  },
  {
    key: "peach-magenta-night",
    label: "Peach Magenta Night",
    colors: ["#ffe0cf", "#ffbf9e", "#ff9367", "#ff4e49", "#de1d6a", "#9b125d", "#631344", "#281339", "#070b2d"],
  },
  {
    key: "charcoal-frost",
    label: "Charcoal Frost",
    colors: ["#0a0a11", "#252633", "#454662", "#6f7194", "#99a8bc", "#bfd3d7", "#d7ebeb", "#ebf5f4", "#ffffff"],
  },
  {
    key: "dust-cream",
    label: "Dust Cream",
    colors: ["#5c3234", "#7a4a4d", "#9d6b6d", "#c08e8c", "#d9b1a7", "#e8cfb1", "#f0e5ba", "#f5f0cf", "#faf9ef"],
  },
];

function hexToRgba(hex: string): [number, number, number, number] {
  const normalized = hex.replace("#", "").trim();
  const expanded = normalized.length === 3
    ? normalized.split("").map((char) => `${char}${char}`).join("")
    : normalized;
  const value = Number.parseInt(expanded, 16);
  const r = (value >> 16) & 255;
  const g = (value >> 8) & 255;
  const b = value & 255;
  return [r, g, b, 255];
}

function precipPaletteByKey(key: string) {
  return PRECIP_PALETTE_PRESETS.find((preset) => preset.key === key) || PRECIP_PALETTE_PRESETS[0];
}

function buildPrecipColorMap(settings: PrecipLegendSettings): TitilerColorMap {
  const palette = precipPaletteByKey(settings.paletteKey);
  const colors = palette.colors;
  const colorMap: TitilerColorMap = {};

  PRECIP_LEGEND_STOP_PCTS.forEach((pct, index) => {
    colorMap[String(Math.round(pct * 255))] = hexToRgba(colors[Math.min(index, colors.length - 1)]);
  });
  colorMap["255"] = hexToRgba(colors[colors.length - 1]);
  return colorMap;
}

function precipLegendTicks(settings: PrecipLegendSettings) {
  return PRECIP_VALUE_TICK_PCTS.map((pct) => Math.round(settings.min + (settings.max - settings.min) * pct));
}

function precipLegendPositionByPct(index: number) {
  const pct = PRECIP_VALUE_TICK_PCTS[index] ?? 1;
  return `${pct * 80}%`;
}

function isUnifiedPrecipLegend(style: any) {
  return style?.legendMode === "precipitation-unified";
}

function toExactLegendGradient(colorMap: TitilerColorMap | null | undefined) {
  if (!colorMap || typeof colorMap !== "object") return null;
  const entries = Object.entries(colorMap)
    .map(([key, rgba]) => ({
      idx: Number(key),
      rgba,
    }))
    .filter(
      (entry): entry is { idx: number; rgba: [number, number, number, number] } =>
        Number.isFinite(entry.idx) && Array.isArray(entry.rgba) && entry.rgba.length === 4
    )
    .sort((a, b) => a.idx - b.idx);

  if (entries.length < 2) return null;
  const min = entries[0].idx;
  const max = entries[entries.length - 1].idx;
  if (max <= min) return null;

  const stops = entries.map(({ idx, rgba }) => {
    const pct = ((idx - min) / (max - min)) * 100;
    const alpha = Math.max(0, Math.min(1, rgba[3] / 255));
    return `rgba(${rgba[0]}, ${rgba[1]}, ${rgba[2]}, ${alpha.toFixed(3)}) ${pct.toFixed(4)}%`;
  });

  return `linear-gradient(90deg, ${stops.join(", ")})`;
}

function toSteppedLegendGradient(colorMap: TitilerColorMap, breaks: number[]) {
  const maxBreak = breaks[breaks.length - 1];
  if (!maxBreak) return null;

  const colorAt = (value: number) => {
    const exact = colorMap[String(value)];
    if (exact) return exact;
    const titilerIndex = String(Math.round((value / 1000) * 255));
    return colorMap[titilerIndex] || null;
  };

  const stops: string[] = [];
  for (let index = 0; index < breaks.length - 1; index += 1) {
    const start = breaks[index];
    const end = breaks[index + 1];
    const rgba = colorAt(start);
    if (!rgba) continue;
    const color = `rgba(${rgba[0]}, ${rgba[1]}, ${rgba[2]}, ${(rgba[3] / 255).toFixed(3)})`;
    const startPct = ((start / maxBreak) * 100).toFixed(4);
    const endPct = ((end / maxBreak) * 100).toFixed(4);
    stops.push(`${color} ${startPct}%`, `${color} ${endPct}%`);
  }
  return `linear-gradient(90deg, ${stops.join(", ")})`;
}

function legendGradient(style: any, exactGradient?: string | null) {
  if (exactGradient) {
    return exactGradient;
  }
  if (style?.legendMode === "precipitation-unified") {
    if (style?.colormap && typeof style.colormap === "object") {
      return (
        toExactLegendGradient(style.colormap as TitilerColorMap) ||
        "linear-gradient(90deg, #fff4cc 0%, #e6d55e 10%, #caf147 22%, #54dc25 38%, #14a024 54%, #0885f6 70%, #447bf6 82%, #751bec 92%, #d010c0 100%)"
      );
    }
    return "linear-gradient(90deg, #fff4cc 0%, #e6d55e 10%, #caf147 22%, #54dc25 38%, #14a024 54%, #0885f6 70%, #447bf6 82%, #751bec 92%, #d010c0 100%)";
  }
  switch (style?.colormap) {
    case "blues":
      return "linear-gradient(90deg, #f7fbff 0%, #c6dbef 35%, #6baed6 65%, #2171b5 100%)";
    case "viridis":
      return "linear-gradient(90deg, #440154 0%, #31688e 35%, #35b779 70%, #fde725 100%)";
    case "ylgnbu":
      return "linear-gradient(90deg, #fff7bc 0%, #c7e9b4 25%, #7fcdbb 52%, #41b6c4 72%, #225ea8 100%)";
    case "turbo":
      return "linear-gradient(90deg, #30123b 0%, #4477ff 25%, #1ae4b6 50%, #ffe14a 75%, #d7263d 100%)";
    case "ylgn":
      return "linear-gradient(90deg, #ffffe5 0%, #d9f0a3 30%, #78c679 65%, #238443 100%)";
    default:
      return "linear-gradient(90deg, #0b4f6c 0%, #00bbf9 45%, #f7b801 100%)";
  }
}

function legendTicks(style: any) {
  if (isUnifiedPrecipLegend(style)) {
        const settings = style?.precipSettings || {
          min: PRECIP_DEFAULT_MIN,
          max: PRECIP_DEFAULT_MAX,
        };
        return [...precipLegendTicks(settings).map((value) => String(value)), String(PRECIP_CAP_MAX)];
    }
  const min = Number(style?.rescale?.[0] ?? 0);
  const max = Number(style?.rescale?.[1] ?? 100);
  if (!Number.isFinite(min) || !Number.isFinite(max) || max <= min) {
    return ["0", "25", "50", "75", "100"];
  }

  const range = max - min;
  const tickCount = 7;
  const step = range / (tickCount - 1);
  const precision = range < 1 ? 3 : range < 10 ? 2 : range < 100 ? 1 : 0;

  return Array.from({ length: tickCount }, (_, index) => min + step * index).map((value) => {
    const rounded = Number(value.toFixed(precision));
    return precision === 0 ? String(Math.round(rounded)) : rounded.toFixed(precision);
  });
}

function legendTitle(selection: RasterSelection | null, style: any) {
  if (!selection) return "";
  if (isUnifiedPrecipLegend(style)) {
    return "Precipitation (Unified Scale, mm)";
  }
  return `${displayVariableName(selection.dataset, selection.variable)} (${displayVariableUnits(selection.dataset, selection.variable)})`;
}

function legendSubtitle(selection: RasterSelection | null, style: any, cumulativeRaster?: CumulativeRaster | null) {
  if (!selection) return "";
  if (isUnifiedPrecipLegend(style)) {
    const base = `Same legend for all precipitation sources - Current: ${displayDatasetName(selection.dataset)}`;
    if (cumulativeRaster) {
      return `${base} - ${cumulativeRaster.label}`;
    }
    return base;
  }
  return "";
}

function legendHint(selection: RasterSelection | null) {
  if (!selection) return "";
  if (selection.dataset.name === "SMAP Rootzone Soil Moisture") {
    return "Dry soil to wet rootzone moisture";
  }
  return "";
}

function legendInterpretation(style: any, selection: RasterSelection | null) {
  if (!selection) return [];
  if (isUnifiedPrecipLegend(style)) {
      return [
        "Fine color detail: 0 to 300 mm",
        "300+ uses one constant extreme color up to 1000 mm",
        "Use the 300+ break to spot exceptional accumulations quickly",
      ];
  }
  const min = Number(style?.rescale?.[0] ?? 0);
  const max = Number(style?.rescale?.[1] ?? 100);
  if (!Number.isFinite(min) || !Number.isFinite(max) || max <= min) return [];
  const span = max - min;
  const fmt = (value: number) => (span < 10 ? value.toFixed(1) : Math.round(value).toString());

  if (selection.dataset.name === "SMAP Rootzone Soil Moisture") {
    const low = min + span * 0.33;
    const mid = min + span * 0.66;
    return [
      `Low moisture: ${fmt(min)} to ${fmt(low)} ${displayVariableUnits(selection.dataset, selection.variable)}`,
      `Moderate moisture: ${fmt(low)} to ${fmt(mid)} ${displayVariableUnits(selection.dataset, selection.variable)}`,
      `High moisture: ${fmt(mid)} to ${fmt(max)} ${displayVariableUnits(selection.dataset, selection.variable)}`,
    ];
  }

  const light = min + span * 0.2;
  const moderate = min + span * 0.5;
  const heavy = min + span * 0.8;
  return [
    `Very light: ${fmt(min)} to ${fmt(light)} ${displayVariableUnits(selection.dataset, selection.variable)}`,
    `Light to moderate: ${fmt(light)} to ${fmt(moderate)} ${displayVariableUnits(selection.dataset, selection.variable)}`,
    `Moderate to heavy: ${fmt(moderate)} to ${fmt(heavy)} ${displayVariableUnits(selection.dataset, selection.variable)}`,
    `Very heavy: above ${fmt(heavy)} ${displayVariableUnits(selection.dataset, selection.variable)}`,
  ];
}

function formatDateTime(value: string | null | undefined) {
  return formatInLebanonTime(value, "-");
}

function constrainRasterAssets(assets: Asset[]) {
  const sorted = [...assets].sort((a, b) => {
    if (!a.time || !b.time) return 0;
    return new Date(a.time).getTime() - new Date(b.time).getTime();
  });

  const now = Date.now();
  const windowStart = now - RASTER_LOOKBACK_DAYS * 24 * 60 * 60 * 1000;
  const windowEnd = now + RASTER_LOOKAHEAD_DAYS * 24 * 60 * 60 * 1000;

  const filtered = sorted.filter((asset) => {
    if (!asset.time) return true;
    const ts = new Date(asset.time).getTime();
    return ts >= windowStart && ts <= windowEnd;
  });

  const visibleAssets = filtered.length ? filtered : sorted;
  const latestPastIndex = visibleAssets.reduce((bestIndex, asset, index) => {
    if (!asset.time) return bestIndex;
    const ts = new Date(asset.time).getTime();
    if (ts <= now) {
      return index;
    }
    return bestIndex;
  }, -1);

  const firstFutureIndex = visibleAssets.findIndex((asset) => {
    if (!asset.time) return false;
    return new Date(asset.time).getTime() > now;
  });

  const selectedIndex =
    latestPastIndex >= 0
      ? latestPastIndex
      : firstFutureIndex >= 0
        ? firstFutureIndex
        : Math.max(visibleAssets.length - 1, 0);

  return { assets: visibleAssets, selectedIndex };
}

function floodSeverityColor(severity: string | undefined) {
  switch (severity) {
    case "EXTREME":
      return "#7f0000";
    case "SEVERE":
      return "#d7301f";
    case "ABOVE_NORMAL":
      return "#fc8d59";
    case "NO_FLOODING":
      return "#4ea8de";
    default:
      return "#9aa0a6";
  }
}

function googleForecastPolyline(ranges: GoogleFloodForecastRange[], width: number, height: number, maxValue: number) {
  if (!ranges.length) return "";
  return ranges
    .map((range, index) => {
      const x = (index / Math.max(ranges.length - 1, 1)) * width;
      const y = height - (range.value / maxValue) * height;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

function googleForecastNowX(ranges: GoogleFloodForecastRange[], width: number) {
  if (!ranges.length) return 0;
  const now = Date.now();
  const currentIndex = ranges.findIndex((range) => {
    const start = range.start_time ? new Date(range.start_time).getTime() : NaN;
    const end = range.end_time ? new Date(range.end_time).getTime() : NaN;
    return Number.isFinite(start) && Number.isFinite(end) && start <= now && now <= end;
  });
  const index = currentIndex >= 0 ? currentIndex : Math.min(ranges.length - 1, Math.floor(ranges.length / 2));
  return (index / Math.max(ranges.length - 1, 1)) * width;
}

const FLOOD_AXIS_DATE_FORMATTER = new Intl.DateTimeFormat("en-US", {
  timeZone: LEBANON_TIMEZONE,
  month: "numeric",
  day: "numeric",
});

function formatFloodAxisDate(value: string | null | undefined) {
  if (!value) return "";
  try {
    return FLOOD_AXIS_DATE_FORMATTER.format(new Date(value));
  } catch {
    return "";
  }
}

function interpolateTimestamp(startMs: number, endMs: number, pct: number) {
  return new Date(startMs + (endMs - startMs) * pct).toISOString();
}

function safeTimestampMs(value: string | null | undefined) {
  if (!value) return NaN;
  const ts = new Date(value).getTime();
  return Number.isFinite(ts) ? ts : NaN;
}

function forecastAxisWindow(
  ranges: GoogleFloodForecastRange[],
  fallbackStart?: string | null,
  fallbackEnd?: string | null,
  issuedTime?: string | null
) {
  const candidateStarts = [
    safeTimestampMs(fallbackStart),
    safeTimestampMs(ranges.find((range) => range.start_time)?.start_time),
    safeTimestampMs(issuedTime),
  ].filter(Number.isFinite);
  const candidateEnds = [
    safeTimestampMs(fallbackEnd),
    safeTimestampMs([...ranges].reverse().find((range) => range.end_time)?.end_time),
  ].filter(Number.isFinite);

  const startMs = candidateStarts.length ? candidateStarts[0] : Date.now();
  let endMs = candidateEnds.length ? candidateEnds[0] : startMs + Math.max(ranges.length - 1, 1) * 24 * 60 * 60 * 1000;
  if (endMs <= startMs) {
    endMs = startMs + Math.max(ranges.length - 1, 1) * 24 * 60 * 60 * 1000;
  }
  return { startMs, endMs };
}

function googleForecastXAxisTicks(
  ranges: GoogleFloodForecastRange[],
  width: number,
  fallbackStart?: string | null,
  fallbackEnd?: string | null,
  issuedTime?: string | null
) {
  if (!ranges.length) return [];
  const positions = [0, 0.33, 0.66, 1];
  const { startMs, endMs } = forecastAxisWindow(ranges, fallbackStart, fallbackEnd, issuedTime);
  return positions.map((pct, index) => {
    const sourceIndex = Math.min(ranges.length - 1, Math.round(pct * Math.max(ranges.length - 1, 0)));
    const range = ranges[sourceIndex];
    const pointTime =
      index === positions.length - 1
        ? range?.end_time || range?.start_time || null
        : range?.start_time || range?.end_time || null;
    const fallbackTime = interpolateTimestamp(startMs, endMs, pct);
    const label = formatFloodAxisDate(pointTime || fallbackTime) || formatFloodAxisDate(fallbackTime);
    return {
      x: pct * width,
      label,
      anchor: index === 0 ? "start" : index === positions.length - 1 ? "end" : "middle",
    };
  });
}

function formatFloodNumber(value: number | null | undefined) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "-";
  if (value >= 100) return Math.round(value).toLocaleString();
  return value.toLocaleString(undefined, { maximumFractionDigits: 1 });
}

function floodGaugeTitle(point: any) {
  return point?.station_name || point?.gauge_name || `${point?.region_code || "Selected"} river forecast`;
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

const featuredSources = [
    { key: "google-flood", label: "Google Flood", match: "Google Flood Status" },
    { key: "chirps", label: "CHIRPS", match: "CHIRPS Daily Precipitation" },
    { key: "imerg", label: "IMERG", match: "IMERG Half-Hourly Precipitation" },
    { key: "smap", label: "SMAP", match: "SMAP Rootzone Soil Moisture" },
    { key: "gfs", label: "GFS", match: "GFS Forecast Precipitation" },
    { key: "gefs", label: "GEFS", match: "GEFS Forecast Precipitation" },
    { key: "era5", label: "ERA5", match: "ERA5 Reanalysis Precipitation" },
    { key: "gsmap", label: "GSMaP", match: "GSMaP Precipitation" },
    { key: "persiann", label: "PERSIANN", match: "PERSIANN PDIRNow Hourly Precipitation" },
    { key: "scampr", label: "SCaMPR", match: "SCaMPR Precipitation" },
    { key: "ecmwf-open", label: "ECMWF Open", match: "ECMWF Open Forecast" },
    { key: "gdps", label: "GDPS", match: "GDPS Forecast" },
    { key: "icon", label: "ICON", match: "ICON Forecast" },
    { key: "hsaf", label: "HSAF", match: "HSAF Products" },
    { key: "modis", label: "MODIS", match: "MODIS Snow" },
    { key: "viirs", label: "VIIRS", match: "VIIRS FAPAR" },
    { key: "acmad", label: "ACMAD", match: "ACMAD CDI" },
  ];

export default function Home() {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<any>(null);
  const activeVectorsRef = useRef<VectorLayer[]>([]);
  const activeRasterRef = useRef<RasterSelection | null>(null);
  const cumulativeRasterRef = useRef<CumulativeRaster | null>(null);
  const pointPickModeRef = useRef(false);
  const colormapGradientCacheRef = useRef<Record<string, string>>({});

  const [apiStatus, setApiStatus] = useState("checking");
  const [wsStatus, setWsStatus] = useState("disconnected");
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [datasetsLoaded, setDatasetsLoaded] = useState(false);
  const [productRegistry, setProductRegistry] = useState<ProductDefinition[]>([]);
  const [architectureBlueprint, setArchitectureBlueprint] = useState<ArchitectureBlueprint | null>(null);
  const [activeRaster, setActiveRaster] = useState<RasterSelection | null>(null);
  const [activeVectors, setActiveVectors] = useState<VectorLayer[]>([]);
  const [opacity, setOpacity] = useState(0.8);
  const [rasterViewMode, setRasterViewMode] = useState<RasterViewMode>("native");
  const [zonesOverlay, setZonesOverlay] = useState<ZonesOverlayResponse | null>(null);
  const [zonesLoading, setZonesLoading] = useState(false);
  const [zonesError, setZonesError] = useState<string | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const playIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const [collapsedSections, setCollapsedSections] = useState<Record<string, boolean>>({});
  const toggleSection = (key: string) => setCollapsedSections((prev) => ({ ...prev, [key]: !prev[key] }));

  useEffect(() => {
    if (isPlaying && activeRaster && activeRaster.assets.length > 1) {
      playIntervalRef.current = setInterval(() => {
        setActiveRaster((prev) => {
          if (!prev) return prev;
          const next = prev.selectedIndex + 1;
          if (next >= prev.assets.length) {
            setIsPlaying(false);
            return { ...prev, selectedIndex: 0 };
          }
          return { ...prev, selectedIndex: next };
        });
      }, 800);
    } else {
      if (playIntervalRef.current) clearInterval(playIntervalRef.current);
    }
    return () => {
      if (playIntervalRef.current) clearInterval(playIntervalRef.current);
    };
  }, [isPlaying, activeRaster?.assets.length]);
  const [mapReady, setMapReady] = useState(false);
  const [hybridLayerEnabled, setHybridLayerEnabled] = useState(false);
  const [baseMap, setBaseMap] = useState<BaseMap>("carto");
  const [styleVersion, setStyleVersion] = useState(0);
  const [identifyResult, setIdentifyResult] = useState<any>(null);
  const [notifications, setNotifications] = useState<string[]>([]);
  const [zonalResult, setZonalResult] = useState<any>(null);
  const [pointResult, setPointResult] = useState<any>(null);
  const [rasterMathResult, setRasterMathResult] = useState<any>(null);
  const [rasterIdentifyValue, setRasterIdentifyValue] = useState<number | null>(null);
  const [selectedFloodPoint, setSelectedFloodPoint] = useState<any | null>(null);
  const [selectedFloodForecast, setSelectedFloodForecast] = useState<GoogleFloodForecast | null>(null);
  const [floodForecastLoading, setFloodForecastLoading] = useState(false);
  const [floodForecastError, setFloodForecastError] = useState<string | null>(null);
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
  const [vectorRefreshNonce, setVectorRefreshNonce] = useState(0);
  const [pulsePhase, setPulsePhase] = useState(0);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [panelOpen, setPanelOpen] = useState(true);
  const [legendOpen, setLegendOpen] = useState(true);
  const [cursorPosition, setCursorPosition] = useState<{ lng: number; lat: number } | null>(null);
  const [universePointer, setUniversePointer] = useState({ x: 0.5, y: 0.5 });
  const [isClientMounted, setIsClientMounted] = useState(false);
  const [exactLegendGradient, setExactLegendGradient] = useState<string | null>(null);
  const [cumulativeMode, setCumulativeMode] = useState("instant");
  const [cumulativeRaster, setCumulativeRaster] = useState<CumulativeRaster | null>(null);
  const [cumulativeLoading, setCumulativeLoading] = useState(false);
  const [cumulativeError, setCumulativeError] = useState<string | null>(null);
  const [precipLegendSettings, setPrecipLegendSettings] = useState<PrecipLegendSettings>({
    min: PRECIP_DEFAULT_MIN,
    max: PRECIP_DEFAULT_MAX,
    paletteKey: PRECIP_PALETTE_PRESETS[0].key,
  });

  useEffect(() => {
    setRasterViewMode(defaultRasterViewMode(activeRaster));
  }, [activeRaster?.dataset.id, activeRaster?.variable.variable_key]);

  activeVectorsRef.current = activeVectors;
  activeRasterRef.current = activeRaster;
  cumulativeRasterRef.current = cumulativeRaster;
  pointPickModeRef.current = pointPickMode;

  const apiFetch = (input: RequestInfo, init: RequestInit = {}) => {
    const headers: Record<string, string> = {
      ...(init.headers as Record<string, string>),
    };
    return fetch(input, { ...init, headers });
  };

  const loadDatasets = () => {
    apiFetch(`${API_BASE}/datasets?include=variables`)
      .then(async (response) => {
        if (!response.ok) {
          throw new Error(`Datasets request failed (${response.status})`);
        }
        return response.json();
      })
      .then((data) => {
        setDatasets(Array.isArray(data) ? data : []);
        setDatasetsLoaded(true);
      })
      .catch(() => {
        setDatasets([]);
        setDatasetsLoaded(true);
      });
  };

  const loadProductRegistry = () => {
    apiFetch(`${API_BASE}/products`)
      .then(async (response) => {
        if (!response.ok) {
          throw new Error(`Products request failed (${response.status})`);
        }
        return response.json();
      })
      .then((data) => {
        setProductRegistry(Array.isArray(data?.products) ? data.products : []);
        setArchitectureBlueprint(data?.architecture ?? null);
      })
      .catch(() => {
        setProductRegistry([]);
        setArchitectureBlueprint(null);
      });
  };

  useEffect(() => {
    setIsClientMounted(true);
  }, []);

  useEffect(() => {
    apiFetch(`${API_BASE}/health`)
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
    loadDatasets();
    loadProductRegistry();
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

      // Enable proper shaping/bidi for Arabic and other RTL labels.
      if (typeof maplibregl.setRTLTextPlugin === "function") {
        try {
          maplibregl.setRTLTextPlugin(
            "https://unpkg.com/@mapbox/mapbox-gl-rtl-text@0.2.3/mapbox-gl-rtl-text.js",
            false
          );
        } catch {
          // Ignore if plugin was already set by HMR reload.
        }
      }

      const map = new maplibregl.Map({
        container: mapContainerRef.current,
        style: OSM_POSITRON_STYLE,
        center: [20, 20],
        zoom: 1.7,
        pitch: 0,
        bearing: 0,
        minZoom: 1.2,
        // Work around a MapLibre ResizeObserver render-loop issue in dev/HMR.
        trackResize: false,
      });

      map.dragRotate.enable();
      map.touchZoomRotate.enableRotation();

      map.addControl(new maplibregl.NavigationControl(), "top-right");
      map.on("load", () => {
        try {
          map.setProjection({ type: "globe" });
        } catch {
          // Globe not supported in this MapLibre version - falls back to mercator
        }
        try {
          (map as any).setFog({
            color: "rgba(220, 235, 255, 0.6)",
            "high-color": "rgba(100, 155, 220, 0.9)",
            "horizon-blend": 0.08,
            "space-color": "rgba(8, 15, 35, 1)",
            "star-intensity": 0.6,
          });
        } catch {
          // Fog not supported - ignore
        }
        // Keep the upstream basemap style untouched.
        // Runtime label rewrites on the Carto style were producing invalid
        // MapLibre expressions in dev.
        setMapReady(true);
      });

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
            apiFetch(`${API_BASE}/identify/vector`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                layer: layer.layerName,
                lng,
                lat,
                // Backend currently translates this to degrees, so flood points
                // need a larger click tolerance to feel actually clickable.
                tolerance_px:
                  parseStyle(layer.variable.style_default)?.theme === "flood_status"
                    ? 80
                    : 6,
              }),
            }).then((res) => res.json())
          )
        ).then(async (responses) => {
          const features = responses.flatMap((res) => res.features || []);
          if (features.length) {
            const floodFeature = features.find((feature: any) => feature?.properties?.gauge_id);
            setSelectedFloodPoint(floodFeature?.properties || null);
            setIdentifyResult({
              lng,
              lat,
              features,
            });
            setRasterIdentifyValue(null);
            return;
          }
          setSelectedFloodPoint(null);

          const rasterSelection = activeRasterRef.current;
          if (rasterSelection) {
            const derivedRaster = cumulativeRasterRef.current;
            const rasterResponse = await apiFetch(`${API_BASE}/identify/raster`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                dataset_id: rasterSelection.dataset.id,
                variable_key: rasterSelection.variable.variable_key,
                time: rasterSelection.assets[rasterSelection.selectedIndex]?.time ?? null,
                uri:
                  derivedRaster?.dataset_id === rasterSelection.dataset.id &&
                  derivedRaster?.variable_key === rasterSelection.variable.variable_key
                    ? derivedRaster.uri
                    : null,
                lng,
                lat,
              }),
            });
            const data = await rasterResponse.json();
            setRasterIdentifyValue(data.value ?? null);
          }
        });
      });

      map.on("mousemove", (event: any) => {
        const { lng, lat } = event.lngLat;
        setCursorPosition({ lng, lat });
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
      loadDatasets();
    };
    return () => {
      socket.close();
    };
  }, []);

  useEffect(() => {
    const interval = setInterval(() => {
      loadDatasets();
    }, 30000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    const gaugeId = selectedFloodPoint?.gauge_id;
    if (!gaugeId) {
      setSelectedFloodForecast(null);
      setFloodForecastError(null);
      setFloodForecastLoading(false);
      return;
    }

    let cancelled = false;
    setFloodForecastLoading(true);
    setFloodForecastError(null);

    apiFetch(`${API_BASE}/google_flood/gauges/${encodeURIComponent(gaugeId)}/forecast`)
      .then(async (response) => {
        if (!response.ok) {
          const detail = await response.text();
          throw new Error(detail || `Request failed (${response.status})`);
        }
        return response.json();
      })
      .then((data: GoogleFloodForecast) => {
        if (cancelled) return;
        setSelectedFloodForecast(data);
      })
      .catch((error) => {
        if (cancelled) return;
        setSelectedFloodForecast(null);
        setFloodForecastError(error?.message || "Unable to load Google forecast");
      })
      .finally(() => {
        if (cancelled) return;
        setFloodForecastLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [selectedFloodPoint?.gauge_id]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    const resizeMap = () => {
      requestAnimationFrame(() => {
        try {
          map.resize();
        } catch {
          // Ignore transient resize errors during style reload/HMR.
        }
      });
    };

    resizeMap();
    const timeoutId = setTimeout(resizeMap, 220);
    window.addEventListener("resize", resizeMap);

    return () => {
      clearTimeout(timeoutId);
      window.removeEventListener("resize", resizeMap);
    };
  }, [mapReady, sidebarOpen, panelOpen, styleVersion]);

  useEffect(() => {
    const interval = setInterval(() => {
      setVectorRefreshNonce((prev) => prev + 1);
    }, 60_000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    const interval = setInterval(() => {
      setPulsePhase((prev) => (prev + 1) % 6);
    }, 900);
    return () => clearInterval(interval);
  }, []);

  const datasetsByCategory = useMemo(() => {
    const datasetList = Array.isArray(datasets) ? datasets : [];
    return datasetList.reduce<Record<string, Dataset[]>>((acc, dataset) => {
      acc[dataset.category] = acc[dataset.category] || [];
      acc[dataset.category].push(dataset);
      return acc;
    }, {});
  }, [datasets]);

  const productRegistryByDatasetName = useMemo(() => {
    return productRegistry.reduce<Record<string, ProductDefinition>>((acc, product) => {
      acc[product.name] = product;
      return acc;
    }, {});
  }, [productRegistry]);

  const featuredDatasetButtons = useMemo(() => {
    const datasetList = Array.isArray(datasets) ? datasets : [];
    return featuredSources.map((source) => {
      const dataset = datasetList.find((item) => item.name === source.match);
      const product = productRegistryByDatasetName[source.match];
      const variable = dataset?.variables?.[0];
      const isActive = dataset && variable
        ? dataset.data_type === "vector"
          ? Boolean(
              activeVectors.find(
                (item) =>
                  item.dataset.id === dataset.id &&
                  item.variable.variable_key === variable.variable_key
              )
            )
          : Boolean(
              activeRaster?.dataset.id === dataset.id &&
                activeRaster.variable.variable_key === variable.variable_key
            )
        : false;
      return { source, dataset, product, variable, isActive };
    });
  }, [datasets, activeVectors, activeRaster, productRegistryByDatasetName]);

  const productSummary = useMemo(() => {
    const raw = productRegistry.filter((item) => item.pipeline_type === "raw").length;
    const derived = productRegistry.filter((item) => item.pipeline_type === "derived").length;
    return { raw, derived };
  }, [productRegistry]);

  const floodLayerActive = useMemo(
    () =>
      activeVectors.some((item) => {
        const style = parseStyle(item.variable.style_default);
        return style?.theme === "flood_status";
      }),
    [activeVectors]
  );

  const rasterStyle = useMemo(() => {
    return effectiveRasterStyle(activeRaster, precipLegendSettings, rasterViewMode);
  }, [activeRaster, precipLegendSettings, rasterViewMode]);

  useEffect(() => {
    if (!activeRaster || (rasterViewMode !== "zones" && rasterViewMode !== "contour")) {
      setZonesOverlay(null);
      setZonesLoading(false);
      setZonesError(null);
      return;
    }

    const currentAsset = activeRaster.assets[activeRaster.selectedIndex] || null;
    const threshold = zonesThreshold(activeRaster, rasterStyle);
    const classBreaks = zoneClassBreaks(activeRaster, rasterStyle);
    const params = new URLSearchParams({
      variable_key: activeRaster.variable.variable_key,
      min_value: String(threshold),
      breaks: classBreaks.join(","),
    });
    if (rasterViewMode === "zones") {
      params.set("smooth", "true");
    }
    if (rasterViewMode === "contour") {
      params.set("contour", "true");
    }
    if (currentAsset?.time) {
      params.set("time", currentAsset.time);
    }
    if (cumulativeRaster?.uri) {
      params.set("uri", cumulativeRaster.uri);
    }

    let cancelled = false;
    setZonesLoading(true);
    setZonesError(null);

    apiFetch(`${API_BASE}/datasets/${activeRaster.dataset.id}/zones?${params.toString()}`)
      .then(async (response) => {
        if (!response.ok) {
          const detail = await response.text();
          throw new Error(detail || `Zones request failed (${response.status})`);
        }
        return response.json();
      })
      .then((data: ZonesOverlayResponse) => {
        if (cancelled) return;
        setZonesOverlay(data);
      })
      .catch((error) => {
        if (cancelled) return;
        setZonesOverlay(null);
        setZonesError(error?.message || "Unable to build zones overlay");
      })
      .finally(() => {
        if (cancelled) return;
        setZonesLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeRaster, rasterStyle, rasterViewMode, cumulativeRaster]);

  const availableCumulativeOptions = useMemo(() => {
    if (!activeRaster || !isPrecipitationSelection(activeRaster)) {
      return [];
    }
    const anchorTime = activeRaster.assets[activeRaster.selectedIndex]?.time || null;
    return CUMULATIVE_WINDOW_OPTIONS.filter((option) =>
      hasAssetsInWindow(activeRaster.assets, anchorTime, option.direction, option.hours)
    );
  }, [activeRaster]);

  const availablePastCumulativeOptions = useMemo(
    () => availableCumulativeOptions.filter((option) => option.direction === "past"),
    [availableCumulativeOptions]
  );

  const availableFutureCumulativeOptions = useMemo(
    () => availableCumulativeOptions.filter((option) => option.direction === "future"),
    [availableCumulativeOptions]
  );

  useEffect(() => {
  const inlineColorMap =
    rasterStyle?.colormap && typeof rasterStyle.colormap === "object"
      ? (rasterStyle.colormap as TitilerColorMap)
      : null;
  if (inlineColorMap) {
    setExactLegendGradient(toExactLegendGradient(inlineColorMap));
    return;
  }

  const colormapName = typeof rasterStyle?.colormap === "string" ? rasterStyle.colormap : null;
  if (!colormapName) {
    setExactLegendGradient(null);
    return;
  }

  const cached = colormapGradientCacheRef.current[colormapName];
  if (cached) {
    setExactLegendGradient(cached);
    return;
  }

  let cancelled = false;
  setExactLegendGradient(null);
  apiFetch(`${TITILER_BASE}/colorMaps/${encodeURIComponent(colormapName)}`)
    .then((response) => {
      if (!response.ok) {
        throw new Error(`colormap request failed: ${response.status}`);
      }
      return response.json();
    })
    .then((payload) => {
      const colorMap: TitilerColorMap | null =
        payload && typeof payload === "object" && payload.colormap
          ? payload.colormap
          : payload;
      const gradient = toExactLegendGradient(colorMap);
      if (!gradient || cancelled) {
        return;
      }
      colormapGradientCacheRef.current[colormapName] = gradient;
      setExactLegendGradient(gradient);
    })
    .catch(() => {
      if (!cancelled) {
        setExactLegendGradient(null);
      }
    });

  return () => {
    cancelled = true;
  };
}, [rasterStyle?.colormap]);

  useEffect(() => {
    if (!activeRaster) {
      return;
    }
    const style = effectiveRasterStyle(activeRaster, precipLegendSettings, rasterViewMode);
    if (typeof style.opacity === "number") {
      setOpacity(style.opacity);
    } else {
      setOpacity(0.8);
    }
  }, [activeRaster, precipLegendSettings, rasterViewMode]);

  useEffect(() => {
    if (!activeRaster || !isPrecipitationSelection(activeRaster) || cumulativeMode === "instant") {
      setCumulativeRaster(null);
      setCumulativeLoading(false);
      setCumulativeError(null);
      return;
    }

    const option = cumulativeOptionByKey(cumulativeMode);
    const anchorAsset = activeRaster.assets[activeRaster.selectedIndex];
    if (!option || !anchorAsset?.time) {
      setCumulativeRaster(null);
      setCumulativeLoading(false);
      setCumulativeError("This time step cannot be accumulated.");
      return;
    }

    let cancelled = false;
    setCumulativeLoading(true);
    setCumulativeError(null);

    const params = new URLSearchParams({
      variable_key: activeRaster.variable.variable_key,
      anchor_time: anchorAsset.time,
      direction: option.direction,
      window_hours: String(option.hours),
    });

    apiFetch(`${API_BASE}/datasets/${activeRaster.dataset.id}/cumulative?${params.toString()}`)
      .then(async (response) => {
        if (!response.ok) {
          const detail = await response.text();
          throw new Error(detail || `Cumulative request failed (${response.status})`);
        }
        return response.json();
      })
      .then((data: CumulativeRaster) => {
        if (cancelled) return;
        setCumulativeRaster(data);
      })
      .catch((error) => {
        if (cancelled) return;
        setCumulativeRaster(null);
        setCumulativeError(error?.message || "Unable to build cumulative raster.");
      })
      .finally(() => {
        if (cancelled) return;
        setCumulativeLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeRaster, cumulativeMode]);

  useEffect(() => {
    if (cumulativeMode === "instant") return;
    if (!availableCumulativeOptions.some((option) => option.key === cumulativeMode)) {
      setCumulativeMode("instant");
      setCumulativeRaster(null);
      setCumulativeLoading(false);
      setCumulativeError(null);
    }
  }, [availableCumulativeOptions, cumulativeMode]);

  // Ã¢â€â‚¬Ã¢â€â‚¬ Google basemap layer Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const sourceId = "google-basemap";
    const layerId = "google-basemap";

    // Remove existing google basemap layer/source
    if (map.getLayer(layerId)) map.removeLayer(layerId);
    if (map.getSource(sourceId)) map.removeSource(sourceId);

    if (baseMap === "carto") return;

    const tileUrl = baseMap === "google-maps" ? GOOGLE_MAPS_TILES : GOOGLE_SATELLITE_TILES;
    map.addSource(sourceId, {
      type: "raster",
      tiles: [tileUrl],
      tileSize: 256,
      attribution: "(c) Google",
    });
    // Insert below the hybrid-imagery layer so data layers stay on top
    const beforeLayer = map.getLayer("hybrid-imagery") ? "hybrid-imagery" : undefined;
    map.addLayer(
      { id: layerId, type: "raster", source: sourceId, paint: { "raster-opacity": 1 } },
      beforeLayer
    );
  }, [baseMap, mapReady]);
  // Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬Ã¢â€â‚¬

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const sourceId = "hybrid-imagery";
    const layerId = "hybrid-imagery";

    if (!hybridLayerEnabled) {
      if (map.getLayer(layerId)) {
        map.removeLayer(layerId);
      }
      if (map.getSource(sourceId)) {
        map.removeSource(sourceId);
      }
      return;
    }

    if (!map.getSource(sourceId)) {
      map.addSource(sourceId, {
        type: "raster",
        tiles: [HYBRID_IMAGERY_TILES],
        tileSize: 256,
        attribution: "Esri World Imagery",
      });
    }

    if (!map.getLayer(layerId)) {
      map.addLayer(
        {
          id: layerId,
          type: "raster",
          source: sourceId,
          paint: {
            "raster-opacity": 0.45,
            "raster-saturation": -0.25,
            "raster-contrast": -0.05,
          },
        },
        activeRaster ? "active-raster" : undefined
      );
    }
  }, [hybridLayerEnabled, mapReady, activeRaster, styleVersion]);

  const currentActiveAsset = activeRaster?.assets[activeRaster.selectedIndex] || null;
  const renderedRasterUri = cumulativeRaster?.uri || currentActiveAsset?.uri || null;
  const renderedRasterTimeLabel = cumulativeRaster
    ? `${cumulativeRaster.label}: ${formatTime(cumulativeRaster.start_time)} to ${formatTime(cumulativeRaster.end_time)}`
    : currentActiveAsset?.time
      ? `Date: ${formatTime(currentActiveAsset.time)}`
      : "Latest available";

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const sourceId = "active-raster";
    const layerId = "active-raster";
    const softLayerId = "active-raster-soft";
    const zonesSourceId = "active-raster-zones";
    const zonesFillLayerId = "active-raster-zones-fill";
    const zonesLineLayerId = "active-raster-zones-line";
    const renderModeUsesLinear =
      rasterStyle?.resampling === "bilinear" || rasterStyle?.resampling === "cubic";
    const shouldAddSoftLayer = rasterViewMode === "surface";
    const forecastSurface = isForecastPrecipitationSelection(activeRaster) && rasterViewMode === "surface";

    if (!activeRaster) {
      if (map.getLayer(zonesLineLayerId)) {
        map.removeLayer(zonesLineLayerId);
      }
      if (map.getLayer(zonesFillLayerId)) {
        map.removeLayer(zonesFillLayerId);
      }
      if (map.getSource(zonesSourceId)) {
        map.removeSource(zonesSourceId);
      }
      if (map.getLayer(softLayerId)) {
        map.removeLayer(softLayerId);
      }
      if (map.getLayer(layerId)) {
        map.removeLayer(layerId);
      }
      if (map.getSource(sourceId)) {
        map.removeSource(sourceId);
      }
      return;
    }

    if (!renderedRasterUri) return;

    if (rasterViewMode === "zones" || rasterViewMode === "contour") {
      if (map.getLayer(softLayerId)) {
        map.removeLayer(softLayerId);
      }
      if (map.getLayer(layerId)) {
        map.removeLayer(layerId);
      }
      if (map.getSource(sourceId)) {
        map.removeSource(sourceId);
      }
      return;
    }

    const tileUrl = buildTileUrl(renderedRasterUri, rasterStyle, String(Date.now()));

    if (map.getLayer(softLayerId)) {
      map.removeLayer(softLayerId);
    }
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
      minzoom: 0,
      maxzoom: 12,
    });

    if (shouldAddSoftLayer) {
      map.addLayer({
        id: softLayerId,
        type: "raster",
        source: sourceId,
        minzoom: 0,
        paint: {
          "raster-opacity": forecastSurface ? Math.min(0.48, opacity * 0.62) : Math.min(0.24, opacity * 0.3),
          "raster-resampling": "linear",
          "raster-contrast": forecastSurface ? Math.max(0.14, (rasterStyle?.contrast ?? 0) * 0.7) : (rasterStyle?.contrast ?? 0) * 0.4,
          "raster-saturation": forecastSurface ? Math.max(0.26, (rasterStyle?.saturation ?? 0) * 0.95) : Math.max(0.08, (rasterStyle?.saturation ?? 0) * 0.75),
          "raster-brightness-min": forecastSurface ? Math.max(0.04, (rasterStyle?.brightnessMin ?? 0) * 0.9) : Math.max(0, (rasterStyle?.brightnessMin ?? 0) * 0.5),
          "raster-brightness-max": forecastSurface ? Math.min(1.18, (rasterStyle?.brightnessMax ?? 1) + 0.08) : Math.min(1.08, (rasterStyle?.brightnessMax ?? 1) + 0.02),
        },
      });
    }

    map.addLayer({
      id: layerId,
      type: "raster",
      source: sourceId,
      minzoom: 0,
      paint: {
        "raster-opacity": forecastSurface ? Math.min(0.68, opacity * 0.82) : opacity,
        "raster-resampling": renderModeUsesLinear ? "linear" : "nearest",
        "raster-contrast": forecastSurface ? Math.max(0.22, rasterStyle?.contrast ?? 0) : rasterStyle?.contrast ?? 0,
        "raster-saturation": forecastSurface ? Math.max(0.34, rasterStyle?.saturation ?? 0) : rasterStyle?.saturation ?? 0,
        "raster-brightness-min": forecastSurface ? Math.max(0.06, rasterStyle?.brightnessMin ?? 0) : rasterStyle?.brightnessMin ?? 0,
        "raster-brightness-max": forecastSurface ? Math.min(1.2, (rasterStyle?.brightnessMax ?? 1) + 0.08) : rasterStyle?.brightnessMax ?? 1,
      },
    });
  }, [activeRaster, renderedRasterUri, rasterStyle, opacity, mapReady, rasterViewMode, styleVersion]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const sourceId = "active-raster-zones";
    const haloSourceId = "active-raster-zones-halo";
    const fillLayerId = "active-raster-zones-fill";
    const lineLayerId = "active-raster-zones-line";
    const contourFillLayerId = "active-raster-contour-fill";
    const contourLineLayerId = "active-raster-contour-line";
    const haloFillLayerId = "active-raster-zones-halo-fill";

    [lineLayerId, fillLayerId, contourLineLayerId, contourFillLayerId, haloFillLayerId].forEach((id) => {
      if (map.getLayer(id)) {
        map.removeLayer(id);
      }
    });
    [sourceId, haloSourceId].forEach((id) => {
      if (map.getSource(id)) {
        map.removeSource(id);
      }
    });

    if (
      !activeRaster ||
      (rasterViewMode !== "zones" && rasterViewMode !== "contour") ||
      !zonesOverlay?.zones
    ) {
      return;
    }

    const palette = zonePalette(activeRaster, rasterStyle);
    const colors = zoneColors(activeRaster, rasterStyle);
    const classBreaks = zonesOverlay.class_breaks || [];
    const classCount = Math.max(1, classBreaks.length - 1);
    const precipZones = isPrecipitationSelection(activeRaster);
    const contourMode = rasterViewMode === "contour";
    const fillMatch: any[] = ["match", ["get", "class_index"]];
    const lineMatch: any[] = ["match", ["get", "class_index"]];
    const haloFillMatch: any[] = ["match", ["get", "class_index"]];
    const fillOpacityMatch: any[] = ["match", ["get", "class_index"]];
    for (let index = 0; index < classCount; index += 1) {
      const color = colors[Math.min(index, colors.length - 1)] || palette.fill;
      fillMatch.push(index, color);
      lineMatch.push(index, color);
      haloFillMatch.push(index, lightenCssColor(color, contourMode ? 0.78 : 0.72));
      const opacityFactor = precipZones
        ? contourMode
          ? 0.12 + (index / Math.max(1, classCount - 1)) * 0.28
          : 0.22 + (index / Math.max(1, classCount - 1)) * 0.42
        : palette.fillOpacity;
      fillOpacityMatch.push(
        index,
        Math.min(
          contourMode ? 0.62 : 0.84,
          opacityFactor * Math.max(contourMode ? 0.55 : 0.45, opacity)
        )
      );
    }
    fillMatch.push(palette.fill);
    lineMatch.push(palette.line);
    haloFillMatch.push(lightenCssColor(palette.fill, contourMode ? 0.78 : 0.72));
    fillOpacityMatch.push(
      Math.min(contourMode ? 0.56 : 0.7, palette.fillOpacity * Math.max(0.35, opacity))
    );
    const haloOpacityMatch: any[] = ["match", ["get", "class_index"]];
    for (let index = 0; index < classCount; index += 1) {
      const opacityFactor = precipZones
        ? contourMode
          ? 0.06 + (index / Math.max(1, classCount - 1)) * 0.12
          : 0.04 + (index / Math.max(1, classCount - 1)) * 0.1
        : 0.08;
      haloOpacityMatch.push(index, Math.min(contourMode ? 0.2 : 0.16, opacityFactor * Math.max(0.45, opacity)));
    }
    haloOpacityMatch.push(Math.min(contourMode ? 0.18 : 0.14, Math.max(0.06, opacity * 0.12)));

    map.addSource(sourceId, {
      type: "geojson",
      data: zonesOverlay.zones as GeoJSON.FeatureCollection,
    });
    if (zonesOverlay.halo_zones?.features?.length) {
      map.addSource(haloSourceId, {
        type: "geojson",
        data: zonesOverlay.halo_zones as GeoJSON.FeatureCollection,
      });
      map.addLayer({
        id: haloFillLayerId,
        type: "fill",
        source: haloSourceId,
        paint: {
          "fill-color": haloFillMatch as any,
          "fill-opacity": haloOpacityMatch as any,
        },
      });
    }

    map.addLayer({
      id: contourMode ? contourFillLayerId : fillLayerId,
      type: "fill",
      source: sourceId,
      paint: {
        "fill-color": fillMatch as any,
        "fill-opacity": precipZones
          ? (fillOpacityMatch as any)
          : Math.min(0.7, palette.fillOpacity * Math.max(0.35, opacity)),
      },
    });

    map.addLayer({
      id: contourMode ? contourLineLayerId : lineLayerId,
      type: "line",
      source: sourceId,
      paint: {
        "line-color": lineMatch as any,
        "line-width": precipZones ? 0 : contourMode ? 1.15 : 1.4,
        "line-opacity": precipZones ? 0 : contourMode ? 0.6 : Math.min(0.95, 0.45 + opacity * 0.35),
      },
    });
  }, [activeRaster, mapReady, opacity, rasterViewMode, zonesOverlay, styleVersion]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || !activeRaster) return;
    const bounds = preferredDatasetBounds(activeRaster.dataset.name);
    if (!bounds) return;
    try {
      map.fitBounds(bounds as any, {
        padding: 48,
        maxZoom: 5,
        duration: 900,
        bearing: 0,
        pitch: 0,
      });
    } catch {
      // Ignore transient fit errors during map/style transitions.
    }
  }, [activeRaster, mapReady]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    const existingSources = activeVectors.map((layer) => layer.key);
    existingSources.forEach((key) => {
      const layerId = `vector-${key}`;
      const outlineId = `vector-${key}-outline`;
      const sourceId = `vector-${key}`;
      const vectorLayer = activeVectors.find((item) => item.key === key);
      if (!vectorLayer) return;
      const style = parseStyle(vectorLayer.variable.style_default);
      const pointTheme = style?.theme;
      const sourceLayerName = vectorLayer.layerName;
      const compatSourceLayerName = vectorLayer.layerName.includes(".")
        ? vectorLayer.layerName.split(".").pop() || vectorLayer.layerName
        : vectorLayer.layerName;
      const isFloodLayer = pointTheme === "flood_status";
      const existingSource: any = map.getSource(sourceId);
      const existingIsGeoJson = !!existingSource && typeof existingSource.setData === "function";

      // If source type changed across releases (vector -> geojson), force recreation.
      if (existingSource && isFloodLayer && !existingIsGeoJson) {
        const pulseId = `vector-${key}-pulse`;
        const compatId = `vector-${key}-compat`;
        const pulseCompatId = `vector-${key}-pulse-compat`;
        if (map.getLayer(pulseCompatId)) map.removeLayer(pulseCompatId);
        if (map.getLayer(compatId)) map.removeLayer(compatId);
        if (map.getLayer(pulseId)) map.removeLayer(pulseId);
        if (map.getLayer(outlineId)) map.removeLayer(outlineId);
        if (map.getLayer(layerId)) map.removeLayer(layerId);
        map.removeSource(sourceId);
      }

      // Keep flood source hot-refreshed.
      if (isFloodLayer) {
        const src: any = map.getSource(sourceId);
        if (src && typeof src.setData === "function") {
          src.setData(`${API_BASE}/google_flood/points?v=${vectorRefreshNonce}`);
        }
      }

      if (!map.getSource(sourceId)) {
        if (isFloodLayer) {
          map.addSource(sourceId, {
            type: "geojson",
            data: `${API_BASE}/google_flood/points?v=${vectorRefreshNonce}`,
          });
        } else {
          map.addSource(sourceId, {
            type: "vector",
            tiles: [`${TILESERVER_BASE}/${vectorLayer.layerName}/{z}/{x}/{y}.pbf?v=${vectorRefreshNonce}`],
          });
        }
        if (style?.geometry === "point") {
          const layerConfig: any = {
            id: layerId,
            type: "circle",
            source: sourceId,
            paint: {
              "circle-color": style?.color || "#4aa3ff",
              "circle-opacity": style?.opacity ?? 0.7,
              "circle-radius": style?.radius ?? 3,
            },
          };
          if (!isFloodLayer) {
            layerConfig["source-layer"] = sourceLayerName;
          }

          if (pointTheme === "precip_points") {
            layerConfig.paint = {
              "circle-color": [
                "interpolate",
                ["linear"],
                ["coalesce", ["get", "value"], 0],
                0, "#e8f7ff",
                0.5, "#c7ecff",
                2, "#93d5ff",
                5, "#57b8ff",
                10, "#2f8fff",
                20, "#1367d1",
              ],
              "circle-radius": [
                "interpolate",
                ["linear"],
                ["zoom"],
                2,
                [
                  "interpolate",
                  ["linear"],
                  ["coalesce", ["get", "value"], 0],
                  0, 2.5,
                  20, 5.5,
                ],
                6,
                [
                  "interpolate",
                  ["linear"],
                  ["coalesce", ["get", "value"], 0],
                  0, 4,
                  20, 9,
                ],
                9,
                [
                  "interpolate",
                  ["linear"],
                  ["coalesce", ["get", "value"], 0],
                  0, 5,
                  20, 11,
                ],
              ],
              "circle-opacity": [
                "interpolate",
                ["linear"],
                ["coalesce", ["get", "value"], 0],
                0, 0.35,
                2, 0.55,
                20, 0.9,
              ],
              "circle-stroke-color": "#f7fbff",
              "circle-stroke-width": 0.8,
            };
          } else if (pointTheme === "flood_status") {
            layerConfig.paint = {
              "circle-color": [
                "match",
                ["get", "severity"],
                "EXTREME",
                "#7f0000",
                "SEVERE",
                "#d7301f",
                "ABOVE_NORMAL",
                "#fc8d59",
                "NO_FLOODING",
                "#1f9cff",
                "#8c97a5",
              ],
              "circle-radius": [
                "match",
                ["get", "severity"],
                "EXTREME",
                16,
                "SEVERE",
                14,
                "ABOVE_NORMAL",
                12,
                "NO_FLOODING",
                8,
                8,
              ],
              "circle-opacity": 0.95,
              "circle-stroke-color": "#eaf4ff",
              "circle-stroke-width": 1.2,
            };
          }

          map.addLayer({
            ...layerConfig,
          });

          if (isFloodLayer) {
            if (compatSourceLayerName !== sourceLayerName && !isFloodLayer) {
              map.addLayer({
                ...layerConfig,
                id: `${layerId}-compat`,
                "source-layer": compatSourceLayerName,
              });
            }
            map.addLayer({
              id: `${layerId}-pulse`,
              type: "circle",
              source: sourceId,
              filter: ["!=", ["get", "severity"], "NO_FLOODING"],
              paint: {
                "circle-color": [
                  "match",
                  ["get", "severity"],
                  "EXTREME",
                  "#7f0000",
                  "SEVERE",
                  "#d7301f",
                  "ABOVE_NORMAL",
                  "#fc8d59",
                  "NO_FLOODING",
                  "#4ea8de",
                  "#9aa0a6",
                ],
                "circle-radius": 9,
                "circle-opacity": 0.2,
              },
            });
            if (compatSourceLayerName !== sourceLayerName && !isFloodLayer) {
              map.addLayer({
                id: `${layerId}-pulse-compat`,
                type: "circle",
                source: sourceId,
                "source-layer": compatSourceLayerName,
                filter: ["!=", ["get", "severity"], "NO_FLOODING"],
                paint: {
                  "circle-color": [
                    "match",
                    ["get", "severity"],
                    "EXTREME",
                    "#7f0000",
                    "SEVERE",
                    "#d7301f",
                    "ABOVE_NORMAL",
                    "#fc8d59",
                    "NO_FLOODING",
                    "#4ea8de",
                    "#9aa0a6",
                  ],
                  "circle-radius": 9,
                  "circle-opacity": 0.2,
                },
              });
            }
          }
        } else {
          map.addLayer({
            id: layerId,
            type: "fill",
            source: sourceId,
            "source-layer": sourceLayerName,
            paint: {
              "fill-color": style?.color || "#2ec4b6",
              "fill-opacity": style?.opacity ?? 0.25,
            },
          });
          map.addLayer({
            id: outlineId,
            type: "line",
            source: sourceId,
            "source-layer": sourceLayerName,
            paint: {
              "line-color": style?.outline || "#8ecae6",
              "line-width": 1,
            },
          });
        }
      }

      // Safety: if source exists but layers were never added (e.g. previous failed render), add them now.
      if (isFloodLayer && map.getSource(sourceId) && !map.getLayer(layerId)) {
        map.addLayer({
          id: layerId,
          type: "circle",
          source: sourceId,
          paint: {
            "circle-color": [
              "match",
              ["get", "severity"],
              "EXTREME",
              "#7f0000",
              "SEVERE",
              "#d7301f",
              "ABOVE_NORMAL",
              "#fc8d59",
              "NO_FLOODING",
              "#1f9cff",
              "#8c97a5",
            ],
            "circle-radius": [
              "match",
              ["get", "severity"],
              "EXTREME",
              16,
              "SEVERE",
              14,
              "ABOVE_NORMAL",
              12,
              "NO_FLOODING",
              8,
              8,
            ],
            "circle-opacity": 0.95,
            "circle-stroke-color": "#eaf4ff",
            "circle-stroke-width": 1.2,
          },
        });
      }
      if (isFloodLayer && map.getSource(sourceId) && !map.getLayer(`${layerId}-pulse`)) {
        map.addLayer({
          id: `${layerId}-pulse`,
          type: "circle",
          source: sourceId,
          filter: ["!=", ["get", "severity"], "NO_FLOODING"],
          paint: {
            "circle-color": [
              "match",
              ["get", "severity"],
              "EXTREME",
              "#7f0000",
              "SEVERE",
              "#d7301f",
              "ABOVE_NORMAL",
              "#fc8d59",
              "NO_FLOODING",
              "#4ea8de",
              "#9aa0a6",
            ],
            "circle-radius": 9,
            "circle-opacity": 0.2,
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
          const pulseId = `vector-${key}-pulse`;
          const compatId = `vector-${key}-compat`;
          const pulseCompatId = `vector-${key}-pulse-compat`;
          const sourceId = `vector-${key}`;
          if (map.getLayer(pulseCompatId)) map.removeLayer(pulseCompatId);
          if (map.getLayer(compatId)) map.removeLayer(compatId);
          if (map.getLayer(pulseId)) map.removeLayer(pulseId);
          if (map.getLayer(outlineId)) map.removeLayer(outlineId);
          if (map.getLayer(layerId)) map.removeLayer(layerId);
          if (map.getSource(sourceId)) map.removeSource(sourceId);
        }
      });
    }
  }, [activeVectors, mapReady, styleVersion, vectorRefreshNonce]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    const pulseRadius = 9 + pulsePhase * 2.2;
    const pulseOpacity = 0.3 - pulsePhase * 0.045;
    const coreBoost = pulsePhase % 2 === 0 ? 1.2 : 0.2;

    activeVectors.forEach((vectorLayer) => {
      const style = parseStyle(vectorLayer.variable.style_default);
      if (style?.theme !== "flood_status") return;

      const layerId = `vector-${vectorLayer.key}`;
      const pulseId = `${layerId}-pulse`;

      if (map.getLayer(layerId)) {
        map.setPaintProperty(layerId, "circle-radius", [
          "+",
          [
            "match",
            ["get", "severity"],
            "EXTREME",
            16,
            "SEVERE",
            14,
            "ABOVE_NORMAL",
            12,
            "NO_FLOODING",
            8,
            8,
          ],
          coreBoost,
        ]);
      }

      if (map.getLayer(pulseId)) {
        map.setPaintProperty(pulseId, "circle-radius", pulseRadius);
        map.setPaintProperty(pulseId, "circle-opacity", Math.max(0.03, pulseOpacity));
      }
    });
  }, [pulsePhase, activeVectors, mapReady]);

  const toggleRaster = async (dataset: Dataset, variable: Variable) => {
    if (
      activeRaster &&
      activeRaster.dataset.id === dataset.id &&
      activeRaster.variable.variable_key === variable.variable_key
    ) {
      setActiveRaster(null);
      return;
    }
    const response = await apiFetch(
      `${API_BASE}/datasets/${dataset.id}/assets?variable_key=${encodeURIComponent(
        variable.variable_key
      )}`
    );
    const assets = (await response.json()) as Asset[];
    const constrained = constrainRasterAssets(assets);
    setActiveRaster({
      dataset,
      variable,
      assets: constrained.assets,
      selectedIndex: constrained.selectedIndex,
    });
  };

  const toggleVector = async (dataset: Dataset, variable: Variable) => {
    const key = `${dataset.id}:${variable.variable_key}`;
    if (activeVectors.find((item) => item.key === key)) {
      setActiveVectors((prev) => prev.filter((item) => item.key !== key));
      return;
    }

    const response = await apiFetch(`${API_BASE}/datasets/${dataset.id}/assets`);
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

    const response = await apiFetch(`${API_BASE}/analytics/zonal`, {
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
    const response = await apiFetch(`${API_BASE}/analytics/point_timeseries`, {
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
    const response = await apiFetch(`${API_BASE}/analytics/raster_math`, {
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
      const response = await apiFetch(`${API_BASE}/jobs/${jobId}/result`);
      if (response.status === 202) return;
      const data = await response.json();
      setter(data.result);
      clearInterval(interval);
    }, 2000);
  };

  const downloadCsv = (series: { label: string; values: { time: string; value: number }[] }[]) => {
    if (!series.length) return;
    const header = ["series", "time", "value"];
    const rows = series.flatMap((item) =>
      item.values.map((point) => [item.label, point.time ?? "", point.value ?? ""])
    );
    const csv = [header, ...rows].map((row) => row.join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "analytics.csv";
    link.click();
    URL.revokeObjectURL(url);
  };

  const initialUiReady = isClientMounted && mapReady && datasetsLoaded && apiStatus !== "checking";
  const legendLeft = sidebarOpen ? 320 : 24;
  const notificationsRight = panelOpen ? 392 : 24;
  const hasLegendContent = Boolean(activeRaster || floodLayerActive);
  const googleRanges = selectedFloodForecast?.forecast_ranges || [];
  const googleThresholds = selectedFloodForecast?.thresholds || {};
  const hasGoogleForecastSeries = googleRanges.length > 0;
  const thresholdValues = [
    googleThresholds.warning,
    googleThresholds.danger,
    googleThresholds.extreme,
  ].filter((value): value is number => typeof value === "number" && Number.isFinite(value));
  const forecastValues = googleRanges.map((range) => range.value);
  const hydroMax = Math.max(1, ...thresholdValues, ...forecastValues) * 1.12;
  const googleSeriesPoints = hasGoogleForecastSeries
    ? googleForecastPolyline(googleRanges, 304, 170, hydroMax)
    : "";
  const nowX = hasGoogleForecastSeries ? googleForecastNowX(googleRanges, 304) : 0;
  const googleXAxisTicks = hasGoogleForecastSeries
    ? googleForecastXAxisTicks(
        googleRanges,
        304,
        selectedFloodPoint?.forecast_start || googleRanges[0]?.start_time || googleRanges[0]?.end_time || null,
        selectedFloodPoint?.forecast_end || googleRanges[googleRanges.length - 1]?.end_time || googleRanges[googleRanges.length - 1]?.start_time || null,
        selectedFloodForecast?.issued_time || selectedFloodPoint?.issued_time || null
      )
    : [];
  const activePrecipPalette = precipPaletteByKey(precipLegendSettings.paletteKey);
  const precipTickLabels = precipLegendTicks(precipLegendSettings);

  return (
    <div
      className={`page ${initialUiReady ? "ready" : "booting"}${panelOpen ? " panel-open" : ""}`}
      onMouseMove={(event) => {
        const rect = event.currentTarget.getBoundingClientRect();
        const x = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
        const y = Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height));
        setUniversePointer({ x, y });
      }}
      style={
        {
          "--universe-x": `${(universePointer.x * 100).toFixed(2)}%`,
          "--universe-y": `${(universePointer.y * 100).toFixed(2)}%`,
          "--universe-dx": `${((universePointer.x - 0.5) * 28).toFixed(2)}px`,
          "--universe-dy": `${((universePointer.y - 0.5) * 28).toFixed(2)}px`,
        } as CSSProperties
      }
    >
      <div className="universe-layer" aria-hidden="true">
        <div className="universe-nebula universe-nebula-a" />
        <div className="universe-nebula universe-nebula-b" />
        <div className="universe-nebula universe-nebula-c" />
        <div className="universe-orbit universe-orbit-a">
          <span className="universe-orbit-body universe-orbit-body-a" />
        </div>
        <div className="universe-orbit universe-orbit-b">
          <span className="universe-orbit-body universe-orbit-body-b" />
        </div>
        <div className="universe-orbit universe-orbit-c">
          <span className="universe-orbit-body universe-orbit-body-c" />
        </div>
        <div className="universe-stars universe-stars-far" />
        <div className="universe-stars universe-stars-mid" />
        <div className="universe-stars universe-stars-near" />
        <div className="universe-glow" />
      </div>
      {initialUiReady && (
        <>
          <header className="header">
            <div className="header-brand">
              <span className="header-icon">CF</span>
              <h1>Climate + Flood</h1>
            </div>
            <div className="header-status">
              <span className={`status-dot ${apiStatus}`} title={`API: ${apiStatus}`} />
              <span className={`status-dot ${wsStatus}`} title={`WS: ${wsStatus}`} />
            </div>
          </header>

          <button
            className="map-fab left"
            title={sidebarOpen ? "Hide layers" : "Show layers"}
            onClick={() => setSidebarOpen((prev) => !prev)}
          >
            {sidebarOpen ? "X" : "Menu"}
          </button>
          <button
            className="map-fab right"
            title={panelOpen ? "Hide panel" : "Show panel"}
            onClick={() => setPanelOpen((prev) => !prev)}
          >
            {panelOpen ? "X" : "Panel"}
          </button>
          <button
            className={hybridLayerEnabled ? "map-fab hybrid active" : "map-fab hybrid"}
            title={hybridLayerEnabled ? "Satellite overlay: on" : "Satellite imagery overlay"}
            onClick={() => setHybridLayerEnabled((prev) => !prev)}
          >
            Sat
          </button>
          <button
            className={baseMap !== "carto" ? "map-fab basemap active" : "map-fab basemap"}
            title={`Basemap: ${BASEMAP_LABELS[baseMap]} - click to cycle`}
            onClick={() => setBaseMap((prev) => prev === "carto" ? "google-maps" : prev === "google-maps" ? "google-satellite" : "carto")}
          >
            {BASEMAP_ICONS[baseMap]}
          </button>
          {hasLegendContent && (
            <button
              className={legendOpen ? "map-fab legend-toggle active" : "map-fab legend-toggle"}
              title={legendOpen ? "Hide legend" : "Open legend"}
              onClick={() => setLegendOpen((prev) => !prev)}
            >
              {legendOpen ? "Hide" : "Open"}
            </button>
          )}
        </>
      )}

      {initialUiReady && sidebarOpen && (
      <aside className="sidebar">
        <div className="section">
          <h2>Layers</h2>
          <div className="category">
            <button className="section-collapse-btn" onClick={() => toggleSection("sources")}>
              <span>Sources</span><span className="chevron">{collapsedSections["sources"] ? ">" : "v"}</span>
            </button>
            {!collapsedSections["sources"] && featuredDatasetButtons.map(({ source, dataset, product, variable, isActive }) => (
              <button
                key={source.key}
                className={isActive ? "layer-button active" : "layer-button"}
                disabled={!dataset || !variable}
                onClick={() => {
                  if (!dataset || !variable) return;
                  if (dataset.data_type === "vector") {
                    void toggleVector(dataset, variable);
                  } else {
                    void toggleRaster(dataset, variable);
                  }
                }}
              >
                <div className="layer-button-main">
                  <div className="layer-button-top">
                    <span>{source.label}</span>
                    {dataset && <span className={`dtype-badge dtype-${dataset.category}`}>{dataset.category}</span>}
                  </div>
                  <div className="layer-button-submeta">
                    <span className="meta">{datasetLatestLabel(dataset)}</span>
                    {productCadenceLabel(product) && <span className="meta">{productCadenceLabel(product)}</span>}
                    {datasetFreshnessNote(dataset) && (
                      <span className="meta">{datasetFreshnessNote(dataset)}</span>
                    )}
                    {productPipelineLabel(product) && <span className="meta">{productPipelineLabel(product)}</span>}
                  </div>
                </div>
                <span className="meta layer-status">
                  {sourceStatusLabel(dataset, variable, isActive)}
                </span>
              </button>
            ))}
          </div>
          {architectureBlueprint && (
            <div className="category">
              <button className="section-collapse-btn" onClick={() => toggleSection("architecture")}>
                <span>Architecture</span>
                <span className="chevron">{collapsedSections["architecture"] ? ">" : "v"}</span>
              </button>
              {!collapsedSections["architecture"] && (
                <div className="dataset architecture-card">
                  <div className="dataset-title">
                    Operational pipeline
                    <span className="dtype-badge dtype-static">live</span>
                  </div>
                  <div className="layer-button-submeta">
                    <span className="meta">Raw products: {productSummary.raw}</span>
                    <span className="meta">Derived products: {productSummary.derived}</span>
                  </div>
                  {architectureBlueprint.layers.map((layer) => (
                    <div key={layer.name} className="architecture-layer">
                      <div className="architecture-layer-title">{layer.name}</div>
                      <div className="meta">{layer.current_components.join(" / ")}</div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
          {Object.entries(datasetsByCategory).map(([category, items]) => (
            <div key={category} className="category">
              <button className="section-collapse-btn" onClick={() => toggleSection(`cat-${category}`)}>
                <span>{categoryLabels[category] || category}</span>
                <span className="chevron">{collapsedSections[`cat-${category}`] ? ">" : "v"}</span>
              </button>
              {!collapsedSections[`cat-${category}`] && items.map((dataset) => (
                <div key={dataset.id} className="dataset">
                  <div className="dataset-title">
                    {displayDatasetName(dataset)}
                    <span className={`dtype-badge dtype-${dataset.data_type}`}>{dataset.data_type}</span>
                  </div>
                  {dataset.variables?.map((variable) => (
                    (() => {
                      const isActive =
                        dataset.data_type === "vector"
                          ? Boolean(
                              activeVectors.find(
                                (item) =>
                                  item.dataset.id === dataset.id &&
                                  item.variable.variable_key === variable.variable_key
                              )
                            )
                          : activeRaster?.dataset.id === dataset.id &&
                            activeRaster.variable.variable_key === variable.variable_key;

                      return (
                        <button
                          key={variable.id}
                          className={isActive ? "layer-button active" : "layer-button"}
                          onClick={() =>
                            dataset.data_type === "vector"
                              ? toggleVector(dataset, variable)
                              : toggleRaster(dataset, variable)
                          }
                        >
                          <span>{displayVariableName(dataset, variable)}</span>
                          <span className="meta layer-status">
                            {isActive ? "Active" : "Show"}
                          </span>
                        </button>
                      );
                    })()
                  ))}
                </div>
              ))}
            </div>
          ))}
        </div>
      </aside>
      )}

      {initialUiReady && panelOpen && (
      <section className="panel">
        <div className="section">
          <button className="section-collapse-btn section-h2" onClick={() => toggleSection("raster")}>
            <span>Active Raster</span><span className="chevron">{collapsedSections["raster"] ? ">" : "v"}</span>
          </button>
          {activeRaster && !collapsedSections["raster"] ? (
            <>
              <div className="active-row">
                <div>
                  <div className="active-name">{displayDatasetName(activeRaster.dataset)}</div>
                  <div className="active-meta-row">
                    <span className={`dtype-badge dtype-${activeRaster.dataset.category}`}>{activeRaster.dataset.category}</span>
                    <span className="meta">{displayVariableName(activeRaster.dataset, activeRaster.variable)} - {activeRaster.variable.units}</span>
                  </div>
                  {datasetFreshnessNote(activeRaster.dataset) && (
                    <div className="active-info-box">
                      <div className="active-info-title">Source update behavior</div>
                      <div className="active-info-text">{datasetFreshnessNote(activeRaster.dataset)}</div>
                      {activeRaster.dataset.name === "VIIRS FAPAR" && (
                        <>
                          <div className="active-info-text">{datasetLatestLabel(activeRaster.dataset)}</div>
                          <div className="active-info-text">
                            Timestamp shows the latest published composite date in Lebanon time.
                          </div>
                        </>
                      )}
                    </div>
                  )}
                </div>
              </div>
              {activeRaster.assets.length > 1 && (() => {
                const total = activeRaster.assets.length;
                const idx = activeRaster.selectedIndex;
                const nowMs = Date.now();
                const nowIndex = activeRaster.assets.reduce((best, asset, i) => {
                  if (!asset.time) return best;
                  const diff = Math.abs(new Date(asset.time).getTime() - nowMs);
                  return diff < Math.abs(new Date(activeRaster.assets[best]?.time ?? 0).getTime() - nowMs) ? i : best;
                }, 0);
                const nowPercent = ((nowIndex / (total - 1)) * 100).toFixed(2);
                const fillPercent = ((idx / (total - 1)) * 100).toFixed(2);
                const isFuture = activeRaster.assets[idx]?.time
                  ? new Date(activeRaster.assets[idx].time!).getTime() > nowMs
                  : false;
                return (
                  <div className="time-slider">
                    <div className="time-slider-header">
                      <div className="time-slider-controls">
                        <button
                          className="ts-btn"
                          title="Previous"
                          onClick={() => {
                            setIsPlaying(false);
                            setActiveRaster((prev) => prev ? { ...prev, selectedIndex: Math.max(0, prev.selectedIndex - 1) } : prev);
                          }}
                          disabled={idx === 0}
                        >{"<"}</button>
                        <button
                          className="ts-btn ts-play"
                          title={isPlaying ? "Pause" : "Play"}
                          onClick={() => setIsPlaying((p) => !p)}
                        >{isPlaying ? "Pause" : "Play"}</button>
                        <button
                          className="ts-btn"
                          title="Next"
                          onClick={() => {
                            setIsPlaying(false);
                            setActiveRaster((prev) => prev ? { ...prev, selectedIndex: Math.min(prev.assets.length - 1, prev.selectedIndex + 1) } : prev);
                          }}
                          disabled={idx === total - 1}
                        >{">"}</button>
                      </div>
                      <div className={`time-slider-timestamp${isFuture ? " ts-future" : ""}`}>
                        {isFuture && <span className="ts-future-badge">FORECAST</span>}
                        {formatTime(activeRaster.assets[idx].time)}
                      </div>
                      <div className="time-slider-count">{idx + 1} / {total}</div>
                    </div>
                    <div className="time-slider-track-wrap">
                      <input
                        type="range"
                        className="time-slider-input"
                        min={0}
                        max={total - 1}
                        value={idx}
                        onChange={(event) => {
                          setIsPlaying(false);
                          setActiveRaster((prev) =>
                            prev ? { ...prev, selectedIndex: Number(event.target.value) } : prev
                          );
                        }}
                        style={{
                          background: `linear-gradient(to right, var(--ts-fill) 0%, var(--ts-fill) ${fillPercent}%, var(--ts-track) ${fillPercent}%, var(--ts-track) 100%)`
                        }}
                      />
                      <div className="ts-now-marker" style={{ left: `${nowPercent}%` }} title="Now" />
                    </div>
                    <div className="time-slider-labels">
                      <span className="ts-edge-label ts-edge-label-start">{formatTime(activeRaster.assets[0].time)}</span>
                      <span className="ts-now-label" style={{ left: `${nowPercent}%` }}>NOW</span>
                      <span className="ts-edge-label ts-edge-label-end">{formatTime(activeRaster.assets[total - 1].time)}</span>
                    </div>
                  </div>
                );
              })()}
              {isPrecipitationSelection(activeRaster) && (
                <div className="cumulative-control">
                  <div className="cumulative-header">
                    <label>Cumulative filter</label>
                    <span className="meta">{cumulativeModeLabel(cumulativeRaster, cumulativeMode)}</span>
                  </div>
                  <div className="cumulative-mode-row">
                    <button
                      type="button"
                      className={cumulativeMode === "instant" ? "cumulative-chip active" : "cumulative-chip"}
                      onClick={() => setCumulativeMode("instant")}
                    >
                      Instant
                    </button>
                  </div>
                  {availablePastCumulativeOptions.length > 0 && (
                    <div className="cumulative-group">
                      <div className="cumulative-group-title">Past accumulation</div>
                      <div className="cumulative-chip-grid">
                        {availablePastCumulativeOptions.map((option) => (
                          <button
                            key={option.key}
                            type="button"
                            title={option.label}
                            className={cumulativeMode === option.key ? "cumulative-chip active" : "cumulative-chip"}
                            onClick={() => setCumulativeMode(option.key)}
                          >
                            {option.shortLabel}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                  {availableFutureCumulativeOptions.length > 0 && (
                    <div className="cumulative-group">
                      <div className="cumulative-group-title">Coming accumulation</div>
                      <div className="cumulative-chip-grid">
                        {availableFutureCumulativeOptions.map((option) => (
                          <button
                            key={option.key}
                            type="button"
                            title={option.label}
                            className={cumulativeMode === option.key ? "cumulative-chip active" : "cumulative-chip"}
                            onClick={() => setCumulativeMode(option.key)}
                          >
                            {option.shortLabel}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                  <div className="meta">
                    Sum the active precipitation source around the current time step without replacing the original source.
                  </div>
                  {cumulativeLoading && (
                    <div className="meta">Building cumulative raster...</div>
                  )}
                  {!cumulativeLoading && cumulativeError && cumulativeMode !== "instant" && (
                    <div className="cumulative-error">{cumulativeError}</div>
                  )}
                  {!cumulativeLoading && cumulativeRaster && cumulativeMode !== "instant" && (
                    <div className="cumulative-summary">
                      <div className="meta">
                        Window: {formatTime(cumulativeRaster.start_time)} to {formatTime(cumulativeRaster.end_time)}
                      </div>
                      <div className="meta">
                        Included rasters: {cumulativeRaster.asset_count}
                      </div>
                    </div>
                  )}
                </div>
              )}
              <div className="render-control">
                <div className="cumulative-header">
                  <label>Render mode</label>
                  <span className="meta">
                    {rasterViewMode === "native"
                      ? "Source grid"
                      : rasterViewMode === "smooth"
                        ? "Smoothed"
                        : rasterViewMode === "surface"
                          ? "Enhanced surface"
                          : rasterViewMode === "zones"
                            ? "Merged zones"
                            : "Filled contours"}
                  </span>
                </div>
                <div className="cumulative-mode-row">
                  <button
                    type="button"
                    className={rasterViewMode === "native" ? "cumulative-chip active" : "cumulative-chip"}
                    onClick={() => setRasterViewMode("native")}
                    title="Show the raster exactly on its source grid"
                  >
                    Native
                  </button>
                  <button
                    type="button"
                    className={rasterViewMode === "smooth" ? "cumulative-chip active" : "cumulative-chip"}
                    onClick={() => setRasterViewMode("smooth")}
                    title="Soften coarse raster edges"
                  >
                    Smooth
                  </button>
                  <button
                    type="button"
                    className={rasterViewMode === "surface" ? "cumulative-chip active" : "cumulative-chip"}
                    onClick={() => setRasterViewMode("surface")}
                    title="Use stronger smoothing and clearer color separation"
                    >
                    Surface
                  </button>
                  <button
                    type="button"
                    className={rasterViewMode === "zones" ? "cumulative-chip active" : "cumulative-chip"}
                    onClick={() => setRasterViewMode("zones")}
                    title="Merge active cells into filled zones for sparse products"
                  >
                    Zones
                  </button>
                  <button
                    type="button"
                    className={rasterViewMode === "contour" ? "cumulative-chip active" : "cumulative-chip"}
                    onClick={() => setRasterViewMode("contour")}
                    title="Render soft filled contours with class isolines"
                  >
                    Contour
                  </button>
                </div>
                <div className="meta">{rasterViewModeNote(rasterViewMode)}</div>
                {(rasterViewMode === "zones" || rasterViewMode === "contour") && zonesLoading && (
                  <div className="meta">Building zones overlay...</div>
                )}
                {(rasterViewMode === "zones" || rasterViewMode === "contour") && !zonesLoading && zonesError && (
                  <div className="cumulative-error">{zonesError}</div>
                )}
                {(rasterViewMode === "zones" || rasterViewMode === "contour") && !zonesLoading && zonesOverlay && (
                  <div className="cumulative-summary">
                    <div className="meta">Threshold: {zonesOverlay.threshold}</div>
                    <div className="meta">Classes: {Math.max(0, (zonesOverlay.class_breaks?.length ?? 0) - 1)}</div>
                    <div className="meta">Merged zones: {zonesOverlay.feature_count}</div>
                  </div>
                )}
              </div>
              <div className="opacity-control">
                <div className="opacity-header">
                  <label>Opacity</label>
                  <span className="opacity-value">{Math.round(opacity * 100)}%</span>
                </div>
                <input
                  type="range"
                  className="opacity-slider"
                  min={0}
                  max={1}
                  step={0.05}
                  value={opacity}
                  onChange={(event) => setOpacity(Number(event.target.value))}
                  style={{ background: `linear-gradient(to right, var(--ok) 0%, var(--ok) ${opacity * 100}%, rgba(255,255,255,0.12) ${opacity * 100}%, rgba(255,255,255,0.12) 100%)` }}
                />
              </div>
            </>
          ) : !collapsedSections["raster"] ? (
            <p className="hint">Select a raster dataset to see controls.</p>
          ) : null}
        </div>

        <div className="section">
          <button className="section-collapse-btn section-h2" onClick={() => toggleSection("identify")}>
            <span>Identify</span><span className="chevron">{collapsedSections["identify"] ? ">" : "v"}</span>
          </button>
          {!collapsedSections["identify"] && <>
          {selectedFloodPoint && (
            <div className="identify">
              <div
                className="meta"
                style={{
                  color: floodSeverityColor(selectedFloodPoint.severity),
                  fontWeight: 700,
                }}
              >
                {selectedFloodPoint.severity || "UNKNOWN"} - {selectedFloodPoint.forecast_trend || "NO_CHANGE"}
              </div>
              <pre>
{JSON.stringify(
  {
    gauge_id: selectedFloodPoint.gauge_id,
    source: selectedFloodPoint.source,
    region_code: selectedFloodPoint.region_code,
    issued_time: formatDateTime(selectedFloodPoint.issued_time),
    forecast_start: formatDateTime(selectedFloodPoint.forecast_start),
    forecast_end: formatDateTime(selectedFloodPoint.forecast_end),
    quality_verified: selectedFloodPoint.quality_verified,
  },
  null,
  2
)}
              </pre>
            </div>
          )}
          {identifyResult ? (
            <div className="identify">
              <div className="meta">
                {identifyResult.features.length} feature(s) @ {identifyResult.lng.toFixed(4)},
                {identifyResult.lat.toFixed(4)}
              </div>
              <pre>{JSON.stringify(identifyResult.features[0]?.properties, null, 2)}</pre>
            </div>
          ) : rasterIdentifyValue !== null ? (
            <div className="identify">
              <div className="meta">Raster value</div>
              <pre>{JSON.stringify({ value: rasterIdentifyValue }, null, 2)}</pre>
            </div>
          ) : (
            <p className="hint">Click a vector layer to inspect attributes.</p>
          )}
          </>
          }
        </div>

        <div className="section">
          <button className="section-collapse-btn section-h2" onClick={() => toggleSection("analytics")}>
            <span>Analytics</span><span className="chevron">{collapsedSections["analytics"] ? ">" : "v"}</span>
          </button>
          {!collapsedSections["analytics"] &&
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
                  <button
                    onClick={() =>
                      downloadCsv(
                        (zonalResult.series || []).map((item: any, index: number) => ({
                          label: `Zone ${item.zone_id || index + 1}`,
                          values: item.values || [],
                        }))
                      )
                    }
                  >
                    Export CSV
                  </button>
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
                  <button
                    onClick={() =>
                      downloadCsv(
                        (pointResult.series || []).map((item: any, index: number) => ({
                          label: `Point ${item.point_id || index + 1}`,
                          values: item.values || [],
                        }))
                      )
                    }
                  >
                    Export CSV
                  </button>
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
          }
        </div>
      </section>
      )}

      {initialUiReady && activeRaster && legendOpen && (
        <div
          className={isUnifiedPrecipLegend(rasterStyle) ? "legend legend-precip-card" : "legend"}
          style={{ left: legendLeft }}
        >
          <button className="legend-close" title="Hide legend" onClick={() => setLegendOpen(false)}>X</button>
          <div className="legend-title">{legendTitle(activeRaster, rasterStyle)}</div>
          {legendSubtitle(activeRaster, rasterStyle, cumulativeRaster) && (
            <div className="legend-subtitle">{legendSubtitle(activeRaster, rasterStyle, cumulativeRaster)}</div>
          )}
          {isUnifiedPrecipLegend(rasterStyle) ? (
            <>
              <div className="legend-palette-shell">
                <div
                  className="legend-bar legend-bar-precip"
                  style={{ background: legendGradient(rasterStyle, exactLegendGradient) }}
                />
                <div className="legend-guides legend-guides-precip" aria-hidden="true">
                  {precipTickLabels.map((tick, index) => (
                    <span
                      key={`guide-${tick}-${index}`}
                      className="legend-guide"
                      style={{ left: precipLegendPositionByPct(index) }}
                    />
                  ))}
                </div>
              </div>
              <div className="legend-label-grid legend-label-grid-precip">
                <div className="legend-label-row legend-label-row-precip">
                  {precipTickLabels.map((tick, index) => (
                    <span
                      key={`top-${tick}-${index}`}
                      className="legend-stop legend-stop-precip"
                      style={{ left: precipLegendPositionByPct(index) }}
                    >
                      {tick}
                    </span>
                  ))}
                  <span className="legend-cap-range legend-cap-range-precip" style={{ left: `92%` }}>
                    {precipLegendSettings.max} to 1000
                  </span>
                </div>
              </div>
              <div className="legend-precip-summary">
                <div className="legend-precip-stat">
                  <span className="legend-precip-stat-label">Min</span>
                  <strong>{precipLegendSettings.min} mm</strong>
                </div>
                <div className="legend-precip-stat">
                  <span className="legend-precip-stat-label">Max</span>
                  <strong>{precipLegendSettings.max} mm</strong>
                </div>
              </div>
              <div className="legend-precip-controls">
                <div className="legend-precip-control">
                  <label className="legend-precip-control-label">Min (mm)</label>
                  <input
                    type="number"
                    min={0}
                    max={Math.max(0, precipLegendSettings.max - 1)}
                    step={1}
                    value={precipLegendSettings.min}
                    onChange={(event) => {
                      const next = Number(event.target.value);
                      if (!Number.isFinite(next)) return;
                      setPrecipLegendSettings((prev) => ({
                        ...prev,
                        min: Math.max(0, Math.min(next, prev.max - 1)),
                      }));
                    }}
                  />
                </div>
                <div className="legend-precip-control">
                  <label className="legend-precip-control-label">Max (mm)</label>
                  <input
                    type="number"
                    min={Math.min(PRECIP_CAP_MAX, precipLegendSettings.min + 1)}
                    max={PRECIP_CAP_MAX}
                    step={1}
                    value={precipLegendSettings.max}
                    onChange={(event) => {
                      const next = Number(event.target.value);
                      if (!Number.isFinite(next)) return;
                      setPrecipLegendSettings((prev) => ({
                        ...prev,
                        max: Math.max(prev.min + 1, Math.min(next, PRECIP_CAP_MAX)),
                      }));
                    }}
                  />
                </div>
              </div>
              <div className="legend-precip-presets">
                <div className="legend-precip-presets-title">Precipitation palette</div>
                <div className="legend-precip-preset-list">
                  {PRECIP_PALETTE_PRESETS.map((preset) => (
                    <button
                      key={preset.key}
                      type="button"
                      className={preset.key === activePrecipPalette.key ? "legend-preset active" : "legend-preset"}
                      onClick={() =>
                        setPrecipLegendSettings((prev) => ({
                          ...prev,
                          paletteKey: preset.key,
                        }))
                      }
                      title={preset.label}
                    >
                      <span
                        className="legend-preset-strip"
                        style={{
                          background: `linear-gradient(90deg, ${preset.colors.join(", ")})`,
                        }}
                      />
                      <span className="legend-preset-name">{preset.label}</span>
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="legend-precip-reset"
                  onClick={() =>
                    setPrecipLegendSettings({
                      min: PRECIP_DEFAULT_MIN,
                      max: PRECIP_DEFAULT_MAX,
                      paletteKey: PRECIP_PALETTE_PRESETS[0].key,
                    })
                  }
                >
                  Reset palette
                </button>
              </div>
            </>
          ) : (
            <>
              <div
                className="legend-bar"
                style={{ background: legendGradient(rasterStyle, exactLegendGradient) }}
              />
              {legendHint(activeRaster) && (
                <div className="legend-hint">{legendHint(activeRaster)}</div>
              )}
              <div className="legend-labels">
                {legendTicks(rasterStyle).map((tick) => (
                  <span key={tick}>{tick}</span>
                ))}
              </div>
              <div className="legend-readme">How to read: left = lower values, right = higher values.</div>
              <div className="legend-classes">
                {legendInterpretation(rasterStyle, activeRaster).map((line) => (
                  <div key={line} className="legend-class-row">{line}</div>
                ))}
              </div>
            </>
          )}
          <div className="meta" style={{ marginTop: 6 }}>
            {renderedRasterTimeLabel}
          </div>
          {cursorPosition && (
            <div className="meta" style={{ marginTop: 4 }}>
              Cursor: {cursorPosition.lat.toFixed(4)} deg, {cursorPosition.lng.toFixed(4)} deg
            </div>
          )}
        </div>
      )}

      {initialUiReady && floodLayerActive && legendOpen && (
        <div className="legend" style={{ left: legendLeft, bottom: activeRaster ? 170 : 24 }}>
          <button className="legend-close" title="Hide legend" onClick={() => setLegendOpen(false)}>X</button>
          <div className="legend-title">Flood Guide</div>
          <div className="meta" style={{ color: "#7f0000" }}>* Extreme</div>
          <div className="meta" style={{ color: "#d7301f" }}>* Severe</div>
          <div className="meta" style={{ color: "#fc8d59" }}>* Above normal</div>
          <div className="meta" style={{ color: "#4ea8de" }}>* No flooding</div>
          <div className="meta" style={{ color: "#9aa0a6" }}>* Unknown</div>
          <div className="meta">Stroke meaning: white = rising, dark = falling</div>
          <div className="meta">Click any point for gauge details.</div>
        </div>
      )}

      {initialUiReady && (
        <div className="notifications" style={{ right: notificationsRight }}>
          <div className="legend-title">Realtime</div>
          {notifications.length === 0 && <div className="hint">No updates yet.</div>}
          {notifications.map((note, index) => (
            <div key={index} className="meta">
              {note}
            </div>
          ))}
        </div>
      )}

      <div ref={mapContainerRef} className="map" style={{ opacity: mapReady ? 1 : 0 }} />

      {initialUiReady && selectedFloodPoint && (
        <aside className="river-card river-card-google">
          <div className="river-card-head">
            <div>
              <h3>
                <span className="river-pin">*</span>
                {floodGaugeTitle(selectedFloodPoint)}
              </h3>
              <div className="river-subtitle">
                Discharge in {selectedFloodForecast?.unit_label || "m3/s"}
              </div>
            </div>
            <button aria-label="Close river forecast" onClick={() => setSelectedFloodPoint(null)}>
              X
            </button>
          </div>

          {floodForecastLoading && (
            <p className="river-note">Loading Google forecast data...</p>
          )}

          {!floodForecastLoading && floodForecastError && (
            <p className="river-note">Google forecast error: {floodForecastError}</p>
          )}

          {!floodForecastLoading && !floodForecastError && hasGoogleForecastSeries && (
            <div className="hydrograph">
              <svg viewBox="0 0 370 248" role="img" aria-label="River forecast hydrograph">
                <g transform="translate(42 18)">
                  {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
                    <g key={tick}>
                      <line x1="0" x2="304" y1={170 - tick * 170} y2={170 - tick * 170} stroke="#e5e7eb" />
                      <text x="-8" y={174 - tick * 170} textAnchor="end">
                        {Math.round(hydroMax * tick)}
                      </text>
                    </g>
                  ))}
                  {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
                    <line key={tick} x1={tick * 304} x2={tick * 304} y1="0" y2="170" stroke="#eef2f7" />
                  ))}
                  {typeof googleThresholds.warning === "number" && (
                    <line
                      x1="0"
                      x2="304"
                      y1={170 - (googleThresholds.warning / hydroMax) * 170}
                      y2={170 - (googleThresholds.warning / hydroMax) * 170}
                      stroke="#f59e0b"
                      strokeWidth="2"
                    />
                  )}
                  {typeof googleThresholds.danger === "number" && (
                    <line
                      x1="0"
                      x2="304"
                      y1={170 - (googleThresholds.danger / hydroMax) * 170}
                      y2={170 - (googleThresholds.danger / hydroMax) * 170}
                      stroke="#ff3b1f"
                      strokeWidth="2"
                    />
                  )}
                  {typeof googleThresholds.extreme === "number" && (
                    <line
                      x1="0"
                      x2="304"
                      y1={170 - (googleThresholds.extreme / hydroMax) * 170}
                      y2={170 - (googleThresholds.extreme / hydroMax) * 170}
                      stroke="#a50f15"
                      strokeWidth="2"
                    />
                  )}
                  <polygon points={`0,170 ${googleSeriesPoints} 304,170`} fill="#bfdbfe" opacity="0.9" />
                  <polyline fill="none" stroke="#1a73e8" strokeWidth="3" points={googleSeriesPoints} />
                  <line x1={nowX} x2={nowX} y1="0" y2="170" stroke="#475569" strokeWidth="2" strokeDasharray="4 3" />
                  <text x={nowX + 8} y="14" className="hydro-now">Now</text>
                  {googleXAxisTicks.map((tick) => (
                    <g key={`${tick.x}-${tick.label}`} />
                  ))}
                </g>
              </svg>
              <div className="hydrograph-axis">
                {googleXAxisTicks.map((tick) => (
                  <span
                    key={`axis-${tick.x}-${tick.label}`}
                    className={`hydrograph-axis-date hydrograph-axis-${tick.anchor}`}
                    style={{ left: `${(tick.x / 304) * 100}%` }}
                  >
                    {tick.label}
                  </span>
                ))}
              </div>
              <div className="hydrograph-source">Google forecast</div>
            </div>
          )}

          {!floodForecastLoading && !floodForecastError && !hasGoogleForecastSeries && (
            <p className="river-note">
              Google returned no discharge time-series for this gauge.
            </p>
          )}

          {!floodForecastLoading && !floodForecastError && (
            <div className="threshold-row">
              <span><b className="dot warning" />Warning<br /><strong>{formatFloodNumber(googleThresholds.warning)}</strong></span>
              <span><b className="dot danger" />Danger<br /><strong>{formatFloodNumber(googleThresholds.danger)}</strong></span>
              <span><b className="dot extreme" />Extreme<br /><strong>{formatFloodNumber(googleThresholds.extreme)}</strong></span>
            </div>
          )}

          <div className="river-divider" />
          <div className="river-section-title">Gauge information <span>(i)</span></div>
          <div className="confidence">
            <span>OK</span>{" "}
            {selectedFloodForecast?.quality_verified ?? selectedFloodPoint.quality_verified
              ? "Higher-confidence gauge"
              : "Unverified forecast point"}
          </div>

          <div className="gauge-grid">
            <div><span>River gauge ID</span><strong>{selectedFloodPoint.gauge_id || "-"}</strong></div>
            <div><span>Source</span><strong>{selectedFloodPoint.source || "-"}</strong></div>
            <div>
              <span>Lat/Long</span>
              <strong>
                {selectedFloodPoint.lat && selectedFloodPoint.lng
                  ? `${Number(selectedFloodPoint.lat).toFixed(6)},${Number(selectedFloodPoint.lng).toFixed(6)}`
                  : "-"}
              </strong>
            </div>
            <div><span>Gauge station name</span><strong>{selectedFloodPoint.station_name || selectedFloodPoint.gauge_name || "-"}</strong></div>
            <div><span>Inundation map</span><strong>{selectedFloodPoint.severity === "NO_FLOODING" ? "No active risk" : "Sometimes"}</strong></div>
            <div><span>Trend</span><strong>{selectedFloodPoint.forecast_trend || "NO_CHANGE"}</strong></div>
            <div><span>Forecast start</span><strong>{formatDateTime(selectedFloodPoint.forecast_start)}</strong></div>
            <div><span>Forecast end</span><strong>{formatDateTime(selectedFloodPoint.forecast_end)}</strong></div>
            <div><span>Google issued</span><strong>{formatDateTime(selectedFloodForecast?.issued_time)}</strong></div>
            <div><span>Gauge model</span><strong>{selectedFloodForecast?.gauge_model_id || "-"}</strong></div>
          </div>

          <div className="basin-row">
            <span className="basin-icon">[]</span>
            <div>
              <span>Basin size (km2)</span>
              <strong>{selectedFloodPoint.basin_area_km2 || selectedFloodPoint.basin_size_km2 || "-"}</strong>
            </div>
            <label className="switch">
              <input type="checkbox" disabled />
              <span />
            </label>
          </div>

          {!floodForecastLoading && !floodForecastError && hasGoogleForecastSeries && (
            <p className="river-note">
              Hydrograph and thresholds are loaded directly from Google Flood API.
            </p>
          )}
        </aside>
      )}

    </div>
  );
}
