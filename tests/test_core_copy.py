"""The Fabricator core (voxel_solid, simplify, tile_features, deliver) is
owned by Fabricator_DarkTide; this repo keeps an unedited copy at the
version stated in tools/core_version.json.  This test fails if the copy
drifts from that version."""
import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CORE = json.loads((ROOT / "tools" / "core_version.json").read_text())
FIX = ("Do not edit core files in this repo. Copy them unchanged from "
       "Fabricator_DarkTide at core version {v} (or Darktide's newer release) "
       "and update tools/core_version.json to match; see CLAUDE.md.")


def fingerprint(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def test_core_version_lists_the_four_core_files():
    assert sorted(CORE["files"]) == ["tools/deliver.py", "tools/simplify.py",
                                     "tools/tile_features.py", "tools/voxel_solid.py"]
    assert CORE["core_version"]


@pytest.mark.parametrize("rel", sorted(CORE["files"]))
def test_core_file_matches_the_stated_version(rel):
    got = fingerprint(ROOT / rel)
    assert got == CORE["files"][rel], f"{rel} differs from core {CORE['core_version']}. " \
        + FIX.format(v=CORE["core_version"])


def test_fingerprint_ignores_windows_line_endings(tmp_path):
    a, b = tmp_path / "a.py", tmp_path / "b.py"
    a.write_bytes(b"x = 1\ny = 2\n")
    b.write_bytes(b"x = 1\r\ny = 2\r\n")
    assert fingerprint(a) == fingerprint(b)
