#!/usr/bin/env python3
"""Runs in the builder's sandbox: the pictures of chosen frames of each ROM in a job list.

Usage: builder_pictures.py JOBS.json [RATNES_BIN]. Writes one tar stream to stdout holding,
for each job, ID.pic (zlib: 61440 little-endian u16 a frame, in order) or ID.err (text).
"""
import concurrent.futures
import io
import json
import subprocess
import sys
import tarfile
import zlib
import zipfile
import os
import tempfile

PICTURE = 256 * 240 * 2


def rom_file(spec, folder):
    if not spec.lower().endswith(".zip"):
        return spec
    with zipfile.ZipFile(spec) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".nes")]
        if len(names) != 1:
            raise ValueError("%d .nes files in the archive" % len(names))
        path = os.path.join(folder, "game.nes")
        with open(path, "wb") as out:
            out.write(z.read(names[0]))
    return path


def pictures(job, ratnes):
    """The wanted frames, asking for a picture only where one is wanted."""
    wanted = set(job["frames"])
    held = job["start"]
    commands = []
    for frame in range(1, max(wanted) + 1):
        pad = "08" if any(a <= frame <= b for a, b in held) else "00"
        commands.append(("step %s 00\n" if frame in wanted else "step_n 1 %s 00\n") % pad)
    with tempfile.TemporaryDirectory() as folder:
        done = subprocess.run([ratnes, "pipe", rom_file(job["rom"], folder)] + job.get("options", []),
                              input=("".join(commands) + "quit\n").encode(), capture_output=True, timeout=300)
    reply = io.BytesIO(done.stdout)
    reply.readline()
    out = []
    for frame in range(1, max(wanted) + 1):
        words = reply.readline().split()
        if not words or words[0] not in (b"ok", b"frame"):
            raise RuntimeError("frame %d: %r %s" % (frame, words, done.stderr.decode(errors="replace")[:200]))
        if words[0] == b"frame":
            out.append(reply.read(PICTURE))
            reply.read(int(words[4]))
            reply.readline()
    return zlib.compress(b"".join(out), 6)


def run(job, ratnes):
    try:
        return job["id"] + ".pic", pictures(job, ratnes)
    except Exception as error:  # reported per game: one bad ROM must not end the sweep
        return job["id"] + ".err", str(error).encode()


def main():
    with open(sys.argv[1], encoding="utf-8") as source:
        jobs = json.load(source)
    ratnes = sys.argv[2] if len(sys.argv) > 2 else "/work/build/ratnes-fast"
    with concurrent.futures.ThreadPoolExecutor(2) as pool, \
            tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
        for name, data in pool.map(lambda job: run(job, ratnes), jobs):
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
            print(name, len(data), file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
