#!/usr/bin/env python3
"""Deliver finished prints to network storage, verified, with no manual steps.

Each STL (and its .report.json) is copied to every destination in
delivery.json: typically a primary drive and a backup drive.  The local
copy is removed only after every destination holds a byte-identical copy,
checked by SHA-256.  If any destination is unreachable the file stays in the
output folder and is retried on the next run, so nothing is lost.

Destinations can be:
  * a folder path: a mapped drive or a network share, e.g.
        "\\\\printserver\\stl"   or   "Z:\\stl"   or   "/mnt/stl"
  * an SSH location (uses the ssh client built into Windows 10/11 and
    Ubuntu, with key-based login so it never stops to ask for a password):
        "ssh://gord@printserver/srv/stl"

    python deliver.py                 deliver everything waiting in prints/
    python deliver.py --check         test that every destination is reachable
    python deliver.py --config my.json --outbox prints
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "delivery.json"
CHUNK = 1 << 20


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


class DeliveryError(Exception):
    pass


# --------------------------------------------------------------------------
# destinations
# --------------------------------------------------------------------------
class FolderDest:
    """A local, mapped or UNC folder."""

    def __init__(self, name, path):
        self.name, self.root = name, Path(path)

    def __str__(self):
        return f"{self.name} ({self.root})"

    def check(self):
        self.root.mkdir(parents=True, exist_ok=True)
        probe = self.root / f".fabricator_probe_{os.getpid()}"
        probe.write_bytes(b"ok")
        probe.unlink()

    def existing_hash(self, rel: str):
        p = self.root / rel
        return sha256_file(p) if p.exists() else None

    def put(self, src: Path, rel: str) -> str:
        dst = self.root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".partial")
        with open(src, "rb") as fi, open(tmp, "wb") as fo:
            shutil.copyfileobj(fi, fo, CHUNK)
            fo.flush()
            os.fsync(fo.fileno())
        os.replace(tmp, dst)          # appears under its real name only when complete
        return sha256_file(dst)       # read back what is actually on the drive


class SshDest:
    """ssh://user@host[:port]/absolute/path, via the system ssh client."""

    def __init__(self, name, url, runner=subprocess.run):
        rest = url[len("ssh://"):]
        hostpart, _, path = rest.partition("/")
        self.name = name
        self.path = "/" + path
        self.host, _, port = hostpart.partition(":")
        self.port = port or "22"
        self.run_ = runner

    def __str__(self):
        return f"{self.name} (ssh {self.host}:{self.path})"

    def _ssh(self, command, stdin=None):
        args = ["ssh", "-p", self.port, "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=10", self.host, command]
        r = self.run_(args, stdin=stdin, capture_output=True)
        if r.returncode != 0:
            msg = (r.stderr or b"").decode(errors="replace").strip()
            raise DeliveryError(f"ssh to {self.host} failed: {msg or r.returncode}")
        return (r.stdout or b"").decode(errors="replace")

    def check(self):
        q = shlex.quote(self.path)
        self._ssh(f"mkdir -p {q} && test -w {q}")

    def existing_hash(self, rel):
        q = shlex.quote(f"{self.path}/{rel}")
        out = self._ssh(f"if [ -f {q} ]; then sha256sum {q}; fi")
        return out.split()[0] if out.strip() else None

    def put(self, src: Path, rel: str) -> str:
        dst = f"{self.path}/{rel}"
        qd, qt = shlex.quote(dst), shlex.quote(dst + ".partial")
        qdir = shlex.quote(dst.rsplit("/", 1)[0])
        with open(src, "rb") as f:
            self._ssh(f"mkdir -p {qdir} && cat > {qt} && sync {qt} 2>/dev/null; "
                      f"mv -f {qt} {qd}", stdin=f)
        out = self._ssh(f"sha256sum {qd}")
        return out.split()[0]


def make_dest(spec, runner=subprocess.run):
    name, path = spec["name"], spec["path"]
    if str(path).startswith("ssh://"):
        return SshDest(name, path, runner)
    return FolderDest(name, path)


# --------------------------------------------------------------------------
# delivery
# --------------------------------------------------------------------------
def load_config(path: Path):
    if not path.exists():
        return None
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if not cfg.get("destinations"):
        raise SystemExit(f"{path}: no destinations listed")
    return cfg


