# Fabricator_PoE2: handoff

**Status (2026-12-18, 14:10 Halifax):** base rule done (branch `base-rule`): every tile
gets one 3 mm base under its lowest printed detail; 46 tests pass. Camera side settled from
Gord's screenshots (the game culls the two near edges); elevation is 35-50 deg, 50 kept.
Shared top height decided: 450 PoE units (now the `--top` default; ~132 mm with\n`--floor -335`). Waiting on Gord: the 3 missing archives.
Solid-wall rule built (14:10, same branch); 55 tests pass. Next: FDM printability checks. A new chat starts with an empty workspace:
follow "Cold start" below first.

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

## Cold start (new chat, empty workspace)
Nothing from the old workspace survives: no extracted files, no reader build. Rebuild:
1. Attach Scribe442/Fabricator_PoE2 and clone it to `/home/claude/fabricator_poe2`;
   `pip install -r requirements.txt --break-system-packages`; `pytest -q` (40 pass).
2. Reader: clone github.com/adamthedash/poe_data_tools (built at `8362e9a`), apply
   `docs/poe_data_tools_stable.patch` (`git apply`), build:
   `RUSTUP_TOOLCHAIN=stable RUSTC_BOOTSTRAP=1 cargo build --release -p poe_data_tools-cli`
   (~5 min). The repo's rust-toolchain.toml asks for nightly and its download host is
   blocked, so `RUSTUP_TOOLCHAIN=stable` is required.
3. Game files: Gord's computer must be linked (desktop app, folder `H:\Work\Fabricator_PoE2`
   connected). Stage from `H:\Work\Fabricator_PoE2\Bundles2` only (never the Steam
   folder; ask read-only access to `H:\Work\Fabricator_PoE2`): `_.index.bin`, the 37
   `Tiny.*.bundle.bin` files, and the archives listed in
   `docs/act5_cistern_archives.txt` (paths relative to Bundles2; 3 of them are the missing
   ones below). Staged files land under `/mnt/user-data/uploads/<folder>/`; make a
   folder `h/` with `Bundles2` as a symlink to the staged Bundles2.
4. Extract and translate (always `--steam`, or it may download from GGG's CDN):
   `poe_data_tools --patch 2 --steam h extract ext 'metadata/terrain/oriath/cistern/**'
   'art/models/terrain/oriath/tiles/cistern/**' 'metadata/terrain/gallows/act5/5_3_1/**'`
   and `poe_data_tools --patch 2 --steam h translate tr 'metadata/terrain/gallows/act5/5_3_1/**/*.arm'`
   (globs from memory of the 18 Dec run: widen if tiles come up missing).
5. Room -> OBJ -> STL -> render:
   `python tools/poe2_room.py tr/.../rooms/fill_room_03.arm.json ext out/fill_room_03.obj`;
   `python tools/poe2_stl.py out/fill_room_03.obj out/X.stl --box 0,0,2250,1500 --floor -335 --top 260`
   (one 3x3 tile, `--box 750,750,1500,1500`: about 1 minute);
   `python tools/render_stl.py out/X.stl out/X.png "title"`. Keep outputs out of the repo.

## Missing archives (patch added them; not in the H: copy)
`Content/data/balance/worldareas/expeditionsubarea_uhtredboss.vworld.bundle.bin`,
`Content/data/balance/worldareas/maprupture.vworld.bundle.bin`,
`Streaming/Content/data/balance/worldareas/mapseptic.vworld.bundle.bin`.
41 files in 5_3_1 (some tunnel rooms, fill_01) need them.

Gord copies them from Steam to the H: copy (Steam is only ever read by this copy, never
by an agent). Paste into PowerShell on AyyyyMD:

```powershell
Clear-Host
Write-Host "===== Copy 3 missing PoE 2 archives to H ====="
$src = "E:\SteamLibrary\steamapps\common\Path of Exile 2\Bundles2"
$dst = "H:\Work\Fabricator_PoE2\Bundles2"
$files = @(
  "Content\data\balance\worldareas\expeditionsubarea_uhtredboss.vworld.bundle.bin",
  "Content\data\balance\worldareas\maprupture.vworld.bundle.bin",
  "Streaming\Content\data\balance\worldareas\mapseptic.vworld.bundle.bin"
)
$n = 0
foreach ($f in $files) {
  $n++
  Write-Host "--- step $n of 3: $f ($(Get-Date -Format HH:mm:ss))"
  $dir = Split-Path $f -Parent
  robocopy (Join-Path $src $dir) (Join-Path $dst $dir) (Split-Path $f -Leaf) /NJH /NP
}
Write-Host "--- check: these should all say True"
foreach ($f in $files) { Write-Host (Test-Path (Join-Path $dst $f)) $f }
Write-Host "===== Copy 3 missing PoE 2 archives to H ====="
```
After it, an agent stages the three from H: and re-runs the 5_3_1 extraction.

## Agreed print rules for PoE 2
- Hidden backs (faces the fixed isometric camera never sees, given the tile's rotation in its
  room): solid fill 4 mm behind the last geometry, straight down to the floor. Default.
- Mirroring across a symmetry plane: optional upgrade for symmetric pieces (bridges), only when
  the visible half is complete.
- Personal use only, never distributed (same as the other Fabricator games).

## STL (`tools/poe2_stl.py`)
- Run: `python tools/poe2_stl.py ROOM.obj OUT.stl --box x0,y0,x1,y1 --floor Z` (PoE units).
  Writes OUT.json beside it (size, triangles, edge check, notes). STLs live in
  `/home/claude/poe2/out`, never the repo.
- Built 18 Dec: `fill_room_03_1to56.stl` (whole room, `--box 0,0,2250,1500 --floor -335`),
  `fill_room_03_tile_r3c3.stl` and `_nobacks.stl` (one tile, `--box 750,750,1500,1500`,
  0.33 mm). About 3 minutes for the whole room on 2 cores.
- Core use, as Darktide's level tiles: inside grid -> base plate to the floor -> (hidden
  backs) -> diagonal-contact fill (own copy of Darktide's non-core grid_fixes idea) ->
  surface -> drop floating parts -> simplify.
- Scale (decision, unverified): 1 mesh unit = 9.2 mm (250 units = 1 tile = 23 game units,
  ~10 game units per metre). `UNIT_M` at the top of the file. Check against something of
  known size before printing big.
- Floor: the cistern rooms are mostly a deep pit: 33% of fill_room_03's footprint is at
  z -1480, walkways at -10 and -70, water(?) at -335. The auto floor picks the pit bottom
  (a 373 mm tall print), so `--floor -335` was used: plate at the water level, walkways
  stand ~53 mm above it.
- Hidden backs: implemented. Air the camera can't see (swept layer by layer along the
  camera ray) is filled 4 mm behind the geometry, then straight down to the plate.
  Camera assumed at azimuth 225 (south-west), elevation 50. This is a guess: Gord can
  tell from the game which walls face the camera. With it, the whole room gains 4.3 L of
  fill; most of the backs are behind the tall walls.
