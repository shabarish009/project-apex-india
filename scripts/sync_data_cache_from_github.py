"""
One-command lossless sync of Project APEX-India market data caches from GitHub Releases.

Downloads all verified NSE Bhavcopy & Zerodha Kite `.parquet` caches into `data/nse_cache/`
and verifies every file against `SHA256SUMS.txt` so zero bytes are lost or corrupted.

Usage:
    python3 scripts/sync_data_cache_from_github.py
    python3 scripts/sync_data_cache_from_github.py --tag data-cache-v2026-12-23
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import urllib.request
from pathlib import Path

REPO_SLUG = "shabarish009/project-apex-india"
DEFAULT_TAG = "data-cache-v2026-12-23"
REPO_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = REPO_ROOT / "data" / "nse_cache"

ASSETS = [
    "SHA256SUMS.txt",
    "nse_eq_bhavcopy_full_2015_2026.parquet",
    "nse_nifty50_index_2015_2026.parquet",
    "kite_diagonal_daily_2015_2026.parquet",
    "kite_etfs_nb_bb_5m_2021_2026.parquet",
    "kite_5m_statarb_30.parquet",
]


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
            raise FileNotFoundError(f"Missing downloaded asset: {fpath}")
        actual = sha256_file(fpath)
        if actual != expected:
            raise RuntimeError(f"SHA-256 mismatch for {fname}: expected {expected}, got {actual}")
        print(f"  [OK] {fname} ({fpath.stat().st_size / (1024 * 1024):.2f} MB) sha256={actual[:12]}...", flush=True)


def download_via_gh(tag: str, cache_dir: Path) -> None:
    cmd = [
        "gh", "release", "download", tag,
        "--repo", REPO_SLUG,
        "--dir", str(cache_dir),
        "--clobber",
    ]
    subprocess.run(cmd, check=True)


def download_via_https(tag: str, cache_dir: Path) -> None:
    base = f"https://github.com/{REPO_SLUG}/releases/download/{tag}"
    for name in ASSETS:
        url = f"{base}/{name}"
        dest = cache_dir / name
        print(f"  Downloading {name}...", flush=True)
        urllib.request.urlretrieve(url, dest)


def main() -> None:
    parser = argparse.ArgumentParser(description="Download & verify APEX-India parquet data caches from GitHub Releases")
    parser.add_argument("--tag", default=DEFAULT_TAG, help=f"GitHub Release tag (default: {DEFAULT_TAG})")
    args = parser.parse_args()

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Syncing APEX-India data cache from GitHub Release `{args.tag}` -> {CACHE_DIR}", flush=True)

    if shutil.which("gh"):
        try:
            download_via_gh(args.tag, CACHE_DIR)
        except subprocess.CalledProcessError:
            print("`gh release download` failed; falling back to direct HTTPS download...", flush=True)
            download_via_https(args.tag, CACHE_DIR)
    else:
        download_via_https(args.tag, CACHE_DIR)

    print("Verifying SHA-256 checksums...", flush=True)
    verify_checksums(CACHE_DIR)
    print("All data cache files verified 100% lossless!", flush=True)


if __name__ == "__main__":
    main()