def bundle_for(stl: Path):
    """The STL plus the files that travel with it: its build report and its
    catalogue sidecar for The Auspex Archivum."""
    files = [stl]
    for extra in (stl.with_suffix(".report.json"), stl.with_name(stl.stem + ".archivum.json")):
        if extra.exists():
            files.append(extra)
    return files


def companion_name(rel_stl: str, f: Path, stl: Path) -> str:
    """Delivered name for a companion file, following the STL's name."""
    return rel_stl[: -len(".stl")] + f.name[len(stl.stem):]


def _follow_rename(sidecar: Path, old_stem: str, new_stem: str):
    """If the STL is delivered under a new name (wall_2.stl), the sidecar's
    file list must name the files as delivered."""
    try:
        doc = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for f in doc.get("files", []):
        if f.get("name", "").startswith(old_stem):
            f["name"] = new_stem + f["name"][len(old_stem):]
    sidecar.write_text(json.dumps(doc, indent=1), encoding="utf-8")


def free_name(dests, rel, digest):
    """Never overwrite a different file that already has this name."""
    stem, dot, ext = rel.rpartition(".")
    n = 1
    cand = rel
    while True:
        hashes = [d.existing_hash(cand) for d in dests]
        if all(h in (None, digest) for h in hashes):
            return cand
        n += 1
        cand = f"{stem}_{n}.{ext}" if dot else f"{rel}_{n}"


def deliver_one(stl: Path, dests, subfolder="", keep_local=False, log=print):
    stl_hash = sha256_file(stl)
    rel_stl = free_name(dests, (subfolder + "/" if subfolder else "") + stl.name, stl_hash)
    new_stem = rel_stl.rsplit("/", 1)[-1][: -len(".stl")]
    sidecar = stl.with_name(stl.stem + ".archivum.json")
    if new_stem != stl.stem and sidecar.exists():
        _follow_rename(sidecar, stl.stem, new_stem)
    digest = {f: (stl_hash if f == stl else sha256_file(f)) for f in bundle_for(stl)}
    names = {f: (rel_stl if f == stl else companion_name(rel_stl, f, stl)) for f in digest}
    for d in dests:
        for f, rel in names.items():
            if d.existing_hash(rel) == digest[f]:
                continue                       # already there and identical
            got = d.put(f, rel)
            if got != digest[f]:
                raise DeliveryError(f"{d}: {rel} copy does not match the original")
        log(f"  verified  {rel_stl}  on {d.name}")
    if not keep_local:
        for f in names:
            f.unlink()
    return rel_stl, digest[stl]


def deliver_all(outbox: Path, cfg, runner=subprocess.run, log=print):
    dests = [make_dest(s, runner) for s in cfg["destinations"]]
    stls = sorted(outbox.glob("*.stl")) if outbox.exists() else []
    if not stls:
        log("nothing waiting to deliver")
        return 0, 0
    try:
        for d in dests:
            d.check()
    except Exception as e:
        log(f"DELIVERY PAUSED: cannot reach {d}: {e}")
        log(f"  {len(stls)} file(s) kept in {outbox}; they are retried on the next run")
        return 0, len(stls)
    ok = bad = 0
    ledger = outbox / "delivered.log"
    for stl in stls:
        try:
            rel, h = deliver_one(stl, dests, cfg.get("subfolder", ""),
                                 cfg.get("keep_local", False), log)
            ok += 1
            with open(ledger, "a", encoding="utf-8") as f:
                f.write(f"{dt.datetime.now().isoformat(timespec='seconds')}\t{rel}\t{h}\t"
                        + ",".join(d.name for d in dests) + "\n")
        except Exception as e:
            bad += 1
            log(f"  FAILED    {stl.name}: {e} (kept locally, retried next run)")
    log(f"delivered {ok}, failed {bad}")
    return ok, bad


def build_parser():
    """The command-line options (also read by the studio page)."""
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    ap.add_argument("--outbox", type=Path, default=ROOT / "prints")
    ap.add_argument("--check", action="store_true", help="only test the destinations")
    return ap


def main(argv=None):
    ap = build_parser()
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    if cfg is None:
        print(f"no {a.config.name}: delivery is off (copy delivery.example.json to set it up)")
        return 0
    if a.check:
        good = True
        for s in cfg["destinations"]:
            d = make_dest(s)
            try:
                d.check()
                print(f"ok    {d}")
            except Exception as e:
                good = False
                print(f"FAIL  {d}: {e}")
        return 0 if good else 1
    ok, bad = deliver_all(a.outbox, cfg)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
