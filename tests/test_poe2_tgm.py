"""Tests for the v15 tile-mesh decoder, on synthetic files.

Game files are never committed, so each test builds a small .tgm in memory
with the layout documented in tools/poe2_tgm.py.
"""

import os
import struct
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import poe2_tgm as tgm  # noqa: E402


def dolm(tris, verts, flags=0x239):
    out = bytearray(b"DOLm" + b"\x06\x00\x01\x00\x00")
    out += struct.pack("<III", flags, len(tris), len(verts))
    for t in tris:
        out += struct.pack("<3H", *t)
    extra = tgm.vertex_stride(flags) - 12
    for x, y, z in verts:
        out += struct.pack("<3f", x, y, z)
        # filler that is NOT a plausible float, so a wrong stride shows up
        out += bytes([0xFF, 0xFF, 0x7F, 0xFF] * (extra // 4))
    return bytes(out)


QUAD_V = [(0, 0, 0), (250, 0, 0), (250, 250, 0), (0, 250, -100)]
QUAD_T = [(0, 1, 2), (0, 2, 3)]


def tile(*chunks, prefix=b"\x00" * 40):
    return bytes([15]) + prefix + b"".join(chunks) + b"\x00" * 8


def test_single_chunk_decodes():
    ms = tgm.meshes(tile(dolm(QUAD_T, QUAD_V)))
    assert len(ms) == 1
    m = ms[0]
    assert m.triangles.tolist() == [[0, 1, 2], [0, 2, 3]]
    assert m.positions.shape == (4, 3)


def test_z_is_flipped_to_up():
    m = tgm.meshes(tile(dolm(QUAD_T, QUAD_V)))[0]
    # PoE stores up as -z; the decoder returns +z up
    assert m.positions[3].tolist() == [0.0, 250.0, 100.0]


def test_two_chunks_in_order():
    small = dolm([(0, 1, 2)], QUAD_V[:3])
    big = dolm(QUAD_T, QUAD_V)
    ms = tgm.meshes(tile(small, big))
    assert [len(m.triangles) for m in ms] == [1, 2]
    assert ms[0].offset < ms[1].offset


def test_magic_inside_vertex_data_is_not_a_chunk():
    # a false "DOLm" in padding before the real chunk must be skipped
    bogus = b"DOLm" + b"\xff" * 30
    ms = tgm.meshes(tile(dolm(QUAD_T, QUAD_V), prefix=bogus))
    assert len(ms) == 1


def test_out_of_range_index_rejected():
    bad = dolm([(0, 1, 9)], QUAD_V)
    with pytest.raises(tgm.TgmError):
        tgm.meshes(tile(bad))


def test_old_version_rejected():
    data = bytearray(tile(dolm(QUAD_T, QUAD_V)))
    data[0] = 14
    with pytest.raises(tgm.TgmError, match="version 14"):
        tgm.meshes(bytes(data))


def test_obj_round_trip(tmp_path):
    m = tgm.meshes(tile(dolm(QUAD_T, QUAD_V)))[0]
    out = tmp_path / "t.obj"
    tgm.write_obj(m, str(out))
    lines = out.read_text().splitlines()
    assert sum(l.startswith("v ") for l in lines) == 4
    assert [l for l in lines if l.startswith("f ")] == ["f 1 2 3", "f 1 3 4"]


@pytest.mark.parametrize("flags,stride", [(0x230, 20), (0x238, 24), (0x239, 28), (0x23B, 32)])
def test_vertex_stride_from_flags(flags, stride):
    assert tgm.vertex_stride(flags) == stride


def test_ground_then_wall_chunks_both_decode():
    # real tiles: a flat ground chunk (0x238, 24-byte vertices) then the
    # wall/prop chunk (0x239, 28-byte); a wrong ground stride used to
    # swallow the wall chunk
    ground = dolm(QUAD_T, [(0, 0, 0), (250, 0, 0), (250, 250, 0), (0, 250, 0)], flags=0x238)
    wall = dolm(QUAD_T, QUAD_V, flags=0x239)
    ms = tgm.meshes(tile(ground, wall))
    assert [m.flags for m in ms] == [0x238, 0x239]
    assert ms[0].positions[:, 2].tolist() == [0, 0, 0, 0]
    assert ms[1].positions[3].tolist() == [0.0, 250.0, 100.0]


def test_unknown_flags_are_not_guessed():
    with pytest.raises(tgm.TgmError):
        tgm.meshes(tile(dolm(QUAD_T, QUAD_V, flags=0x2FF)))
