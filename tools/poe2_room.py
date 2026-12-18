"""Assemble a Path of Exile 2 room (.arm) into one mesh.

A room does not list its tiles. Each "K" slot in the room grid says which
edge types (.et) cross its four sides and which ground type (.gt) sits at
each corner; the game picks a tile (.tdt) whose edges and corner grounds
match, possibly rotated by 90-degree steps. This module does the same
matching, deterministically (first match in sorted file order).

Conventions found on 18 Dec 2026 against the Act 5 cistern rooms
(see docs/HANDOFF.md):
- .tdt sides down/right/up/left = S/E/N/W; corners down_left/down_right/
  up_right/up_left = SW/SE/NE/NW. A tile's "down" side is -y in its mesh.
- An edge type marks where a wall line CROSSES that side, not which side
  is solid; the corner grounds (black_inside_wall = behind the wall) say
  which side is solid.
- The room file's corner labels are rotated 180 degrees from the tile
  files' (room "NE" = tile "SW", and so on): with that, 38 of 40 3x3 slots
  across the six cistern rooms match a tile exactly.
- Grid row 0 is the south edge. One grid unit = one 250-unit tile: the
  .tgm header's size (u16 x, u16 y after the version byte) equals the .tdt
  size for all 110 cistern tiles, so a "3 x 3" tile is 750 x 750 units.
- Mesh frame (hypothesis, holds for 1x1 and most 3x3 tiles): the tile's
  centre sits at (125, 125), the centre of its middle 250-unit sub-tile, so a
  3 x 3 tile spans -250..500. Geometry often reaches up to ~250 past the
  tile edge on its solid side (backdrop nobody sees in game).
- Rotating a tile k steps turns it k x 90 degrees counter-clockwise about
  its centre (its S side ends up facing E after one step).

Usage:
    python tools/poe2_room.py ROOM.arm.json GAME_ROOT OUT.obj
GAME_ROOT is the folder files were extracted into (lower-case paths, as
poe_data_tools writes them); ROOM.arm.json is poe_data_tools' translation.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import struct
import sys
from dataclasses import dataclass, field

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import poe2_tgm  # noqa: E402

TILE = 250.0            # world units per tile
UNITS_PER_TILE = 1      # room grid units per 250-unit tile
MESH_CENTRE = (125.0, 125.0)   # where a tile's centre is in its own mesh frame
SIDES = ("down", "right", "up", "left")           # tdt order
SIDE_DIRS = ("S", "E", "N", "W")
CORNERS = ("down_left", "down_right", "up_right", "up_left")
CORNER_DIRS = ("SW", "SE", "NE", "NW")
ROOM_CORNER_TO_TILE = {"SW": "NE", "SE": "NW", "NE": "SW", "NW": "SE"}


# ---------------------------------------------------------------- tiles

@dataclass
class Tdt:
    path: str
    inherits: str | None = None
    tgt: str | None = None
    edges: dict = field(default_factory=dict)     # side -> et path or ""
    size: tuple = (0, 0)
    ground: dict = field(default_factory=dict)    # corner -> gt path or ""


def read_tdt(path: str) -> Tdt:
    """Tile definition, format 15 (layout as annalithic/poeformats Tdt.cs)."""
    d = open(path, "rb").read()
    _version, nchar = struct.unpack_from("<ii", d, 0)
    pos = 8 + nchar * 2

    def string_at(i: int) -> str:
        if i < 0 or i >= nchar:
            return ""
        b = 8 + i * 2
        e = b
        while e + 1 < len(d) and d[e:e + 2] != b"\0\0":
            e += 2
        return d[b:e].decode("utf-16le")

    def s() -> str:
        nonlocal pos
        (i,) = struct.unpack_from("<i", d, pos)
        pos += 4
        return string_at(i)

    def b() -> int:
        nonlocal pos
        v = d[pos]
        pos += 1
        return v

    t = Tdt(path)
    t.inherits = s() or None
    if t.inherits:
        return t
    t.tgt = s()
    s()  # feature
    t.edges = {k: s().lower() for k in SIDES}
    t.size = (b(), b())
    t.ground = {k: s().lower() for k in CORNERS}
    return t


def tgt_mesh_root(path: str) -> str:
    """The TileMeshRoot line of a .tgt (UTF-16 text)."""
    text = open(path, "rb").read().decode("utf-16")
    for line in text.splitlines():
        if line.startswith("TileMeshRoot"):
            return line.split('"')[1]
    raise ValueError(f"no TileMeshRoot in {path}")


def rotated(t: Tdt, k: int) -> tuple[dict, dict]:
    """Edges and corner grounds of tile t turned k x 90 degrees CCW,
    keyed by compass direction."""
    e = {SIDE_DIRS[(i + k) % 4]: t.edges[SIDES[i]] for i in range(4)}
    g = {CORNER_DIRS[(i + k) % 4]: t.ground[CORNERS[i]] for i in range(4)}
    return e, g


def mesh_file(game_root: str, t: Tdt) -> str | None:
    """The .tgm a tile uses, or None if its .tgt or .tgm wasn't extracted."""
    tgt = os.path.join(game_root, (t.tgt or "").lower())
    if not t.tgt or not t.tgt.lower().endswith(".tgt") or not os.path.exists(tgt):
        return None
    tgm = os.path.join(game_root, tgt_mesh_root(tgt).lower() + ".tgm")
    return tgm if os.path.exists(tgm) else None


def load_tiles(game_root: str, tile_dirs: list[str]) -> tuple[list[Tdt], list[Tdt]]:
    """(usable tiles, tiles skipped because their mesh files are missing)."""
    tiles, missing = [], []
    for d in tile_dirs:
        for f in sorted(glob.glob(os.path.join(game_root, d.lower(), "**", "*.tdt"),
                                  recursive=True)):
            t = read_tdt(f)
            if t.inherits:
                continue
            (tiles if mesh_file(game_root, t) else missing).append(t)
    return tiles, missing


