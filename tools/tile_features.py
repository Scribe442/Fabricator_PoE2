"""Tabletop features worked directly in the voxel grid.

joins:     holes in the cut edges of a tile for pins or magnets.  Hole
           positions are fixed to the level's grid (pins: two per 10 m cell
           edge; magnets: three), so any two tiles cut on grid lines line up,
           whatever their size.
overhangs: finds solid that would print over thin air: cells with nothing
           in the 3 x 3 cells below them, further than the bridging limit
           from anything that is supported.
"""
from __future__ import annotations

import numpy as np

JOINS = {
    # diameter mm, depth mm, positions along each 10 m cell edge (fractions).
    # Sizes are 0.2 mm over nominal for a push fit on a well-calibrated printer.
    "pins": (3.2, 8.0, (0.25, 0.75)),             # 3 mm dowels, 16 mm long
    # two stacked 6 x 2 mm disc magnets (4.02 mm).  5.0 mm deep, not 4.2: on the
    # first coupon (Orca, Creality Hi, no supports) the stack stopped ~0.85 mm
    # short of the back wall while the opening gripped tightly, so the extra
    # depth is for the back of a printed pocket, not for the magnets.
    "magnets": (6.2, 5.0, (1 / 6, 0.5, 5 / 6)),
}


def join_positions(box_mm, cell_mm, origin_mm, fractions=(0.25, 0.75)):
    """Hole centres along each cut edge, as (side, along-coordinate) pairs.
    side: 'x0', 'x1' (edges at fixed x) or 'y0', 'y1' (fixed y)."""
    x0, y0, x1, y1 = box_mm
    out = []

    def quarter_points(a0, a1, org):
        pts = []
        k0 = int(np.floor((a0 - org) / cell_mm)) - 1
        k1 = int(np.ceil((a1 - org) / cell_mm)) + 1
        for k in range(k0, k1 + 1):
            for f in fractions:
                p = org + (k + f) * cell_mm
                if a0 + 3 <= p <= a1 - 3:
                    pts.append(p)
        return pts

    for y in quarter_points(y0, y1, origin_mm[1]):
        out += [("x0", y), ("x1", y)]
    for x in quarter_points(x0, x1, origin_mm[0]):
        out += [("y0", x), ("y1", x)]
    return out


def carve_hole(inside, lo, pitch, side, along, z_mm, dia, depth, face_mm, need_solid=True):
    """One horizontal hole into a vertical face.  side: 'x0'/'x1' (face at
    fixed x, hole runs along x) or 'y0'/'y1'.  Returns True if cut."""
    r = dia / 2
    nx, ny, nz = inside.shape
    cx = lo[0] + (np.arange(nx) + 0.5) * pitch
    cy = lo[1] + (np.arange(ny) + 0.5) * pitch
    cz = lo[2] + (np.arange(nz) + 0.5) * pitch
    kz = np.nonzero(np.abs(cz - z_mm) <= r + 1.2 + pitch)[0]
    inward = 1 if side.endswith("0") else -1
    if side.startswith("x"):
        depth_c, along_c = cx, cy
    else:
        depth_c, along_c = cy, cx
    ka = np.nonzero(np.abs(along_c - along) <= r + 1.2 + pitch)[0]
    kd = np.nonzero(((depth_c - face_mm) * inward >= -pitch) & ((depth_c - face_mm) * inward <= depth))[0]
    kd = kd[::inward]                                 # nearest the face first
    if len(kz) == 0 or len(ka) == 0 or len(kd) == 0:
        return False
    A, Z = np.meshgrid(along_c[ka], cz[kz], indexing="ij")
    d2 = (A - along) ** 2 + (Z - z_mm) ** 2
    disk = d2 <= r * r
    ring = d2 <= (r + 1.2) ** 2
    if side.startswith("x"):
        sub = inside[np.ix_(kd, ka, kz)]              # depth, along, z
    else:
        sub = np.moveaxis(inside[np.ix_(ka, kd, kz)], 1, 0)
    if need_solid and not sub[: max(1, int(1.0 / pitch))][:, ring].all():
        return False
    sub[:, disk] = False
    if side.startswith("x"):
        inside[np.ix_(kd, ka, kz)] = sub
    else:
        inside[np.ix_(ka, kd, kz)] = np.moveaxis(sub, 0, 1)
    return True


