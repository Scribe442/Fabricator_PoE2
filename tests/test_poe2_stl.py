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
    Vf, Ff, rep = st.build(V, F, (0, 0, 200, 200), pitch_mm=0.5,
                           floor=0.0, log=lambda *_: None)
    assert rep["open_edges"] == 0 and rep["nonmanifold_edges"] == 0
    mm = st.mm_per_unit()
    # footprint is the crop box at scale (within a voxel)
    assert rep["size_mm"][0] == pytest.approx(200 * mm, abs=1.0)
    # height: the 3 mm base under the floor plus the block, within a voxel or two
    assert rep["size_mm"][2] == pytest.approx(3.0 + 40 * mm, abs=1.0)


def test_top_cut_makes_every_piece_the_same_height():
    V1, F1 = box_mesh(0, 0, -20, 200, 200, 0)
    V2, F2 = box_mesh(80, 80, 0, 120, 120, 300)        # a tall tower
    V = np.vstack([V1, V2])
    F = np.vstack([F1, F2 + len(V1)])
    mm = st.mm_per_unit()
    Vf, Ff, rep = st.build(V, F, (0, 0, 200, 200), pitch_mm=0.5,
                           floor=0.0, top=100.0, hidden_backs=False, log=lambda *_: None)
    assert rep["open_edges"] == 0 and rep["nonmanifold_edges"] == 0
    assert rep["size_mm"][2] == pytest.approx(3.0 + 100 * mm, abs=1.0)
    # the cut is flat: the tower's top vertices all sit at the maximum height
    tops = Vf[np.isclose(Vf[:, 2], Vf[:, 2].max(), atol=0.3)]
    assert len(tops) >= 4


# --- base rule: one 3 mm base under the lowest printed detail ---------------

def test_base_levels_put_the_base_3_mm_under_the_detail():
    mm = st.mm_per_unit()
    bottom, top = st.base_levels(-335.0, mm)
    assert top == pytest.approx(-335 * mm)
    assert top - bottom == pytest.approx(3.0)


def test_lowest_detail_is_the_floor_when_geometry_goes_below_it():
    # a pit floor at -1480 under a walkway at -10: with the floor set to -335
    # the pit is buried in the base, so the lowest printed level is -335
    V1, F1 = box_mesh(0, 0, -1500, 200, 200, -1480)
    V2, F2 = box_mesh(0, 0, -30, 100, 200, -10)
    V = np.vstack([V1, V2])
    F = np.vstack([F1, F2 + len(V1)])
    assert st.lowest_detail(V, F, (0, 0, 200, 200), -335.0) == -335.0


def test_lowest_detail_is_the_geometry_when_it_sits_above_the_floor():
    V, F = box_mesh(0, 0, 40, 200, 200, 60)
    assert st.lowest_detail(V, F, (0, 0, 200, 200), 0.0) == 40.0


def test_lowest_detail_ignores_geometry_outside_the_box():
    V1, F1 = box_mesh(0, 0, 40, 200, 200, 60)
    V2, F2 = box_mesh(500, 500, -900, 600, 600, -800)     # outside the crop
    V = np.vstack([V1, V2])
    F = np.vstack([F1, F2 + len(V1)])
    assert st.lowest_detail(V, F, (0, 0, 200, 200), 0.0) == 40.0


def test_built_tile_has_a_3_mm_base_and_nothing_under_it():
    # deep pit under the crop: everything below the floor becomes the base,
    # and the print is exactly base + (top - floor) tall
    V1, F1 = box_mesh(0, 0, -1500, 200, 200, -1480)
    V2, F2 = box_mesh(0, 0, -30, 200, 200, 0)
    V3, F3 = box_mesh(80, 80, 0, 120, 120, 60)
    V = np.vstack([V1, V2, V3])
    F = np.vstack([F1, F2 + len(V1), F3 + len(V1) + len(V2)])
    mm = st.mm_per_unit()
    Vf, Ff, rep = st.build(V, F, (0, 0, 200, 200), pitch_mm=0.25, floor=0.0,
                           hidden_backs=False, log=lambda *_: None)
    assert rep["open_edges"] == 0 and rep["nonmanifold_edges"] == 0
    assert rep["base_mm"] == 3.0 and rep["lowest_detail_units"] == 0.0
    assert rep["size_mm"][2] == pytest.approx(3.0 + 60 * mm, abs=0.5)
    # the base is a full slab: the top of the base (z = 3 mm) carries the
    # floor over the whole footprint, so vertices exist at the 4 corners
    corners = Vf[(Vf[:, 2] > 2.5)
                 & ((Vf[:, 0] < 0.3) | (Vf[:, 0] > Vf[:, 0].max() - 0.3))
                 & ((Vf[:, 1] < 0.3) | (Vf[:, 1] > Vf[:, 1].max() - 0.3))]
    assert len(corners) >= 4


