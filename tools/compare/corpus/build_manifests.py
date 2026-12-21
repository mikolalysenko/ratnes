#!/usr/bin/env python3
"""Build TASVideos NES run manifests matched against RATNES_GAMES_INDEX.

Python 3 standard library only. Reads cached TASVideos API snapshots from
RATNES_CORPUS/cache/tasvideos/ (or fetches them politely if missing) and writes:
  - smb_runs.json  (all SMB publications, current and obsolete)
  - nes_runs.json  (current NES publications matching supported boards)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.request
from typing import Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
COMPARE_DIR = os.path.dirname(SCRIPT_DIR)
if COMPARE_DIR not in sys.path:
    sys.path.insert(0, COMPARE_DIR)

import common  # noqa: E402

SUPPORTED_MAPPERS = set(common.SUPPORTED_MAPPERS)
LEGACY_EXTS = {".fcm", ".fmv", ".vmv", ".bkm", ".smv", ".nmg", ".nmv", ".nsv", ".ymv"}
USER_AGENT = "ratnes-corpus/1.0"


def norm_name(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"\[[^\]]*\]", " ", s)
    s = re.sub(r"\.(nes|fds|zip|unf|unif)$", "", s)
    s = re.sub(r",\s*(the|a|an)\b", "", s)
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    words = s.split()
    if words and words[0] in ("the", "a", "an") and len(words) > 1:
        words = words[1:]
    return " ".join(words)


def load_index(path: str) -> Tuple[List[dict], Dict[str, dict], Dict[str, dict], Dict[str, dict], Dict[str, List[dict]]]:
    rows: List[dict] = []
    by_md5: Dict[str, dict] = {}
    by_sha1_body: Dict[str, dict] = {}
    by_sha1_file: Dict[str, dict] = {}
    by_norm: Dict[str, List[dict]] = {}
    with open(path, encoding="utf-8") as f:
        for raw in csv.DictReader(f, delimiter="\t"):
            row = {
                "zip": raw["zip"],
                "file": raw["file"],
                "mapper": int(raw["mapper"]),
                "prg_kib": int(raw["prg_kib"]),
                "chr_kib": int(raw["chr_kib"]),
                "header": raw["header"],
                "battery": raw["battery"],
                "md5_body": raw["md5_body"].lower(),
                "sha1_body": raw["sha1_body"].lower(),
                "sha1_file": raw["sha1_file"].lower(),
            }
            rows.append(row)
            # Prefer supported-mapper entry if duplicate hash exists.
            for tbl, key in (
                (by_md5, row["md5_body"]),
                (by_sha1_body, row["sha1_body"]),
                (by_sha1_file, row["sha1_file"]),
            ):
                if key and (key not in tbl or row["mapper"] in SUPPORTED_MAPPERS):
                    tbl[key] = row
            nk = norm_name(row["file"])
            by_norm.setdefault(nk, []).append(row)
    return rows, by_md5, by_sha1_body, by_sha1_file, by_norm


_PAL_REGION_TAGS = (
    "(europe)",
    "(europe,",
    "(pal)",
    "(australia)",
    "(germany)",
    "(france)",
    "(spain)",
    "(italy)",
    "(sweden)",
    "(uk)",
)


def _name_region_compatible(fn_lower: str, region_hint: str) -> bool:
    """Refuse cross-region name fallbacks when the movie's region hint is specific."""
    rh = (region_hint or "").upper()
    if not rh:
        return True
    if "E" in rh and "U" not in rh and "W" not in rh and "J" not in rh:
        return any(tag in fn_lower for tag in _PAL_REGION_TAGS)
    if "J" in rh and "U" not in rh and "W" not in rh and "E" not in rh:
        return "(japan" in fn_lower or "(world)" in fn_lower
    if "U" in rh and "J" not in rh and "W" not in rh and "E" not in rh:
        return "(usa" in fn_lower or "(world)" in fn_lower
    return True


def _choose_rom_candidate(cands: List[dict], region_hint: str) -> Optional[dict]:
    """Prefer supported mapper, then USA/World/Japan matching region hint."""
    rh = (region_hint or "").upper()
    compat = [r for r in cands if _name_region_compatible(r["file"].lower(), rh)]
    if not compat:
        return None

    def score(r: dict) -> Tuple[int, int, int]:
        sup = 1 if r["mapper"] in SUPPORTED_MAPPERS else 0
        fn = r["file"].lower()
        if "E" in rh and "U" not in rh and "W" not in rh:
            reg = 2 if "(europe)" in fn else (1 if "(world)" in fn else 0)
        elif "J" in rh and "U" not in rh and "W" not in rh:
            reg = 2 if "(japan)" in fn else (1 if "(world)" in fn else 0)
        else:
            reg = 3 if "(usa)" in fn else (2 if "(world)" in fn or "usa, europe" in fn else (1 if "(japan)" in fn else 0))
        rev = -1 if "(rev " in fn or "(beta" in fn or "(proto" in fn else 0
        return (sup, reg, rev)

    return max(compat, key=score)