def carve_joins(inside, lo, pitch, box_mm, cell_mm, origin_mm, z_mm, kind):
    """Cut horizontal holes into the cut faces of the tile.  z_mm: height of
    the hole centre (middle of the base slab).  Holes are only made where
    the edge is solid all round the hole, so open edges are left alone.
    Returns the number of holes made."""
    dia, depth, fractions = JOINS[kind]
    faces = {"x0": box_mm[0], "x1": box_mm[2], "y0": box_mm[1], "y1": box_mm[3]}
    made = 0
    for side, along in join_positions(box_mm, cell_mm, origin_mm, fractions):
        made += carve_hole(inside, lo, pitch, side, along, z_mm, dia, depth, faces[side])
    return made


def find_overhangs(inside, lo, pitch, limit_mm=8.0, min_area_mm2=4.0, step=2):
    """Regions printed over air further than limit_mm from support.

    A solid cell is 'supported' if any of the 3 x 3 cells under it is solid
    (that also accepts slopes down to 45 degrees).  For unsupported cells,
    the distance to the nearest supported solid cell in the same layer is
    measured; beyond limit_mm the printer would be bridging or cantilevering
    too far.  Works on a grid coarsened by `step` for speed.
    Returns (regions, flagged grid, its cell size); regions are dicts with
    centre_mm, size_mm, area_mm2."""
    from scipy import ndimage

    g = inside
    if step > 1:
        sx, sy, sz = (s // step * step for s in g.shape)
        g = g[:sx, :sy, :sz].reshape(sx // step, step, sy // step, step, sz // step, step).any(axis=(1, 3, 5))
    p = pitch * step
    below = np.zeros_like(g)
    below[:, :, 1:] = g[:, :, :-1]
    below = ndimage.maximum_filter(below, size=(3, 3, 1))
    unsupported = g & ~below
    unsupported[:, :, 0] = False                    # the bed supports the bottom
    flagged = np.zeros_like(g)
    for k in np.nonzero(unsupported.any(axis=(0, 1)))[0]:
        anchored = g[:, :, k] & ~unsupported[:, :, k]
        if not anchored.any():
            dist = np.full(anchored.shape, np.inf)
        else:
            dist = ndimage.distance_transform_edt(~anchored) * p
        flagged[:, :, k] = unsupported[:, :, k] & (dist > limit_mm)
    lab, n = ndimage.label(flagged, structure=np.ones((3, 3, 3)))
    regions = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        if sl is None:
            continue
        m = lab[sl] == i
        area = m.sum() * p * p
        if area < min_area_mm2:
            continue
        idx = np.argwhere(m) + [s.start for s in sl]
        mn = idx.min(0) * p + lo
        mx = (idx.max(0) + 1) * p + lo
        regions.append({"centre_mm": [round(float(v), 1) for v in (mn + mx) / 2],
                        "size_mm": [round(float(v), 1) for v in mx - mn],
                        "area_mm2": round(float(area), 1)})
    regions.sort(key=lambda r: -r["area_mm2"])
    return regions, flagged, p


def add_base_plate(inside, lo, pitch, top_mm, gap_mm):
    """Make everything up to top_mm solid, then close air gaps of up to
    gap_mm between that plate and a floor sitting just above it, so floors
    print solid instead of as hollow bridges."""
    cz = lo[2] + (np.arange(inside.shape[2]) + 0.5) * pitch
    top = int(np.searchsorted(cz, top_mm, side="right"))
    inside[:, :, :top] = True
    gap = int(np.ceil(gap_mm / pitch))
    above = inside[:, :, top:top + gap + 1]          # a view: edits land in inside
    if above.shape[2]:
        hit = above.any(axis=2)
        first = np.argmax(above, axis=2)             # cells of air before the floor
        fill = hit & (first > 0)
        k = np.arange(above.shape[2])[None, None, :]
        above |= fill[:, :, None] & (k < first[:, :, None])
