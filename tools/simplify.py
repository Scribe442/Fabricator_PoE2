"""Shrink meshes without changing their shape (numpy only).

The voxel step covers every surface in small, even triangles, so a flat wall
the size of a hand carries hundreds of thousands of them.  This collapses
edges wherever the surface stays put:

  * every vertex carries an error quadric: the original surface planes it
    stands for, area weighted.  A collapse of v onto a neighbour u is allowed
    only if u lies within `eps` (RMS) of all of them, and within `eps` of
    each current face around v.  Because the quadrics accumulate, many small
    collapses on a curved surface cannot add up to a large drift.
  * so vertices inside flat areas go, and so do vertices along straight
    edges and creases (u further along the same line), while corners and
    curves keep their vertices
  * a collapse that would flip or crush a triangle is skipped
  * a collapse that would join two separate sheets is skipped (the edge must
    have exactly two shared neighbours), so closed meshes stay closed
  * collapses are done in batches of vertices far enough apart not to
    interfere, pass after pass until (almost) nothing more can go

A flat rectangle ends up as a handful of triangles.
"""
from __future__ import annotations

import numpy as np


def _face_normals(V, F):
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    a = np.linalg.norm(n, axis=1)
    return n / np.maximum(a, 1e-30)[:, None], a / 2


def _edges(F, nv):
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    lo = np.minimum(e[:, 0], e[:, 1])
    hi = np.maximum(e[:, 0], e[:, 1])
    k = np.unique(lo * nv + hi)
    return np.stack([k // nv, k % nv], axis=1)


def _compact(V, F):
    used = np.zeros(len(V), dtype=bool)
    used[F.reshape(-1)] = True
    newid = np.cumsum(used) - 1
    return V[used], newid[F]


def _expand(starts, counts):
    tot = int(counts.sum())
    return np.repeat(starts, counts) + (np.arange(tot) - np.repeat(np.cumsum(counts) - counts, counts))


def _plane_quadrics(V, F, fn, fa):
    """Per-vertex sum of area-weighted plane quadrics (nv, 4, 4) and weights."""
    d = -np.einsum("ij,ij->i", fn, V[F[:, 0]])
    p = np.hstack([fn, d[:, None]])
    K = p[:, :, None] * p[:, None, :] * fa[:, None, None]
    Q = np.zeros((len(V), 4, 4))
    W = np.zeros(len(V))
    for c in range(3):
        np.add.at(Q, F[:, c], K)
        np.add.at(W, F[:, c], fa)
    return Q, W


def simplify_flat(V, F, eps, cos_tol=0.7, max_passes=400, min_gain=0.001, rng_seed=0,
                  log=None, chunk=150_000):
    """Return (V, F) with removable vertices collapsed away.  eps: allowed
    deviation (same units as V).  cos_tol: only vertices whose faces all
    have a normal within this cosine of their mean are considered (this
    keeps sharp corners and saves work)."""
    V = np.asarray(V, dtype=np.float64)
    F = np.asarray(F, dtype=np.int64)
    rng = np.random.default_rng(rng_seed)
    start = len(F)
    fn, fa = _face_normals(V, F)
    Q, W = _plane_quadrics(V, F, fn, fa)
    eps2 = eps * eps
    stuck = np.zeros(len(V), dtype=bool)
    for it in range(max_passes):
        nv = len(V)
        fn, fa = _face_normals(V, F)
        # vertex -> faces (CSR)
        vf_v = F.reshape(-1)
        vf_f = np.repeat(np.arange(len(F)), 3)
        o = np.argsort(vf_v, kind="stable")
        vf_v, vf_f = vf_v[o], vf_f[o]
        vstart = np.searchsorted(vf_v, np.arange(nv + 1))
        deg = np.diff(vstart)

        mean = np.zeros((nv, 3))
        np.add.at(mean, vf_v, fn[vf_f] * fa[vf_f, None])
        mean /= np.maximum(np.linalg.norm(mean, axis=1), 1e-30)[:, None]
        cosv = np.einsum("ij,ij->i", fn[vf_f], mean[vf_v])
        worst_cos = np.ones(nv)
        np.minimum.at(worst_cos, vf_v, cosv)

        E = _edges(F, nv)
        a, b = E[:, 0], E[:, 1]
        nbr_v = np.concatenate([a, b])
        nbr_w = np.concatenate([b, a])
        o = np.argsort(nbr_v, kind="stable")
        nbr_v, nbr_w = nbr_v[o], nbr_w[o]
        nstart = np.searchsorted(nbr_v, np.arange(nv + 1))

        cand = (deg >= 3) & (worst_cos >= cos_tol) & ~stuck
        if not cand.any():
            break
        # independent set first: no other chosen vertex within two steps, so
        # collapses never share a triangle or a target's neighbourhood
        key = np.full(nv, -1.0)
        cidx = np.nonzero(cand)[0]
        key[cidx] = rng.random(len(cidx))
        ring1 = key.copy()
        np.maximum.at(ring1, a, key[b])
        np.maximum.at(ring1, b, key[a])
        ring2 = ring1.copy()
        np.maximum.at(ring2, a, ring1[b])
        np.maximum.at(ring2, b, ring1[a])
        chosen = cidx[ring2[cidx] <= key[cidx]]

        # best valid target for each chosen vertex, evaluated in chunks
        best_u = np.full(nv, -1)
        for c0 in range(0, len(chosen), chunk):
            cv = chosen[c0:c0 + chunk]
            cnt = nstart[cv + 1] - nstart[cv]
            pv = np.repeat(cv, cnt)
            pu = nbr_w[_expand(nstart[cv], cnt)]
            pid = np.arange(len(pv))

            # link condition: v and u share exactly two neighbours
            cu_cnt = nstart[pu + 1] - nstart[pu]
            own_u = np.repeat(pid, cu_cnt)
            w_u = nbr_w[_expand(nstart[pu], cu_cnt)]
            cv_cnt = nstart[pv + 1] - nstart[pv]
            own_v = np.repeat(pid, cv_cnt)
            w_v = nbr_w[_expand(nstart[pv], cv_cnt)]
            common = np.bincount(own_v[np.isin(own_v * nv + w_v, own_u * nv + w_u)],
                                 minlength=len(pv))
            ok = common == 2

            # accumulated error: u against every original plane v and u stand for
            h = np.hstack([V[pu], np.ones((len(pu), 1))])
            Qs = Q[pv] + Q[pu]
            err = np.einsum("ni,nij,nj->n", h, Qs, h) / np.maximum(W[pv] + W[pu], 1e-30)
            ok &= err <= eps2

            # triangles around v (not containing u): u near each one's plane,
            # orientation kept, no slivers
            dv = deg[pv]
            fo = np.repeat(pid, dv)
            fidx = vf_f[_expand(vstart[pv], dv)]
            tri = F[fidx]
            has_u = (tri == pu[fo][:, None]).any(1)
            dist = np.abs(np.einsum("ij,ij->i", fn[fidx], V[pu[fo]] - V[pv[fo]]))
            tri2 = np.where(tri == pv[fo][:, None], pu[fo][:, None], tri)
            n2, a2 = _face_normals(V, tri2)
            good = has_u | ((dist <= eps) & (np.einsum("ij,ij->i", n2, fn[fidx]) > 0.95)
                            & (a2 > 1e-4 * eps2))
            ok &= np.bincount(fo[~good], minlength=len(pv)) == 0

            # among valid options, the lowest error, then the shortest edge
            plen = np.linalg.norm(V[pv] - V[pu], axis=1)
            score = np.where(ok, err, np.inf)
            o = np.lexsort((plen, score, pv))
            pv, pu, score = pv[o], pu[o], score[o]
            first = np.r_[True, pv[1:] != pv[:-1]] if len(pv) else np.zeros(0, bool)
            sel = first & np.isfinite(score)
            best_u[pv[sel]] = pu[sel]

        cv = chosen[best_u[chosen] >= 0]
        stuck[chosen[best_u[chosen] < 0]] = True       # retried once their area changes
        if len(cv) == 0:
            if not ((deg >= 3) & (worst_cos >= cos_tol) & ~stuck).any():
                break
            continue
        cu = best_u[cv]
        # anything within two steps of a collapse may be removable now
        t = np.zeros(nv, dtype=bool)
        t[cv] = t[cu] = True
        for _ in range(2):
            t2 = t.copy()
            t2[a[t[b]]] = True
            t2[b[t[a]]] = True
            t = t2
        stuck[t] = False

        np.add.at(Q, cu, Q[cv])
        np.add.at(W, cu, W[cv])
        remap = np.arange(nv)
        remap[cv] = cu
        F = remap[F]
        F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])]
        used = np.zeros(nv, dtype=bool)
        used[F.reshape(-1)] = True
        newid = np.cumsum(used) - 1
        V, Q, W, F = V[used], Q[used], W[used], newid[F]
        stuck = stuck[used]
        if log:
            log(f"  pass {it + 1}: {len(F):,} triangles")
        if len(cv) < min_gain * nv:
            break
    if log:
        log(f"  simplified {start:,} -> {len(F):,} triangles")
    return V, F


