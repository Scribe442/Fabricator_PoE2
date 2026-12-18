import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import poe2_room as room  # noqa: E402
import poe2_tiles as tiles  # noqa: E402


def test_label_names_each_compass_side():
    t = room.Tdt("metadata/t/wall_st.tdt", size=(3, 3),
                 edges={"up": "", "right": "metadata/x/cistern_thickwall.et",
                        "down": "", "left": "metadata/x/cistern_thickwall.et"})
    assert tiles.label(t) == {"tile": "wall_st", "size": "3x3", "N": "open",
                              "E": "cistern_thickwall", "S": "open", "W": "cistern_thickwall"}
