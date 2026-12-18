"""Tests for poe2_stl.py on small synthetic grids and meshes."""

import os
import struct
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import poe2_stl as st  # noqa: E402


def test_scale_is_9_2_mm_per_unit_over_56():
    assert st.mm_per_unit(56) == pytest.approx(9.2 / 56)
    # a 3 x 3 tile (750 units) is about 123 mm at 1:56
    assert 750 * st.mm_per_unit() == pytest.approx(123.2, abs=0.1)


def test_camera_straight_down_sees_everything_above_the_first_solid():
    air = np.ones((3, 3, 5), dtype=bool)
    air[1, 1, 3] = False                       # one solid cell
    seen = st.camera_seen(air, 1.0, 0.0, 90.0)
    assert seen[1, 1, 4] and not seen[1, 1, 2] and not seen[1, 1, 0]
    assert seen[0, 0, 0]                       # other columns are open


def test_camera_at_an_angle_is_shadowed_sideways():
    # camera towards +x at 45 degrees: the ray from a cell rises one cell in
    # z for each cell it moves in x
    air = np.ones((6, 1, 6), dtype=bool)
    air[3, 0, 3] = False
    seen = st.camera_seen(air, 1.0, 0.0, 45.0)
    assert not seen[2, 0, 2]                   # looks straight at the solid
    assert seen[3, 0, 2]                       # directly below, but the ray goes off to +x
    assert seen[4, 0, 3]                       # beside it on the camera side


def wall_grid():
    # a floor plate (z 0..1) and a thin wall along y at x = 5, 1 cell thick
    g = np.zeros((12, 4, 10), dtype=bool)
    g[:, :, :2] = True
    g[5, :, 2:8] = True
    return g


def test_hidden_back_fills_behind_the_wall_and_down_to_the_plate():
    g = wall_grid()
    # camera on the -x side, fairly steep: x < 5 is seen, the strip behind is not
    n = st.add_hidden_backs(g, pitch=1.0, plate_cells=2, back_mm=2.0,
                            azimuth_deg=180.0, elevation_deg=60.0)
    assert n > 0
    # the camera's shadow behind a 60-degree view is a wedge: the cell right
    # behind the wall is hidden almost to the top, the next one lower down
    assert g[6, :, 2:7].all()
    assert g[7, :, 2:5].all()
    assert not g[6, :, 7].any()                # seen over the wall top: left open
    assert not g[9:, :, 2:].any()              # beyond 2 mm stays open
    assert not g[:5, :, 2:].any()              # the camera side is untouched


def test_seen_side_gets_nothing():
    g = wall_grid()
    before = g.copy()
    st.add_hidden_backs(g, pitch=1.0, plate_cells=2, back_mm=2.0,
                        azimuth_deg=180.0, elevation_deg=60.0)
    assert (g[:5] == before[:5]).all()


def test_diagonal_contacts_are_filled():
    g = np.zeros((2, 2, 1), dtype=bool)
    g[0, 0, 0] = g[1, 1, 0] = True
    assert st.fill_diagonal_contacts(g) == 1
    assert g.sum() == 3


def test_floor_level_is_the_biggest_upward_area():
    # two upward squares: a big one at z 0 and a small one at z 50
    V = np.array([[0, 0, 0], [100, 0, 0], [100, 100, 0], [0, 100, 0],
                  [10, 10, 50], [20, 10, 50], [20, 20, 50], [10, 20, 50]], dtype=float)
    F = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]])
    assert st.floor_level(V, F, (0, 0, 100, 100)) == 0.0


def test_stl_round_trip(tmp_path):
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float)
    F = np.array([[0, 1, 2]])
    p = tmp_path / "t.stl"
    st.write_stl(str(p), V, F, "solid nonsense")
    d = p.read_bytes()
    assert not d[:5].lower().startswith(b"solid")
    assert struct.unpack_from("<I", d, 80)[0] == 1
    assert np.allclose(np.frombuffer(d, "<f4", 9, 84 + 12), V.reshape(-1))


def box_mesh(x0, y0, z0, x1, y1, z1):
    V = np.array([[x, y, z] for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)], float)
    F = np.array([[0, 2, 1], [1, 2, 3], [4, 5, 6], [5, 7, 6], [0, 1, 4], [1, 5, 4],
                  [2, 6, 3], [3, 6, 7], [0, 4, 2], [2, 4, 6], [1, 3, 5], [3, 7, 5]])
    return V, F


def test_build_makes_a_watertight_solid_with_a_plate():
    # a 200 x 200 unit floor slab with a 40-unit block on it (PoE units)
    V1, F1 = box_mesh(0, 0, -20, 200, 200, 0)
    V2, F2 = box_mesh(80, 80, 0, 120, 120, 40)
    V = np.vstack([V1, V2])
    F = np.vstack([F1, F2 + len(V1)])
    Vf, Ff, rep = st.build(V, F, (0, 0, 200, 200), pitch_mm=0.5, below_floor=10,
                           floor=0.0, log=lambda *_: None)
    assert rep["open_edges"] == 0 and rep["nonmanifold_edges"] == 0
    mm = st.mm_per_unit()
    # footprint is the crop box at scale (within a voxel)
    assert rep["size_mm"][0] == pytest.approx(200 * mm, abs=1.0)
    # height: plate under the floor plus the block, within a couple of voxels
    assert rep["size_mm"][2] == pytest.approx(3.0 + 10 * mm + 40 * mm, abs=1.5)


def test_top_cut_makes_every_piece_the_same_height():
    V1, F1 = box_mesh(0, 0, -20, 200, 200, 0)
    V2, F2 = box_mesh(80, 80, 0, 120, 120, 300)        # a tall tower
    V = np.vstack([V1, V2])
    F = np.vstack([F1, F2 + len(V1)])
    mm = st.mm_per_unit()
    Vf, Ff, rep = st.build(V, F, (0, 0, 200, 200), pitch_mm=0.5, below_floor=10,
                           floor=0.0, top=100.0, hidden_backs=False, log=lambda *_: None)
    assert rep["open_edges"] == 0 and rep["nonmanifold_edges"] == 0
    assert rep["size_mm"][2] == pytest.approx(3.0 + 110 * mm, abs=1.0)
    # the cut is flat: the tower's top vertices all sit at the maximum height
    tops = Vf[np.isclose(Vf[:, 2], Vf[:, 2].max(), atol=0.3)]
    assert len(tops) >= 4
