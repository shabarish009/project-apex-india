"""
One-command lossless sync of Project APEX-India market data caches from GitHub (`data-cache` branch).

Downloads all verified NSE Bhavcopy & Zerodha Kite `.parquet` caches into `data/nse_cache/`
(using a shallow fetch of the dedicated orphan `data-cache` branch so `main` stays lightweight),
automatically reassembles any <=40 MB `.part*` split files, and verifies every single file
against `SHA256SUMS.txt` so zero bytes are lost or corrupted.

Usage:
    python3 scripts/sync_data_cache_from_github.py
    python3 scripts/sync_data_cache_from_github.py --branch data-cache
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = REPO_ROOT / "data" / "nse_cache"
DEFAULT_BRANCH = "data-cache"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_checksums(cache_dir: Path) -> None:
    sums_path = cache_dir / "SHA256SUMS.txt"
    if not sums_path.exists():
        raise FileNotFoundError(f"Missing {sums_path}")
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        expected, fname = line.split(None, 1)
        fname = fname.strip().lstrip("*")
        fpath = cache_dir / fname
        if not fpath.exists():
            raise FileNotFoundError(f"Missing restored cache file: {fpath}")
        actual = sha256_file(fpath)
        if actual != expected:
            raise RuntimeError(f"SHA-256 mismatch for {fname}: expected {expected}, got {actual}")
        print(f"  [OK] {fname} ({fpath.stat().st_size / (1024 * 1024):.2f} MB) sha256={actual[:12]}...", flush=True)


def reassemble_parts(src_dir: Path, dst_dir: Path) -> None:
    dst_dir.mkdir(parents=True, exist_ok=True)
    part_groups: dict[str, list[Path]] = {}
    for p in sorted(src_dir.iterdir()):
        if not p.is_file():
            continue
        if ".part" in p.name:
            base = p.name.rsplit(".part", 1)[0]
            part_groups.setdefault(base, []).append(p)
        else:
            shutil.copy2(p, dst_dir / p.name)

    for base, parts in sorted(part_groups.items()):
        out_path = dst_dir / base
        with out_path.open("wb") as out_f:
            for part in sorted(parts):
                with part.open("rb") as in_f:
                    shutil.copyfileobj(in_f, out_f, length=4 * 1024 * 1024)
        print(f"  Reassembled {base} from {len(parts)} parts", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Download & verify APEX-India parquet data caches from GitHub")
    parser.add_argument("--branch", default=DEFAULT_BRANCH, help=f"Git branch holding data cache (default: {DEFAULT_BRANCH})")
    args = parser.parse_args()

    git_bin = shutil.which("git") or "git"
    tar_bin = shutil.which("tar") or "tar"

    print(f"Fetching `{args.branch}` from origin (shallow)...", flush=True)
    subprocess.run(
        [git_bin, "fetch", "--depth", "1", "origin", args.branch],
        cwd=str(REPO_ROOT),
        check=True,
    )

    with tempfile.TemporaryDirectory(prefix="apex_data_sync_") as tmp:
        tmp_path = Path(tmp)
        tar_proc = subprocess.Popen(
            [git_bin, "archive", "FETCH_HEAD", "nse_cache"],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
        )
        extract_proc = subprocess.Popen(
            [tar_bin, "-x", "-C", str(tmp_path)],
            stdin=tar_proc.stdout,
        )
        assert tar_proc.stdout is not None
        tar_proc.stdout.close()
        rc_ext = extract_proc.wait()
        rc_tar = tar_proc.wait()
        if rc_tar != 0 or rc_ext != 0:
            raise RuntimeError(f"git archive/tar extraction failed (git={rc_tar}, tar={rc_ext})")

        reassemble_parts(tmp_path / "nse_cache", CACHE_DIR)

    print("Verifying SHA-256 checksums...", flush=True)
    verify_checksums(CACHE_DIR)
    print(f"All APEX-India data cache files restored 100% lossless to {CACHE_DIR}!", flush=True)


if __name__ == "__main__":
    main()