- By eye (renders `/home/claude/poe2/out/*_stl.png`, `fill_room_03_tile_r3c3*.png`): the
  tile's floor plan is symmetric and clean from above (dome-like arc, steps); the walls go
  to 196 mm with a hollow square chimney on top. Whether that tall top belongs in a
  tabletop piece is Gord's call (a `--top` cut would be easy).

## Gord's decisions, 18 Dec midday
- Camera south-west, 50 deg: "not a bad guess"; Gord will screenshot the same spot in game
  to confirm. Scale 9.2 mm/unit looks okay.
- Every tile gets cut flat at ONE shared height so a second board layer can sit on top.
  196 mm is too high; the tower in the middle of fill_room_03 is unplayable. `--top`
  (PoE units) now does the cut. Previews: 260 -> 111 mm tall, 450 -> 142 mm
  (`/home/claude/poe2/out/preview_top*.png`). Natural ledges above the walkway (-10):
  60, 260, 400, 450, 630.
- Planned "solid wall" rule (after the camera is confirmed): the ragged, broken geometry on
  the hidden side becomes one clean solid wall, from the bottom (3 mm under the lowest
  printed detail, so a 3 mm base under the whole tile) to exactly the shared top height.
  Idea to try: take the solid side from the tiles' own corner grounds
  (black_inside_wall = behind the wall) instead of from the camera.

- Gord, 12:21: on the hidden side, fill solid out to the tile's corner so the outside of
  the tile is a clean right angle (flat outer faces on the tile edge, ~3 mm skin).
- Tile-to-tile connection (checked on fill_room_03): tiles join by edge TYPE, not by a
  centred opening. Matching types put the wall line in the same place across the seam;
  where the walkway crosses is up to the tile. fill_room_03 is a filler room: every outer
  side is cistern_thickwall and almost no walkway crosses the room's outer edge. Inside, the
  walkways cross the seams near the ends (e.g. x=1500 seam: 0-44 mm; y=750 seam: 0-44 and
  327-370 mm), not the middle. (Rough check: upward faces at walkway height near each seam.)
  For mix-and-match table tiles, pair only tiles whose shared edges have the same type, or
  use rooms with exits (tunnel rooms need the 3 missing archives).

- Gord, 12:24: do BOTH (pair table tiles by edge type, and use rooms with exits).
  `tools/poe2_tiles.py EXTRACT_ROOT` lists every tile's N/E/S/W edge types (TSV; 18 Dec run in
  `/home/claude/poe2/out/cistern_tile_edges.tsv`): 121 cistern tiles, 86 of them 3x3; 217
  of the sides are open, the rest spread over 16 edge types (abyss 50, thickwall 43,
  pipewall 41, ...). `cistern_walkway` (17 sides) is the obvious connector edge.

## Base rule (done 18 Dec, branch `base-rule`)
- `lowest_detail()`: the floor (`--floor`), or the lowest geometry in the box if that is
  higher; everything below the floor is buried. `base_levels()`: the grid starts exactly
  `BASE_MM` (3 mm, `--base-mm`) under it. The old `below_floor` (60 units, ~10 mm extra
  under the floor) is gone.
