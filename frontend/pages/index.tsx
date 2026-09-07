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
  checksum?: string | null;
  model_run_time?: string | null;
  lead_time_hours?: number | null;
};

type CumulativeDirection = "past" | "future";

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
  sourceAssets: Asset[];
  assets: Asset[];
  selectedIndex: number;
  selectedRunTime: string | null;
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

type ProductDefinition = {
  product_key: string;
  name: string;
  catalog_name?: string;
  provider?: string;
  category?: string;
  hazard_family?: string;
  pipeline_type?: "raw" | "derived" | string;
  generation_mode?: string;
  update_cadence?: string;
  retention_policy?: string;
  portrayal?: {
    layer_type: string;
    legend_type: string;
    style_source: string;
    interpolation?: "bilinear" | "nearest" | string;
  };
  processing_chain?: string[];
  depends_on?: string[];
  registered?: boolean;
  dataset_id?: string | null;
  data_type?: string | null;
  latest_time?: string | null;
  asset_count?: number;
  pipeline_status?: string;
  available?: boolean;
  v1?: boolean;
  product_code?: string;
  temporal_resolution?: string;
  spatial_resolution?: string;
  source_url?: string;
  hazards?: string[];
};

type FireProductOperational = {
  key: string;
  title: string;
  dataset_name: string;
  provider: string;
  authority: string;
  product_type: string;
  processing_version: string;
  cadence: string;
  configuration_checksum: string;
  available: boolean;
  latest_run?: {
    run_id: string;
    model_run_time: string;
    execution_mode: string;
    status: string;
    processing_version: string;
    completed_at?: string | null;
    output_count: number;
    quality_status: "green" | "yellow" | "red" | "grey";
    error_category?: string | null;
    error_message?: string | null;
  } | null;
  catalog?: {
    id: string;
    min_time?: string | null;
    max_time?: string | null;
    updated_at?: string | null;
    asset_count: number;
  } | null;
};

type StaticLegendClass = {
  label: string;
  color: string;
  values: string[];
};

type WildfireStaticLayer = {
  key: string;
  title: string;
  provider: string;
  service_url: string;
  tile_url: string;
  item_id: string;
  extent: [number, number, number, number];
  min_zoom: number;
  max_zoom: number;
  legend: StaticLegendClass[];
  usage: string;
  model_ready: boolean;
  license: string | null;
  source_page: string;
  notes: string;
};

type HazardNavigationKey =
  | "all"
  | "rainfall"
  | "precipitation"
  | "flood"
  | "soil-moisture"
  | "fire"
  | "heat"
  | "snow"
  | "vegetation"
  | "drought";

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
type RasterClockZone = "lebanon" | "utc";
const RASTER_CLOCK_TIMEZONES: Record<RasterClockZone, string> = {
  lebanon: LEBANON_TIMEZONE,
  utc: "UTC",
};
const RASTER_CLOCK_FORMATTERS: Record<RasterClockZone, Intl.DateTimeFormat> = {
  lebanon: new Intl.DateTimeFormat("en-CA", {
    timeZone: LEBANON_TIMEZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }),
  utc: new Intl.DateTimeFormat("en-CA", {
    timeZone: "UTC",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }),
};
const CALENDAR_MONTH_FORMATTER = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC",
  month: "long",
  year: "numeric",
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
  "risico-cima-ippf": "hourly synchronization after CIMA publication",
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

const RISICO_AGGR_STATISTICS = [
  { code: "MEAN_V", label: "Mean Rate of Spread" },
  { code: "P50_MEAN_V", label: "50th Perc Mean Rate of Spread" },
  { code: "P75_MEAN_V", label: "75th Perc Mean Rate of Spread" },
  { code: "P90_MEAN_V", label: "90th Perc Mean Rate of Spread" },
];

const RISICO_AGGR_RESOLUTIONS = ["Mohafaza", "Caza", "Cadast"];

const RISICOLEBANON_VARIABLE_GROUPS = [
  {
    label: "Tri-hourly model fields",
    variables: [
      { key: "I", label: "Fireline Intensity (kW/m)" },
      { key: "dffm", label: "Fine Fuel Moisture Content" },
      { key: "V", label: "Rate of Spread (m/h)" },
      { key: "W", label: "Effect of Wind on ROS (-)" },
    ],
  },
  {
    label: "Daily summaries",
    variables: [
      { key: "DFFM_P50", label: "Fine Fuel Moisture Content (P50)" },
      { key: "DFFM_MEAN", label: "Fine Fuel Moisture Content (MEAN)" },
      { key: "V_P50", label: "Rate of Spread (P50) (m/h)" },
      { key: "V_MEAN", label: "Rate of Spread (MEAN) (m/h)" },
    ],
  },
];

function aggregateVariableMetadata(variable: Variable | undefined) {
  const style = parseStyle(variable?.style_default);
  const keyParts = variable?.variable_key?.split("__") || [];
  const sourceVariable = style.statistic_code || style.source_variable || keyParts[1] || "";
  const spatialResolution =
    style.spatial_resolution ||
    RISICO_AGGR_RESOLUTIONS.find(
      (resolution) => resolution.toUpperCase() === keyParts[0]
    ) ||
    "";
  return {
    sourceVariable,
    spatialResolution,
    statistic:
      style.statistic ||
      RISICO_AGGR_STATISTICS.find((item) => item.code === sourceVariable)?.label ||
      variable?.display_name ||
      "",
    isDefault: Boolean(style.aggregate_default),
  };
}

function preferredDatasetVariable(dataset: Dataset | undefined) {
  const variables = dataset?.variables || [];
  if (dataset?.name === "RISICOLEBANON") {
    return variables.find((variable) => variable.variable_key === "V") || variables[0];
  }
  if (dataset?.name !== "RISICOLEBANON_AGGR") return variables[0];
  return (
    variables.find((variable) => aggregateVariableMetadata(variable).isDefault) ||
    variables.find(
      (variable) =>
        aggregateVariableMetadata(variable).sourceVariable === "P75_MEAN_V" &&
        aggregateVariableMetadata(variable).spatialResolution === "Caza"
    ) ||
    variables[0]
  );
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
  if (!product?.pipeline_type) return "";
  return product.pipeline_type;
}

function risicoAuthority(
  dataset: Dataset | undefined,
  product: ProductDefinition | undefined
): { kind: "authoritative" | "research"; label: string; detail: string } | null {
  if (!dataset?.name.toLowerCase().includes("risico")) return null;
  if (dataset.name === "RISICO LIBANO") {
    return {
      kind: "authoritative",
      label: "Authoritative · CIMA RISICO",
      detail:
        "Numeric RISICOLIBANO IPPF coverage ingested directly from the public CIMA DDS WCS. Provider values, grid coverage and categorical portrayal are preserved.",
    };
  }
  if (dataset.name === "RISICO LIBANO AGGR") {
    return {
      kind: "authoritative",
      label: "Authoritative · CIMA RISICO",
      detail:
        "Provider GEN-PERC75-V values are ingested from the CIMA DDS WFS at Mohafaza resolution and rasterized without interpolation.",
    };
  }
  if (dataset.name === "RISICOLEBANON") {
    return {
      kind: "research",
      label: "Local model · RISICO-2023",
      detail:
        "Rate of Spread (V) generated locally by the pinned RISICO-2023 engine from versioned Lebanon fuel, terrain and forecast-weather inputs. External parity validation is still required.",
    };
  }
  if (dataset.name === "RISICOLEBANON CIMA Reference Fireline Intensity") {
    return {
      kind: "authoritative",
      label: "Validation reference · CIMA RISICO",
      detail:
        "External CIMA fireline-intensity coverage retained for numerical comparison. It is not the local RISICOLEBANON Rate of Spread product.",
    };
  }
  return {
    kind: "research",
    label: product?.pipeline_type === "derived" ? "Independent · local model" : "Research product",
    detail:
      "Local research reconstruction. Its fuel map, weather forcing and model state differ from the operational CIMA chain, so its values are not expected to reproduce DEWETRA.",
  };
}

function fireProductQuality(
  dataset: Dataset | undefined,
  product: FireProductOperational
): "green" | "yellow" | "red" | "grey" {
  if (dataset?.name === "RISICOLEBANON Local PPF Reconstruction") return "red";
  if (dataset?.name === "RISICOLEBANON") return "yellow";
  return product.latest_run?.quality_status || "grey";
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
  if (dataset.name === "RISICOLEBANON Local PPF Reconstruction") {
    return "RISICOLEBANON LOCAL";
  }
  if (dataset.name === "RISICO Lebanon Daily Persistent FLI") {
    return "RISICOLEBANON_AGGR (2024)";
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
  cumulativeRaster?: CumulativeRaster | null
) {
  if (!selection) return {};
  const base = parseStyle(selection.variable.style_default);
  const isPrecipitationDataset = isPrecipitationSelection(selection);

  if (isPrecipitationDataset) {
    const profile = precipitationPortrayalProfile(selection, cumulativeRaster);
    const baseSettings = precipSettings || {
      min: PRECIP_DEFAULT_MIN,
      max: PRECIP_DEFAULT_MAX,
      paletteKey: PRECIP_PALETTE_PRESETS[0].key,
      auto: true,
    };
    const settings = baseSettings.auto === false
      ? baseSettings
      : { ...baseSettings, min: profile.min, max: profile.max, auto: true };
    return {
      ...base,
      // DEWETRA-style product portrayal: the product owns its operational scale.
      nodata: -9999,
      rescale: [settings.min, settings.max],
      colormap: buildPrecipColorMap(settings, profile.breaks),
      legendMode: "precipitation-unified",
      precipSettings: settings,
      precipBreaks: profile.breaks,
      portrayalMode: settings.auto ? "automatic-product" : "manual-override",
      opacity: 0.84,
      resampling: "bilinear",
      brightnessMin: 0,
      brightnessMax: 1,
      contrast: 0,
      saturation: 0,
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
      resampling: "bilinear",
      contrast: 0,
      saturation: 0,
      brightnessMin: 0,
      brightnessMax: 1,
    };
  }

  if (selection.dataset.name === "ACMAD CDI") {
    return {
      ...base,
      // CDI is categorical and must not be interpolated between classes.
      resampling: "nearest",
      opacity: 0.82,
      rescale: [0, 5],
      colormap: "inferno",
      contrast: 0,
      saturation: 0,
      brightnessMin: 0,
      brightnessMax: 1,
    };
  }

  if (selection.dataset.name === "MODIS Snow") {
    return {
      ...base,
      nodata: -9999,
      rescale: [1, 100],
      colormap: "blues",
      opacity: 0.86,
      resampling: "nearest",
      contrast: 0,
      saturation: 0,
      brightnessMin: 0,
      brightnessMax: 1,
    };
  }

  if (selection.dataset.name === "VIIRS FAPAR") {
    return {
      ...base,
      nodata: -9999,
      rescale: [0.05, 0.9],
      colormap: "ylgn",
      opacity: 0.84,
      resampling: "bilinear",
      contrast: 0,
      saturation: 0,
      brightnessMin: 0,
      brightnessMax: 1,
    };
  }

  return {
    ...base,
    resampling: base?.resampling || "bilinear",
    contrast: base?.contrast ?? 0,
    saturation: base?.saturation ?? 0,
    brightnessMin: base?.brightnessMin ?? 0,
    brightnessMax: base?.brightnessMax ?? 1,
  };
}

function formatTime(value: string | null) {
  return formatInLebanonTime(value, "static");
}

function formatSignedLeadHours(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value)) return "-";
  return `${value > 0 ? "+" : ""}${value} h`;
}

