"""Reads what a program ran that the counting compiler built, and writes it as lines of a profile.

The counters stand in the program's own memory. This starts it as a debugger would, lets it run,
and reads them as it exits, so the program needs no code for it. Only for x86-64 Linux.

The lines' format is described in rattle/compiler/backend/profile/src/lib.rt in the Rattle
compiler. How they are chosen follows compiler/base/src/counts.rt in its tools/profile/counting.patch
(Copyright 2026 Anthropic PBC, Apache-2.0).
"""
import array
import collections
import ctypes
import os
import struct

DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"

# From <sys/ptrace.h>.
TRACEME, CONT, SETOPTIONS = 0, 7, 0x4200
TRACE_EXIT, EXIT_EVENT = 0x40, 6

# The functions whose lines have a name and marks make up this share of all runs.
MARKED = 0.98


class Program:
    """A counting program: where its counters are, and whose."""

    def __init__(self, path):
        self.path = path
        with open(path, "rb") as file:
            self.file = file.read()
        symbols = self._symbols()
        self.first = symbols["counts::first"]
        self.blocks = (symbols["counts::end"] - self.first) // 16
        at = self._offset(symbols["counts::table"])
        text = self.file[at:self.file.index(b"\0", at)].decode()
        self.functions, self.calls = [], []
        counter = 0
        for line in text.splitlines():
            kind, *words = line.split(" ")
            if kind == "f":
                self.functions.append((words[0], words[1], counter, int(words[2]), words[3], words[4]))
                counter += int(words[2])
            else:
                self.calls.append((words[0], words[1], int(words[2])))
        if counter != self.blocks:
            raise ValueError(f"{path} has {self.blocks} counters but names {counter} blocks")

    def _symbols(self):
        """The address of each of our symbols."""
        table, size, count = struct.unpack_from("<Q", self.file, 40)[0], *struct.unpack_from("<HH", self.file, 58)
        sections = [struct.unpack_from("<IIQQQQIIQQ", self.file, table + size * i) for i in range(count)]
        found = {}
        for section in sections:
            if section[1] != 2:
                continue
            names = sections[section[6]][4]
            for at in range(section[4], section[4] + section[5], 24):
                name, _, _, _, value, _ = struct.unpack_from("<IBBHQQ", self.file, at)
                if self.file.startswith(b"counts::", names + name):
                    found[self.file[names + name:self.file.index(b"\0", names + name)].decode()] = value
        return found

    def _offset(self, address):
        """Where the file has what is loaded at an address."""
        table, size, count = struct.unpack_from("<Q", self.file, 32)[0], *struct.unpack_from("<HH", self.file, 54)
        for i in range(count):
            kind, _, offset, start, _, length, _, _ = struct.unpack_from("<IIQQQQQQ", self.file, table + size * i)
            if kind == 1 and start <= address < start + length:
                return offset + address - start
        raise ValueError(f"nothing is loaded at {address:x}")

    def run(self, arguments):
        """Runs it to its end, and gives how often each block ran."""
        libc = ctypes.CDLL(None, use_errno=True)
        libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]
        child = os.fork()
        if child == 0:
            null = os.open("/dev/null", os.O_RDWR)
            for stream in range(3):
                os.dup2(null, stream)
            libc.ptrace(TRACEME, 0, None, None)
            os.execv(self.path, [self.path, *arguments])
        os.waitpid(child, 0)
        if libc.ptrace(SETOPTIONS, child, None, TRACE_EXIT) != 0:
            raise OSError(ctypes.get_errno(), "this system lets no process trace its child")
        signal = 0
        while True:
            libc.ptrace(CONT, child, None, signal)
            _, status = os.waitpid(child, 0)
            if not os.WIFSTOPPED(status):
                raise RuntimeError(f"{self.path} ended before its counters were read")
            if status >> 16 == EXIT_EVENT:
                break
            signal = os.WSTOPSIG(status)
        counts = self._read(child)
        libc.ptrace(CONT, child, None, None)
        _, status = os.waitpid(child, 0)
        if status != 0:
            raise RuntimeError(f"{' '.join(arguments)}: ended with status {status}")
        return counts

    def _read(self, child):
        own = os.path.realpath(self.path)
        with open(f"/proc/{child}/maps", encoding="utf-8") as maps:
            base = min(int(line.split("-")[0], 16) for line in maps if line.rstrip("\n").endswith(" " + own))
        with open(f"/proc/{child}/mem", "rb", buffering=0) as memory:
            memory.seek(base + self.first)
            data = b""
            while len(data) < 16 * self.blocks:
                data += memory.read(16 * self.blocks - len(data))
        return array.array("Q", data)[::2]

    def function_lines(self, counts):
        """The functions that ran, hottest first."""
        lines = []
        for ident, shape, first, blocks, name, marks in self.functions:
            own = counts[first:first + blocks]
            if own[0] == 0:
                continue
            while own[-1] == 0:
                own.pop()
            digits = "".join(DIGITS[min(it.bit_length(), 35)] for it in own)
            lines.append((sum(own), f"f {ident} {shape} {digits}", f" {name} {marks[:2 * len(own)]}"))
        lines.sort(key=lambda it: (-it[0], it[1]))
        total, before, kept = sum(it[0] for it in lines), 0, []
        for runs, line, marks in lines:
            kept.append(line + (marks if before < MARKED * total else ""))
            before += runs
        return kept

    def call_lines(self, counts, share, most):
        """The calls that ran most often: as many as make up that share of all, but no more than `most`."""
        sums = collections.Counter()
        for caller, callee, counter in self.calls:
            sums[f"c {caller} {callee}"] += counts[counter]
        total, before, kept = sum(sums.values()), 0, []
        for line, runs in sorted(sums.items(), key=lambda it: (-it[1], it[0])):
            if before >= share * total or len(kept) == most:
                break
            kept.append(line)
            before += runs
        return kept
