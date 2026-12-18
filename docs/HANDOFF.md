# Fabricator_PoE2: handoff

**Status (2026-12-18, 04:15 Halifax):** tile-mesh decoder `tools/poe2_tgm.py` reads
all 199 Act 5 cistern tiles. New `tools/poe2_room.py` assembles a whole room:
`fill_room_03` (cisterns) comes out as one 193k-triangle OBJ whose top view is a
coherent, symmetric room (floor channels run across tile seams, walls ring the
north and south sides). 22 tests pass. Overnight work continues from "Next";
Gord asleep, nothing needed from him yet.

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
- v15 header, partly known: byte 0 = version, then u16 size x, u16 size y in 250-unit
  tiles (matches the `.tdt` size for all 110 cistern tiles), then per-sub-tile records
  with float bounding boxes (min x, max x, min y, max y, min z, max z) and counts.
  The rest (what the records index) is still unknown.

## How a room becomes one mesh (`tools/poe2_room.py`)
- `.arm` room grid: one cell = one 250-unit tile; row 0 = south. "K" cells are slots
  (width, height in tiles, edge types N/W/S/E, ground types at corners).
- A slot takes the first `.tdt` (sorted path order, inheriting tdts skipped) whose
  size, edges and corner grounds match after turning it 0-3 quarter turns CCW.
- The room's corner labels are 180 degrees round from the tiles' (room NE = tile SW).
  Found by testing conventions: this one gives 38 of 40 exact matches over the six
  cistern rooms; every other convention gives 3 to 20.
- `.tdt` -> `.tgt` (UTF-16 text, `TileMeshRoot "…"`) -> `.tgm`. 4 cistern tiles have no
  extracted `.tgt`/`.tgm` and are skipped (reported).
- Mesh frame (hypothesis that fits 1x1 and most 3x3 tiles): the tile's centre is at
  (125, 125), so a 3x3 tile spans -250..500. Placement turns about that point and moves
  it to the slot centre. Wall tiles carry backdrop geometry up to ~250 past the tile
  edge on their solid side and down to z -1480; this is what the hidden-back rule
  should replace. Bigger tiles (6x6 dam, 9x15 waterwheel) don't fit the hypothesis
  cleanly; they need the header decoded.
- Run (Linux workspace): `python tools/poe2_room.py ROOM.arm.json EXTRACT_ROOT OUT.obj`
  (room JSON from `poe_data_tools translate`). Renders: `/home/claude/poe2/out/room_fill_room_03*.png`.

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
1. Copy the Fabricator core from Fabricator_DarkTide unedited (core_version.json +
   test_core_copy), then fill_room_03 OBJ -> STL at 1:56 with a floor. Crop to the room
   footprint first (backdrop geometry outside it is unseen in game).
2. Hidden-back rule (4 mm solid behind the last geometry, down to the floor).
3. Decode the rest of the v15 header so 6x6+ tiles place correctly.