- Checked on fill_room_03 r3c3 with `--floor -335 --top 260`: 123.6 x 123.6 x 100.8 mm
  (= 3 + 595 x 0.1643), 0 open / 0 non-manifold edges. (Was 111 mm with the old base.)
  Render: `/home/claude/poe2/out/r3c3_base.png`.

## Solid-wall rule (done 18 Dec 14:10, branch `base-rule`)
- `poe2_room.py` now also writes `OUT.tiles.json`: per placed tile, its box (room units),
  turn, and its compass corners after the turn; `black` = corners that are
  `black_inside_wall`. fill_room_03: every black corner is on the room's outer edge.
- `poe2_stl.py` reads it automatically (`OBJ_STEM.tiles.json`, or `--tiles`;
  `--no-solid-walls` to skip). `solid_walls()`: walls = columns solid in the top 2 voxel
  layers (the shared top cut), gaps up to 2 mm closed, walls carried out to the grid
  border; flood the open columns from each black corner (inset 3 mm); fill those columns
  base to top, out to the tile edge. A region that also holds an open-ground corner has
  leaked through a wall gap and is skipped (noted in the report).
- With corners known, the camera-based hidden backs are now OFF by default
  (`use_camera_backs`; `--hidden-backs` forces them on). Reason: on r3c3 they added
  622 cm3, mostly clogging the room side; a table has no fixed camera.
- r3c3, `--floor -335`, top 450: 123.6 x 123.6 x 132.0 mm, watertight; solid walls add
  415 cm3 (north ~40% of the tile becomes one block with flat N/E/W outer faces).
  Renders: `/home/claude/poe2/out/r3c3_walls.png` (with camera backs),
  `r3c3_walls_nocam.png` (without). Without camera backs, 128 small floating parts are
  dropped (bits cut loose by the top plane): check what they are in the FDM pass.
- Gord's 14:11 screenshots: the game cuts NEAR-side walls down to a low height with a
  black cap so the player can see in. Possible option (not decided): print near-edge
  walls at a lower cut than 450 for a view into the room, as the game does.

## Levels and floating pieces (18 Dec, 19:50-20:00)
- r3c3 has NO game floor at -335. Up-facing area above -1000: the walkway at about -75
  (41%) and 0 (35%), y 884-1343, on columns; the rest is the abyss, down to -1475. The
  "lower floor" in the renders is our base plate cutting the abyss at -335, ~43-55 mm
  under the walkway (Gord spotted it as a "double layer").
- With --floor -335, 197 voxel pieces (5.5 cm3) float: they sit 8-38 mm above -335, under
  the walkway (supports/trim). Nothing in the source mesh is under them. Diagnostic
  scripts outside the repo: /home/claude/diag/floaters.py, under.py, levels.py.
- Proposed (waiting on Gord): --floor -75 (walkway) for fill_room_03. Tried: 123.6 x
  123.6 x 89.6 mm, watertight, solid walls 280 cm3, 65 floating parts still dropped
  (not yet looked at). Render /home/claude/poe2/out/r3c3_floor75.png. Cost: the abyss
  drop beside the walkway becomes flat base at walkway level.
- Other cistern tiles have up-facing levels from 0 to ~975 (stairs, ramps, platforms):
  one fixed floor won't suit every tile; the floor will need to follow each tile's walk
  level (walkability data not decoded yet).
- Seen in every r3c3 render, for the FDM pass: from behind, the 450 top cut leaves a thin
  roof slab overhanging the lower west part.

## Camera (Gord's screenshots, 18 Dec 13:53-13:57; not cistern, same camera)
- The game culls the walls on the two screen-near edges: hidden side = the two edges
  nearest the camera, seen side = the two far edges. Confirms a camera looking along the
  grid diagonal.
- Elevation is uncertain: perspective camera. Gord's hand-drawn square read as ~48 deg
  overall (near corner ~62, far corner ~34); a stair corner near screen centre read ~35 deg
  and ~11 deg off the diagonal. Honest range 35-50; 50 kept as the default. It matters
  little once the solid-wall rule fills the hidden side to the tile edge. To settle it:
  render a decoded cistern tile at several angles and match a cistern screenshot.
- Which world direction is screen-down is not settled by the screenshots (no compass);
  take it from the tiles' inside-wall corner data.

## Next
1. (Done 14:10) Solid-wall rule. Gord (19:50) picked the no-camera-backs render: the
   camera fill brings the wall too far forward into the room. Camera backs stay off when
   tile corners are known (already the default).
2. WAITING ON GORD (asked 19:55): floor at the walkway (-75) or keep -335? See "Levels".
2. (Done 14:06) Shared top = 450 PoE units, Gord's pick over 260. `SHARED_TOP_UNITS`,
   default for `--top`; `--no-top` for an uncut preview.
3. FDM checks: nothing in mid-air, bridges under 100 mm, no too-thin parts.
4. Decode the rest of the v15 header so 6x6+ tiles place correctly.
5. Gord runs the PowerShell block for the 3 missing archives; then stage + re-extract 5_3_1.
