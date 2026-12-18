"""Tests for room assembly, on synthetic tiles and rooms."""

import json
import os
import struct
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import poe2_room as room  # noqa: E402
from test_poe2_tgm import dolm, tile  # noqa: E402

WALL = "Metadata/Terrain/Test/wall.et"
CHAN = "Metadata/Terrain/Test/chan.gt"
BLACK = "Metadata/Terrain/black_inside_wall.gt"


def tdt_bytes(tgt, edges, size, ground, inherits=""):
    """A format-15 .tdt: string table, then string indices and bytes."""
    strings = []

    def idx(s):
        if not s:
            return -1
        pos = sum(len(x) + 1 for x in strings)
        strings.append(s)
        return pos

    fields = []
    fields.append(("i", idx(inherits)))
    if not inherits:
        fields.append(("i", idx(tgt)))
        fields.append(("i", -1))                       # feature
        for side in ("down", "right", "up", "left"):
            fields.append(("i", idx(edges.get(side, ""))))
        fields.append(("B", size[0]))
        fields.append(("B", size[1]))
        for c in ("down_left", "down_right", "up_right", "up_left"):
            fields.append(("i", idx(ground.get(c, ""))))
        fields += [("B", 0)] * 12
    table = "".join(s + "\0" for s in strings).encode("utf-16le")
    out = struct.pack("<ii", 15, len(table) // 2) + table
    for fmt, v in fields:
        out += struct.pack("<" + fmt, v)
    return out


def write_tile(root, name, edges, ground, verts, tris=((0, 1, 2),)):
    """Writes metadata/t/<name>.tdt, art/t/<name>.tgt and art/t/<name>.tgm."""
    tgt_path = f"Art/T/{name}.tgt"
    md = os.path.join(root, "metadata", "t")
    art = os.path.join(root, "art", "t")
    os.makedirs(md, exist_ok=True)
    os.makedirs(art, exist_ok=True)
    open(os.path.join(md, name + ".tdt"), "wb").write(
        tdt_bytes(tgt_path, edges, (3, 3), ground))
    open(os.path.join(art, name + ".tgt"), "wb").write(
        f'version 3\r\nSize 3 3\r\nTileMeshRoot "Art/T/{name}"\r\n'.encode("utf-16"))
    open(os.path.join(art, name + ".tgm"), "wb").write(tile(dolm(list(tris), verts)))


def k_slot(edges, corners, w=3, h=3):
    return {"kind": "K", "data": {
        "width": w, "height": h,
        "edges": [{"direction": d, "edge": edges.get(d)} for d in "NWSE"],
        "corners": [{"direction": d, "ground": corners.get(d)} for d in ("SW", "SE", "NE", "NW")],
    }}


def test_tdt_round_trip(tmp_path):
    p = tmp_path / "a.tdt"
    p.write_bytes(tdt_bytes("Art/x.tgt", {"right": WALL, "left": WALL}, (3, 3),
                            {"up_left": BLACK, "up_right": BLACK,
                             "down_left": CHAN, "down_right": CHAN}))
    t = room.read_tdt(str(p))
    assert t.tgt == "Art/x.tgt"
    assert t.size == (3, 3)
    assert t.edges == {"down": "", "right": WALL.lower(), "up": "", "left": WALL.lower()}
    assert t.ground["up_left"] == BLACK.lower()


def test_inheriting_tdt_has_no_geometry(tmp_path):
    p = tmp_path / "v.tdt"
    p.write_bytes(tdt_bytes("", {}, (0, 0), {}, inherits="Metadata/a.tdt"))
    t = room.read_tdt(str(p))
    assert t.inherits == "Metadata/a.tdt" and t.tgt is None


def test_rotation_moves_south_edge_to_east():
    t = room.Tdt("x", edges={"down": "w", "right": "", "up": "", "left": ""},
                 ground={"down_left": "a", "down_right": "b", "up_right": "c", "up_left": "d"})
    e, g = room.rotated(t, 1)
    assert e == {"E": "w", "N": "", "W": "", "S": ""}
    assert g == {"SE": "a", "NE": "b", "NW": "c", "SW": "d"}


def test_slot_centre_is_in_250_unit_tiles():
    s = room.Slot(row=3, col=6, width=3, height=3, edges={}, ground={})
    assert room.slot_centre(s) == (1875.0, 1125.0)


def test_turn_is_counter_clockwise_about_centre():
    p = np.array([[250.0, 125.0, 7.0]])           # east edge midpoint
    out = room.turn(p, 1, (125, 125))
    assert out.round(6).tolist() == [[125.0, 250.0, 7.0]]   # now north


def straight_wall_tile(root):
    # a 3 x 3 tile (750 units, mesh frame -250..500) with a wall crossing
    # it west to east, solid ("black") to the north; its one triangle sits
    # in the northern band, y 400..490
    write_tile(root, "wall_st",
               {"left": WALL, "right": WALL},
               {"down_left": CHAN, "down_right": CHAN, "up_right": BLACK, "up_left": BLACK},
               verts=[(-250, 400, 0), (500, 400, 0), (125, 490, -300)])


def test_room_corner_labels_are_turned_180_degrees(tmp_path):
    root = str(tmp_path)
    straight_wall_tile(root)
    tiles, missing = room.load_tiles(root, ["metadata/t"])
    assert len(tiles) == 1 and not missing
    # a room slot along the room's SOUTH side: wall crosses W-E, solid to the
    # south. In the room file's convention that solid ground is labelled at
    # the N corners (labels are turned 180 degrees from the tile files').
    slot_json = k_slot({"W": WALL, "E": WALL}, {"NW": BLACK, "NE": BLACK, "SW": CHAN, "SE": CHAN})
    arm = {"grid": [[slot_json]]}
    (slot,) = room.room_slots(arm)
    p = room.choose(slot, tiles)
    assert p.exact and p.turns == 2      # the tile turned so its solid side faces south


def test_assembled_tile_lands_in_its_slot(tmp_path):
    root = str(tmp_path)
    straight_wall_tile(root)
    tiles, _ = room.load_tiles(root, ["metadata/t"])
    empty = {"kind": "N"}
    south = k_slot({"W": WALL, "E": WALL}, {"NW": BLACK, "NE": BLACK, "SW": CHAN, "SE": CHAN})
    north = k_slot({"W": WALL, "E": WALL}, {"SW": BLACK, "SE": BLACK, "NW": CHAN, "NE": CHAN})
    # 3 rows of units per slot; row 0 = south
    grid = [[south] + [empty] * 2] + [[empty] * 3] * 2 + [[north] + [empty] * 2] + [[empty] * 3] * 2
    v, f, places = room.assemble({"grid": grid}, root, tiles)
    assert [p.turns for p in places] == [2, 0]
    assert all(p.exact for p in places)
    south_tri, north_tri = v[f[0]], v[f[1]]
    # the south slot spans y 0..750; turned 180 degrees its wall is at the south
    assert south_tri[:, 1].min() >= 10 - 1e-6 and south_tri[:, 1].max() <= 100 + 1e-6
    # it still spans the slot's full width, x 0..750
    assert south_tri[:, 0].min() == pytest.approx(0) and south_tri[:, 0].max() == pytest.approx(750)
    # the north slot starts at y = 750 (3 rows of 250) and keeps the tile unturned
    assert north_tri[:, 1].min() == pytest.approx(750 + 650)
    # heights come through untouched (z up)
    assert sorted(south_tri[:, 2].tolist())[-1] == 300.0


def test_missing_mesh_files_are_skipped(tmp_path):
    root = str(tmp_path)
    straight_wall_tile(root)
    os.remove(os.path.join(root, "art", "t", "wall_st.tgm"))
    tiles, missing = room.load_tiles(root, ["metadata/t"])
    assert tiles == [] and len(missing) == 1


def test_slot_without_any_tile_is_reported_not_fatal(tmp_path):
    root = str(tmp_path)
    straight_wall_tile(root)
    tiles, _ = room.load_tiles(root, ["metadata/t"])
    odd = k_slot({"N": WALL, "S": WALL, "E": WALL, "W": WALL}, {})
    v, f, places = room.assemble({"grid": [[odd]]}, root, tiles)
    assert len(f) == 0 and places[0].tile is None


def test_tile_records_give_box_and_black_corners_after_the_turn(tmp_path):
    root = str(tmp_path)
    straight_wall_tile(root)
    tiles, _ = room.load_tiles(root, ["metadata/t"])
    empty = {"kind": "N"}
    south = k_slot({"W": WALL, "E": WALL}, {"NW": BLACK, "NE": BLACK, "SW": CHAN, "SE": CHAN})
    grid = [[empty] * 3 + [south] + [empty] * 2] + [[empty] * 6] * 2
    _, _, places = room.assemble({"grid": grid}, root, tiles)
    (rec,) = room.tile_records(places)
    assert rec["tile"] == "wall_st.tdt" and rec["turns"] == 2 and rec["exact"]
    assert rec["box"] == [750.0, 0.0, 1500.0, 750.0]
    # the tile's solid (north) side turned 180 degrees: now the south corners
    assert rec["black"] == ["SE", "SW"]