def match_rom(
    version: Optional[dict],
    game: Optional[dict],
    by_md5: Dict[str, dict],
    by_sha1_body: Dict[str, dict],
    by_sha1_file: Dict[str, dict],
    by_norm: Dict[str, List[dict]],
) -> Tuple[Optional[dict], Optional[str]]:
    if version:
        sha1 = (version.get("sha1") or "").strip().lower()
        md5 = (version.get("md5") or "").strip().lower()
        if sha1 and sha1 in by_sha1_body:
            return by_sha1_body[sha1], "sha1_body"
        if sha1 and sha1 in by_sha1_file:
            return by_sha1_file[sha1], "sha1_file"
        if md5 and md5 in by_md5:
            return by_md5[md5], "md5_body"
    # Fallback: normalized name (strict equality after stripping region/tags).
    candidates_names: List[str] = []
    region_hint = (version or {}).get("region") or ""
    if version and version.get("name"):
        if version["name"].lower().endswith(".fds"):
            return None, None
        candidates_names.append(version["name"])
    if game:
        if game.get("displayName"):
            candidates_names.append(game["displayName"])
        aliases = game.get("aliases")
        if isinstance(aliases, str) and aliases.strip():
            for a in aliases.split(","):
                if a.strip():
                    candidates_names.append(a.strip())
    for raw_n in candidates_names:
        nk = norm_name(raw_n)
        if not nk or len(nk) < 3:
            continue
        cands = by_norm.get(nk)
        if cands:
            chosen = _choose_rom_candidate(cands, region_hint)
            if chosen is not None:
                return chosen, "name"
    return None, None


def pub_record(
    pub: dict,
    games_by_id: Dict[int, dict],
    versions_by_id: Dict[int, dict],
    by_md5: Dict[str, dict],
    by_sha1_body: Dict[str, dict],
    by_sha1_file: Dict[str, dict],
    by_norm: Dict[str, List[dict]],
) -> dict:
    gid = pub.get("gameId")
    vid = pub.get("gameVersionId")
    game = games_by_id.get(gid) if gid is not None else None
    ver = versions_by_id.get(vid) if vid is not None else None
    matched, method = match_rom(ver, game, by_md5, by_sha1_body, by_sha1_file, by_norm)
    mf = pub.get("movieFileName") or ""
    ext = os.path.splitext(mf.lower())[1]
    is_fds_ver = bool(ver and (ver.get("name") or "").lower().endswith(".fds"))
    sup = bool(matched and matched["mapper"] in SUPPORTED_MAPPERS)
    matched_info = None
    if matched:
        matched_info = {
            "zip": matched["zip"],
            "file": matched["file"],
            "mapper": matched["mapper"],
            "prg_kib": matched["prg_kib"],
            "chr_kib": matched["chr_kib"],
            "md5_body": matched["md5_body"],
            "sha1_body": matched["sha1_body"],
            "sha1_file": matched["sha1_file"],
        }
    return {
        "id": pub["id"],
        "title": pub.get("title"),
        "game_id": gid,
        "game_name": game.get("displayName") if game else None,
        "branch": pub.get("branch"),
        "goal": pub.get("goal"),
        "class": pub.get("class"),
        "obsoleted_by_id": pub.get("obsoletedById"),
        "current": pub.get("obsoletedById") is None,
        "emulator_version": pub.get("emulatorVersion"),
        "frames": pub.get("frames"),
        "rerecord_count": pub.get("rerecordCount"),
        "system_frame_rate": pub.get("systemFrameRate"),
        "movie_file_name": mf,
        "movie_ext": ext,
        "legacy_format": ext in LEGACY_EXTS,
        "movie_url": f"https://tasvideos.org/{pub['id']}M?handler=Download",
        "page_url": f"https://tasvideos.org/{pub['id']}M",
        "tags": pub.get("tags") or [],
        "flags": pub.get("flags") or [],
        "rom_version_id": vid,
        "rom_version_name": ver.get("name") if ver else None,
        "rom_region": ver.get("region") if ver else None,
        "rom_md5_tasvideos": (ver.get("md5") or "").lower() if ver else None,
        "rom_sha1_tasvideos": (ver.get("sha1") or "").lower() if ver else None,
        "is_fds_version": is_fds_ver,
        "match_method": method,
        "supported_board": sup,
        "matched_rom": matched_info,
    }


def _fetch_json_cached(path: str, url: str, delay: float = 0.5) -> object:
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    with open(path, "wb") as f:
        f.write(data)
    time.sleep(delay)
    return json.loads(data)


