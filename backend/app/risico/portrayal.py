from __future__ import annotations

import math


# DEWETRA-style fireline-intensity portrayal. TiTiler applies interval
# colormaps after rescaling source values to the 0-255 display range.
RISICO_FLI_RESCALE = [0, 5000]
RISICO_FLI_CLASS_BREAKS = [0, 86, 345, 1724, 2000, 3500, 4000]
RISICO_FLI_CLASS_LABELS = [
    "0 kW/m",
    "86 kW/m",
    "345 kW/m",
    "1724 kW/m",
    "2000 kW/m",
    "3500 kW/m",
    ">= 4000 kW/m",
]


def _display_value(value: float) -> float:
    return value / RISICO_FLI_RESCALE[1] * 255.0


RISICO_FLI_COLORMAP = [
    [[_display_value(0), _display_value(86)], [0, 255, 255, 255]],
    [[_display_value(86), _display_value(345)], [0, 255, 0, 255]],
    [[_display_value(345), _display_value(1724)], [255, 255, 0, 255]],
    [[_display_value(1724), _display_value(2000)], [255, 153, 0, 255]],
    [[_display_value(2000), _display_value(3500)], [255, 0, 0, 255]],
    [[_display_value(3500), _display_value(4000)], [255, 0, 255, 255]],
    [[_display_value(4000), 256.0], [128, 0, 128, 255]],
]

RISICO_CLASS_COLORS = [
    [0, 255, 255, 255],
    [0, 255, 0, 255],
    [255, 255, 0, 255],
    [255, 153, 0, 255],
    [255, 0, 0, 255],
    [255, 0, 255, 255],
    [128, 0, 128, 255],
]

RISICO_ROS_RESCALE = [0, 500]
RISICO_ROS_CLASS_BREAKS = [0, 42, 89, 166, 293, 395, 500]
RISICO_ROS_CLASS_LABELS = [
    "0 m/h",
    "42 m/h",
    "89 m/h",
    "166 m/h",
    "293 m/h",
    "395 m/h",
    ">= 500 m/h",
]
RISICO_ROS_CLASS_COLORS = [
    [0, 255, 255, 255],
    [0, 238, 238, 255],
    [0, 255, 0, 255],
    [255, 255, 0, 255],
    [255, 153, 0, 255],
    [255, 0, 0, 255],
    [255, 0, 255, 255],
]

CIMA_AGGR_RESCALE = [-1000, 1000]
CIMA_AGGR_CLASS_BREAKS = [-1000, 0, 20, 50, 100, 150, 250, 300]
CIMA_AGGR_CLASS_LABELS = [
    "NULL",
    "VERY LOW",
    "LOW",
    "MEDIUM-LOW",
    "MEDIUM",
    "MEDIUM-HIGH",
    "HIGH",
    "EXTREME",
]
CIMA_AGGR_CLASS_COLORS = [
    [0, 0, 0, 255],
    [0, 0, 255, 255],
    [0, 255, 0, 255],
    [173, 255, 47, 255],
    [255, 255, 0, 255],
    [255, 128, 0, 255],
    [255, 0, 0, 255],
    [255, 64, 255, 255],
]


def _scaled_interval_colormap(
    *,
    rescale: list[float],
    class_breaks: list[float],
    colors: list[list[int]],
) -> list[list]:
    minimum, maximum = rescale
    span = maximum - minimum
    intervals = []
    for index, start in enumerate(class_breaks):
        end = class_breaks[index + 1] if index + 1 < len(class_breaks) else maximum
        # TiTiler rescales into uint8 before applying interval colormaps. Align
        # every boundary to that truncated integer domain so an exact class
        # break is assigned to the class beginning at that break, not the
        # preceding class (notably 0 m/h must not render as provider NULL).
        scaled_start = math.floor((start - minimum) / span * 255.0)
        scaled_end = (
            256.0
            if index + 1 == len(class_breaks)
            else math.floor((end - minimum) / span * 255.0)
        )
        intervals.append([[scaled_start, scaled_end], colors[index]])
    return intervals