def collapse_short_edges(V, F, tol, max_passes=50):
    """Remove crumbs: collapse every edge shorter than `tol` onto one of its
    ends, so near-zero-area triangles disappear.  Marching cubes leaves a
    few wherever the surface passes almost through a grid point; repair
    tools (e.g. 3D Builder) merge their corners and then report the file as
    needing repair.  The surface moves by less than `tol`.  An edge is only
    collapsed if its ends share exactly two neighbours, so closed meshes
    stay closed."""
    V = np.asarray(V, dtype=np.float64)
    F = np.asarray(F, dtype=np.int64)
    for _ in range(max_passes):
        nv = len(V)
        E = _edges(F, nv)
        L = np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1)
        short = E[L < tol]
        if len(short) == 0:
            break
        short = short[np.argsort(L[L < tol], kind="stable")]       # shortest first
        a_, b_ = np.concatenate([E[:, 0], E[:, 1]]), np.concatenate([E[:, 1], E[:, 0]])
        o = np.argsort(a_, kind="stable")
        a_, b_ = a_[o], b_[o]
        start = np.searchsorted(a_, np.arange(nv + 1))
        nbrs = lambda v: b_[start[v]:start[v + 1]]                  # noqa: E731
        touched = np.zeros(nv, dtype=bool)
        remap = np.arange(nv)
        done = 0
        for u, v in short:
            if touched[u] or touched[v]:
                continue
            nu, nvv = nbrs(u), nbrs(v)
            if len(np.intersect1d(nu, nvv, assume_unique=True)) != 2:
                continue
            remap[v] = u
            touched[u] = touched[v] = True
            touched[nu] = touched[nvv] = True
            done += 1
        if done == 0:
            break
        F = remap[F]
        F = F[(F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 2] != F[:, 0])]
        V, F = _compact(V, F)
    return _merge_crumb_clusters(V, F, tol)