function buildTileUrl(uri: string, style: any, cacheBust?: string) {
  const params = new URLSearchParams();
  params.set("url", uri);
  const normalizedResampling =
    style?.resampling === "linear" ? "bilinear" : style?.resampling;
  if (typeof style?.expression === "string" && style.expression.trim()) {
    params.set("expression", style.expression.trim());
  } else if (typeof style?.bidx === "number") {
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
type TitilerIntervalColorMap = Array<[[number, number], [number, number, number, number]]>;
type PrecipPalettePreset = {
  key: string;
  label: string;
  colors: string[];
};
type PrecipLegendSettings = {
  min: number;
  max: number;
  paletteKey: string;
  auto: boolean;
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

function precipitationPortrayalProfile(
  selection: RasterSelection,
  cumulativeRaster?: CumulativeRaster | null
) {
  if (cumulativeRaster) {
    const hours = cumulativeRaster.window_hours;
    const max = hours <= 3 ? 50 : hours <= 6 ? 80 : hours <= 12 ? 120 : hours <= 24 ? 200 : hours <= 48 ? 300 : 500;
    return {
      min: 0,
      max,
      breaks: [0, 0.2, 1, 2, 5, 10, 20, 50, max],
    };
  }

  const name = selection.dataset.name;
  if (name === "PERSIANN PDIRNow Hourly Precipitation" || name === "GSMaP Precipitation" || name === "SCaMPR Precipitation") {
    return { min: 0, max: 50, breaks: [0, 0.1, 0.5, 1, 2, 5, 10, 25, 50] };
  }
  if (name === "ERA5 Reanalysis Precipitation") {
    return { min: 0, max: 50, breaks: [0, 0.1, 0.5, 1, 2, 5, 10, 25, 50] };
  }
  if (name === "CHIRPS Daily Precipitation") {
    return { min: 0, max: 200, breaks: [0, 0.5, 1, 2, 5, 10, 25, 50, 200] };
  }
  return { min: 0, max: 200, breaks: [0, 0.1, 0.5, 1, 2, 5, 10, 50, 200] };
}

function interpolateRgba(
  start: [number, number, number, number],
  end: [number, number, number, number],
  amount: number
): [number, number, number, number] {
  const t = Math.max(0, Math.min(1, amount));
  return [
    Math.round(start[0] + (end[0] - start[0]) * t),
    Math.round(start[1] + (end[1] - start[1]) * t),
    Math.round(start[2] + (end[2] - start[2]) * t),
    Math.round(start[3] + (end[3] - start[3]) * t),
  ];
}

function buildPrecipColorMap(settings: PrecipLegendSettings, breaks?: number[]): TitilerIntervalColorMap {
  const palette = precipPaletteByKey(settings.paletteKey);
  const colors = palette.colors.map(hexToRgba);
  const colorMap: TitilerIntervalColorMap = [];
  const scaleBreaks = breaks?.length === colors.length
    ? breaks
    : PRECIP_LEGEND_STOP_PCTS.map((pct) => settings.min + (settings.max - settings.min) * pct);

  // Compact interval maps avoid oversized tile URLs while preserving smooth visual steps.
  const intervalCount = 64;
  for (let index = 0; index < intervalCount; index += 1) {
    const lower = (index * 256) / intervalCount;
    const upper = ((index + 1) * 256) / intervalCount;
    const normalizedValue = (lower + upper) / 2;
    const value = settings.min + ((settings.max - settings.min) * normalizedValue) / 255;
    if (index === 0 || value <= 0) {
      colorMap.push([[lower, upper], [0, 0, 0, 0]]);
      continue;
    }
    let segment = scaleBreaks.findIndex((breakValue) => value <= breakValue) - 1;
    if (segment < 0) segment = 0;
    if (segment >= scaleBreaks.length - 1) segment = scaleBreaks.length - 2;
    const start = scaleBreaks[segment];
    const end = scaleBreaks[segment + 1];
    const amount = end > start ? (value - start) / (end - start) : 0;
    const rgba = interpolateRgba(colors[segment], colors[Math.min(segment + 1, colors.length - 1)], amount);
    rgba[3] = Math.round(255 * Math.min(1, Math.max(0.22, value / Math.max(0.5, scaleBreaks[2] || 1))));
    colorMap.push([[lower, upper], rgba]);
  }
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

function isRisicoAggregateLegend(style: any) {
  return style?.legendMode === "risico-aggr-categorical";
}

function isRisicoClassifiedLegend(style: any) {
  return style?.legendMode === "risico-classified";
}

function rgbaCss(value: unknown) {
  if (!Array.isArray(value) || value.length < 4) return "transparent";
  const [red, green, blue, alpha] = value.map(Number);
  if (![red, green, blue, alpha].every(Number.isFinite)) return "transparent";
  return `rgba(${red}, ${green}, ${blue}, ${Math.max(0, Math.min(1, alpha / 255))})`;
}

type RisicoAggregateLegendEntry = {
  label: string;
  range: string;
  color: string;
};

function risicoAggregateLegendEntries(
  style: any,
  selection: RasterSelection
): RisicoAggregateLegendEntry[] {
  const labels: string[] = Array.isArray(style?.class_labels)
    ? style.class_labels.map(String)
    : [];
  const breaks = Array.isArray(style?.class_breaks) ? style.class_breaks : [];
  const colors = Array.isArray(style?.colormap) ? style.colormap : [];
  const units = displayVariableUnits(selection.dataset, selection.variable);
  const maximum = Number(style?.rescale?.[1] ?? 1000);

  return labels.map((label, index) => {
    const lower = Number(breaks[index]);
    const upper = Number(breaks[index + 1] ?? maximum);
    const color = rgbaCss(colors[index]?.[1]);
    const range =
      label === "NULL"
        ? "Provider NULL class"
        : `${lower} to ${upper} ${units}`;
    return { label, range, color };
  });
}

type RisicoClassifiedLegendEntry = {
  label: string;
  color: string;
};

function risicoClassifiedLegendEntries(
  style: any,
  selection: RasterSelection
): RisicoClassifiedLegendEntry[] {
  const breaks = Array.isArray(style?.class_breaks) ? style.class_breaks : [];
  const labels = Array.isArray(style?.class_labels) ? style.class_labels : [];
  const colors = Array.isArray(style?.colormap) ? style.colormap : [];
  const units = displayVariableUnits(selection.dataset, selection.variable);

  return breaks.map((value: number | string, index: number) => ({
    label: String(labels[index] ?? `${value} ${units}`),
    color: rgbaCss(colors[index]?.[1]),
  }));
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

function toIntervalLegendGradient(colorMap: TitilerIntervalColorMap | null | undefined) {
  if (!Array.isArray(colorMap) || colorMap.length === 0) return null;
  const entries = colorMap
    .filter((entry) =>
      Array.isArray(entry) &&
      Array.isArray(entry[0]) &&
      entry[0].length === 2 &&
      Array.isArray(entry[1]) &&
      entry[1].length === 4
    )
    .sort((a, b) => a[0][0] - b[0][0]);
  if (entries.length === 0) return null;

  const min = entries[0][0][0];
  const max = entries[entries.length - 1][0][1];
  if (!Number.isFinite(min) || !Number.isFinite(max) || max <= min) return null;
  const stops: string[] = [];
  entries.forEach(([[lower, upper], rgba]) => {
    const color = `rgba(${rgba[0]}, ${rgba[1]}, ${rgba[2]}, ${Math.max(0, Math.min(1, rgba[3] / 255)).toFixed(3)})`;
    stops.push(
      `${color} ${(((lower - min) / (max - min)) * 100).toFixed(4)}%`,
      `${color} ${(((upper - min) / (max - min)) * 100).toFixed(4)}%`
    );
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
    const palette = precipPaletteByKey(style?.precipSettings?.paletteKey || PRECIP_PALETTE_PRESETS[0].key);
    const paletteGradient = `linear-gradient(90deg, ${palette.colors.join(", ")})`;
    if (style?.colormap && typeof style.colormap === "object") {
      return (
        toExactLegendGradient(style.colormap as TitilerColorMap) ||
        paletteGradient
      );
    }
    return paletteGradient;
  }
  if (Array.isArray(style?.colormap)) {
    return toIntervalLegendGradient(style.colormap as TitilerIntervalColorMap) ||
      "linear-gradient(90deg, #00ffff, #00ff00, #ffff00, #ff9900, #ff0000, #ff00ff, #800080)";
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

function legendTicks(style: any): string[] {
  if (isUnifiedPrecipLegend(style)) {
        const settings = style?.precipSettings || {
          min: PRECIP_DEFAULT_MIN,
          max: PRECIP_DEFAULT_MAX,
          paletteKey: PRECIP_PALETTE_PRESETS[0].key,
          auto: true,
        };
        return [...precipLegendTicks(settings).map((value) => String(value)), String(PRECIP_CAP_MAX)];
    }
  if (Array.isArray(style?.class_breaks) && style.class_breaks.length > 1) {
    return style.class_breaks.map((value: number | string) => String(value));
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
    return "Precipitation (Product Scale, mm)";
  }
  return `${displayVariableName(selection.dataset, selection.variable)} (${displayVariableUnits(selection.dataset, selection.variable)})`;
}

function legendSubtitle(selection: RasterSelection | null, style: any, cumulativeRaster?: CumulativeRaster | null) {
  if (!selection) return "";
  if (isUnifiedPrecipLegend(style)) {
    const mode = style?.portrayalMode === "manual-override" ? "Manual palette override" : "Automatic source portrayal";
    const base = `${mode} - ${displayDatasetName(selection.dataset)}`;
    if (cumulativeRaster) {
      return `${base} - ${cumulativeRaster.label}`;
    }
    return base;
  }
  if (
    style?.legendMode === "risico-classified" ||
    style?.legendMode === "risico-aggr-categorical"
  ) {
    if (typeof style?.legend_subtitle === "string") {
      return style.legend_subtitle;
    }
    return "Shared RISICO classes - non-burnable land is 0; permanent water is transparent";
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

function legendInterpretation(style: any, selection: RasterSelection | null): string[] {
  if (!selection) return [];
  if (isUnifiedPrecipLegend(style)) {
      const max = Number(style?.precipSettings?.max ?? PRECIP_DEFAULT_MAX);
      return [
        `Transparent: 0 mm / NoData`,
        `Product-calibrated detail: 0 to ${max} mm`,
        `${max}+ uses the highest-intensity color`,
      ];
  }
  if (
    Array.isArray(style?.class_breaks) &&
    Array.isArray(style?.class_labels) &&
    style.class_breaks.length === style.class_labels.length
  ) {
    return style.class_labels.map((label: string, index: number) => {
      const next = style.class_breaks[index + 1];
      return next === undefined ? label : `${label} to ${next} ${displayVariableUnits(selection.dataset, selection.variable)}`;
    });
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
  const latestRunByValidTime = new Map<string, Asset>();
  assets.forEach((asset) => {
    const key = asset.time || asset.id;
    const current = latestRunByValidTime.get(key);
    const assetRun = asset.model_run_time ? new Date(asset.model_run_time).getTime() : -Infinity;
    const currentRun = current?.model_run_time ? new Date(current.model_run_time).getTime() : -Infinity;
    if (!current || assetRun > currentRun) {
      latestRunByValidTime.set(key, asset);
    }
  });
  const sorted = [...latestRunByValidTime.values()].sort((a, b) => {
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

type RasterClockParts = {
  year: string;
  month: string;
  day: string;
  hour: string;
  minute: string;
  second: string;
  dateKey: string;
  timeKey: string;
  secondsOfDay: number;
};

function rasterClockParts(
  value: string | null | undefined,
  zone: RasterClockZone
): RasterClockParts | null {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  const values: Record<string, string> = {};
  RASTER_CLOCK_FORMATTERS[zone].formatToParts(date).forEach((part) => {
    if (part.type !== "literal") values[part.type] = part.value;
  });
  const year = values.year;
  const month = values.month;
  const day = values.day;
  const hour = values.hour;
  const minute = values.minute;
  const second = values.second;
  if (!year || !month || !day || !hour || !minute || !second) return null;
  return {
    year,
    month,
    day,
    hour,
    minute,
    second,
    dateKey: `${year}-${month}-${day}`,
    timeKey: `${hour}:${minute}:${second}`,
    secondsOfDay: Number(hour) * 3600 + Number(minute) * 60 + Number(second),
  };
}

function formatRasterClock(
  value: string | null | undefined,
  zone: RasterClockZone,
  emptyValue = "-"
) {
  const parts = rasterClockParts(value, zone);
  if (!parts) return emptyValue;
  const suffix = zone === "utc" ? "UTC" : "Lebanon";
  return `${parts.day}/${parts.month}/${parts.year} ${parts.timeKey} ${suffix}`;
}

function calendarMonthKey(value: string) {
  return value.slice(0, 7);
}

function shiftCalendarMonth(monthKey: string, offset: number) {
  const [year, month] = monthKey.split("-").map(Number);
  const shifted = new Date(Date.UTC(year, month - 1 + offset, 1));
  return `${shifted.getUTCFullYear()}-${String(shifted.getUTCMonth() + 1).padStart(2, "0")}`;
}

function calendarMonthLabel(monthKey: string) {
  const [year, month] = monthKey.split("-").map(Number);
  return CALENDAR_MONTH_FORMATTER.format(new Date(Date.UTC(year, month - 1, 1)));
}

function calendarCells(monthKey: string) {
  const [year, month] = monthKey.split("-").map(Number);
  const firstDay = new Date(Date.UTC(year, month - 1, 1));
  const mondayOffset = (firstDay.getUTCDay() + 6) % 7;
  const start = new Date(Date.UTC(year, month - 1, 1 - mondayOffset));
  return Array.from({ length: 42 }, (_, index) => {
    const date = new Date(start.getTime() + index * 24 * 60 * 60 * 1000);
    const dateKey = [
      date.getUTCFullYear(),
      String(date.getUTCMonth() + 1).padStart(2, "0"),
      String(date.getUTCDate()).padStart(2, "0"),
    ].join("-");
    return {
      dateKey,
      day: date.getUTCDate(),
      inCurrentMonth: date.getUTCMonth() === month - 1,
    };
  });
}

function nearestAssetIndex(assets: Asset[], targetMs: number) {
  return assets.reduce((bestIndex, asset, index) => {
    const assetMs = asset.time ? new Date(asset.time).getTime() : NaN;
    if (!Number.isFinite(assetMs)) return bestIndex;
    if (bestIndex < 0) return index;
    const bestMs = assets[bestIndex]?.time
      ? new Date(assets[bestIndex].time as string).getTime()
      : NaN;
    return Math.abs(assetMs - targetMs) < Math.abs(bestMs - targetMs)
      ? index
      : bestIndex;
  }, -1);
}

function PreciseRasterCalendar({
  selection,
  onSelectIndex,
  onSelectRun,
}: {
  selection: RasterSelection;
  onSelectIndex: (index: number) => void;
  onSelectRun: (runTime: string | null) => void;
}) {
  const [zone, setZone] = useState<RasterClockZone>("lebanon");
  const [calendarOpen, setCalendarOpen] = useState(true);
  const selectedAsset = selection.assets[selection.selectedIndex] || null;
  const selectedParts = rasterClockParts(selectedAsset?.time, zone);
  const todayParts = rasterClockParts(new Date().toISOString(), zone);
  const fallbackMonth =
    selectedParts?.dateKey.slice(0, 7) ||
    todayParts?.dateKey.slice(0, 7) ||
    new Date().toISOString().slice(0, 7);
  const [visibleMonth, setVisibleMonth] = useState(fallbackMonth);

  const timedAssets = useMemo(
    () =>
      selection.assets.flatMap((asset, index) => {
        const parts = rasterClockParts(asset.time, zone);
        return parts ? [{ asset, index, parts }] : [];
      }),
    [selection.assets, zone]
  );

  const assetsByDay = useMemo(() => {
    const grouped = new Map<
      string,
      Array<{ asset: Asset; index: number; parts: RasterClockParts }>
    >();
    timedAssets.forEach((item) => {
      const current = grouped.get(item.parts.dateKey) || [];
      current.push(item);
      grouped.set(item.parts.dateKey, current);
    });
    grouped.forEach((items) =>
      items.sort((left, right) => left.parts.secondsOfDay - right.parts.secondsOfDay)
    );
    return grouped;
  }, [timedAssets]);

  const modelRuns = useMemo(
    () =>
      Array.from(
        new Set(
          selection.sourceAssets
            .map((asset) => asset.model_run_time)
            .filter((value): value is string => Boolean(value))
        )
      ).sort((left, right) => new Date(right).getTime() - new Date(left).getTime()),
    [selection.sourceAssets]
  );

  useEffect(() => {
    if (selectedParts) {
      setVisibleMonth(calendarMonthKey(selectedParts.dateKey));
    }
  }, [selectedAsset?.time, zone]);

  if (!timedAssets.length || !selectedParts || !selectedAsset) {
    return (
      <div className="precise-time-picker">
        <div className="precision-empty">This product has no timestamped frames.</div>
      </div>
    );
  }

  const selectedDayAssets = assetsByDay.get(selectedParts.dateKey) || [];
  const cells = calendarCells(visibleMonth);
  const firstAvailable = timedAssets[0];
  const lastAvailable = timedAssets[timedAssets.length - 1];
  const leadHours =
    selectedAsset.lead_time_hours ??
    (selectedAsset.model_run_time && selectedAsset.time
      ? Math.round(
          (new Date(selectedAsset.time).getTime() -
            new Date(selectedAsset.model_run_time).getTime()) /
            3600000
        )
      : null);

  const selectDay = (dateKey: string) => {
    const candidates = assetsByDay.get(dateKey);
    if (!candidates?.length) return;
    const targetSeconds = selectedParts.secondsOfDay;
    const closest = candidates.reduce((best, item) =>
      Math.abs(item.parts.secondsOfDay - targetSeconds) <
      Math.abs(best.parts.secondsOfDay - targetSeconds)
        ? item
        : best
    );
    onSelectIndex(closest.index);
  };

  const selectNearestNow = () => {
    const index = nearestAssetIndex(selection.assets, Date.now());
    if (index >= 0) onSelectIndex(index);
  };

  return (
    <div className="precise-time-picker">
      <div className="precision-heading">
        <div>
          <span className="precision-kicker">Temporal reference</span>
          <strong>Exact date and time</strong>
        </div>
        <div className="precision-zone-toggle" aria-label="Calendar timezone">
          <button
            type="button"
            className={zone === "lebanon" ? "active" : ""}
            onClick={() => setZone("lebanon")}
          >
            Lebanon
          </button>
          <button
            type="button"
            className={zone === "utc" ? "active" : ""}
            onClick={() => setZone("utc")}
          >
            UTC
          </button>
        </div>
      </div>

      {modelRuns.length > 0 && (
        <label className="precision-field">
          <span>Model run</span>
          <select
            value={selection.selectedRunTime || ""}
            onChange={(event) => onSelectRun(event.target.value || null)}
          >
            <option value="">Latest available for each valid time</option>
            {modelRuns.map((runTime) => (
              <option key={runTime} value={runTime}>
                {formatRasterClock(runTime, zone)}
              </option>
            ))}
          </select>
        </label>
      )}

      <div className="precision-date-time-row">
        <button
          type="button"
          className="precision-date-button"
          onClick={() => setCalendarOpen((current) => !current)}
          aria-expanded={calendarOpen}
        >
          <span>Date</span>
          <strong>{selectedParts.day}/{selectedParts.month}/{selectedParts.year}</strong>
          <small>{calendarOpen ? "Close calendar" : "Open calendar"}</small>
        </button>
        <label className="precision-field precision-time-field">
          <span>Available time</span>
          <select
            value={String(selection.selectedIndex)}
            onChange={(event) => onSelectIndex(Number(event.target.value))}
          >
            {selectedDayAssets.map((item) => (
              <option key={item.asset.id} value={item.index}>
                {item.parts.timeKey}
              </option>
            ))}
          </select>
        </label>
      </div>

      {calendarOpen && (
        <div className="precision-calendar">
          <div className="precision-calendar-toolbar">
            <button
              type="button"
              aria-label="Previous month"
              onClick={() => setVisibleMonth((current) => shiftCalendarMonth(current, -1))}
            >
              {"<"}
            </button>
            <strong>{calendarMonthLabel(visibleMonth)}</strong>
            <button
              type="button"
              aria-label="Next month"
              onClick={() => setVisibleMonth((current) => shiftCalendarMonth(current, 1))}
            >
              {">"}
            </button>
          </div>
          <div className="precision-calendar-weekdays" aria-hidden="true">
            {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((day) => (
              <span key={day}>{day}</span>
            ))}
          </div>
          <div className="precision-calendar-grid">
            {cells.map((cell) => {
              const frames = assetsByDay.get(cell.dateKey)?.length || 0;
              const isSelected = cell.dateKey === selectedParts.dateKey;
              const isToday = cell.dateKey === todayParts?.dateKey;
              return (
                <button
                  key={cell.dateKey}
                  type="button"
                  className={[
                    !cell.inCurrentMonth ? "outside" : "",
                    frames ? "available" : "",
                    isSelected ? "selected" : "",
                    isToday ? "today" : "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  disabled={!frames}
                  onClick={() => selectDay(cell.dateKey)}
                  title={
                    frames
                      ? `${frames} available frame${frames === 1 ? "" : "s"}`
                      : "No published data"
                  }
                >
                  <span>{cell.day}</span>
                  {frames > 0 && <small>{frames}</small>}
                </button>
              );
            })}
          </div>
        </div>
      )}

      <div className="precision-actions">
        <button type="button" onClick={selectNearestNow}>Nearest now</button>
        <button type="button" onClick={() => onSelectIndex(lastAvailable.index)}>Latest</button>
        <span>
          {formatRasterClock(firstAvailable.asset.time, zone)} to{" "}
          {formatRasterClock(lastAvailable.asset.time, zone)}
        </span>
      </div>

      <div className="precision-comparison">
        <div>
          <span>Valid time · Lebanon</span>
          <strong>{formatRasterClock(selectedAsset.time, "lebanon")}</strong>
        </div>
        <div>
          <span>Valid time · UTC</span>
          <strong>{formatRasterClock(selectedAsset.time, "utc")}</strong>
        </div>
        <div>
          <span>Model run · UTC</span>
          <strong>{formatRasterClock(selectedAsset.model_run_time, "utc")}</strong>
        </div>
        <div>
          <span>Forecast lead</span>
          <strong>{formatSignedLeadHours(leadHours)}</strong>
        </div>
      </div>
      <div className="precision-parity-note">
        Match DEWETRA using both the model run and valid time in UTC.
      </div>
    </div>
  );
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
    {
      key: "risico-cima-ippf",
      label: "RISICO LIBANO",
      match: "RISICO LIBANO",
    },
    {
      key: "risico-libano-aggr",
      label: "RISICO LIBANO AGGR",
      match: "RISICO LIBANO AGGR",
    },
    {
      key: "risico-lebanon",
      label: "RISICOLEBANON",
      match: "RISICOLEBANON",
    },
    {
      key: "risico-lebanon-local-ppf",
      label: "RISICOLEBANON LOCAL PPF",
      match: "RISICOLEBANON Local PPF Reconstruction",
    },
    {
      key: "risico-lebanon-aggr-2024",
      label: "RISICOLEBANON_AGGR",
      match: "RISICOLEBANON_AGGR",
    },
  ];

const RISICO_FIRE_SUITE_DATASETS = new Set([
  "RISICO LIBANO",
  "RISICO LIBANO AGGR",
  "RISICOLEBANON",
  "RISICOLEBANON Local PPF Reconstruction",
  "RISICOLEBANON_AGGR",
]);

const RISICO_FIRE_SUITE_ORDER = [
  "RISICO LIBANO",
  "RISICO LIBANO AGGR",
  "RISICOLEBANON",
  "RISICOLEBANON Local PPF Reconstruction",
  "RISICOLEBANON_AGGR",
];

const hazardNavigationItems: Array<{
  key: HazardNavigationKey;
  label: string;
  shortLabel: string;
  description: string;
}> = [
  { key: "all", label: "All sources", shortLabel: "All", description: "Every connected operational data source" },
  { key: "rainfall", label: "Rainfall", shortLabel: "Rain", description: "Observed and reanalysis rainfall products" },
  { key: "precipitation", label: "Precipitation", shortLabel: "Forecast", description: "Deterministic and ensemble precipitation forecasts" },
  { key: "flood", label: "Floods", shortLabel: "Flood", description: "River forecasts, gauges and flood status" },
  { key: "soil-moisture", label: "Soil moisture", shortLabel: "Soil", description: "Surface and root-zone wetness monitoring" },
  { key: "fire", label: "Fire", shortLabel: "Fire", description: "Active fire and fire-weather products" },
  { key: "heat", label: "Heat", shortLabel: "Heat", description: "Temperature extremes and heat-stress products" },
  { key: "snow", label: "Snow", shortLabel: "Snow", description: "Snow cover and snow-water monitoring" },
  { key: "vegetation", label: "Vegetation", shortLabel: "Veg", description: "Vegetation condition and FAPAR products" },
  { key: "drought", label: "Drought", shortLabel: "Drought", description: "Continental and local drought indicators" },
];

function datasetHazardNavigationKey(
  dataset: Dataset | undefined,
  variable: Variable | undefined
): HazardNavigationKey | null {
  if (!dataset || !variable) return null;
  const signature = `${dataset.name} ${variable.variable_key} ${variable.display_name}`.toLowerCase();
  if (dataset.data_type === "vector" || signature.includes("flood")) return "flood";
  if (
    signature.includes("risico") ||
    signature.includes("fireline") ||
    signature.includes("fire danger") ||
    signature.includes("rate of spread") ||
    signature.includes("fuel moisture")
  ) return "fire";
  if (signature.includes("soil") || signature.includes("smap")) return "soil-moisture";
  if (signature.includes("snow") || signature.includes("modis")) return "snow";
  if (signature.includes("fapar") || signature.includes("vegetation") || signature.includes("viirs")) return "vegetation";
  if (signature.includes("drought") || signature.includes("acmad") || signature.includes("cdi")) return "drought";
  if (signature.includes("precip") || signature.includes("rain")) {
    return dataset.category === "forecast" ? "precipitation" : "rainfall";
  }
  return null;
}

function supportsNonBurnableDisplayMode(selection: RasterSelection | null) {
  if (!selection) return false;
  return (
    ["RISICOLEBANON", "RISICOLEBANON Local PPF Reconstruction"].includes(
      selection.dataset.name
    ) && ["I", "IPPF"].includes(selection.variable.variable_key)
  );
}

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
  const [fireProducts, setFireProducts] = useState<FireProductOperational[]>([]);
  const [architectureBlueprint, setArchitectureBlueprint] = useState<ArchitectureBlueprint | null>(null);
  const [wildfireStaticLayers, setWildfireStaticLayers] = useState<WildfireStaticLayer[]>([]);
  const [activeWildfireLayerKey, setActiveWildfireLayerKey] = useState<string | null>(null);
  const [activeRaster, setActiveRaster] = useState<RasterSelection | null>(null);
  const [activeVectors, setActiveVectors] = useState<VectorLayer[]>([]);
  const [opacity, setOpacity] = useState(0.8);
  const [firelineDisplayMode, setFirelineDisplayMode] = useState<
    "fuel-only" | "cima-classes"
  >("fuel-only");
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
  const sidebarOpen = false;
  const [panelOpen, setPanelOpen] = useState(true);
  const [legendOpen, setLegendOpen] = useState(true);
  const [sourceCatalogueView, setSourceCatalogueView] = useState("all");
  const [hazardMenuOpen, setHazardMenuOpen] = useState(false);
  const [activeHazardNavigation, setActiveHazardNavigation] = useState<HazardNavigationKey>("all");
  const [sourceSearch, setSourceSearch] = useState("");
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
    auto: true,
  });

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

  const loadWildfireStaticLayers = () => {
    apiFetch(`${API_BASE}/risico/static/wildfire-layers`)
      .then(async (response) => {
        if (!response.ok) {
          throw new Error(`Wildfire static layers request failed (${response.status})`);
        }
        return response.json();
      })
      .then((data) => {
        setWildfireStaticLayers(Array.isArray(data?.layers) ? data.layers : []);
      })
      .catch(() => setWildfireStaticLayers([]));
  };

  const loadFireProducts = () => {
    apiFetch(`${API_BASE}/risico/fire-products`)
      .then(async (response) => {
        if (!response.ok) {
          throw new Error(`Fire products request failed (${response.status})`);
        }
        return response.json();
      })
      .then((data) => {
        setFireProducts(Array.isArray(data?.products) ? data.products : []);
      })
      .catch(() => setFireProducts([]));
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
    loadWildfireStaticLayers();
    loadFireProducts();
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
        trackResize: true,
      });

      mapRef.current = map;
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
        // The operations panels mount after the map. Resize again once that
        // layout has painted so the WebGL canvas cannot retain a zero-size
        // startup viewport.
        requestAnimationFrame(() => {
          map.resize();
          requestAnimationFrame(() => map.resize());
        });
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

  const activeRasterProduct = activeRaster
    ? productRegistryByDatasetName[activeRaster.dataset.name]
    : undefined;
  const fireProductsByDatasetName = useMemo(
    () =>
      fireProducts.reduce<Record<string, FireProductOperational>>((acc, product) => {
        acc[product.dataset_name] = product;
        return acc;
      }, {}),
    [fireProducts]
  );
  const activeFireProduct = activeRaster
    ? fireProductsByDatasetName[activeRaster.dataset.name]
    : undefined;
  const activeAggregateSelection = useMemo(() => {
    if (activeRaster?.dataset.name !== "RISICOLEBANON_AGGR") return null;
    const variables = activeRaster.dataset.variables || [];
    const current = aggregateVariableMetadata(activeRaster.variable);
    const available = variables.map((variable) => ({
      variable,
      ...aggregateVariableMetadata(variable),
    }));
    return {
      current,
      available,
      statistics: RISICO_AGGR_STATISTICS.filter((statistic) =>
        available.some((item) => item.sourceVariable === statistic.code)
      ),
      resolutions: RISICO_AGGR_RESOLUTIONS.filter((resolution) =>
        available.some((item) => item.spatialResolution === resolution)
      ),
    };
  }, [activeRaster]);
  const activeRisicoLebanonVariables = useMemo(() => {
    if (activeRaster?.dataset.name !== "RISICOLEBANON") return null;
    const available = new Map(
      (activeRaster.dataset.variables || []).map((variable) => [
        variable.variable_key,
        variable,
      ])
    );
    return { available };
  }, [activeRaster]);

  const featuredDatasetButtons = useMemo(() => {
    const datasetList = Array.isArray(datasets) ? datasets : [];
    return featuredSources.map((source) => {
      const dataset = datasetList.find((item) => item.name === source.match);
      const product = productRegistryByDatasetName[source.match];
      const variable = preferredDatasetVariable(dataset);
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

  const hazardCatalogueDatasetButtons = useMemo(() => {
    const featuredMatches = new Set(featuredSources.map((source) => source.match));
    const dynamicButtons = (Array.isArray(datasets) ? datasets : []).flatMap((dataset) => {
      if (featuredMatches.has(dataset.name)) return [];
      const variable = preferredDatasetVariable(dataset);
      if (!variable) return [];
      if (
        datasetHazardNavigationKey(dataset, variable) === "fire" &&
        !RISICO_FIRE_SUITE_DATASETS.has(dataset.name)
      ) {
        return [];
      }
      const product = productRegistryByDatasetName[dataset.name];
      const isActive = dataset.data_type === "vector"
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
          );
      return [{
        source: {
          key: `dataset-${dataset.id}`,
          label: product?.catalog_name || dataset.name,
          match: dataset.name,
        },
        dataset,
        product,
        variable,
        isActive,
      }];
    });

    return [
      ...featuredDatasetButtons.filter(({ dataset, variable }) => dataset && variable),
      ...dynamicButtons,
    ];
  }, [
    datasets,
    activeVectors,
    activeRaster,
    featuredDatasetButtons,
    productRegistryByDatasetName,
  ]);

  const hazardNavigationSources = useMemo(() => {
    const sources = hazardCatalogueDatasetButtons.filter(({ dataset, variable }) => {
      if (!dataset || !variable) return false;
      return activeHazardNavigation === "all" || datasetHazardNavigationKey(dataset, variable) === activeHazardNavigation;
    });
    if (activeHazardNavigation !== "fire") return sources;
    return [...sources].sort((left, right) => {
      const rank = (name: string | undefined) =>
        name ? RISICO_FIRE_SUITE_ORDER.indexOf(name) : -1;
      return rank(left.dataset?.name) - rank(right.dataset?.name);
    });
  }, [hazardCatalogueDatasetButtons, activeHazardNavigation]);

  const hazardNavigationCounts = useMemo(() => {
    const counts = hazardCatalogueDatasetButtons.reduce<Record<HazardNavigationKey, number>>(
      (counts, item) => {
        const key = datasetHazardNavigationKey(item.dataset, item.variable);
        if (item.dataset && item.variable) {
          counts.all += 1;
        }
        if (key && item.dataset && item.variable) {
          counts[key] += 1;
        }
        return counts;
      },
      {
        all: 0,
        rainfall: 0,
        precipitation: 0,
        flood: 0,
        "soil-moisture": 0,
        fire: 0,
        heat: 0,
        snow: 0,
        vegetation: 0,
        drought: 0,
      }
    );
    return counts;
  }, [hazardCatalogueDatasetButtons]);

  const showWildfireStaticSources = false;
  const hazardNavigationSourceCount =
    hazardNavigationSources.length + (
      showWildfireStaticSources
        ? wildfireStaticLayers.length
        : 0
    );
  const activeWildfireLayer =
    wildfireStaticLayers.find((layer) => layer.key === activeWildfireLayerKey) || null;

  const sourceMatchesCatalogueView = (dataset: Dataset | undefined) => {
    if (sourceCatalogueView === "all") return true;
    if (!dataset) return sourceCatalogueView === "all";
    if (sourceCatalogueView === "hazards") {
      return dataset.data_type === "vector" || dataset.name.toLowerCase().includes("flood");
    }
    return dataset.category === sourceCatalogueView;
  };

  const sourceMatchesSearch = (dataset: Dataset | undefined, label = "") => {
    const query = sourceSearch.trim().toLowerCase();
    if (!query) return true;
    return `${label} ${dataset?.name || ""} ${dataset?.provider || ""}`.toLowerCase().includes(query);
  };

  const visibleFeaturedDatasetButtons = featuredDatasetButtons.filter(({ source, dataset }) =>
    sourceMatchesCatalogueView(dataset) && sourceMatchesSearch(dataset, source.label)
  );

  const visibleDatasetsByCategory = Object.entries(datasetsByCategory).reduce<Record<string, Dataset[]>>(
    (acc, [category, items]) => {
      const visibleItems = items.filter(
        (dataset) => {
          const variable = preferredDatasetVariable(dataset);
          const isHiddenFireComponent =
            variable &&
            datasetHazardNavigationKey(dataset, variable) === "fire" &&
            !RISICO_FIRE_SUITE_DATASETS.has(dataset.name);
          return (
            !isHiddenFireComponent &&
            sourceMatchesCatalogueView(dataset) &&
            sourceMatchesSearch(dataset, displayDatasetName(dataset))
          );
        }
      );
      if (visibleItems.length > 0) acc[category] = visibleItems;
      return acc;
    },
    {}
  );

  const productSummary = useMemo(() => {
    const raw = productRegistry.filter((item) => item.pipeline_type === "raw").length;
    const derived = productRegistry.filter((item) => item.pipeline_type === "derived").length;
    return { raw, derived };
  }, [productRegistry]);

  const v1SourceProducts = useMemo(
    () => productRegistry.filter((item) => item.pipeline_type === "raw" && item.v1),
    [productRegistry]
  );

  const floodLayerActive = useMemo(
    () =>
      activeVectors.some((item) => {
        const style = parseStyle(item.variable.style_default);
        return style?.theme === "flood_status";
      }),
    [activeVectors]
  );

  const rasterStyle = useMemo(() => {
    const style = effectiveRasterStyle(
      activeRaster,
      precipLegendSettings,
      cumulativeRaster
    );
    if (
      supportsNonBurnableDisplayMode(activeRaster) &&
      firelineDisplayMode === "fuel-only"
    ) {
      // Preserve intrinsic NoData while masking only the explicit 0 kW/m
      // non-burnable class in TiTiler's expression result.
      return { ...style, expression: "b1/(b1!=0)" };
    }
    return style;
  }, [activeRaster, precipLegendSettings, cumulativeRaster, firelineDisplayMode]);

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
      ? rasterStyle.colormap
      : null;
  if (inlineColorMap) {
    setExactLegendGradient(
      Array.isArray(inlineColorMap)
        ? toIntervalLegendGradient(inlineColorMap as TitilerIntervalColorMap)
        : toExactLegendGradient(inlineColorMap as TitilerColorMap)
    );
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
    const style = effectiveRasterStyle(activeRaster, precipLegendSettings, cumulativeRaster);
    if (typeof style.opacity === "number") {
      setOpacity(style.opacity);
    } else {
      setOpacity(0.8);
    }
  }, [activeRaster, precipLegendSettings, cumulativeRaster]);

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
  const renderedRasterRevision =
    cumulativeRaster?.uri || currentActiveAsset?.checksum || currentActiveAsset?.id || null;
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
    const usesLinearInterpolation =
      rasterStyle?.resampling === "bilinear" || rasterStyle?.resampling === "cubic";

    if (!activeRaster) {
      if (map.getLayer(layerId)) {
        map.removeLayer(layerId);
      }
      if (map.getSource(sourceId)) {
        map.removeSource(sourceId);
      }
      return;
    }

    if (!renderedRasterUri) return;

    // Render the ingested CIMA coverage through TiTiler. The stored COG keeps
    // the provider's numeric values, while avoiding a runtime dependency on
    // the provider WMS (which may be unavailable after ingestion).
    const tileUrl = buildTileUrl(
      renderedRasterUri,
      rasterStyle,
      renderedRasterRevision || String(Date.now())
    );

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

    const contextLayerId = map.getStyle().layers?.find(
      (layer: { id: string; type?: string }) =>
        layer.type === "line" || layer.type === "symbol"
    )?.id;
    map.addLayer({
      id: layerId,
      type: "raster",
      source: sourceId,
      minzoom: 0,
      paint: {
        "raster-opacity": opacity,
        "raster-resampling": usesLinearInterpolation ? "linear" : "nearest",
        "raster-contrast": rasterStyle?.contrast ?? 0,
        "raster-saturation": rasterStyle?.saturation ?? 0,
        "raster-brightness-min": rasterStyle?.brightnessMin ?? 0,
        "raster-brightness-max": rasterStyle?.brightnessMax ?? 1,
      },
    }, contextLayerId);
  }, [
    activeRaster,
    renderedRasterUri,
    renderedRasterRevision,
    rasterStyle,
    opacity,
    mapReady,
    styleVersion,
  ]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    wildfireStaticLayers.forEach((layer) => {
      const layerId = `wildfire-static-${layer.key}`;
      const sourceId = `wildfire-static-${layer.key}`;
      if (map.getLayer(layerId)) map.removeLayer(layerId);
      if (map.getSource(sourceId)) map.removeSource(sourceId);
    });

    if (!activeWildfireLayer) return;

    const sourceId = `wildfire-static-${activeWildfireLayer.key}`;
    const layerId = `wildfire-static-${activeWildfireLayer.key}`;
    map.addSource(sourceId, {
      type: "raster",
      tiles: [activeWildfireLayer.tile_url],
      tileSize: 256,
      minzoom: activeWildfireLayer.min_zoom,
      maxzoom: activeWildfireLayer.max_zoom,
      attribution: activeWildfireLayer.provider,
    });
    map.addLayer({
      id: layerId,
      type: "raster",
      source: sourceId,
      paint: {
        "raster-opacity": 0.82,
        "raster-resampling": "nearest",
        "raster-contrast": 0.04,
        "raster-saturation": 0.08,
      },
    });

    const [west, south, east, north] = activeWildfireLayer.extent;
    map.fitBounds(
      [
        [west, south],
        [east, north],
      ],
      {
        padding: 72,
        maxZoom: activeWildfireLayer.min_zoom,
        duration: 900,
        bearing: 0,
        pitch: 0,
      }
    );
  }, [activeWildfireLayer, wildfireStaticLayers, mapReady, styleVersion]);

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

  const activateRasterVariable = async (
    dataset: Dataset,
    variable: Variable,
    preferredTime?: string | null
  ) => {
    const response = await apiFetch(
      `${API_BASE}/datasets/${dataset.id}/assets?variable_key=${encodeURIComponent(
        variable.variable_key
      )}`
    );
    const assets = (await response.json()) as Asset[];
    const constrained = constrainRasterAssets(assets);
    let selectedIndex = constrained.selectedIndex;
    if (preferredTime) {
      const nearest = nearestAssetIndex(
        constrained.assets,
        new Date(preferredTime).getTime()
      );
      if (nearest >= 0) selectedIndex = nearest;
    }
    setActiveRaster({
      dataset,
      variable,
      sourceAssets: assets,
      assets: constrained.assets,
      selectedIndex,
      selectedRunTime: null,
    });
  };

  const toggleRaster = async (dataset: Dataset, variable: Variable) => {
    if (
      activeRaster &&
      activeRaster.dataset.id === dataset.id &&
      activeRaster.variable.variable_key === variable.variable_key
    ) {
      setActiveRaster(null);
      return;
    }
    await activateRasterVariable(dataset, variable);
  };

  const selectAggregateDimension = async (
    dimension: "statistic" | "resolution",
    value: string
  ) => {
    if (!activeRaster || !activeAggregateSelection) return;
    const current = activeAggregateSelection.current;
    const exact = activeAggregateSelection.available.find((item) =>
      dimension === "statistic"
        ? item.sourceVariable === value &&
          item.spatialResolution === current.spatialResolution
        : item.spatialResolution === value &&
          item.sourceVariable === current.sourceVariable
    );
    const fallback = activeAggregateSelection.available.find((item) =>
      dimension === "statistic"
        ? item.sourceVariable === value
        : item.spatialResolution === value
    );
    const target = exact || fallback;
    if (!target || target.variable.variable_key === activeRaster.variable.variable_key) {
      return;
    }
    const preferredTime = activeRaster.assets[activeRaster.selectedIndex]?.time;
    await activateRasterVariable(
      activeRaster.dataset,
      target.variable,
      preferredTime
    );
  };

  const selectRisicoLebanonVariable = async (variableKey: string) => {
    if (!activeRaster || !activeRisicoLebanonVariables) return;
    const variable = activeRisicoLebanonVariables.available.get(variableKey);
    if (!variable || variable.variable_key === activeRaster.variable.variable_key) return;
    const preferredTime = activeRaster.assets[activeRaster.selectedIndex]?.time;
    await activateRasterVariable(activeRaster.dataset, variable, preferredTime);
  };

  const selectActiveRasterIndex = (index: number) => {
    setIsPlaying(false);
    setActiveRaster((previous) => {
      if (!previous || index < 0 || index >= previous.assets.length) return previous;
      return { ...previous, selectedIndex: index };
    });
  };

  const selectActiveRasterRun = (runTime: string | null) => {
    setIsPlaying(false);
    setActiveRaster((previous) => {
      if (!previous) return previous;
      const currentTime = previous.assets[previous.selectedIndex]?.time;
      const runAssets = runTime
        ? previous.sourceAssets.filter(
            (asset) => asset.model_run_time === runTime
          )
        : previous.sourceAssets;
      const constrained = constrainRasterAssets(runAssets);
      let selectedIndex = constrained.selectedIndex;
      if (currentTime) {
        const currentTimeMs = new Date(currentTime).getTime();
        const nearest = nearestAssetIndex(constrained.assets, currentTimeMs);
        if (nearest >= 0) selectedIndex = nearest;
      }
      return {
        ...previous,
        assets: constrained.assets,
        selectedIndex,
        selectedRunTime: runTime,
      };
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
  const hasLegendContent = Boolean(activeRaster || floodLayerActive || activeWildfireLayer);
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
  const resolvedPrecipSettings = (rasterStyle?.precipSettings || precipLegendSettings) as PrecipLegendSettings;
  const activePrecipPalette = precipPaletteByKey(resolvedPrecipSettings.paletteKey);
  const precipTickLabels = precipLegendTicks(resolvedPrecipSettings);
  const navigationDataset = activeRaster?.dataset;
  const navigationAsset = activeRaster?.assets[activeRaster.selectedIndex];
  const navigationProductLabel = navigationDataset
    ? displayDatasetName(navigationDataset)
    : activeVectors.length > 0
      ? "Vector monitoring"
      : "Operational overview";
  const navigationTimeLabel = navigationAsset?.time
    ? formatInLebanonTime(navigationAsset.time, "Live workspace")
    : "Live workspace";

  return (
    <div
      className={`page ${initialUiReady ? "ready" : "booting"}${sidebarOpen ? " sidebar-open" : ""}${panelOpen ? " panel-open" : ""}`}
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
              <span className="header-icon" aria-hidden="true">C+</span>
              <div className="header-title-group">
                <h1>Climate + Flood</h1>
                <span>Operational Intelligence</span>
              </div>
            </div>
            <nav className="command-nav" aria-label="Primary workspace navigation">
              <button
                type="button"
                className={hazardMenuOpen ? "command-nav-item active product-command" : "command-nav-item product-command"}
                aria-expanded={hazardMenuOpen}
                aria-controls="hazard-navigation-menu"
                onClick={() => setHazardMenuOpen((prev) => !prev)}
              >
                <span className="toolbar-glyph" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M4 4h6v6H4V4Zm10 0h6v6h-6V4ZM4 14h6v6H4v-6Zm10 0h6v6h-6v-6Z" /></svg>
                </span>
                <span className="command-nav-label">Products</span>
                <span className="nav-chevron" aria-hidden="true">{hazardMenuOpen ? "-" : "+"}</span>
              </button>
              <button
                type="button"
                className={panelOpen ? "command-nav-item active" : "command-nav-item"}
                onClick={() => setPanelOpen((prev) => !prev)}
              >
                <span className="toolbar-glyph" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M4 19V9m6 10V5m6 14v-7m4 7H2" /></svg>
                </span>
                <span className="command-nav-label">Analysis</span>
              </button>
            </nav>
            <div className="navigation-context" title={`${navigationProductLabel} - ${navigationTimeLabel}`}>
              <span className="navigation-context-kicker">Active workspace</span>
              <strong>{navigationProductLabel}</strong>
              <span className="navigation-context-time">{navigationTimeLabel}</span>
            </div>
            <nav className="map-command-nav" aria-label="Map display controls">
              <button
                type="button"
                className="map-command-item"
                title="Return to globe view"
                onClick={() => {
                  const map = mapRef.current;
                  if (!map) return;
                  try {
                    map.setProjection({ type: "globe" });
                  } catch {
                    // Older MapLibre builds keep their current projection.
                  }
                  map.easeTo({
                    center: [20, 20],
                    zoom: 1.7,
                    pitch: 0,
                    bearing: 0,
                    duration: 900,
                  });
                }}
              >
                <span className="toolbar-glyph" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0 0c2.2-2.4 3.3-5.4 3.3-9S14.2 5.4 12 3m0 18c-2.2-2.4-3.3-5.4-3.3-9S9.8 5.4 12 3M3.5 9h17m-17 6h17" /></svg>
                </span>
                <span>Globe</span>
              </button>
              <button
                type="button"
                className={hybridLayerEnabled ? "map-command-item active" : "map-command-item"}
                title={hybridLayerEnabled ? "Disable satellite overlay" : "Enable satellite overlay"}
                onClick={() => setHybridLayerEnabled((prev) => !prev)}
              >
                <span className="toolbar-glyph" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M4 16.5 9 11l4 4 2-2 5 5M4 5h16v14H4V5Zm11 4h.01" /></svg>
                </span>
                <span>Satellite</span>
              </button>
              <button
                type="button"
                className={baseMap !== "carto" ? "map-command-item active" : "map-command-item"}
                title={`Basemap: ${BASEMAP_LABELS[baseMap]} - click to cycle`}
                onClick={() => setBaseMap((prev) => prev === "carto" ? "google-maps" : prev === "google-maps" ? "google-satellite" : "carto")}
              >
                <span className="toolbar-glyph" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm-8.5-7h17M12 3c2 2.3 3 5.3 3 9s-1 6.7-3 9c-2-2.3-3-5.3-3-9s1-6.7 3-9Z" /></svg>
                </span>
                <span>{BASEMAP_LABELS[baseMap]}</span>
              </button>
              {hasLegendContent && (
                <button
                  type="button"
                  className={legendOpen ? "map-command-item active" : "map-command-item"}
                  title={legendOpen ? "Hide legend" : "Open legend"}
                  onClick={() => setLegendOpen((prev) => !prev)}
                >
                  <span className="toolbar-glyph legend-glyph" aria-hidden="true"><i /><i /><i /></span>
                  <span>Legend</span>
                </button>
              )}
            </nav>
            <div className="header-status">
              <span className="system-status" title={`API: ${apiStatus}`}>
                <span className={`status-dot ${apiStatus}`} />
                API <strong>{apiStatus}</strong>
              </span>
              <span className="system-status" title={`Live updates: ${wsStatus}`}>
                <span className={`status-dot ${wsStatus}`} />
                Live <strong>{wsStatus}</strong>
              </span>
            </div>
          </header>

          {hazardMenuOpen && (
            <>
              <button
                type="button"
                className="hazard-menu-scrim"
                aria-label="Close product navigation"
                onClick={() => setHazardMenuOpen(false)}
              />
              <section id="hazard-navigation-menu" className="hazard-navigation-menu" aria-label="Hazard product catalogue">
                <div className="hazard-navigation-heading">
                  <div>
                    <span>Operational data catalogue</span>
                    <strong>Select a hazard, then choose a source</strong>
                  </div>
                  <button type="button" onClick={() => setHazardMenuOpen(false)} aria-label="Close product catalogue">Close</button>
                </div>
                <div className="hazard-navigation-layout">
                  <nav className="hazard-navigation-sections" aria-label="Hazard sections">
                    {hazardNavigationItems.map((item) => (
                      <button
                        type="button"
                        key={item.key}
                        className={activeHazardNavigation === item.key ? "active" : ""}
                        onClick={() => setActiveHazardNavigation(item.key)}
                      >
                        <span className={`hazard-section-mark hazard-section-${item.key}`} aria-hidden="true" />
                        <span className="hazard-section-copy">
                          <strong>{item.label}</strong>
                          <small>{item.description}</small>
                        </span>
                        <span className="hazard-section-count">{hazardNavigationCounts[item.key]}</span>
                      </button>
                    ))}
                  </nav>
                  <div className="hazard-navigation-sources">
                    <div className="hazard-source-heading">
                      <div>
                        <span>{hazardNavigationItems.find((item) => item.key === activeHazardNavigation)?.label}</span>
                        <strong>{hazardNavigationSourceCount} connected source{hazardNavigationSourceCount === 1 ? "" : "s"}</strong>
                      </div>
                      <span className="hazard-source-instruction">Select to render on map</span>
                    </div>
                    {hazardNavigationSourceCount > 0 ? (
                      <div className="hazard-source-grid">
                        {hazardNavigationSources.map(({ source, dataset, product, variable, isActive }) => {
                          const authority = risicoAuthority(dataset, product);
                          const operational = dataset
                            ? fireProductsByDatasetName[dataset.name]
                            : undefined;
                          return (
                            <button
                              type="button"
                              key={source.key}
                              className={isActive ? "hazard-source-card active" : "hazard-source-card"}
                              disabled={!dataset || !variable}
                              onClick={() => {
                                if (!dataset || !variable) return;
                                if (dataset.data_type === "vector") {
                                  void toggleVector(dataset, variable);
                                } else {
                                  void toggleRaster(dataset, variable);
                                }
                                setHazardMenuOpen(false);
                              }}
                            >
                              <span className={`hazard-source-status hazard-source-status-${dataset?.category || "pending"}`} aria-hidden="true" />
                              <span className="hazard-source-card-copy">
                                <strong>{source.label}</strong>
                                {authority && (
                                  <span className={`source-authority source-authority-${authority.kind}`}>
                                    {authority.label}
                                  </span>
                                )}
                                <small>{dataset?.provider || product?.provider || "Source pending"}</small>
                                <span>{datasetLatestLabel(dataset)}</span>
                                {operational?.latest_run && (
                                  <span>
                                    Pipeline: {operational.latest_run.status} · Quality:{" "}
                                    {operational.latest_run.quality_status.toUpperCase()}
                                  </span>
                                )}
                                {operational?.latest_run?.error_message && (
                                  <span title={operational.latest_run.error_message}>
                                    {operational.latest_run.error_category || "Pipeline error"}
                                  </span>
                                )}
                              </span>
                              <span className="hazard-source-action">{isActive ? "Hide" : dataset && variable ? "Show" : "Pending"}</span>
                            </button>
                          );
                        })}
                        {showWildfireStaticSources && wildfireStaticLayers.map((layer) => {
                          const isActive = activeWildfireLayerKey === layer.key;
                          return (
                            <button
                              type="button"
                              key={layer.key}
                              className={isActive ? "hazard-source-card active" : "hazard-source-card"}
                              onClick={() => {
                                setActiveWildfireLayerKey(isActive ? null : layer.key);
                                setLegendOpen(true);
                                setHazardMenuOpen(false);
                              }}
                            >
                              <span className="hazard-source-status hazard-source-status-static" aria-hidden="true" />
                              <span className="hazard-source-card-copy">
                                <strong>{layer.title}</strong>
                                <small>{layer.provider}</small>
                                <span>
                                  {layer.usage === "research_model_input"
                                    ? "Lebanon fuel input · research calibrated"
                                    : layer.usage === "terrain_model_input"
                                      ? "Terrain input · 100 m baseline"
                                      : "National wildfire baseline · visualization"}
                                </span>
                              </span>
                              <span className="hazard-source-action">{isActive ? "Hide" : "Show"}</span>
                            </button>
                          );
                        })}
                      </div>
                    ) : (
                      <div className="hazard-source-empty">
                        <span aria-hidden="true">0</span>
                        <div>
                          <strong>No operational source connected yet</strong>
                          <p>This hazard remains in the catalogue and will list sources here when its pipeline is available.</p>
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              </section>
            </>
          )}

          <button
            className="map-fab right"
            title={panelOpen ? "Hide panel" : "Show panel"}
            onClick={() => setPanelOpen((prev) => !prev)}
          >
            <span className="fab-symbol">A</span>
            <span className="fab-label">{panelOpen ? "Close analysis" : "Analysis"}</span>
          </button>
        </>
      )}

      {initialUiReady && sidebarOpen && (
      <aside className="sidebar">
        <div className="section">
          <div className="panel-heading">
            <div>
              <span className="panel-kicker">Data catalogue</span>
              <h2>Operational layers</h2>
            </div>
            <span className="panel-count">{featuredDatasetButtons.filter(({ dataset, variable }) => dataset && variable).length} online</span>
          </div>
          <p className="panel-intro">Monitor observations, forecasts and hazard products from one workspace.</p>

          <div className="source-domain-tabs" role="tablist" aria-label="Data source domain">
            {[
              { key: "all", label: "All", code: "00" },
              { key: "observed", label: "Observations", code: "OB" },
              { key: "forecast", label: "Forecasts", code: "FC" },
              { key: "reanalysis", label: "Reanalysis", code: "RA" },
              { key: "hazards", label: "Hazards", code: "HZ" },
            ].map((view) => (
              <button
                key={view.key}
                type="button"
                role="tab"
                aria-selected={sourceCatalogueView === view.key}
                className={sourceCatalogueView === view.key ? "source-domain-tab active" : "source-domain-tab"}
                onClick={() => setSourceCatalogueView(view.key)}
              >
                <span>{view.code}</span>
                {view.label}
              </button>
            ))}
          </div>

          <label className="source-search">
            <span className="source-search-mark" aria-hidden="true" />
            <input
              type="search"
              value={sourceSearch}
              placeholder="Search source or provider"
              aria-label="Search source or provider"
              onChange={(event) => setSourceSearch(event.target.value)}
            />
            {sourceSearch && (
              <button type="button" aria-label="Clear source search" onClick={() => setSourceSearch("")}>Clear</button>
            )}
          </label>

          <div className="category active-layer-stack">
            <button className="section-collapse-btn" onClick={() => toggleSection("active-layers")}>
              <span><span className="section-index">01</span> Layer list</span>
              <span className="active-layer-count">{(activeRaster ? 1 : 0) + activeVectors.length}</span>
              <span className="chevron">{collapsedSections["active-layers"] ? "+" : "-"}</span>
            </button>
            {!collapsedSections["active-layers"] && (
              <div className="active-layer-list">
                {!activeRaster && activeVectors.length === 0 && (
                  <div className="active-layer-empty">
                    <span className="empty-layer-glyph" aria-hidden="true" />
                    <div>
                      <strong>No layers loaded</strong>
                      <span>Select a source below to add it to the map.</span>
                    </div>
                  </div>
                )}
                {activeRaster && (
                  <button
                    type="button"
                    className="active-layer-item"
                    onClick={() => void toggleRaster(activeRaster.dataset, activeRaster.variable)}
                    title="Hide raster layer"
                  >
                    <span className="layer-grip" aria-hidden="true">::</span>
                    <span className={`active-layer-kind layer-accent-${activeRaster.dataset.category}`}>R</span>
                    <span className="active-layer-copy">
                      <strong>{displayDatasetName(activeRaster.dataset)}</strong>
                      <span>{displayVariableName(activeRaster.dataset, activeRaster.variable)}</span>
                    </span>
                    <span className="layer-visibility on">On</span>
                  </button>
                )}
                {activeVectors.map((item) => (
                  <button
                    key={item.key}
                    type="button"
                    className="active-layer-item"
                    onClick={() => void toggleVector(item.dataset, item.variable)}
                    title="Hide vector layer"
                  >
                    <span className="layer-grip" aria-hidden="true">::</span>
                    <span className={`active-layer-kind layer-accent-${item.dataset.category}`}>V</span>
                    <span className="active-layer-copy">
                      <strong>{displayDatasetName(item.dataset)}</strong>
                      <span>{displayVariableName(item.dataset, item.variable)}</span>
                    </span>
                    <span className="layer-visibility on">On</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="category">
            <button className="section-collapse-btn" onClick={() => toggleSection("sources")}>
              <span><span className="section-index">02</span> Source catalogue</span>
              <span className="source-result-count">{visibleFeaturedDatasetButtons.length}</span>
              <span className="chevron">{collapsedSections["sources"] ? "+" : "-"}</span>
            </button>
            {!collapsedSections["sources"] && visibleFeaturedDatasetButtons.map(({ source, dataset, product, variable, isActive }) => (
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
                <span className={`layer-accent layer-accent-${dataset?.category || "pending"}`} aria-hidden="true" />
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
            {!collapsedSections["sources"] && visibleFeaturedDatasetButtons.length === 0 && (
              <div className="source-no-results">No sources match this domain and search.</div>
            )}
          </div>
          {architectureBlueprint && (
            <div className="category">
              <button className="section-collapse-btn" onClick={() => toggleSection("architecture")}>
                <span><span className="section-index">03</span> System architecture</span>
                <span className="chevron">{collapsedSections["architecture"] ? "+" : "-"}</span>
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
                  <div className="v1-readiness">
                    <div className="architecture-layer-title">V1 source readiness</div>
                    {v1SourceProducts.map((product) => (
                      <div className="v1-readiness-row" key={product.product_key}>
                        <span className="v1-product-copy">
                          <strong>{product.catalog_name || product.name}</strong>
                          <small>{product.product_code || product.provider}</small>
                        </span>
                        <span className={`pipeline-state pipeline-state-${product.pipeline_status || "planned"}`}>
                          {(product.pipeline_status || "planned").replaceAll("_", " ")}
                        </span>
                      </div>
                    ))}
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
          {Object.entries(visibleDatasetsByCategory).map(([category, items]) => (
            <div key={category} className="category">
              <button className="section-collapse-btn" onClick={() => toggleSection(`cat-${category}`)}>
                <span>{categoryLabels[category] || category}</span>
                <span className="chevron">{collapsedSections[`cat-${category}`] ? "+" : "-"}</span>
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
          <div className="panel-heading inspector-heading">
            <div>
              <span className="panel-kicker">Workspace</span>
              <h2>Analysis inspector</h2>
            </div>
            <span className={activeRaster ? "workspace-state active" : "workspace-state"}>{activeRaster ? "Layer active" : "Standby"}</span>
          </div>
          <button className="section-collapse-btn section-h2" onClick={() => toggleSection("raster")}>
            <span><span className="section-index">01</span> Active raster</span><span className="chevron">{collapsedSections["raster"] ? "+" : "-"}</span>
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
              {activeRisicoLebanonVariables && (
                <div className="aggregate-dimension-control">
                  <div className="aggregate-dimension-heading">
                    <span>Model variable</span>
                    <span>Local RISICO-2023 output</span>
                  </div>
                  <label className="aggregate-dimension-field">
                    <span>Displayed field</span>
                    <select
                      value={activeRaster.variable.variable_key}
                      onChange={(event) =>
                        void selectRisicoLebanonVariable(event.target.value)
                      }
                    >
                      {RISICOLEBANON_VARIABLE_GROUPS.map((group) => (
                        <optgroup key={group.label} label={group.label}>
                          {group.variables.map((item) => {
                            const available = activeRisicoLebanonVariables.available.has(
                              item.key
                            );
                            return (
                              <option
                                key={item.key}
                                value={item.key}
                                disabled={!available}
                              >
                                {item.label}{available ? "" : " (unavailable)"}
                              </option>
                            );
                          })}
                        </optgroup>
                      ))}
                    </select>
                  </label>
                  <div className="aggregate-dimension-status">
                    Native fields are tri-hourly; P50 and MEAN fields are complete-day
                    summaries from eight UTC frames.
                  </div>
                </div>
              )}
              {activeAggregateSelection && (
                <div className="aggregate-dimension-control">
                  <div className="aggregate-dimension-heading">
                    <span>Aggregate configuration</span>
                    <span>Local model output</span>
                  </div>
                  <label className="aggregate-dimension-field">
                    <span>Rate-of-spread statistic</span>
                    <select
                      value={activeAggregateSelection.current.sourceVariable}
                      onChange={(event) =>
                        void selectAggregateDimension("statistic", event.target.value)
                      }
                    >
                      {RISICO_AGGR_STATISTICS.map((statistic) => {
                        const available = activeAggregateSelection.available.some(
                          (item) =>
                            item.sourceVariable === statistic.code &&
                            item.spatialResolution ===
                              activeAggregateSelection.current.spatialResolution
                        );
                        return (
                          <option
                            key={statistic.code}
                            value={statistic.code}
                            disabled={!available}
                          >
                            {statistic.label}{available ? "" : " (unavailable)"}
                          </option>
                        );
                      })}
                    </select>
                  </label>
                  <label className="aggregate-dimension-field">
                    <span>Spatial resolution</span>
                    <select
                      value={activeAggregateSelection.current.spatialResolution}
                      onChange={(event) =>
                        void selectAggregateDimension("resolution", event.target.value)
                      }
                    >
                      {RISICO_AGGR_RESOLUTIONS.map((resolution) => {
                        const available = activeAggregateSelection.available.some(
                          (item) =>
                            item.spatialResolution === resolution &&
                            item.sourceVariable ===
                              activeAggregateSelection.current.sourceVariable
                        );
                        return (
                          <option
                            key={resolution}
                            value={resolution}
                            disabled={!available}
                          >
                            {resolution}{available ? "" : " (unavailable)"}
                          </option>
                        );
                      })}
                    </select>
                  </label>
                  <div className="aggregate-dimension-status">
                    {activeAggregateSelection.available.length} published combination
                    {activeAggregateSelection.available.length === 1 ? "" : "s"}
                  </div>
                </div>
              )}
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
                          onClick={() => selectActiveRasterIndex(Math.max(0, idx - 1))}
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
                          onClick={() => selectActiveRasterIndex(Math.min(total - 1, idx + 1))}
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
                        onChange={(event) => selectActiveRasterIndex(Number(event.target.value))}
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
                    {activeRaster.assets[idx].model_run_time && (
                      <div className="active-info-text">
                        Model run: {formatTime(activeRaster.assets[idx].model_run_time)}
                        {activeRaster.assets[idx].lead_time_hours != null
                          ? ` | Lead: ${formatSignedLeadHours(activeRaster.assets[idx].lead_time_hours)}`
                          : ""}
                      </div>
                    )}
                  </div>
                );
              })()}
              {activeRaster.assets.length > 0 && (
                <PreciseRasterCalendar
                  selection={activeRaster}
                  onSelectIndex={selectActiveRasterIndex}
                  onSelectRun={selectActiveRasterRun}
                />
              )}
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
              {activeRasterProduct?.portrayal && (
                <div className="active-info-box">
                  <div className="active-info-title">Product portrayal</div>
                  <div className="active-info-text">
                    {activeRasterProduct.portrayal.layer_type} · {activeRasterProduct.portrayal.legend_type}
                  </div>
                  <div className="active-info-text">
                    Applied automatically from the product definition; {activeRasterProduct.portrayal.interpolation || "native"} interpolation.
                  </div>
                  {isRisicoAggregateLegend(rasterStyle) && (
                    <>
                      <div className="active-info-text">
                        Variable: {rasterStyle.statistic || "75th percentile mean rate of spread (PPF)"}
                      </div>
                      <div className="active-info-text">
                        Resolution: {rasterStyle.spatial_resolution || "Mohafaza"} · Classification: CIMA-compatible thresholds
                      </div>
                    </>
                  )}
                </div>
              )}
              {(() => {
                const authority = risicoAuthority(activeRaster.dataset, activeRasterProduct);
                if (!authority) return null;
                return (
                  <div className={`active-info-box active-info-${authority.kind}`}>
                    <div className="active-info-title">{authority.label}</div>
                    <div className="active-info-text">{authority.detail}</div>
                  </div>
                );
              })()}
              {activeFireProduct && (
                <div className={`active-info-box active-info-${
                  fireProductQuality(activeRaster.dataset, activeFireProduct) === "green"
                    ? "authoritative"
                    : "research"
                }`}>
                  <div className="active-info-title">Operational provenance</div>
                  <div className="active-info-text">
                    {activeFireProduct.provider} · {activeFireProduct.authority}
                  </div>
                  <div className="active-info-text">
                    Version {activeFireProduct.processing_version} · Quality{" "}
                    {fireProductQuality(activeRaster.dataset, activeFireProduct).toUpperCase()}
                  </div>
                  {activeRaster.dataset.name === "RISICOLEBANON Local PPF Reconstruction" && (
                    <div className="active-info-text">
                      Neutral seasonal PPF reconstruction. The rejected static fitted proxy is
                      disabled; this product is not CIMA-equivalent or validated for operational
                      warning decisions.
                    </div>
                  )}
                  <div className="active-info-text">
                    {activeFireProduct.latest_run ? (
                      <>
                        Run{" "}
                        {formatInLebanonTime(
                          activeFireProduct.latest_run.model_run_time,
                          "not recorded"
                        )}{" "}
                        ·{" "}
                        {activeFireProduct.latest_run.output_count > 0
                          ? `${activeFireProduct.latest_run.output_count} tracked output(s)`
                          : `${activeFireProduct.catalog?.asset_count || 0} catalog forecast frame(s)`}
                      </>
                    ) : (
                      <>
                        Catalog-only publication · {activeFireProduct.catalog?.asset_count || 0}{" "}
                        forecast frame(s)
                      </>
                    )}
                  </div>
                  <div className="active-info-text">
                    Owner cadence: {activeFireProduct.cadence}
                  </div>
                </div>
              )}
              {supportsNonBurnableDisplayMode(activeRaster) && (
                <div className="active-info-box fireline-display-control">
                  <div className="active-info-title">Zero-class display</div>
                  <div className="fireline-display-options">
                    <button
                      type="button"
                      className={
                        firelineDisplayMode === "fuel-only"
                          ? "cumulative-chip active"
                          : "cumulative-chip"
                      }
                      onClick={() => setFirelineDisplayMode("fuel-only")}
                    >
                      Fuel-only
                    </button>
                    <button
                      type="button"
                      className={
                        firelineDisplayMode === "cima-classes"
                          ? "cumulative-chip active"
                          : "cumulative-chip"
                      }
                      onClick={() => setFirelineDisplayMode("cima-classes")}
                    >
                      CIMA classes
                    </button>
                  </div>
                  <div className="active-info-text">
                    {firelineDisplayMode === "fuel-only"
                      ? "Exact 0 kW/m non-burnable cells are transparent; modeled positive intensity is unchanged."
                      : "The operational threshold palette is shown unchanged, including cyan for 0 kW/m non-burnable land."}
                  </div>
                </div>
              )}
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
          className={
            isUnifiedPrecipLegend(rasterStyle)
              ? "legend legend-precip-card"
              : isRisicoAggregateLegend(rasterStyle)
                ? "legend legend-risico-aggr"
                : isRisicoClassifiedLegend(rasterStyle)
                  ? "legend legend-risico-classified"
                : "legend"
          }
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
                    {resolvedPrecipSettings.max} to 1000
                  </span>
                </div>
              </div>
              <div className="legend-precip-summary">
                <div className="legend-precip-stat">
                  <span className="legend-precip-stat-label">Min</span>
                  <strong>{resolvedPrecipSettings.min} mm</strong>
                </div>
                <div className="legend-precip-stat">
                  <span className="legend-precip-stat-label">Max</span>
                  <strong>{resolvedPrecipSettings.max} mm</strong>
                </div>
              </div>
              <div className="legend-precip-controls">
                <div className="legend-precip-control">
                  <label className="legend-precip-control-label">Min (mm)</label>
                  <input
                    type="number"
                    min={0}
                    max={Math.max(0, resolvedPrecipSettings.max - 1)}
                    step={1}
                    value={resolvedPrecipSettings.min}
                    onChange={(event) => {
                      const next = Number(event.target.value);
                      if (!Number.isFinite(next)) return;
                      setPrecipLegendSettings({
                        ...resolvedPrecipSettings,
                        min: Math.max(0, Math.min(next, resolvedPrecipSettings.max - 1)),
                        auto: false,
                      });
                    }}
                  />
                </div>
                <div className="legend-precip-control">
                  <label className="legend-precip-control-label">Max (mm)</label>
                  <input
                    type="number"
                    min={Math.min(PRECIP_CAP_MAX, resolvedPrecipSettings.min + 1)}
                    max={PRECIP_CAP_MAX}
                    step={1}
                    value={resolvedPrecipSettings.max}
                    onChange={(event) => {
                      const next = Number(event.target.value);
                      if (!Number.isFinite(next)) return;
                      setPrecipLegendSettings({
                        ...resolvedPrecipSettings,
                        max: Math.max(resolvedPrecipSettings.min + 1, Math.min(next, PRECIP_CAP_MAX)),
                        auto: false,
                      });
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
                        setPrecipLegendSettings({
                          ...resolvedPrecipSettings,
                          paletteKey: preset.key,
                          auto: false,
                        })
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
                      auto: true,
                    })
                  }
                >
                  Use automatic product style
                </button>
              </div>
            </>
          ) : isRisicoAggregateLegend(rasterStyle) ? (
            <>
              <div className="legend-risico-aggr-grid">
                {risicoAggregateLegendEntries(rasterStyle, activeRaster).map((entry) => (
                  <div className="legend-risico-aggr-row" key={entry.label}>
                    <span
                      className="legend-risico-aggr-swatch"
                      style={{ backgroundColor: entry.color }}
                    />
                    <strong>{entry.label}</strong>
                    <span>{entry.range}</span>
                  </div>
                ))}
              </div>
              <div className="legend-readme">
                Provider-defined Mohafaza categories. Values and colors are discrete and are rendered without interpolation.
              </div>
            </>
          ) : isRisicoClassifiedLegend(rasterStyle) ? (
            <div className="legend-risico-classified-table">
              <div className="legend-risico-classified-unit">
                {displayVariableUnits(activeRaster.dataset, activeRaster.variable)}
              </div>
              {risicoClassifiedLegendEntries(rasterStyle, activeRaster).map((entry) => (
                <div
                  className="legend-risico-classified-row"
                  key={entry.label}
                  style={{ backgroundColor: entry.color }}
                >
                  {entry.label}
                </div>
              ))}
              <div
                className="legend-risico-classified-nodata"
                aria-label="NoData"
                title="NoData"
              />
            </div>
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

      {initialUiReady && activeWildfireLayer && legendOpen && (
        <div className={activeRaster ? "legend legend-static legend-stacked" : "legend legend-static"}>
          <button className="legend-close" title="Hide legend" onClick={() => setLegendOpen(false)}>X</button>
          <div className="legend-title">{activeWildfireLayer.title}</div>
          <div className="legend-subtitle">{activeWildfireLayer.provider}</div>
          <div className="legend-static-classes">
            {activeWildfireLayer.legend.map((entry) => (
              <div className="legend-static-row" key={`${activeWildfireLayer.key}-${entry.label}`}>
                <span className="legend-static-swatch" style={{ backgroundColor: entry.color }} />
                <span>{entry.label}</span>
              </div>
            ))}
          </div>
          <div className="legend-hint">
            {activeWildfireLayer.usage === "research_model_input"
              ? "This categorical layer is used by the local RISICO research pipeline. It is not yet certified for official warnings."
              : activeWildfireLayer.usage === "terrain_model_input"
                ? "The local RISICO pipeline derives slope and aspect from this terrain baseline."
                : "Reference visualization only. The original categorical GIS raster is required for RISICO calculations."}
          </div>
        </div>
      )}

      {initialUiReady && floodLayerActive && legendOpen && (
        <div className={activeRaster ? "legend legend-flood legend-stacked" : "legend legend-flood"}>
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
        <div className="notifications">
          <div className="legend-title">Realtime</div>
          {notifications.length === 0 && <div className="hint">No updates yet.</div>}
          {notifications.map((note, index) => (
            <div key={index} className="meta">
              {note}
            </div>
          ))}
        </div>
      )}

      <div ref={mapContainerRef} className="map" />

      {initialUiReady && selectedFloodPoint && (
        <aside className={sidebarOpen ? "river-card river-card-google sidebar-offset" : "river-card river-card-google"}>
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