PRIVATE_MATCH_FIELDS = ("zip", "file", "md5_body", "sha1_body", "sha1_file")


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate TASVideos SMB and NES manifests.")
    parser.add_argument(
        "--corpus-dir",
        default=os.path.expanduser(os.environ.get("RATNES_CORPUS", "~/.cache/ratnes/work/corpus")),
    )
    parser.add_argument(
        "--index",
        default=os.path.expanduser(os.environ.get("RATNES_GAMES_INDEX", "~/.cache/ratnes/games/index.tsv")),
    )
    parser.add_argument("--out-dir", default=SCRIPT_DIR)
    args = parser.parse_args()

    cache = os.path.join(args.corpus_dir, "cache", "tasvideos")
    games = json.load(open(os.path.join(cache, "all_nes_games.json"), encoding="utf-8"))
    pubs_curr = json.load(open(os.path.join(cache, "all_nes_pubs_current.json"), encoding="utf-8"))
    smb_pubs = json.load(open(os.path.join(cache, "smb_pubs_all.json"), encoding="utf-8"))

    games_by_id: Dict[int, dict] = {g["id"]: g for g in games}
    versions_by_id: Dict[int, dict] = {}
    for g in games:
        for v in g.get("versions") or []:
            versions_by_id[v["id"]] = v

    _, by_md5, by_sha1_body, by_sha1_file, by_norm = load_index(args.index)

    smb_records = [
        pub_record(p, games_by_id, versions_by_id, by_md5, by_sha1_body, by_sha1_file, by_norm)
        for p in sorted(smb_pubs, key=lambda x: x["id"])
    ]
    nes_all_records = [
        pub_record(p, games_by_id, versions_by_id, by_md5, by_sha1_body, by_sha1_file, by_norm)
        for p in sorted(pubs_curr, key=lambda x: x["id"])
    ]
    nes_supported = [r for r in nes_all_records if r["supported_board"] and not r["is_fds_version"]]

    os.makedirs(args.out_dir, exist_ok=True)
    smb_out = {
        "source": "https://tasvideos.org/api/v1/publications?GameIds=1&ShowObsoleted=true",
        "license_terms": "TASVideos movie files are published for non-commercial viewing/verification; attribute authors and publication IDs. See https://tasvideos.org/TermsOfUse.",
        "game": "Super Mario Bros. (NES)",
        "count": len(smb_records),
        "runs": smb_records,
    }
    nes_out = {
        "source": "https://tasvideos.org/api/v1/publications?Systems=NES",
        "license_terms": "TASVideos movie files are published for non-commercial viewing/verification; attribute authors and publication IDs. See https://tasvideos.org/TermsOfUse.",
        "supported_mappers": sorted(SUPPORTED_MAPPERS),
        "count": len(nes_supported),
        "runs": nes_supported,
    }
    # Which local file matched each run stays out of the manifests: they are
    # committed, and the files are private. It goes to the work folder.
    matches = {}
    for name, manifest in (("smb_runs", smb_out), ("nes_runs", nes_out)):
        for run in manifest.get("runs", []):
            full = run.get("matched_rom")
            if isinstance(full, dict):
                matches["%s:%s" % (name, run.get("id"))] = dict(full)
                run["matched_rom"] = {k: v for k, v in full.items() if k not in PRIVATE_MATCH_FIELDS}
    matches_path = os.path.join(args.corpus_dir, "matches.json")
    known = {}
    if os.path.exists(matches_path):
        with open(matches_path, encoding="utf-8") as f:
            known = json.load(f)
    known.update(matches)
    os.makedirs(args.corpus_dir, exist_ok=True)
    with open(matches_path, "w", encoding="utf-8") as f:
        json.dump(known, f, indent=1)
    with open(os.path.join(args.out_dir, "smb_runs.json"), "w", encoding="utf-8") as f:
        json.dump(smb_out, f, indent=1)
        f.write("\n")
    with open(os.path.join(args.out_dir, "nes_runs.json"), "w", encoding="utf-8") as f:
        json.dump(nes_out, f, indent=1)
        f.write("\n")

    from collections import Counter

    print(f"SMB runs: {len(smb_records)} (current={sum(r['current'] for r in smb_records)}, "
          f"obsolete={sum(not r['current'] for r in smb_records)})")
    print("  match_method:", dict(Counter(r["match_method"] for r in smb_records)))
    print("  exts:", dict(Counter(r["movie_ext"] for r in smb_records)))
    print(f"Current NES pubs total: {len(nes_all_records)}")
    print(f"  matched supported board (non-FDS): {len(nes_supported)}")
    print("  by mapper:", dict(sorted(Counter(r["matched_rom"]["mapper"] for r in nes_supported).items())))
    print("  match_method:", dict(Counter(r["match_method"] for r in nes_supported)))
    print("  exts:", dict(Counter(r["movie_ext"] for r in nes_supported)))
    unmatched = sum(1 for r in nes_all_records if r["matched_rom"] is None)
    unsup = sum(1 for r in nes_all_records if r["matched_rom"] is not None and not r["supported_board"])
    print(f"  unmatched={unmatched}, unsupported_board={unsup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
