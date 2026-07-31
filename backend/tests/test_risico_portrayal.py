from app.risico.portrayal import (
    RISICO_ROS_CLASS_BREAKS,
    RISICO_ROS_CLASS_LABELS,
    dewetra_rate_of_spread_style,
)


def test_risicolebanon_rate_of_spread_uses_dewetra_classes():
    style = dewetra_rate_of_spread_style()

    assert style["rescale"] == [0, 500]
    assert style["class_breaks"] == [0, 42, 89, 166, 293, 395, 500]
    assert style["class_breaks"] == RISICO_ROS_CLASS_BREAKS
    assert style["class_labels"] == RISICO_ROS_CLASS_LABELS
    assert style["legend_mode"] == "risico-classified"
    assert len(style["colormap"]) == 7