# ---------------------------------------------------------------- rooms

@dataclass
class Slot:
    row: int
    col: int
    width: int
    height: int
    edges: dict      # compass -> et path ("" = none)
    ground: dict     # compass, already converted to tile convention


def room_slots(arm: dict) -> list[Slot]:
    out = []
    for r, row in enumerate(arm["grid"]):
        for c, cell in enumerate(row):
            if cell.get("kind") != "K":
                continue
            dd = cell["data"]
            edges = {e["direction"]: (e["edge"] or "").lower() for e in dd["edges"]}
            ground = {ROOM_CORNER_TO_TILE[x["direction"]]: (x.get("ground") or "").lower()
                      for x in dd.get("corners", [])}
            out.append(Slot(r, c, dd["width"], dd["height"], edges, ground))
    return out


@dataclass
class Placement:
    slot: Slot
    tile: Tdt | None
    turns: int
    exact: bool


def choose(slot: Slot, tiles: list[Tdt]) -> Placement:
    size = (slot.width, slot.height)
    loose = None
    for t in tiles:
        for k in range(4):
            tsize = t.size if k % 2 == 0 else (t.size[1], t.size[0])
            if tsize != size:
                continue
            e, g = rotated(t, k)
            if e != slot.edges:
                continue
            if g == slot.ground:
                return Placement(slot, t, k, True)
            if loose is None:
                loose = Placement(slot, t, k, False)
    return loose or Placement(slot, None, 0, False)


def turn(points: np.ndarray, k: int, centre: tuple[float, float]) -> np.ndarray:
    """Rotate x, y by k x 90 degrees counter-clockwise about centre."""
    p = points.copy()
    cx, cy = centre
    x, y = p[:, 0] - cx, p[:, 1] - cy
    for _ in range(k % 4):
        x, y = -y, x
    p[:, 0], p[:, 1] = x + cx, y + cy
    return p


def slot_centre(slot: Slot) -> tuple[float, float]:
    return ((slot.col + slot.width / 2) / UNITS_PER_TILE * TILE,
            (slot.row + slot.height / 2) / UNITS_PER_TILE * TILE)


def place_mesh(positions: np.ndarray, p: Placement) -> np.ndarray:
    """Turn the tile about its centre, then move that centre to the slot's."""
    pts = turn(positions, p.turns, MESH_CENTRE)
    cx, cy = slot_centre(p.slot)
    pts[:, 0] += cx - MESH_CENTRE[0]
    pts[:, 1] += cy - MESH_CENTRE[1]
    return pts


def assemble(arm: dict, game_root: str, tiles: list[Tdt]):
    """Returns (vertices, triangles, placements)."""
    verts, tris, placements = [], [], []
    base = 0
    for slot in room_slots(arm):
        p = choose(slot, tiles)
        placements.append(p)
        if p.tile is None:
            continue
        for m in poe2_tgm.meshes(open(mesh_file(game_root, p.tile), "rb").read()):
            verts.append(place_mesh(m.positions, p))
            tris.append(m.triangles + base)
            base += len(m.positions)
    if not verts:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=int), placements
    return np.vstack(verts), np.vstack(tris), placements


def tile_records(placements: list[Placement]) -> list[dict]:
    """What poe2_stl needs to know about each placed tile: its box in room
    units and which compass corners are behind a wall (black_inside_wall),
    after the tile's turn."""
    out = []
    for p in placements:
        s = p.slot
        box = [s.col * TILE / UNITS_PER_TILE, s.row * TILE / UNITS_PER_TILE,
               (s.col + s.width) * TILE / UNITS_PER_TILE, (s.row + s.height) * TILE / UNITS_PER_TILE]
        ground = rotated(p.tile, p.turns)[1] if p.tile else dict(s.ground)
        out.append({"tile": os.path.basename(p.tile.path) if p.tile else None,
                    "row": s.row, "col": s.col, "turns": p.turns, "exact": p.exact,
                    "box": box,
                    "corners": {k: os.path.basename(v) for k, v in sorted(ground.items())},
                    "black": sorted(k for k, v in ground.items() if v.endswith("black_inside_wall.gt"))})
    return out


def write_obj(path: str, v: np.ndarray, f: np.ndarray) -> None:
    with open(path, "w", encoding="ascii") as out:
        for x, y, z in v:
            out.write(f"v {x:.3f} {y:.3f} {z:.3f}\n")
        for a, b, c in f + 1:
            out.write(f"f {a} {b} {c}\n")


def _main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("room")
    ap.add_argument("game_root")
    ap.add_argument("out")
    ap.add_argument("--tiles", action="append",
                    default=None, help="tile folder(s) under game_root to match from")
    a = ap.parse_args()
    tiles, missing = load_tiles(a.game_root, a.tiles or ["metadata/terrain/oriath/cistern"])
    print(f"{len(tiles)} tiles usable, {len(missing)} skipped (mesh files not extracted)")
    arm = json.load(open(a.room))
    v, f, places = assemble(arm, a.game_root, tiles)
    for p in places:
        name = os.path.basename(p.tile.path) if p.tile else "NO TILE"
        print(f"slot row {p.slot.row} col {p.slot.col}: {name} turned {p.turns * 90} deg"
              f"{'' if p.exact else '  (edge-only match)'}")
    write_obj(a.out, v, f)
    side = os.path.splitext(a.out)[0] + ".tiles.json"
    with open(side, "w") as out:
        json.dump(tile_records(places), out, indent=1)
    print(f"wrote {a.out}: {len(f)} triangles; tile corners in {side}")


if __name__ == "__main__":
    _main()