def test_base_thickness_can_be_changed():
    V1, F1 = box_mesh(0, 0, -20, 200, 200, 0)
    V2, F2 = box_mesh(80, 80, 0, 120, 120, 40)
    V = np.vstack([V1, V2])
    F = np.vstack([F1, F2 + len(V1)])
    mm = st.mm_per_unit()
    _, _, rep = st.build(V, F, (0, 0, 200, 200), pitch_mm=0.25, floor=0.0, base_mm=5.0,
                         hidden_backs=False, log=lambda *_: None)
    assert rep["size_mm"][2] == pytest.approx(5.0 + 40 * mm, abs=0.5)


def test_shared_top_is_450_by_default():
    a = st.make_parser().parse_args(["in.obj", "out.stl", "--box", "0,0,1,1"])
    assert a.top == 450.0 and not a.no_top
    a = st.make_parser().parse_args(["in.obj", "out.stl", "--box", "0,0,1,1", "--no-top"])
    assert a.no_top


# --- solid-wall rule -------------------------------------------------------

def wall_room_grid(gap=False):
    """10 x 10 mm grid at 1 mm, 0..10 mm tall: base 2 cells, a wall along
    y = 6 that reaches the top, ragged bits behind it (y > 6) that don't.
    The box is PoE units with mm = 1 for simplicity."""
    g = np.zeros((10, 10, 10), dtype=bool)
    g[:, :, :2] = True
    g[:, 6, :] = True                      # the wall, full height
    g[2, 8, 2:5] = True                    # ragged backdrop, low
    if gap:
        g[4:7, 6, 3:] = False              # a doorway reaching the top
    return g


REC = {"box": [0, 0, 10, 10], "black": ["NE", "NW"]}


def test_solid_walls_fill_behind_the_wall_to_the_tile_edge():
    g = wall_room_grid()
    n, notes = st.solid_walls(g, np.zeros(3), 1.0, [REC], mm=1.0, inset_mm=1.0, close_mm=1.0)
    assert n > 0
    assert g[:, 7:, :].all()               # behind the wall: solid, base to top, to the edge
    assert not g[:, :6, 2:].any()          # the room side is untouched
    assert g[:, 6, :].all()


def test_solid_walls_skip_a_region_that_leaks_into_the_room():
    g = wall_room_grid(gap=True)
    before = g.copy()
    n, notes = st.solid_walls(g, np.zeros(3), 1.0, [REC], mm=1.0, inset_mm=1.0, close_mm=1.0)
    assert n == 0 and (g == before).all()
    assert any("skipped" in x for x in notes)


def test_small_gaps_in_the_wall_are_closed():
    g = wall_room_grid()
    g[5, 6, 8:] = False                    # a 1-cell notch at the top of the wall
    st.solid_walls(g, np.zeros(3), 1.0, [REC], mm=1.0, inset_mm=1.0, close_mm=1.0)
    assert g[:, 7:, :].all() and not g[:, :6, 2:].any()


def test_no_black_corners_means_no_fill():
    g = wall_room_grid()
    before = g.copy()
    n, _ = st.solid_walls(g, np.zeros(3), 1.0, [{"box": [0, 0, 10, 10], "black": []}],
                          mm=1.0, inset_mm=1.0, close_mm=1.0)
    assert n == 0 and (g == before).all()


def test_corner_point_is_inset_towards_the_centre():
    assert st.corner_point([0, 0, 750, 750], "NE", 10) == (740, 740)
    assert st.corner_point([0, 0, 750, 750], "SW", 10) == (10, 10)


def test_build_with_tiles_makes_flat_outer_faces():
    # floor slab, a wall at y 150..160 to above the top, and a low lump behind it
    V1, F1 = box_mesh(0, 0, -20, 200, 200, 0)
    V2, F2 = box_mesh(0, 150, 0, 200, 160, 120)
    V3, F3 = box_mesh(50, 170, 0, 80, 190, 30)
    V = np.vstack([V1, V2, V3])
    F = np.vstack([F1, F2 + len(V1), F3 + len(V1) + len(V2)])
    mm = st.mm_per_unit()
    rec = {"box": [0, 0, 200, 200], "black": ["NE", "NW"]}
    Vf, Ff, rep = st.build(V, F, (0, 0, 200, 200), pitch_mm=0.4, floor=0.0, top=100.0,
                           tiles=[rec], hidden_backs=False, log=lambda *_: None)
    assert rep["open_edges"] == 0 and rep["nonmanifold_edges"] == 0
    assert rep["solid_walls"]
    # the back (north) face is one flat face at the tile edge, full height
    ymax = Vf[:, 1].max()
    back = Vf[Vf[:, 1] > ymax - 0.5]          # within a voxel of the edge (the core simplifier
    assert back[:, 2].max() == pytest.approx(Vf[:, 2].max(), abs=0.1)   # softens edges slightly)
    assert back[:, 0].max() - back[:, 0].min() == pytest.approx(200 * mm, abs=0.5)
    # in front of the wall it stays low (floor + base)
    front = Vf[Vf[:, 1] < 100 * mm]
    assert front[:, 2].max() < 3.0 + 1.0


def test_camera_backs_only_when_tile_corners_are_unknown():
    assert st.use_camera_backs(False) is True
    assert st.use_camera_backs(True) is False
    assert st.use_camera_backs(True, force_on=True) is True
    assert st.use_camera_backs(False, force_off=True) is False