def _closed_counts(F, nv):
    """(boundary, non-manifold, wrongly oriented) edge counts."""
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    lo, hi = np.minimum(e[:, 0], e[:, 1]), np.maximum(e[:, 0], e[:, 1])
    key = lo * nv + hi
    u, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    fwd = np.bincount(inv, weights=(e[:, 0] < e[:, 1]).astype(float), minlength=len(u))
    pairs = cnt == 2
    return int((cnt == 1).sum()), int((cnt > 2).sum()), int((pairs & (fwd != 1)).sum())


def _merge_crumb_clusters(V, F, tol):
    """What edge collapses can't remove (tiny triangles wired to their
    neighbours more than once): merge each cluster of points joined by
    edges shorter than tol into one point, then drop the faces that became
    flat or doubled.  Kept only if the mesh is exactly as closed as before."""
    nv = len(V)
    E = _edges(F, nv)
    short = E[np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1) < tol]
    if len(short) == 0:
        return V, F
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    g = coo_matrix((np.ones(len(short)), (short[:, 0], short[:, 1])), shape=(nv, nv))
    _, lab = connected_components(g, directed=False)
    rep = np.full(lab.max() + 1, nv)
    np.minimum.at(rep, lab, np.arange(nv))           # each cluster -> its first point
    F2 = rep[lab][F]
    F2 = F2[(F2[:, 0] != F2[:, 1]) & (F2[:, 1] != F2[:, 2]) & (F2[:, 2] != F2[:, 0])]
    _, inv, cnt = np.unique(np.sort(F2, axis=1), axis=0, return_inverse=True, return_counts=True)
    F2 = F2[cnt[inv.reshape(-1)] == 1]                # a face and its mirror cancel out
    if len(F2) == 0 or _closed_counts(F2, nv) != _closed_counts(F, nv):
        return V, F                                  # would open or pinch the mesh: keep as is
    return _compact(V, F2)

