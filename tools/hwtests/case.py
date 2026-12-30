"""One test: a piece of assembly that starts in a known state and leaves bytes at $0300 (runner.s)."""

# The cycles that `pause` in runner.s takes for A = X = 0 with `lda #`, `ldx #` and `jsr` in front, measured on the chip.
PAUSE = 292


class Case:
    def __init__(self, group, name, code, count, timed=True, source="chip", series=None, shift=0, steady=False,
                 start=0):
        """`count` bytes at $0300 count. `timed`: so does the number of cycles. `source`: where the expected
        values come from: `chip` is a run of `chip.c`, anything else is a text for people. Tests that differ only
        in when something happens share a `series`, and `shift` says how many cycles each lasts longer for that
        reason alone. build.py refuses a series in which nothing changes, since it has missed its moment, and one that
        changes although it is called `steady`. `start` is for the PPU's tests: which of three dots they begin in."""
        assert count <= 32 and len(name) <= 27, name
        self.group, self.name, self.code, self.count, self.timed, self.source = group, name, code, count, timed, source
        self.series, self.shift, self.steady, self.start = series, shift, steady, start

    @property
    def key(self):
        return self.group + "/" + self.name


def pause(cycles):
    """Code that takes so many cycles. Up to 400 of them it changes no register and no flag, above that all but S."""
    if cycles > 400:
        rest = cycles - PAUSE
        return "lda #%d\nldx #%d\njsr pause\n" % (rest & 0xFF, rest >> 8)
    calls, rest = divmod(cycles, 12)
    if rest == 1 and calls:
        calls, rest = calls - 1, 13
    assert cycles == 0 or cycles > 1, "%d cycles can't be waited for" % cycles
    odd = rest & 1
    return "jsr nothing\n" * calls + "jmp *+3\n" * odd + "nop\n" * ((rest - 3 * odd) // 2)


COST = {"pha": 3, "php": 3, "pla": 4, "plp": 4, "jsr": 6, "rts": 6, "rti": 6, "brk": 7, "jmp": 3}


def cost(line):
    """The cycles of an instruction without a DMA, a branch or an index."""
    name, _, operand = line.partition(" ")
    if name == "jsr" and operand == "nothing":
        return 12
    if name in COST:
        return COST[name]
    if not operand or operand.startswith("#"):
        return 2
    assert "," not in operand and name[0] != "b" or name == "bit", line
    return 3 if len(operand) == 3 else 4


class Script:
    """Code with a clock. `t` is the cycle of the test in which the next instruction begins, the first being 0."""

    def __init__(self, text=""):
        self.text, self.t = "", 0
        self.do(text)

    def do(self, text):
        self.text += text
        self.t += sum(cost(line) for line in text.splitlines())
        return self

    def until(self, t):
        """Waits, and spoils A, X, Y and the flags if that takes more than 400 cycles."""
        self.text += pause(t - self.t)
        self.t = t
        return self

    def put(self, value, at):
        return self.do("lda #$%02X\nsta $%04X\n" % (value, at))

    def look(self, at, place):
        return self.do("lda $%04X\nsta $%04X\n" % (at, 0x0300 + place))