def classified_risico_style(
    *,
    rescale: list[float],
    class_breaks: list[float],
    class_labels: list[str],
    reverse_risk: bool = False,
) -> dict:
    """Build the shared RISICO class portrayal for a product-specific scale."""
    if len(class_breaks) != len(class_labels):
        raise ValueError("RISICO class breaks and labels must have equal lengths")
    if len(class_breaks) > len(RISICO_CLASS_COLORS):
        raise ValueError("RISICO portrayal defines at most seven classes")
    minimum, maximum = rescale
    span = maximum - minimum
    if span <= 0:
        raise ValueError("RISICO portrayal rescale must be increasing")
    colors = RISICO_CLASS_COLORS[: len(class_breaks)]
    if reverse_risk:
        # Keep the explicit non-burnable zero class cyan, then reverse the
        # risk colors because low fuel moisture means greater fire danger.
        colors = [colors[0], *reversed(colors[1:])]
    intervals = []
    for index, start in enumerate(class_breaks):
        end = class_breaks[index + 1] if index + 1 < len(class_breaks) else maximum
        scaled_start = (start - minimum) / span * 255.0
        scaled_end = 256.0 if index + 1 == len(class_breaks) else (end - minimum) / span * 255.0
        intervals.append([[scaled_start, scaled_end], colors[index]])
    return {
        "rescale": list(rescale),
        "colormap": intervals,
        "class_breaks": list(class_breaks),
        "class_labels": list(class_labels),
        "legend_mode": "risico-classified",
    }


def fuel_moisture_style(maximum: float = 100) -> dict:
    return classified_risico_style(
        rescale=[0, maximum],
        class_breaks=[0, 0.1, 6, 10, 15, 20, 30],
        class_labels=[
            "Non-burnable land",
            "Critical dryness",
            "Very dry",
            "Dry",
            "Moderate moisture",
            "Moist",
            "Wet",
        ],
        reverse_risk=True,
    )


def rate_of_spread_style(maximum: float = 100) -> dict:
    scale = maximum / 100.0
    return classified_risico_style(
        rescale=[0, maximum],
        class_breaks=[value * scale for value in [0, 1, 5, 10, 25, 50, 75]],
        class_labels=[
            "No spread",
            "Very slow",
            "Slow",
            "Moderate",
            "Fast",
            "Very fast",
            "Extreme spread",
        ],
    )


def dewetra_rate_of_spread_style() -> dict:
    """Discrete portrayal used by DEWETRA's RISICOLEBANON V product."""
    return {
        "rescale": list(RISICO_ROS_RESCALE),
        "colormap": _scaled_interval_colormap(
            rescale=RISICO_ROS_RESCALE,
            class_breaks=RISICO_ROS_CLASS_BREAKS,
            colors=RISICO_ROS_CLASS_COLORS,
        ),
        "class_breaks": list(RISICO_ROS_CLASS_BREAKS),
        "class_labels": list(RISICO_ROS_CLASS_LABELS),
        "legend_mode": "risico-classified",
        "legend_subtitle": "RISICOLEBANON Rate of Spread classes",
    }


def wind_topography_style() -> dict:
    return classified_risico_style(
        rescale=[0, 7],
        class_breaks=[0, 1, 2, 3, 4, 5, 6],
        class_labels=[
            "Non-burnable land",
            "Very low",
            "Low",
            "Moderate",
            "High",
            "Very high",
            "Extreme effect",
        ],
    )


def meteorological_fire_danger_style() -> dict:
    return classified_risico_style(
        rescale=[0, 100],
        class_breaks=[0, 10, 25, 50, 75, 90, 95],
        class_labels=[
            "Minimal",
            "Very low",
            "Low",
            "Moderate",
            "High",
            "Very high",
            "Extreme danger",
        ],
    )


def fireline_intensity_style() -> dict:
    return {
        "rescale": list(RISICO_FLI_RESCALE),
        "colormap": RISICO_FLI_COLORMAP,
        "class_breaks": list(RISICO_FLI_CLASS_BREAKS),
        "class_labels": list(RISICO_FLI_CLASS_LABELS),
        "legend_mode": "risico-classified",
        "resampling": "nearest",
        "zero_class": {
            "value": 0,
            "label": "Non-burnable land",
            "operational_color": [0, 255, 255, 255],
            "analytical_display": "transparent",
            "water_and_unknown_display": "nodata",
        },
    }


def aggregated_rate_of_spread_style() -> dict:
    """Exact ACR4RISICO_V_AGGR class boundaries and colors from CIMA."""
    return {
        "rescale": list(CIMA_AGGR_RESCALE),
        "colormap": _scaled_interval_colormap(
            rescale=CIMA_AGGR_RESCALE,
            class_breaks=CIMA_AGGR_CLASS_BREAKS,
            colors=CIMA_AGGR_CLASS_COLORS,
        ),
        "class_breaks": list(CIMA_AGGR_CLASS_BREAKS),
        "class_labels": list(CIMA_AGGR_CLASS_LABELS),
        "legend_mode": "risico-aggr-categorical",
        "resampling": "nearest",
    }
