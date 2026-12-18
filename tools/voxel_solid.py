"""Turn a 'looks closed' triangle soup into one solid, watertight mesh.

Game models are built from many overlapping, open pieces that only look solid.
Thickening each piece separately makes slivers poke through neighbouring
surfaces.  Instead, this module decides for every small cube of space whether
it is inside the model, then builds a fresh surface around the inside region.

Inside test: winding numbers along rays.  Rays are cast along x, y and z,
from both ends.  Each of the six gives a vote, and a cell is inside when at
least four agree.  That vote absorbs small gaps and stray open sheets, and
overlapping pieces count as inside, unlike a simple odd/even crossing count.

Needs numpy, scipy and scikit-image.
"""
from __future__ import annotations

import numpy as np


def _axis_winding(V, F, origin, pitch, shape, axis, max_pairs=4_000_000):
    """Return (w_from_low, w_total) int16 grids for rays along `axis`."""
    a, b = [k for k in range(3) if k != axis]
    na, nb, nc = shape[a], shape[b], shape[axis]
    p0, p1, p2 = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    nrm = np.cross(p1 - p0, p2 - p0)
    sgn = np.sign(nrm[:, axis]).astype(np.int16)
    keep = sgn != 0
    p0, p1, p2, sgn = p0[keep], p1[keep], p2[keep], sgn[keep]

    # cell-centre index range each triangle covers in the (a, b) plane
    def rng(k):
        lo = np.minimum(np.minimum(p0[:, k], p1[:, k]), p2[:, k])
        hi = np.maximum(np.maximum(p0[:, k], p1[:, k]), p2[:, k])
        i0 = np.ceil((lo - origin[k]) / pitch - 0.5).astype(np.int64)
        i1 = np.floor((hi - origin[k]) / pitch - 0.5).astype(np.int64)
        # triangles wholly outside the grid end up with i1 < i0 (no cells)
        return np.maximum(i0, 0), np.minimum(i1, shape[k] - 1)

    ia0, ia1 = rng(a)
    ib0, ib1 = rng(b)
    ca = np.maximum(ia1 - ia0 + 1, 0)
    cb = np.maximum(ib1 - ib0 + 1, 0)
    cnt = ca * cb

    delta = np.zeros((na, nb, nc + 1), dtype=np.int16)
    order = np.nonzero(cnt)[0]
    csum = np.cumsum(cnt[order])
    start = 0
    while start < len(order):
        stop = int(np.searchsorted(csum, (csum[start - 1] if start else 0) + max_pairs, "right"))
        stop = max(stop, start + 1)
        t = order[start:stop]
        start = stop
        c = cnt[t]
        tri = np.repeat(t, c)
        local = np.arange(c.sum()) - np.repeat(np.cumsum(c) - c, c)
        ia = ia0[tri] + local % ca[tri]
        ib = ib0[tri] + local // ca[tri]
        xa = origin[a] + (ia + 0.5) * pitch
        xb = origin[b] + (ib + 0.5) * pitch
        A0, A1, A2 = p0[tri], p1[tri], p2[tri]
        # 2-D barycentric coordinates of the ray in the triangle's projection
        d = (A1[:, b] - A2[:, b]) * (A0[:, a] - A2[:, a]) + (A2[:, a] - A1[:, a]) * (A0[:, b] - A2[:, b])
        ok = np.abs(d) > 1e-18
        d = np.where(ok, d, 1.0)
        l0 = ((A1[:, b] - A2[:, b]) * (xa - A2[:, a]) + (A2[:, a] - A1[:, a]) * (xb - A2[:, b])) / d
        l1 = ((A2[:, b] - A0[:, b]) * (xa - A2[:, a]) + (A0[:, a] - A2[:, a]) * (xb - A2[:, b])) / d
        l2 = 1.0 - l0 - l1
        # half-open edge rule so a ray through a shared edge counts once
        inside = ok & (l0 >= 0) & (l1 >= 0) & (l2 > 0)
        if not inside.any():
            continue
        h = (l0 * A0[:, axis] + l1 * A1[:, axis] + l2 * A2[:, axis])[inside]
        ic = np.ceil((h - origin[axis]) / pitch - 0.5).astype(np.int64)
        ic = np.clip(ic, 0, nc)
        np.add.at(delta, (ia[inside], ib[inside], ic), sgn[tri][inside])
    w = np.cumsum(delta, axis=2, dtype=np.int16)
    total = w[:, :, -1:]
    w = w[:, :, :nc]
    # move the ray axis back into place
    perm = np.argsort([a, b, axis])
    return np.transpose(w, perm), np.transpose(np.broadcast_to(total, w.shape), perm)


