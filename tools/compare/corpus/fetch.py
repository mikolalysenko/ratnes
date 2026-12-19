#!/usr/bin/env python3
"""Polite, caching fetcher for ratnes corpus manifests.

Python 3 standard library only. Compatible with Python 3.9+.

Environment variables:
  RATNES_CORPUS       Work directory for downloads, caches, and .pad files
                      (default: ~/.cache/ratnes/work/corpus).
  RATNES_GAMES_INDEX  Path to the private game index TSV
                      (default: ~/.cache/ratnes/games/index.tsv).
  RATNES_GAMES_ZIPS   Path to the private ROM zip directory
                      (default: ~/.cache/ratnes/games/nes-zips).

All HTTP requests are sequential with a pause between requests, carry no
personal details (generic User-Agent), and cache every downloaded file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Dict, List, Optional

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import movies  # noqa: E402

USER_AGENT = "ratnes-corpus/1.0"


def default_corpus_dir() -> str:
    return os.path.expanduser(os.environ.get("RATNES_CORPUS", "~/.cache/ratnes/work/corpus"))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def download_cached(
    url: str,
    dest: str,
    delay: float = 0.75,
    expected_sha256: Optional[str] = None,
    timeout: int = 30,
) -> Dict[str, object]:
    """Download URL to dest if not already cached. Never prints personal info."""
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        digest = sha256_file(dest)
        if expected_sha256 and digest != expected_sha256.lower():
            return {"status": "sha256_mismatch", "path": dest, "sha256": digest, "cached": True}
        return {"status": "cached", "path": dest, "sha256": digest, "bytes": os.path.getsize(dest)}
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
    except urllib.error.HTTPError as exc:
        time.sleep(delay)
        return {"status": "http_error", "code": exc.code, "url": url}
    except Exception as exc:
        time.sleep(delay)
        return {"status": "error", "error": str(exc), "url": url}
    digest = sha256_bytes(data)
    if expected_sha256 and digest != expected_sha256.lower():
        time.sleep(delay)
        return {"status": "sha256_mismatch", "url": url, "sha256": digest, "bytes": len(data)}
    tmp = dest + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dest)
    time.sleep(delay)
    return {"status": "fetched", "path": dest, "sha256": digest, "bytes": len(data)}


def _safe_name(name: str) -> str:
    out = []
    for ch in name:
        if ch.isalnum() or ch in "._-":
            out.append(ch)
        else:
            out.append("_")
    return "".join(out).strip("_") or "item"


def fetch_movie_manifest(
    manifest_path: str,
    corpus_dir: str,
    group: str,
    delay: float = 0.75,
    limit: Optional[int] = None,
    only_convertible: bool = False,
    convert: bool = True,
) -> Dict[str, object]:
    """Fetch movies listed in a TASVideos run manifest and convert to .pad."""
    with open(manifest_path, encoding="utf-8") as f:
        entries = json.load(f)
    if isinstance(entries, dict):
        entries = entries.get("runs", [])
    # Which local ROM file a run matched is private and kept in the work
    # folder by build_manifests.py, not in the manifest.
    matches: Dict[str, dict] = {}
    matches_path = os.path.join(corpus_dir, "matches.json")
    if os.path.exists(matches_path):
        with open(matches_path, encoding="utf-8") as f:
            matches = json.load(f)
    manifest_name = os.path.splitext(os.path.basename(manifest_path))[0]
    movie_dir = os.path.join(corpus_dir, "movies", group)
    pad_dir = os.path.join(corpus_dir, "pads", group)
    os.makedirs(movie_dir, exist_ok=True)
    if convert:
        os.makedirs(pad_dir, exist_ok=True)
    summary: Dict[str, object] = {
        "group": group,
        "total": len(entries),
        "fetched": 0,
        "cached": 0,
        "converted_clean": 0,
        "converted_with_issues": 0,
        "skipped_legacy": 0,
        "failed": 0,
        "items": [],
    }
    count = 0
    for entry in entries:
        if limit is not None and count >= limit:
            break
        pub_id = entry.get("id") or entry.get("publication_id")
        movie_file = entry.get("movie_file_name") or ""
        url = entry.get("movie_url")
        if not url and pub_id:
            url = f"https://tasvideos.org/{pub_id}M?handler=Download"
        if not url:
            continue
        ext = os.path.splitext(movie_file.lower())[1]
        if ext in movies.LEGACY_FORMATS:
            summary["skipped_legacy"] = int(summary["skipped_legacy"]) + 1
            summary["items"].append({"id": pub_id, "status": "skipped_legacy", "ext": ext, "movie": movie_file})
            continue
        if only_convertible and entry.get("supported_board") is False:
            continue
        count += 1
        dest_name = f"{pub_id}_{_safe_name(movie_file)}.zip" if movie_file else f"{pub_id}.zip"
        dest = os.path.join(movie_dir, dest_name)
        dl = download_cached(url, dest, delay=delay, expected_sha256=entry.get("sha256"))
        status = dl["status"]
        if status == "fetched":
            summary["fetched"] = int(summary["fetched"]) + 1
        elif status == "cached":
            summary["cached"] = int(summary["cached"]) + 1
        else:
            summary["failed"] = int(summary["failed"]) + 1
            summary["items"].append({"id": pub_id, "status": status, "detail": dl})
            continue
        item_report: Dict[str, object] = {
            "id": pub_id,
            "status": status,
            "sha256": dl.get("sha256"),
            "bytes": dl.get("bytes"),
        }
        if convert:
            try:
                res = movies.convert_file(dest, source=f"tasvideos:{pub_id}")
                rom_sha1 = (matches.get("%s:%s" % (manifest_name, pub_id)) or {}).get("sha1_file")
                pad_text = movies.format_pad(res, rom_sha1_file=rom_sha1, source=f"tasvideos:{pub_id}")
                pad_path = os.path.join(pad_dir, f"{pub_id}.pad")
                with open(pad_path, "w", encoding="utf-8") as pf:
                    pf.write(pad_text)
                item_report["pad_path"] = pad_path
                item_report["pad_frames"] = len(res.pad_lines)
                item_report["format"] = res.format
                item_report["issues"] = res.issues
                item_report["convertible_cleanly"] = res.convertible_cleanly
                if res.convertible_cleanly:
                    summary["converted_clean"] = int(summary["converted_clean"]) + 1
                else:
                    summary["converted_with_issues"] = int(summary["converted_with_issues"]) + 1
            except movies.UnsupportedFormatError as exc:
                summary["skipped_legacy"] = int(summary["skipped_legacy"]) + 1
                item_report["convert_status"] = "skipped_legacy"
                item_report["detail"] = str(exc)
            except Exception as exc:
                summary["failed"] = int(summary["failed"]) + 1
                item_report["convert_status"] = "convert_error"
                item_report["detail"] = str(exc)
        summary["items"].append(item_report)
    return summary


def fetch_rom_manifest(
    manifest_path: str,
    corpus_dir: str,
    group: str,
    delay: float = 0.75,
    max_bytes: Optional[int] = 2_000_000,
) -> Dict[str, object]:
    """Fetch small benchmark or homebrew ROM archives listed in a JSON manifest."""
    with open(manifest_path, encoding="utf-8") as f:
        entries = json.load(f)
    if isinstance(entries, dict):
        entries = entries.get("items", [])
    out_dir = os.path.join(corpus_dir, "roms", group)
    os.makedirs(out_dir, exist_ok=True)
    summary: Dict[str, object] = {
        "group": group,
        "total": len(entries),
        "fetched": 0,
        "cached": 0,
        "skipped": 0,
        "failed": 0,
        "items": [],
    }
    for entry in entries:
        name = entry.get("name", "unknown")
        url = entry.get("download_url") or entry.get("url")
        if entry.get("already_fetched") or not entry.get("fetchable", True):
            summary["skipped"] = int(summary["skipped"]) + 1
            summary["items"].append({"name": name, "status": "skipped"})
            continue
        if not url:
            summary["skipped"] = int(summary["skipped"]) + 1
            summary["items"].append({"name": name, "status": "no_url"})
            continue
        est = entry.get("approx_bytes")
        if max_bytes is not None and isinstance(est, int) and est > max_bytes:
            summary["skipped"] = int(summary["skipped"]) + 1
            summary["items"].append({"name": name, "status": "too_large"})
            continue
        fname = entry.get("filename") or os.path.basename(url.split("?")[0]) or _safe_name(name)
        dest = os.path.join(out_dir, _safe_name(fname))
        dl = download_cached(url, dest, delay=delay, expected_sha256=entry.get("sha256"))
        st = dl["status"]
        if st == "fetched":
            summary["fetched"] = int(summary["fetched"]) + 1
        elif st == "cached":
            summary["cached"] = int(summary["cached"]) + 1
        else:
            summary["failed"] = int(summary["failed"]) + 1
        summary["items"].append({"name": name, **dl})
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch ratnes corpus manifests politely.")
    parser.add_argument("kind", choices=["movies", "roms"], help="Manifest type.")
    parser.add_argument("manifest", help="Path to JSON manifest file.")
    parser.add_argument("--group", required=True, help="Subdirectory name inside RATNES_CORPUS.")
    parser.add_argument("--corpus-dir", default=None, help="Override RATNES_CORPUS.")
    parser.add_argument("--delay", type=float, default=0.75, help="Pause in seconds between HTTP requests.")
    parser.add_argument("--limit", type=int, default=None, help="Max movie items to fetch.")
    parser.add_argument("--no-convert", action="store_true", help="Do not convert fetched movies to .pad.")
    parser.add_argument("--report", help="Write summary JSON to this path.")
    args = parser.parse_args(argv)
    corpus_dir = os.path.expanduser(args.corpus_dir) if args.corpus_dir else default_corpus_dir()
    if args.kind == "movies":
        summary = fetch_movie_manifest(
            args.manifest,
            corpus_dir,
            args.group,
            delay=args.delay,
            limit=args.limit,
            convert=not args.no_convert,
        )
    else:
        summary = fetch_rom_manifest(args.manifest, corpus_dir, args.group, delay=args.delay)
    if args.report:
        os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
    brief = {k: v for k, v in summary.items() if k != "items"}
    print(json.dumps(brief, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
