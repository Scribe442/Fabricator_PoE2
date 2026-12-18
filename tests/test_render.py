import os, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))


def test_render_stl_draws_a_png(tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    import poe2_stl, render_stl
    from test_poe2_stl import box_mesh
    V, F = box_mesh(0, 0, 0, 10, 10, 10)
    stl = tmp_path / "b.stl"
    poe2_stl.write_stl(str(stl), V, F)
    T = render_stl.load(str(stl))
    assert T.shape == (12, 3, 3)
