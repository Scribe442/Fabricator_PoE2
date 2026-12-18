"""List tiles with their four edge types, so table tiles can be paired the
way the game pairs them: two tiles may sit side by side only where the
shared sides have the same edge type.

Usage: python tools/poe2_tiles.py EXTRACT_ROOT [TILE_FOLDER ...]
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import poe2_room as room  # noqa: E402

SIDE_NAMES = {"up": "N", "right": "E", "down": "S", "left": "W"}


def short(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0] if path else "open"


def label(t: room.Tdt) -> dict:
    """Name, size and edge type per compass side ("open" = no edge type)."""
    return {"tile": short(t.path), "size": f"{t.size[0]}x{t.size[1]}",
            **{SIDE_NAMES[s]: short(t.edges.get(s, "")) for s in ("up", "right", "down", "left")}}


def main() -> None:
    root = sys.argv[1]
    folders = sys.argv[2:] or ["metadata/terrain/oriath/cistern"]
    tiles, missing = room.load_tiles(root, folders)
    print("tile\tsize\tN\tE\tS\tW")
    for t in tiles:
        r = label(t)
        print("\t".join([r["tile"], r["size"], r["N"], r["E"], r["S"], r["W"]]))
    if missing:
        print(f"# {len(missing)} tiles skipped: mesh files not extracted", file=sys.stderr)


if __name__ == "__main__":
    main()
