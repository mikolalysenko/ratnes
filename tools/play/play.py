#!/usr/bin/env python3
"""Minimal local web viewer for `ratnes pipe` (Python 3 standard library only)."""
import argparse
import http.server
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
INDEX_HTML = os.path.join(HERE, "index.html")


class PipeError(RuntimeError):
    pass


class RatnesPipe:
    """Thread-safe wrapper around a `ratnes pipe` subprocess."""

    def __init__(self, ratnes_bin, rom, movie=None, force=False, record=None, state_file=None):
        cmd = [ratnes_bin, "pipe", rom]
        if movie:
            cmd.extend(["--movie", movie])
        if force:
            cmd.append("--force")
        if record:
            cmd.extend(["--record", record])

        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.lock = threading.Lock()
        self.state_file = state_file
        self.slot_files = [
            state_file if i == 0 else f"{state_file}.slot{i}"
            for i in range(10)
        ]
        self.frame = 0
        self.cycles = 0
        self.movie_cursor = 0
        self.movie_total = 0

        greeting = self._readline()
        parts = greeting.split(" ")
        if len(parts) != 7 or parts[0] != "ok" or parts[1] != "ratnes-pipe" or parts[2] != "1":
            stderr = self._read_stderr()
            self.close()
            raise PipeError(f"unexpected pipe greeting: {greeting!r} ({stderr})")

        self.region = parts[3]
        self.width = int(parts[4])
        self.height = int(parts[5])
        self.sample_rate = int(parts[6])

        self.palette = list(self._fetch_palette())
        self._refresh_movie()

    def _read_stderr(self):
        try:
            return self.proc.stderr.read().decode("utf-8", errors="replace").strip()
        except Exception:
            return ""

    def _readline(self):
        raw = self.proc.stdout.readline()
        if not raw:
            raise PipeError("ratnes pipe closed stdout unexpectedly")
        return raw.decode("utf-8").rstrip("\r\n")

    def _read_exact(self, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = self.proc.stdout.read(n - len(buf))
            if not chunk:
                raise PipeError("ratnes pipe truncated binary reply")
            buf.extend(chunk)
        return bytes(buf)

    def _send(self, line):
        self.proc.stdin.write((line + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def _read_trailer(self):
        trailer = self._read_exact(4)
        if trailer != b"end\n":
            raise PipeError(f"bad binary trailer: {trailer!r}")

    def _fetch_palette(self):
        self._send("palette")
        line = self._readline()
        parts = line.split(" ")
        if len(parts) != 2 or parts[0] != "data":
            raise PipeError(f"palette failed: {line}")
        length = int(parts[1])
        data = self._read_exact(length)
        self._read_trailer()
        return data

    def _refresh_movie(self):
        self._send("movie")
        line = self._readline()
        parts = line.split(" ")
        if len(parts) == 4 and parts[0] == "ok" and parts[1] == "movie":
            self.movie_cursor = int(parts[2])
            self.movie_total = int(parts[3])

    def slots_status(self):
        with self.lock:
            return [os.path.exists(p) for p in self.slot_files]

    def info(self):
        with self.lock:
            return {
                "region": self.region,
                "width": self.width,
                "height": self.height,
                "sampleRate": self.sample_rate,
                "palette": self.palette,
                "frame": self.frame,
                "cycles": self.cycles,
                "movie": {"cursor": self.movie_cursor, "total": self.movie_total},
                "slots": [os.path.exists(p) for p in self.slot_files],
            }

    def step(self, pad0=0, pad1=0, use_movie=False):
        with self.lock:
            if use_movie:
                self._send("step_movie")
            else:
                p0 = max(0, min(255, int(pad0)))
                p1 = max(0, min(255, int(pad1)))
                self._send(f"step {p0:02x} {p1:02x}")
            line = self._readline()
            if line.startswith("err "):
                return None, line[4:]
            parts = line.split(" ")
            if len(parts) != 5 or parts[0] != "frame":
                raise PipeError(f"unexpected step reply: {line!r}")
            self.frame = int(parts[1])
            self.cycles = int(parts[2])
            video_len = int(parts[3])
            audio_len = int(parts[4])
            video = self._read_exact(video_len)
            audio = self._read_exact(audio_len) if audio_len else b""
            self._read_trailer()
            if use_movie:
                self.movie_cursor += 1
            return (video, audio, self.frame, self.cycles, self.movie_cursor, self.movie_total), None

    def reset(self):
        with self.lock:
            self._send("reset")
            line = self._readline()
            if line.startswith("err "):
                return None, line[4:]
            parts = line.split(" ")
            self.frame = int(parts[2])
            self.cycles = int(parts[3])
            return {"ok": True, "frame": self.frame, "cycles": self.cycles}, None

    def _slot_path(self, slot):
        try:
            idx = int(slot)
        except (TypeError, ValueError):
            return None, None
        if not (0 <= idx < len(self.slot_files)):
            return None, None
        return idx, self.slot_files[idx]

    def save_state(self, slot=0):
        idx, path = self._slot_path(slot)
        if path is None:
            return None, "slot must be 0-9"
        with self.lock:
            self._send(f"save {path}")
            line = self._readline()
            if line.startswith("err "):
                return None, line[4:]
            parts = line.split(" ")
            return {
                "ok": True,
                "slot": idx,
                "frame": self.frame,
                "cycles": self.cycles,
                "bytes": int(parts[2]),
                "path": path,
                "slots": [os.path.exists(p) for p in self.slot_files],
            }, None

    def load_state(self, slot=0):
        idx, path = self._slot_path(slot)
        if path is None:
            return None, "slot must be 0-9"
        with self.lock:
            self._send(f"load {path}")
            line = self._readline()
            if line.startswith("err "):
                return None, line[4:]
            parts = line.split(" ")
            self.frame = int(parts[2])
            self.cycles = int(parts[3])
            return {
                "ok": True,
                "slot": idx,
                "frame": self.frame,
                "cycles": self.cycles,
                "slots": [os.path.exists(p) for p in self.slot_files],
            }, None

    def close(self):
        if self.proc.poll() is None:
            try:
                with self.lock:
                    self._send("quit")
                    self.proc.stdout.readline()
            except Exception:
                pass
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is not None and not stream.closed:
                stream.close()


def make_handler(pipe, html_bytes):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _write_json(self, code, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            try:
                if path == "/" or path == "/index.html":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html_bytes)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(html_bytes)
                elif path == "/api/info":
                    self._write_json(200, pipe.info())
                else:
                    self._write_json(404, {"error": "not found"})
            except (BrokenPipeError, ConnectionResetError):
                return

        def _read_json_body(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            try:
                if path == "/api/step":
                    body = self._read_json_body()
                    result, err = pipe.step(
                        pad0=body.get("pad0", 0),
                        pad1=body.get("pad1", 0),
                        use_movie=bool(body.get("movie", False)),
                    )
                    if err is not None:
                        code = 409 if err == "end of movie" else 400
                        self._write_json(code, {"error": err})
                        return
                    video, audio, frame, cycles, mc, mt = result
                    want_audio = bool(body.get("audio", False))
                    payload = video + audio if want_audio else video
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(payload)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Ratnes-Frame", str(frame))
                    self.send_header("X-Ratnes-Cycles", str(cycles))
                    self.send_header("X-Ratnes-Video-Len", str(len(video)))
                    self.send_header("X-Ratnes-Audio-Len", str(len(audio)))
                    self.send_header("X-Ratnes-Sample-Rate", str(pipe.sample_rate))
                    self.send_header("X-Ratnes-Movie-Cursor", str(mc))
                    self.send_header("X-Ratnes-Movie-Total", str(mt))
                    self.end_headers()
                    self.wfile.write(payload)
                elif path == "/api/reset":
                    data, err = pipe.reset()
                    self._write_json(200 if err is None else 400, data or {"error": err})
                elif path == "/api/save":
                    body = self._read_json_body()
                    data, err = pipe.save_state(slot=body.get("slot", 0))
                    self._write_json(200 if err is None else 400, data or {"error": err})
                elif path == "/api/load":
                    body = self._read_json_body()
                    data, err = pipe.load_state(slot=body.get("slot", 0))
                    self._write_json(200 if err is None else 400, data or {"error": err})
                else:
                    self._write_json(404, {"error": "not found"})
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception as exc:
                self._write_json(500, {"error": str(exc)})

    return Handler


def default_ratnes_bin():
    env = os.environ.get("RATNES")
    if env:
        return env
    candidate = os.path.join(REPO_ROOT, "build", "ratnes-dev")
    if os.path.exists(candidate):
        return candidate
    return "ratnes"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Play a ROM in a browser via `ratnes pipe`.")
    parser.add_argument("rom", help="Path to an iNES or NES 2.0 ROM image")
    parser.add_argument("--ratnes", default=default_ratnes_bin(), help="Path to ratnes executable")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="HTTP port (default: 8080; 0 for free port)")
    parser.add_argument("--movie", help="Optional .fm2 or .rnm movie to play")
    parser.add_argument("--force", action="store_true", help="Ignore movie ROM hash mismatch")
    parser.add_argument("--record", help="Optional .rnm output path for recording")
    parser.add_argument("--state", help="Savestate file path for Save/Load buttons")
    args = parser.parse_args(argv)

    with open(INDEX_HTML, "rb") as f:
        html_bytes = f.read()

    tmp_dir = None
    state_file = args.state
    if not state_file:
        tmp_dir = tempfile.TemporaryDirectory(prefix="ratnes-play-")
        state_file = os.path.join(tmp_dir.name, "slot0.state")

    pipe = RatnesPipe(
        args.ratnes,
        args.rom,
        movie=args.movie,
        force=args.force,
        record=args.record,
        state_file=state_file,
    )
    server = http.server.ThreadingHTTPServer((args.host, args.port), make_handler(pipe, html_bytes))
    host, port = server.server_address
    print(f"ratnes play: http://{host}:{port}/", flush=True)

    def stop_handler(_signum, _frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop_handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        pipe.close()
        if tmp_dir is not None:
            tmp_dir.cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
