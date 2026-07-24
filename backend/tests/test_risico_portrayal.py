from app.risico.portrayal import (
    fireline_intensity_style,
    fuel_moisture_style,
    meteorological_fire_danger_style,
    rate_of_spread_style,
    wind_topography_style,
)


def test_all_risico_styles_use_the_shared_classified_legend():
    styles = (
        fireline_intensity_style(),
        fuel_moisture_style(),
        rate_of_spread_style(),
        wind_topography_style(),
        meteorological_fire_danger_style(),
    )

    for style in styles:
        assert style["legend_mode"] == "risico-classified"
        assert len(style["class_breaks"]) == len(style["class_labels"])
        assert len(style["colormap"]) == len(style["class_breaks"])
        assert style["colormap"][0][1] == [0, 255, 255, 255]


def test_scaled_rate_of_spread_legend_preserves_product_maximum():
    style = rate_of_spread_style(300)

    assert style["rescale"] == [0, 300]
    assert style["class_breaks"][-1] == 225
    assert style["colormap"][-1][0][1] == 256.0
