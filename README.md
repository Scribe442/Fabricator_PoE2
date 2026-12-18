# Fabricator_PoE2

Path of Exile 2 terrain to printable STL, for personal use. Private.
Start with `docs/HANDOFF.md`.

## Setup (Windows)

From the repo folder:

    py -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    .venv\Scripts\python.exe -m pytest -q tests

## Tools so far

| File | Job |
|---|---|
| `tools/poe2_tgm.py` | tile meshes (`.tgm`, format 15): `info FILE` lists mesh chunks, `obj FILE OUT.obj` exports one |
