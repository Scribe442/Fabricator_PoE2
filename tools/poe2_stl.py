"""Turn an assembled PoE 2 room (OBJ from poe2_room.py) into a printable STL.

Steps, the same as Fabricator_DarkTide's level tiles, using the shared core
(voxel_solid, tile_features), which this file never edits:
1. Crop: a box in PoE units (default: the whole room footprint) and a
   height window from a little under the floor to the top of the walls.
   Every triangle still counts for inside/outside; the grid does the cutting.
2. Scale: PoE mesh units to mm at 1:56 (see UNIT_M below).
3. Inside/outside grid (core), base plate up to the floor (core). Base rule
   (Gord, 18 Dec): the base is BASE_MM thick under the lowest printed detail
   (the floor, or the lowest geometry in the box if higher); everything below
   the floor is buried in it.
4. Solid walls (this file, needs the .tiles.json from poe2_room.py):
   behind every wall, solid from the base to the top, out to the tile edge.
   Hidden backs (this file): air the fixed PoE camera can never see is
   filled for HIDDEN_BACK_MM behind the geometry in front of it, and below
   that straight down to the plate.
5. Surface (core), drop floating bits (core), simplify (core), binary STL.

Scale (decision, 18 Dec 2026, unverified): PoE's game "units" put 23 to a
tile and roughly 10 to a metre; a tile is 250 mesh units, so one mesh unit
is 2.3 m / 250 = 9.2 mm in the world. Change UNIT_M if a measured
reference (a door, stairs, a character) says otherwise.

Camera (decision, unverified): azimuth CAMERA_AZIMUTH_DEG is the compass
direction the camera sits in, seen from the scene (0 = +x, 90 = +y);
elevation CAMERA_ELEVATION_DEG above the ground.
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))

UNIT_M = 2.3 / 250.0
SCALE = 56.0
HIDDEN_BACK_MM = 4.0
BASE_MM = 3.0                  # solid base under the lowest printed detail
SHARED_TOP_UNITS = 450.0       # Gord, 18 Dec: every tile cut flat here (~132 mm at --floor -335)
CAMERA_AZIMUTH_DEG = 225.0     # camera south-west of the scene, looking north-east
CAMERA_ELEVATION_DEG = 50.0


def mm_per_unit(scale: float = SCALE, unit_m: float = UNIT_M) -> float:
    return unit_m * 1000.0 / scale


def read_obj(path: str):
    V, F = [], []
    with open(path) as f:
        for line in f:
            if line.startswith("v "):
                V.append([float(x) for x in line.split()[1:4]])
            elif line.startswith("f "):
                F.append([int(x.split("/")[0]) - 1 for x in line.split()[1:4]])
    return np.array(V, dtype=np.float64), np.array(F, dtype=np.int64)


def floor_level(V, F, box):
    """Height with the most upward-facing area inside the box (PoE units)."""
    T = V[F]
    c = T.mean(1)
    inb = (c[:, 0] >= box[0]) & (c[:, 0] <= box[2]) & (c[:, 1] >= box[1]) & (c[:, 1] <= box[3])
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    area = np.linalg.norm(n, axis=1) / 2
    up = inb & (n[:, 2] > 0.9 * np.linalg.norm(n, axis=1))
    if not up.any():
        return float(c[inb, 2].min()) if inb.any() else float(V[:, 2].min())
    z = np.round(c[up, 2] / 5) * 5
    vals, inv = np.unique(z, return_inverse=True)
    w = np.bincount(inv, weights=area[up])
    return float(vals[np.argmax(w)])


def camera_seen(air: np.ndarray, pitch: float, azimuth_deg: float, elevation_deg: float) -> np.ndarray:
    """Air cells from which the camera direction is clear all the way out of
    the grid. Swept layer by layer from the top: a cell is seen when it is
    air and the cell one layer up along the camera ray is seen. Rays that
    leave through the sides count as seen (open beyond the crop)."""
    nx, ny, nz = air.shape
    az, el = np.radians(azimuth_deg), np.radians(elevation_deg)
    # horizontal travel (cells) per cell of height, towards the camera
    sx = np.cos(az) / np.tan(el)
    sy = np.sin(az) / np.tan(el)
    seen = np.zeros_like(air)
    seen[:, :, nz - 1] = air[:, :, nz - 1]
    for k in range(nz - 2, -1, -1):
        up = nz - 1 - k          # layers below the top
        dx = int(round(up * sx)) - int(round((up - 1) * sx))
        dy = int(round(up * sy)) - int(round((up - 1) * sy))
        src = np.ones((nx, ny), dtype=bool)        # off the grid: open
        xs0, xs1 = max(0, dx), min(nx, nx + dx)
        ys0, ys1 = max(0, dy), min(ny, ny + dy)
        if xs0 < xs1 and ys0 < ys1:
            src[xs0 - dx:xs1 - dx, ys0 - dy:ys1 - dy] = seen[xs0:xs1, ys0:ys1, k + 1]
        seen[:, :, k] = air[:, :, k] & src
    return seen


def add_hidden_backs(inside: np.ndarray, pitch: float, plate_cells: int,
                     back_mm: float = HIDDEN_BACK_MM,
                     azimuth_deg: float = CAMERA_AZIMUTH_DEG,
                     elevation_deg: float = CAMERA_ELEVATION_DEG) -> int:
    """Fill, in place, hidden air within back_mm of the solid, then hidden
    air straight below those cells down to the plate. Returns cells added."""
    from scipy import ndimage

    hidden = ~inside & ~camera_seen(~inside, pitch, azimuth_deg, elevation_deg)
    r = max(1, int(round(back_mm / pitch)))
    near = ndimage.maximum_filter(inside, size=2 * r + 1)
    back = hidden & near
    # straight down: every hidden cell under a back cell in its column
    below = np.flip(np.logical_or.accumulate(np.flip(back, axis=2), axis=2), axis=2)
    fill = hidden & below
    fill[:, :, :plate_cells] = False
    n = int(fill.sum())
    inside |= fill
    return n


CORNER_XY = {"SW": (0, 1), "SE": (2, 1), "NE": (2, 3), "NW": (0, 3)}   # indices into box


def corner_point(box, corner, inset):
    """A point inset from a box corner towards the box centre (same units)."""
    x, y = box[CORNER_XY[corner][0]], box[CORNER_XY[corner][1]]
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return x + np.sign(cx - x) * inset, y + np.sign(cy - y) * inset


def solid_walls(inside, glo, pitch, records, mm, inset_mm=3.0, close_mm=2.0,
                wall_cells=2):
    """Solid-wall rule (Gord, 18 Dec): everything behind the walls becomes
    solid from the base to the top, out to the tile edge.

    Walls are the columns that are solid in the top wall_cells layers (the
    shared top cut). Small gaps (close_mm) are closed. Each tile's
    black_inside_wall corners seed a flood of the open columns; a flooded
    region that also holds a tile's open-ground corner has leaked through a
    gap in the wall and is left alone. Fills, in place, every column of the
    remaining regions. Returns (cells added, notes)."""
    from scipy import ndimage

    nx, ny, nz = inside.shape
    barrier = inside[:, :, nz - wall_cells:].any(axis=2)
    r = max(1, int(round(close_mm / pitch)))
    # the grid's last row/column can stick out past the crop where the
    # walls stop: carry the walls out to the grid border so the flood can't
    # slip round a wall's end
    b = min(r + 1, nx // 2, ny // 2)
    barrier[:b, :] |= barrier[b:b + 1, :]
    barrier[-b:, :] |= barrier[-b - 1:-b, :]
    barrier[:, :b] |= barrier[:, b:b + 1]
    barrier[:, -b:] |= barrier[:, -b - 1:-b]
    padded = np.pad(barrier, r + 1, mode="edge")
    barrier = ndimage.binary_closing(padded, structure=np.ones((2 * r + 1, 2 * r + 1)))[r + 1:-r - 1, r + 1:-r - 1]
    lab, _ = ndimage.label(~barrier)

    def label_at(pt):
        i = int((pt[0] - glo[0]) / pitch)
        j = int((pt[1] - glo[1]) / pitch)
        if 0 <= i < nx and 0 <= j < ny:
            return int(lab[i, j])
        return None

    seeds, guards, notes = set(), set(), []
    inset = inset_mm / mm
    for rec in records:
        for corner in ("SW", "SE", "NE", "NW"):
            pt = corner_point(rec["box"], corner, inset)
            L = label_at((pt[0] * mm, pt[1] * mm))
            if not L:                       # outside the crop, or on the wall itself
                continue
            (seeds if corner in rec.get("black", []) else guards).add(L)
    leaked = seeds & guards
    if leaked:
        notes.append(f"solid walls: {len(leaked)} region(s) skipped, they reach open ground "
                     "(gap in a wall below the top)")
    fill = np.isin(lab, sorted(seeds - guards))
    n = int((fill[:, :, None] & ~inside).sum())
    inside[fill, :] = True
    notes.append(f"solid walls: {n * pitch ** 3 / 1000:.1f} cm3 added behind the walls")
    return n, notes


def write_stl(path: str, V: np.ndarray, F: np.ndarray, header: str = "") -> None:
    T = V[F].astype(np.float32)
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    rec = np.zeros(len(F), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"], rec["v"] = n, T
    head = header.encode("ascii", "replace")[:80]
    if head[:5].lower() == b"solid":
        head = (b"_" + head)[:80]
    with open(path, "wb") as f:
        f.write(head.ljust(80, b" "))
        f.write(struct.pack("<I", len(F)))
        f.write(rec.tobytes())


def audit(V, F):
    """Edge check: boundary (open) and non-manifold edge counts."""
    e = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    _, cnt = np.unique(e, axis=0, return_counts=True)
    return {"triangles": int(len(F)), "open_edges": int((cnt == 1).sum()),
            "nonmanifold_edges": int((cnt > 2).sum()),
            "size_mm": [round(float(x), 1) for x in V.max(0) - V.min(0)]}


def fill_diagonal_contacts(inside: np.ndarray, max_passes: int = 10) -> int:
    """Two solid cells touching only along an edge make a non-manifold edge
    in the surface; fill one of the two empty cells. (Same idea as
    Darktide's grid_fixes.py, which is not part of the shared core.)"""
    added = 0
    for _ in range(max_passes):
        n = 0
        for a, b in ((0, 1), (0, 2), (1, 2)):
            def s(da, db):
                sl = [slice(None)] * 3
                sl[a] = slice(da, inside.shape[a] - 1 + da)
                sl[b] = slice(db, inside.shape[b] - 1 + db)
                return tuple(sl)
            p00, p11, p10, p01 = inside[s(0, 0)], inside[s(1, 1)], inside[s(1, 0)], inside[s(0, 1)]
            one = p00 & p11 & ~p10 & ~p01
            other = p10 & p01 & ~p00 & ~p11
            if one.any():
                inside[s(1, 0)] |= one
                n += int(one.sum())
            if other.any():
                inside[s(0, 0)] |= other
                n += int(other.sum())
        added += n
        if not n:
            break
    return added


def lowest_detail(V, F, box, floor):
    """Lowest printed height in PoE units: the floor (everything under it is
    buried in the base), or the lowest geometry in the box if that is higher."""
    T = V[F]
    c = T.mean(1)
    inb = (c[:, 0] >= box[0]) & (c[:, 0] <= box[2]) & (c[:, 1] >= box[1]) & (c[:, 1] <= box[3])
    if not inb.any():
        return float(floor)
    return max(float(floor), float(T[inb][:, :, 2].min()))


def base_levels(detail_units, mm, base_mm=BASE_MM):
    """Base rule (Gord, 18 Dec): one solid base of base_mm under the whole
    tile, its top at the lowest printed detail. Returns (bottom_mm, top_mm)."""
    top_mm = detail_units * mm
    return top_mm - base_mm, top_mm


def build(V, F, box, scale=SCALE, base_mm=BASE_MM, pitch_mm=0.4,
          max_cells=80_000_000, hidden_backs=True, floor=None, top=None, tiles=None,
          azimuth_deg=CAMERA_AZIMUTH_DEG,
          elevation_deg=CAMERA_ELEVATION_DEG, log=print):
    """Returns (V_mm, F, report). box = (x0, y0, x1, y1) in PoE units."""
    import tile_features as tf
    import voxel_solid as vx

    mm = mm_per_unit(scale)
    if floor is None:
        floor = floor_level(V, F, box)
    T = V[F]
    c = T.mean(1)
    inb = (c[:, 0] >= box[0]) & (c[:, 0] <= box[2]) & (c[:, 1] >= box[1]) & (c[:, 1] <= box[3])
    if top is None:
        top = float(T[inb][:, :, 2].max()) if inb.any() else floor + 100
    detail = lowest_detail(V, F, box, floor)
    base_bottom_mm, plate_top_mm = base_levels(detail, mm, base_mm)
    Vm = V * mm
    lo = np.array([box[0] * mm, box[1] * mm, base_bottom_mm])
    hi = np.array([box[2] * mm, box[3] * mm, top * mm])
    pitch = pitch_mm
    shape = tuple(int(x) for x in np.ceil((hi - lo) / pitch))
    notes = []
    if np.prod(shape) > max_cells:
        pitch *= (np.prod(shape) / max_cells) ** (1 / 3)
        shape = tuple(int(x) for x in np.ceil((hi - lo) / pitch))
        notes.append(f"detail lowered to {pitch:.2f} mm to stay under {max_cells:,} cells")
    log(f"grid {shape} at {pitch:.3f} mm")
    inside, glo = vx.inside_grid(Vm, F, pitch, lo, shape)
    tf.add_base_plate(inside, glo, pitch, plate_top_mm, gap_mm=0.3)
    plate_cells = int(np.searchsorted(glo[2] + (np.arange(shape[2]) + 0.5) * pitch,
                                      plate_top_mm, side="right"))
    if tiles:
        _, wall_notes = solid_walls(inside, glo, pitch, tiles, mm)
        notes += wall_notes
    if hidden_backs:
        n = add_hidden_backs(inside, pitch, plate_cells, azimuth_deg=azimuth_deg,
                             elevation_deg=elevation_deg)
        notes.append(f"hidden backs: {n * pitch ** 3 / 1000:.1f} cm3 added")
    fill_diagonal_contacts(inside)
    Vf, Ff = vx.surface_from_grid(inside, glo, pitch, min_feature=1.5)
    Vf, Ff, dropped = vx.keep_grounded(Vf, Ff, tol=2 * pitch)
    if dropped:
        notes.append(f"removed {dropped} floating part(s)")
    Vf, Ff, msg = vx.simplify(Vf, Ff, pitch)
    if msg:
        notes.append(msg)
    Vf = Vf - Vf.min(0)
    rep = {"box_units": list(box), "floor_units": floor, "top_units": top,
           "lowest_detail_units": detail, "base_mm": base_mm,
           "scale": f"1:{scale:g}", "mm_per_unit": round(mm, 5), "voxel_mm": round(pitch, 3),
           "hidden_backs": hidden_backs, "solid_walls": bool(tiles), "camera": [azimuth_deg, elevation_deg],
           "notes": notes, **audit(Vf, Ff)}
    return Vf, Ff, rep


def use_camera_backs(has_tiles: bool, force_on: bool = False, force_off: bool = False) -> bool:
    """Camera-based hidden backs are the fallback for when the tile corners
    are not known. With them known, the solid-wall rule covers the hidden
    side, and the camera fill would only clog the room side (a table has no
    fixed camera). --hidden-backs / --no-hidden-backs override."""
    if force_off:
        return False
    return force_on or not has_tiles


def make_parser():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("obj")
    ap.add_argument("out_stl")
    ap.add_argument("--box", required=True, help="x0,y0,x1,y1 in PoE units")
    ap.add_argument("--scale", type=float, default=SCALE, help="56 means 1:56")
    ap.add_argument("--voxel-mm", type=float, default=0.4)
    ap.add_argument("--max-cells", type=int, default=80_000_000)
    ap.add_argument("--no-hidden-backs", action="store_true")
    ap.add_argument("--hidden-backs", action="store_true",
                    help="camera-based backs even when the solid-wall rule runs (default: only "
                         "without tile corners)")
    ap.add_argument("--top", type=float, default=SHARED_TOP_UNITS,
                    help="cut everything flat at this height, PoE units (default: the shared "
                         "%(default)g, so a second board can sit on top). --no-top: no cut")
    ap.add_argument("--no-top", action="store_true", help="do not cut the top")
    ap.add_argument("--floor", type=float,
                    help="plate top in PoE units (default: the height with most upward area; "
                         "cistern pits make that the pit bottom, -1480)")
    ap.add_argument("--tiles", help="tile corners from poe2_room.py (default: OBJ_STEM.tiles.json "
                                    "beside the OBJ, if there) for the solid-wall rule")
    ap.add_argument("--no-solid-walls", action="store_true")
    ap.add_argument("--base-mm", type=float, default=BASE_MM,
                    help="solid base under the lowest printed detail (default 3 mm)")
    ap.add_argument("--camera-azimuth", type=float, default=CAMERA_AZIMUTH_DEG)
    ap.add_argument("--camera-elevation", type=float, default=CAMERA_ELEVATION_DEG)
    return ap


def _main():
    a = make_parser().parse_args()
    if a.no_top:
        a.top = None
    V, F = read_obj(a.obj)
    tiles = None
    side = a.tiles or os.path.splitext(a.obj)[0] + ".tiles.json"
    if not a.no_solid_walls and os.path.exists(side):
        tiles = json.load(open(side))
    box = tuple(float(x) for x in a.box.split(","))
    Vf, Ff, rep = build(V, F, box, scale=a.scale, pitch_mm=a.voxel_mm, max_cells=a.max_cells,
                        hidden_backs=use_camera_backs(bool(tiles), a.hidden_backs, a.no_hidden_backs), floor=a.floor, base_mm=a.base_mm, tiles=tiles, top=a.top, azimuth_deg=a.camera_azimuth,
                        elevation_deg=a.camera_elevation)
    write_stl(a.out_stl, Vf, Ff, f"Fabricator_PoE2 {os.path.basename(a.obj)} 1:{a.scale:g}")
    with open(os.path.splitext(a.out_stl)[0] + ".json", "w") as f:
        json.dump(rep, f, indent=1)
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    _main()