def grid_for(V, pitch, pad=3):
    lo = V.min(0) - pad * pitch
    hi = V.max(0) + pad * pitch
    shape = tuple(int(x) for x in np.ceil((hi - lo) / pitch))
    return lo, shape


def inside_grid(V, F, pitch, lo=None, shape=None, chunk_cells=40_000_000):
    """Inside/outside for every cell.  Work is split into slabs so memory
    stays bounded however large the grid is."""
    if lo is None:
        lo, shape = grid_for(V, pitch)
    lo = np.asarray(lo, dtype=np.float64)
    votes = np.zeros(shape, dtype=np.uint8)
    for axis in range(3):
        # slab along the largest of the two other axes; each ray stays whole
        others = [k for k in range(3) if k != axis]
        c = max(others, key=lambda k: shape[k])
        per = max(1, int(chunk_cells // max(1, np.prod(shape) // shape[c])))
        for s0 in range(0, shape[c], per):
            s1 = min(shape[c], s0 + per)
            sub_lo = lo.copy()
            sub_lo[c] += s0 * pitch
            sub_shape = list(shape)
            sub_shape[c] = s1 - s0
            w, total = _axis_winding(V, F, sub_lo, pitch, tuple(sub_shape), axis)
            sl = [slice(None)] * 3
            sl[c] = slice(s0, s1)
            v = votes[tuple(sl)]
            # Ray from the low end: inside if winding > 0.  Ray from the
            # high end: crossings above the cell are total - w.  Normals
            # point outward, so entering a solid from below crosses a face
            # whose normal points down (sign -1); hence the negation.
            v += (-w > 0)
            v += ((total - w) > 0)
            del w, total
    inside = votes >= 4
    del votes
    return inside, lo


def covered_fraction(inside, lo, pitch, V, F, depth):
    """Fraction of each face's centre that, pushed `depth` behind the face,
    lands inside the solid.  Low values mean a lone open sheet."""
    p0, p1, p2 = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.cross(p1 - p0, p2 - p0)
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    c = (p0 + p1 + p2) / 3.0 - n * depth
    idx = np.floor((c - lo) / pitch).astype(np.int64)
    idx = np.clip(idx, 0, np.array(inside.shape) - 1)
    return inside[idx[:, 0], idx[:, 1], idx[:, 2]]


def _drop_small_parts(verts, faces, min_size):
    ncomp, lab = components(verts, faces)
    if ncomp <= 1:
        return verts, faces
    mn = np.full((ncomp, 3), np.inf)
    mx = np.full((ncomp, 3), -np.inf)
    np.minimum.at(mn, lab, verts)
    np.maximum.at(mx, lab, verts)
    keep_c = np.linalg.norm(mx - mn, axis=1) >= min_size
    keep_f = keep_c[lab[faces[:, 0]]]
    faces = faces[keep_f]
    used, inv = np.unique(faces.reshape(-1), return_inverse=True)
    return verts[used], inv.reshape(-1, 3)


def components(verts, faces):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(verts)
    e = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]]])
    g = coo_matrix((np.ones(len(e), dtype=np.int8), (e[:, 0], e[:, 1])), shape=(n, n))
    return connected_components(g, directed=False)


