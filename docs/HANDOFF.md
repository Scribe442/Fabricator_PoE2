# Fabricator_PoE2: handoff

**Status (2026-12-18, 03:15 Halifax):** repo created by Gord. Tile-mesh decoder
`tools/poe2_tgm.py` reads all 199 Act 5 cistern tiles (13 tests). Overnight
work continues from "Next" below; Gord asleep, nothing needed from him yet.

## Where things are
- Game install (read only, never written): `E:\SteamLibrary\steamapps\common\Path of Exile 2\Bundles2`
- Working copy on AyyyyMD (Gord's rule: we only read from this copy, never the Steam folder):
  `H:\Work\Fabricator_PoE2\Bundles2` (850 files, 1.56 GB, copied 2026-12-17 with robocopy patterns)
- Reader: `poe_data_tools` (github.com/adamthedash/poe_data_tools), built on stable Rust with
  `RUSTC_BOOTSTRAP=1` and a local patch replacing nightly `String::from_utf16le/be`.
  Use `--patch 2 --steam <dir containing Bundles2>`. Never run it without `--steam`: it can
  fall back to downloading from GGG's CDN.
- Target areas: Act 5 cisterns. `metadata/terrain/gallows/act5/5_3_1` (cisterns) and
  `5_3_2` (frozen cistern). Both reuse `art/models/terrain/oriath/tiles/cistern` and `icecistern`.

## What decodes
- Room layouts (`.arm`, version 36): decode to JSON with poe_data_tools (grid size, edges, ground types).
- Tile meshes (`.tgm`): all 199 are format **version 15** (new in the Dec 2026 patch).
  poe_data_tools fails on v15; annalithic/poeformats only stubs it. Our own decode works:
  - Mesh data is in `DOLm` chunks: `DOLm`, 5 unknown bytes (always `06 00 01 00 00`),
    u32 vertex-format flags at +9, u32 triangle count at +13, u32 vertex count at +17,
    u16 indices from +21 (3 per triangle), then vertices.
  - Vertex = float32 x, y, z, plus 4 bytes per set bit in the flags' low byte:
    0x230 = 20, 0x238 = 24 (flat ground), 0x239 = 28 (walls/props), 0x23b = 32.
  - PoE z points down: the decoder negates z.
  - All 199 cistern tiles decode: 1 to 12 chunks each, usually a 250 x 250 flat ground
    chunk (0x238) then wall/prop chunks. `icethickwall_xmmmm_01`: ground 196 triangles,
    walls 4243 triangles (column with scaffolding and ice walls, rendered 2026-12-17).
- Still unknown: the v15 header before the first chunk (sub-tile split, ~250-unit tile grid,
  bounding boxes) and how `.tgt`/`.tdt` place tiles within a room.

## Missing archives (patch added them; not in the H: copy)
`Content/data/balance/worldareas/expeditionsubarea_uhtredboss.vworld.bundle.bin`,
`Content/data/balance/worldareas/maprupture.vworld.bundle.bin`,
`Streaming/Content/data/balance/worldareas/mapseptic.vworld.bundle.bin`.
41 files in 5_3_1 (some tunnel rooms, fill_01) need them.

## Agreed print rules for PoE 2
- Hidden backs (faces the fixed isometric camera never sees, given the tile's rotation in its
  room): solid fill 4 mm behind the last geometry, straight down to the floor. Default.
- Mirroring across a symmetry plane: optional upgrade for symmetric pieces (bridges), only when
  the visible half is complete.
- Personal use only, never distributed (same as the other Fabricator games).

## Next
1. Decode the v15 header before the first chunk (sub-tiles, bounding box); do the later
   chunks of one tile belong to sub-tiles or levels of detail?
2. Read `.tgt` to map a room's tile names to `.tgm` files; assemble one cistern room.
3. OBJ -> Fabricator core (copy from Fabricator_DarkTide, unedited) -> STL; judge it.
