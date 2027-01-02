"""A single ordered connection to the local ratnes pipe process."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile

PIXELS = 256 * 240 * 2
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Problem(ValueError):
    """A message for the local player."""


class Pipe:
    def __init__(self, exe, game, movie=None, bios=None, battery=None, config=None):
        self.temp = tempfile.TemporaryDirectory(prefix="console-")
        self.folder = Path(self.temp.name)
        self.state = self.folder / "slot.state"
        cmd = [str(exe), "pipe", str(game)]
        if movie:
            cmd.extend(["--movie", str(movie), "--movie-ports"])
        if bios:
            cmd.extend(["--fds-bios", str(bios)])
        if battery is not None:
            (self.folder / "battery.sav").write_bytes(battery)
            cmd.extend(["--save-ram", "battery.sav"])
        for key, value in (config or {}).items():
            if value != "auto":
                cmd.extend(["--" + key, value])
        self.errors = tempfile.TemporaryFile()
        self.process = None
        try:
            self.process = subprocess.Popen(cmd, cwd=self.folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=self.errors, creationflags=HIDDEN, bufsize=256 * 1024)
            hello = self._line().split()
            if len(hello) != 7 or hello[:3] != ["ok", "ratnes-pipe", "1"] or hello[4:] != ["256", "240", "48000"]:
                raise Problem("Unexpected emulator protocol. Use the ratnes included in this release.")
            self.region = hello[3]
            self.palette = self.data("palette", 1536)
            if len(self.palette) != 1536:
                raise Problem("Missing display palette.")
            self.total = int(self.text("movie").split()[-1])
            self.frame = self.cycles = 0
        except BaseException:
            self.close()
            raise

    def _line(self):
        line = self.process.stdout.readline(4096)
        if not line or not line.endswith(b"\n"):
            self.errors.seek(0)
            msg = self.errors.read(1600).decode("utf-8", errors="replace").strip()
            raise Problem(msg.removeprefix("ratnes: ") or "The emulator stopped. Reopen the game.")
        return line.decode("utf-8", errors="replace").rstrip("\n")

    def _send(self, command):
        if "\n" in command or "\r" in command or "\x00" in command or len(command) > 4000:
            raise Problem("Invalid console command.")
        try:
            self.process.stdin.write(command.encode("ascii") + b"\n")
            self.process.stdin.flush()
        except (OSError, ValueError) as exc:
            raise Problem("Lost the emulator connection. Reopen the game.") from exc
        return self._line()

    def text(self, cmd):
        line = self._send(cmd)
        if not line.startswith("ok "):
            raise Problem(line.removeprefix("err "))
        return line[3:]

    def _payload(self, size):
        data = self.process.stdout.read(size)
        if len(data) != size or self.process.stdout.read(4) != b"end\n":
            raise Problem("Incomplete emulator response.")
        return data

    def data(self, cmd, limit):
        line = self._send(cmd)
        if not line.startswith("data "):
            raise Problem(line.removeprefix("err "))
        n = int(line[5:])
        if not 0 <= n <= limit:
            raise Problem("Unexpected emulator data size.")
        return self._payload(n)

    def picture(self, command):
        line = self._send(command)
        if line == "err end of movie":
            return None
        if not line.startswith("frame "):
            raise Problem(line.removeprefix("err "))
        self.frame, self.cycles, video, audio = map(int, line.split()[1:])
        if video != PIXELS or audio < 0 or audio > 65536 or audio % 2:
            raise Problem("Invalid picture or audio length.")
        data = self._payload(video + audio)
        return data[:video], data[video:]

    def save(self):
        self.text("save slot.state")
        return self.state.read_bytes()

    def load(self, data):
        self.state.write_bytes(data)
        _, f, c = self.text("load slot.state").split()
        self.frame, self.cycles = int(f), int(c)

    def peek(self, address, size=1):
        row = self.text(f"peek {address:04X} {size}")
        return bytes.fromhex(row.split()[-1])

    def close(self):
        p = self.process
        if p is not None:
            if p.poll() is None:
                try:
                    p.stdin.close()
                    p.wait(timeout=2)
                except (subprocess.TimeoutExpired, OSError):
                    p.kill()
                    p.wait()
            for stream in (p.stdout, p.stdin):
                try:
                    stream.close()
                except OSError:
                    pass
            self.process = None
        self.errors.close()
        self.temp.cleanup()
