"""Path of Exile 2 tile meshes (.tgm), format version 15 (Dec 2026 patch).

No public tool reads v15 yet (poe_data_tools fails, annalithic/poeformats
stubs it), so this decoder is ours. What is known (docs/HANDOFF.md):

- byte 0 is the format version (15).
- Mesh data sits in one or more ``DOLm`` chunks:
    +0   b"DOLm"
    +4   5 bytes, not yet understood (always 06 00 01 00 00 so far)
    +9   u32 vertex-format flags (0x230, 0x238, 0x239, 0x23b seen)
    +13  u32 triangle count
    +17  u32 vertex count
    +21  u16 indices, 3 per triangle
    then vertices. Each starts with float32 x, y, z; each set bit in the
    low byte of the flags adds 4 more bytes (packed normal, tangent, UVs...):
    0x230 -> 20 bytes, 0x238 -> 24 (flat ground), 0x239 -> 28 (walls, props),
    0x23b -> 32. Checked against all 199 cistern tiles (2026-12-18).
- PoE's z axis points down; ``Mesh.positions`` is returned with z negated,
  so +z is up as in the rest of the Fabricator pipeline.

Usage:
    python tools/poe2_tgm.py info FILE.tgm
    python tools/poe2_tgm.py obj FILE.tgm OUT.obj [--chunk N]
"""

from __future__ import annotations

import argparse
import struct
from dataclasses import dataclass

import numpy as np

MAGIC = b"DOLm"
HEADER_LEN = 21
KNOWN_FLAGS = (0x230, 0x238, 0x239, 0x23B)


def vertex_stride(flags: int) -> int:
    """Bytes per vertex for a DOLm chunk's format flags."""
    return 12 + 4 * bin(flags & 0xFF).count("1")
SUPPORTED_VERSIONS = (15,)
MAX_COORD = 1.0e5   # game units; real tiles stay within a few thousand


class TgmError(ValueError):
    """The file is not a tile mesh this decoder understands."""


@dataclass
class Mesh:
    offset: int                 # byte offset of the DOLm chunk in the file
    header_extra: bytes         # the 5 bytes after the magic, meaning unknown
    flags: int                  # vertex-format flags
    triangles: np.ndarray       # (n, 3) int vertex indices
    positions: np.ndarray       # (m, 3) float, z up

    @property
    def end(self) -> int:
        return (self.offset + HEADER_LEN + len(self.triangles) * 6
                + len(self.positions) * vertex_stride(self.flags))


def version(data: bytes) -> int:
    if not data:
        raise TgmError("empty file")
    return data[0]


def _chunk_at(data: bytes, offset: int) -> Mesh | None:
    if offset + HEADER_LEN > len(data):
        return None
    flags, n_tri, n_vert = struct.unpack_from("<III", data, offset + 9)
    if flags not in KNOWN_FLAGS:
        return None
    stride = vertex_stride(flags)
    idx_start = offset + HEADER_LEN
    vert_start = idx_start + n_tri * 6
    vert_end = vert_start + n_vert * stride
    if n_tri == 0 or n_vert == 0 or vert_end > len(data):
        return None
    tris = np.frombuffer(data, dtype="<u2", count=n_tri * 3,
                         offset=idx_start).reshape(-1, 3).astype(np.int64)
    if tris.max() >= n_vert:
        return None
    raw = np.frombuffer(data, dtype=np.uint8, count=n_vert * stride,
                        offset=vert_start).reshape(n_vert, stride)
    pos32 = raw[:, :12].copy().view("<f4").reshape(n_vert, 3)
    if not np.all(np.isfinite(pos32)) or np.abs(pos32).max() > MAX_COORD:
        return None
    pos = pos32.astype(np.float64)
    pos[:, 2] *= -1.0
    return Mesh(offset, bytes(data[offset + 4:offset + 9]), flags, tris, pos)


def meshes(data: bytes) -> list[Mesh]:
    """Every DOLm chunk that decodes cleanly, in file order."""
    v = version(data)
    if v not in SUPPORTED_VERSIONS:
        raise TgmError(f"tgm version {v} not supported (expected 15)")
    found = []
    start = 0
    while True:
        at = data.find(MAGIC, start)
        if at < 0:
            break
        mesh = _chunk_at(data, at)
        if mesh is not None:
            found.append(mesh)
            start = mesh.end
        else:
            start = at + 1
    if not found:
        raise TgmError("no decodable DOLm chunk")
    return found


def write_obj(mesh: Mesh, path: str) -> None:
    with open(path, "w", encoding="ascii") as f:
        for x, y, z in mesh.positions:
            f.write(f"v {x:.4f} {y:.4f} {z:.4f}\n")
        for a, b, c in mesh.triangles + 1:
            f.write(f"f {a} {b} {c}\n")


def _main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("info"); p.add_argument("file")
    p = sub.add_parser("obj"); p.add_argument("file"); p.add_argument("out")
    p.add_argument("--chunk", type=int, default=None,
                   help="chunk number (default: the one with most triangles)")
    a = ap.parse_args()
    data = open(a.file, "rb").read()
    ms = meshes(data)
    if a.cmd == "info":
        print(f"version {version(data)}, {len(data)} bytes, {len(ms)} mesh chunk(s)")
        for i, m in enumerate(ms):
            lo, hi = m.positions.min(0), m.positions.max(0)
            print(f"  [{i}] at 0x{m.offset:x} flags 0x{m.flags:x}: {len(m.triangles)} triangles, "
                  f"{len(m.positions)} vertices, size "
                  f"{hi[0]-lo[0]:.0f} x {hi[1]-lo[1]:.0f} x {hi[2]-lo[2]:.0f}")
    else:
        m = ms[a.chunk] if a.chunk is not None else max(ms, key=lambda m: len(m.triangles))
        write_obj(m, a.out)
        print(f"wrote {a.out}: {len(m.triangles)} triangles")


if __name__ == "__main__":
    _main()