def keep_grounded(verts, faces, tol):
    """Drop pieces that do not reach the bottom of the model (cables, cut-off
    walkways): on a table they would just fall over."""
    ncomp, lab = components(verts, faces)
    if ncomp <= 1:
        return verts, faces, 0
    zmin = np.full(ncomp, np.inf)
    np.minimum.at(zmin, lab, verts[:, 2])
    ok = zmin <= verts[:, 2].min() + tol
    faces = faces[ok[lab[faces[:, 0]]]]
    used, inv = np.unique(faces.reshape(-1), return_inverse=True)
    return verts[used], inv.reshape(-1, 3), int((~ok).sum())


def simplify(verts, faces, pitch, enabled=True):
    """Remove triangles from flat areas; the surface moves by at most about
    0.4 x pitch (0.08 mm at 0.2 mm detail).  Returns (V, F, note)."""
    if not enabled:
        return verts, faces, None
    from simplify import collapse_short_edges, simplify_flat
    n0 = len(faces)
    if n0 >= 20_000:
        verts, faces = simplify_flat(verts, faces, eps=0.4 * pitch, cos_tol=0.7)
    # crumbs under 1/40 of the detail size (0.005 mm at 0.2 mm) would make
    # repair tools flag the file; removing them moves nothing you can print
    v, f = collapse_short_edges(verts, faces, tol=pitch / 40)
    return v, f, (f"simplified {n0:,} -> {len(f):,} triangles" if n0 >= 20_000 else None)


def surface_from_grid(inside, lo, pitch, min_feature=0.0, chunk_cells=40_000_000):
    """Watertight, outward-facing surface around the inside cells.

    Built in slabs along x with a small overlap for the smoothing filter;
    slabs share their boundary plane exactly, so their vertices weld."""
    from scipy import ndimage
    from skimage import measure

    if not inside.any():
        raise ValueError("nothing inside: the mesh may be open or inside-out")
    inside = np.pad(inside, 1)
    lo = np.asarray(lo, dtype=np.float64) - pitch
    nx = inside.shape[0]
    per = max(8, int(chunk_cells // max(1, inside.shape[1] * inside.shape[2])))
    margin = 4                                    # > 3 sigma of the filter
    Vs, Fs, base = [], [], 0
    s0 = 0
    while s0 < nx - 1:
        s1 = min(nx - 1, s0 + per)                # planes s0..s1 inclusive
        a0, a1 = max(0, s0 - margin), min(nx, s1 + 1 + margin)
        # light smoothing keeps sharp game edges but removes stair-steps
        field = ndimage.gaussian_filter(inside[a0:a1].astype(np.float32), 0.6)
        field = field[s0 - a0:s1 - a0 + 1]
        if field.min() < 0.5 < field.max():
            v, f, _, _ = measure.marching_cubes(field, 0.5, spacing=(pitch,) * 3)
            v[:, 0] += s0 * pitch
            Vs.append(v)
            Fs.append(f.astype(np.int64) + base)
            base += len(v)
        s0 = s1
    verts = np.vstack(Vs)
    faces = np.vstack(Fs)
    if len(Vs) > 1:                               # weld the shared planes
        key = np.round(verts / (pitch * 1e-4)).astype(np.int64)
        _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
        verts, faces = verts[first], inv.reshape(-1)[faces]
    verts = verts + lo + pitch * 0.5
    if min_feature > 0:
        verts, faces = _drop_small_parts(verts, faces, min_feature)
    p0, p1, p2 = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    if np.einsum("ij,ij->i", p0, np.cross(p1, p2)).sum() < 0:
        faces = faces[:, [0, 2, 1]]
    return verts, faces


def solidify_voxel(V, F, pitch, min_feature=0.0):
    """Return (V, F) of a watertight solid enclosing the model, in V's units."""
    inside, lo = inside_grid(V, F, pitch)
    return surface_from_grid(inside, lo, pitch, min_feature)
