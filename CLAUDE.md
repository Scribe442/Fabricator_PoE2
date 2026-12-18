# Fabricator_PoE2: rules for agents

Read `docs/HANDOFF.md` first; it is the current state and next step.

## Game files
- Personal use only. Extracted geometry, STLs and this tool are never
  distributed.
- Never read from or write to the Steam install
  (`E:\SteamLibrary\steamapps\common\Path of Exile 2`). Gord's rule: we work
  only on the copy in `H:\Work\Fabricator_PoE2\Bundles2`. A new file that is
  needed gets copied there first (a PowerShell block for Gord), then read.
- Game files and outputs never go in the repo (see `.gitignore`); tests build
  synthetic files in memory.
- `poe_data_tools` (used to unpack bundles) must always get
  `--steam <dir with Bundles2>`: without it, it can download from GGG's CDN.

## Code
- Code changes come with tests; the full suite passes before a push.
- Nothing is deleted: rename to `backup_old_<name>` instead.
- The Fabricator core (`voxel_solid.py`, `simplify.py`, `tile_features.py`,
  `deliver.py`), once copied in, is an unedited copy of Fabricator_DarkTide's
  master. Same rule as Fabricator_Vermintide: never edit it here; core needs
  go in `docs/CORE_REQUESTS_FOR_DARKTIDE.md` for Gord to pass on.
