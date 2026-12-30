#!/usr/bin/env python3
"""Finds the inputs that reach a goal in a game in the fewest frames: docs/route.md.

  route.py search QUESTION [-o OUT.fm2] [--gpu] [--width N] [--frames N] ...

A question is a text file of "name = value" lines:

  rom    = game.nes
  start  = start.fm2             inputs from power-on to where the search begins
  inputs = R+B R+A+B R -         what may be pressed ("-": nothing)
  let x  = word(0x86, 0x6D)      names for later lines; word: low byte, high byte
  score  = x * 4 + s8(ram[0x57]) the larger the better
  stage  = x >= 200              on the way, before the goal: one line for each place to come by, in their order
  goal   = x >= 430              reached?
  dead   = ram[0x0E] == 11       not worth going on?
  niche  = ram[0xCE] // 16       keep some of each (quota says how many), or auto: found by trying
  ignore = auto 0x200-0x2FF 0x7E0  memory that doesn't make two states different; auto: all that no
                                 frame reads after an earlier one wrote it, as far as tries show
  lift   = plain                 search with the program alone, without clock, picture and sound,
                                 or, with the name of a C file, with a step of your own
  reduce = safe                  leave out calls that change nothing (safe), or nothing that
                                 score, goal, dead and niche show (bold)
  width = 20000, time, quota, hold, frames, more, learn: numbers; see docs/route.md

Whatever the search finds is played again from power-on before it is written. The files it makes from the
game are kept in a private folder ($ROUTE_CACHE, else ~/.cache/ratnes-route), because they contain the game."""
import argparse, ast, copy, hashlib, os, re, shutil, subprocess, sys, time

try: import fcntl
except ImportError: fcntl = None

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lift, translate
from tools.kit import image, pads

BUTTONS = dict(A=1, B=2, SELECT=4, START=8, SEL=4, ST=8, S=4, T=8, UP=16, DOWN=32, LEFT=64, RIGHT=128, U=16, D=32, L=64, R=128)
RUNS = 32 # so many random runs show a reduction what matters
QUOTA = 3 # so many states of a niche go on, if the question doesn't say
PARTS = 9 # into so many files a game is compiled, if there are as many cores
DECIDES = 80 # `niche = auto`: in so many of 1,000 tries a byte has to change the score to count
NUMBERS = dict(width=10000, quota=None, hold=1, frames=1000, more=0, picture=0, seen=256, time=0, memory=4096)


class Mistake(Exception): pass


class Needs(Exception):
    """The machine was built without something that the program uses: 'sound' for the sound chip's counters and their
    interrupts, 'ram_code' for programs in RAM, 'wram' for the RAM on the cartridge."""


# ---- formulas: Python's grammar, C's 32-bit numbers

class Formula(ast.NodeVisitor):
    """An expression over ram[..], wram[..], word(low, high), s8(..), min, max, abs, bit(value, n), pad and names, as C."""
    OPS = {ast.Add: '+', ast.Sub: '-', ast.Mult: '*', ast.BitAnd: '&', ast.BitOr: '|', ast.BitXor: '^', ast.LShift: '<<', ast.RShift: '>>'}
    TESTS = {ast.Eq: '==', ast.NotEq: '!=', ast.Lt: '<', ast.LtE: '<=', ast.Gt: '>', ast.GtE: '>='}

    def __init__(self, names): self.names = names

    def generic_visit(self, node): raise Mistake('a formula cannot have "%s"' % ast.unparse(node) if hasattr(ast, 'unparse') else type(node).__name__)

    def visit_Expression(self, n): return self.visit(n.body)

    def visit_Constant(self, n):
        if isinstance(n.value, bool) or not isinstance(n.value, int) or abs(n.value) > 0x7FFFFFFF: raise Mistake('only whole numbers of 32 bits')
        return '%d' % n.value

    def visit_Name(self, n):
        if n.id == 'pad': return '((i32)pad)'
        if n.id == 'stage': return '((i32)STAGE(s))'
        if n.id not in self.names: raise Mistake('the name "%s" is not known' % n.id)
        return 'v_%s(s, pad)' % n.id

    def visit_UnaryOp(self, n):
        op = {ast.USub: '-', ast.Not: '!', ast.Invert: '~'}.get(type(n.op))
        if not op: self.generic_visit(n)
        return '(%s%s)' % (op, self.visit(n.operand))

    def visit_BinOp(self, n):
        a, b = self.visit(n.left), self.visit(n.right)
        if isinstance(n.op, (ast.FloorDiv, ast.Div)): return 'over(%s, %s)' % (a, b)
        if isinstance(n.op, ast.Mod): return 'rest(%s, %s)' % (a, b)
        if type(n.op) not in self.OPS: self.generic_visit(n)
        return '(%s %s %s)' % (a, self.OPS[type(n.op)], b)

    def visit_BoolOp(self, n): return '(%s)' % (' && ' if isinstance(n.op, ast.And) else ' || ').join(self.visit(v) for v in n.values)

    def visit_Compare(self, n):
        out, left = [], self.visit(n.left)
        for op, r in zip(n.ops, n.comparators):
            if type(op) not in self.TESTS: self.generic_visit(n)
            right = self.visit(r)
            out.append('(%s %s %s)' % (left, self.TESTS[type(op)], right))
            left = right
        return '(%s)' % ' && '.join(out)

    def visit_IfExp(self, n): return '(%s ? %s : %s)' % (self.visit(n.test), self.visit(n.body), self.visit(n.orelse))

    def visit_Subscript(self, n):
        if not isinstance(n.value, ast.Name) or n.value.id not in ('ram', 'wram'): self.generic_visit(n)
        index = getattr(n.slice, 'value', n.slice) if type(n.slice).__name__ == 'Index' else n.slice
        return '((i32)%s((u32)(%s)))' % ('RAM_AT' if n.value.id == 'ram' else 'WRAM_AT', self.visit(index))

    def visit_Call(self, n):
        if not isinstance(n.func, ast.Name) or n.keywords: self.generic_visit(n)
        f, a = n.func.id, [self.visit(x) for x in n.args]
        if f == 'word' and len(a) == 2: return '((i32)(RAM_AT((u32)(%s)) | RAM_AT((u32)(%s)) << 8))' % tuple(a)
        if f == 's8' and len(a) == 1: return 'signed_byte(%s)' % a[0]
        if f == 'abs' and len(a) == 1: return 'far_from_0(%s)' % a[0]
        if f in ('min', 'max') and len(a) >= 2:
            out = a[0]
            for x in a[1:]: out = '%s_of(%s, %s)' % (f, out, x)
            return out
        if f == 'bit' and len(a) == 2: return '((%s) >> (%s) & 1)' % tuple(a)
        raise Mistake('no function "%s" with %d values' % (f, len(a)))


def formula(text, names):
    try: return Formula(names).visit(ast.parse(text.strip(), mode='eval'))
    except SyntaxError: raise Mistake('cannot read the formula "%s"' % text)


def niche(text, names):
    """One formula is a number below 65,536. Several, with commas, are mixed into one: states are in the same niche if all agree."""
    try: t = ast.parse('(%s)' % text.strip(), mode='eval').body
    except SyntaxError: raise Mistake('cannot read the formula "%s"' % text)
    if not isinstance(t, ast.Tuple): return formula(text, names)
    out = '1u'
    for x in t.elts: out = 'seek_mix(%s, %s)' % (out, Formula(names).visit(x))
    return '(i32)(%s & 0xFFFFu)' % out


# ---- movies

def one_pad(text):
    v = 0
    if text != '-':
        for k in text.upper().split('+'):
            if k not in BUTTONS: raise Mistake('no button "%s"' % k)
            v |= BUTTONS[k]
    return v


def read_movie(path):
    """The movie in a file. tools/kit/pads.py has the forms; what has another name is two hexadecimal numbers a line."""
    form = os.path.splitext(path)[1].lower()
    try: m = pads.read(path, form if form in pads.READ else '.pads')
    except (pads.PadError, OSError) as e: raise Mistake('%s: %s' % (path, e))
    if m.flags or m.events: raise Mistake('%s: resets, and inputs that change within a frame, are not supported' % path)
    if not m.pads: raise Mistake('%s has no inputs' % path)
    return m


def read_pads(path): return read_movie(path).pads


def phase(movie, path):
    """(dot-offset, get-first): the console's phase at power-on, as docs/nondeterminism.md has it."""
    head = dict(pads.START, **{'power-on.dot-offset': '0', 'power-on.get-first': '0'})
    head.update((k, v) for k, v in movie.head.items() if k == 'region' or k.startswith('power-on.') and k != 'power-on.palette')
    dot, get = int(head.pop('power-on.dot-offset')) % 3, int(head.pop('power-on.get-first'))
    other = ['%s %s' % kv for kv in head.items() if kv not in pads.START.items()]
    if other: raise Mistake('%s: a start with %s is not supported' % (path, ', '.join(other)))
    return dot, get


def write_pads(path, movie): pads.write(path, movie, form='.pads')


# ---- questions

class Question:
    def __init__(self, path):
        self.dir, self.lets, self.text = os.path.dirname(os.path.abspath(path)), {}, {}
        self.numbers = dict(NUMBERS)
        self.learn, self.reduce, self.lift, self.carried = [], 'no', 'no', None
        self.stages = []
        self.sense = False # is the niche to be found?
        self.needed = set() # the calls that a reduction could not leave out
        self.tests = [] # inputs on which a reduction is tried when it is ready
        self.ways = [] # (n, inputs after the start): what a reduction has to keep right, from frame n on
        with open(path, encoding="utf-8") as f: lines = f.readlines()
        for n, line in enumerate(lines, 1):
            line = line.split('#')[0].strip()
            if not line: continue
            m = re.match(r'(?:(let)\s+)?([A-Za-z_]\w*)\s*=\s*(.+)$', line)
            if not m: raise Mistake('%s, line %d: not "name = value"' % (path, n))
            let, name, value = m.groups()
            try:
                if let and name in ('stage', 'pad', 'ram', 'wram'): raise Mistake('"%s" has a meaning already' % name)
                if let: self.lets[name] = formula(value, self.lets)
                elif name in NUMBERS: self.numbers[name] = int(value, 0)
                elif name == 'niche': self.sense, self.text[name] = value == 'auto', '0' if value == 'auto' else niche(value, self.lets)
                elif name == 'stage': self.stages.append(formula(value, self.lets))
                elif name in ('score', 'goal', 'dead'): self.text[name] = formula(value, self.lets)
                elif name in ('rom', 'start', 'inputs', 'ignore'): self.text[name] = value
                elif name == 'reduce':
                    if value not in ('safe', 'bold', 'no'): raise Mistake('reduce is safe, bold or no')
                    self.reduce = value
                elif name == 'lift':
                    self.lift = value if value in ('plain', 'no') else self.file(value)
                    if value not in ('plain', 'no') and not os.path.isfile(self.lift): raise Mistake('lift is plain, no or a file, and there is no file %s' % value)
                elif name == 'learn': self.learn = [self.file(v) for v in value.split()]
                else: raise Mistake('"%s" is not something a question can say' % name)
            except (Mistake, ValueError) as e: raise Mistake('%s, line %d: %s' % (path, n, e))
        for need in ('rom', 'start', 'inputs', 'score', 'goal'):
            if need not in self.text: raise Mistake('%s doesn\'t say its %s' % (path, need))
        if len(self.stages) > 30: raise Mistake('more than 30 stages')
        if self.stages: # those that are further on come first, unless the score speaks of it itself
            self.text['stages'] = ', '.join(self.stages)
            if 'STAGE(s)' not in self.text['score'] + ''.join(self.lets.values()): self.text['score'] += ' + ((i32)STAGE(s) << 26)'
            self.text['goal'] = 'STAGE(s) == %du && (%s)' % (len(self.stages), self.text['goal'])
        self.rom, self.movie = self.file(self.text['rom']), read_movie(self.file(self.text['start']))
        self.start, self.phase = self.movie.pads, phase(self.movie, self.file(self.text['start']))
        self.pads = []
        for t in self.text['inputs'].split():
            two = t.split('/')
            p = one_pad(two[0]) | (one_pad(two[1]) << 8 if len(two) > 1 else 0)
            if p not in self.pads: self.pads.append(p)

    def file(self, name): return os.path.join(self.dir, os.path.expanduser(name))

    def mask(self, size, first):
        m = bytearray(b'\xff' * size)
        if self.carried: m = bytearray(255 if self.carried[first + i] else 0 for i in range(size))
        for t in self.text.get('ignore', '').split():
            if t == 'auto': continue
            a, _, b = t.partition('-')
            a, b = int(a, 0), int(b or a, 0)
            if not 0 <= a <= b <= 0x7FFF: raise Mistake('cannot ignore %s' % t)
            for i in range(max(a, first), min(b, first + size - 1) + 1): m[i - first] = 0
        return bytes(m)

    def key_rows(self, wram):
        """For key_of in layer.h: the rows of 32 bytes in which something counts, with a salt for each of their words."""
        out, words, n = [], [], 0
        for name, area, size, m in (('RAM', 's->ram', 2048, self.mask(2048, 0)), ('WRAM', 's->wram', wram, self.mask(wram, 0x6000)), ('NT', 's->nt', 2048, b'\xff' * 2048)):
            if name == 'NT' and (not self.numbers['picture'] or self.lift != 'no'): continue
            masks = [int.from_bytes(m[i:i + 8], 'little') for i in range(0, size, 8)]
            rows = [r for r in range(size // 32) if any(masks[4 * r:4 * r + 4])]
            salts = []
            for k, r in enumerate(rows):
                for j in range(4):
                    x = (n + 1) * 0x9E3779B97F4A7C15 & (1 << 64) - 1 # splitmix64
                    x = (x ^ x >> 30) * 0xBF58476D1CE4E5B9 & (1 << 64) - 1
                    x = (x ^ x >> 27) * 0x94D049BB133111EB & (1 << 64) - 1
                    n += 1
                    salts.append((x ^ x >> 31) if masks[4 * r + j] else 0)
                    if masks[4 * r + j]: words.append('WORD(%s, %d, %d, 0x%016Xul, 0x%016Xul)' % (area, 4 * (k % 2) + j, 4 * r + j, masks[4 * r + j], salts[-1]))
            if len(rows) % 2: rows, salts, masks = rows + [size // 32], salts + [0] * 4, masks + [0] * 4 # nothing
            ats = [r if r < size // 32 else 0 for r in rows]
            out += ['#define SEEK_%s_ROWS %du' % (name, len(rows)), 'TABLE u16 SEEK_%s_AT[] = {%s};' % (name, ', '.join(map(str, ats or [0])))]
            for what, v in (('MASK', [x for r in rows for x in masks[4 * r:4 * r + 4]]), ('SALT', salts)):
                out.append('TABLE u64 SEEK_%s_%s[] = {%s};' % (name, what, ', '.join('0x%016Xul' % x for x in v or [0])))
        return ['#ifdef __OPENCL_VERSION__', '#define SEEK_WORDS ' + ' '.join(words), '#else'] + out + ['#endif']

    def goal_h(self, wram):
        f = ['/* made by route.py */', '#define SEEK_HOLD %d' % self.numbers['hold'], '#define SEEK_PICTURE %d' % self.numbers['picture'],
             '#ifndef RAM_AT /* reduce.c brings its own */', '#define RAM_AT(a) s->ram[(a) & 0x7FFu]', '#define WRAM_AT(a) %s' % ('s->wram[(a) & (RT_WRAM - 1u)]' if wram else '0u'), '#endif',
             ] + self.key_rows(wram)
        f += ['FN i32 signed_byte(i32 v) { return (v & 255) >= 128 ? (v & 255) - 256 : v & 255; }',
              'FN i32 far_from_0(i32 v) { return v < 0 ? -v : v; }',
              'FN i32 min_of(i32 a, i32 b) { return a < b ? a : b; }', 'FN i32 max_of(i32 a, i32 b) { return a > b ? a : b; }',
              '/* as Python divides: down */',
              'FN i32 over(i32 a, i32 b) { if (!b) return 0; const i32 q = a / b; return a % b && (a < 0) != (b < 0) ? q - 1 : q; }',
              'FN u32 seek_mix(u32 h, i32 v) { h = (h ^ (u32)v) * 0x9E3779B1u; return h ^ h >> 15; }',
              'FN i32 rest(i32 a, i32 b) { return b ? a - over(a, b) * b : 0; }']
        for name, c in self.lets.items(): f.append('FN i32 v_%s(const RtState *s, u32 pad) { (void)s; (void)pad; return %s; }' % (name, c))
        for name, kind, c in (('score', 'i32', self.text['score']), ('goal', 'u32', self.text['goal']), ('dead', 'u32', self.text.get('dead', '0')), ('niche', 'u32', self.text.get('niche', '0'))):
            f.append('FN %s seek_%s(const RtState *s, u32 pad) { (void)s; (void)pad; return (%s)(%s); }' % (kind, name, kind, c))
        f.append('FN void seek_on(RtState *s, u32 pad) { (void)s; (void)pad; %s}' % ''.join('if (STAGE(s) == %du && (%s)) STAGE(s) = %du; ' % (i, c, i + 1) for i, c in enumerate(self.stages)))
        return '\n'.join(f) + '\n'


# ---- building

def cache():
    d = os.environ.get('ROUTE_CACHE') or os.path.expanduser('~/.cache/ratnes-route')
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def digest(*files):
    h = hashlib.sha256()
    for f in files: h.update(open(f, 'rb').read() if os.path.exists(f) else f.encode()); h.update(b'\0')
    return h.hexdigest()[:16]


def inlined(path, dirs, done=None):
    """The text of a kernel file with its includes in place."""
    done = set() if done is None else done
    out = []
    for line in open(path):
        m = re.match(r'\s*#include "([\w.]+)"', line)
        if not m: out.append(line); continue
        name = m.group(1)
        if name in done and name != 'blocks.inc': continue
        done.add(name)
        found = next((os.path.join(d, name) for d in dirs if os.path.exists(os.path.join(d, name))), None)
        if found: out.append(inlined(found, dirs, done)) # own.h is there only if the question has one
    return ''.join(out)


class Build:
    """The programs for one question. A reduced one is made of another, by `reduced`."""
    def __init__(self, q, translated=True, **more):
        self.q, self.more = q, more
        self.as_card = os.environ.get('ROUTE_FORM') == 'card' # the processor runs the translated code in its form for a card: for the tests
        self.game = lift.Game(q.rom, phase=q.phase, **more)
        if self.game.left_out and any('wram' in str(v) for v in q.text.values()): raise Needs('wram')
        home = os.path.join(cache(), self.game.sha[:16])
        # a folder for each question, so that two searches in one game don't meet; what is compiled they share
        self.dir = os.path.join(home, digest(str((q.text, q.lift, q.reduce, q.numbers, q.start, q.phase, translated, self.game.sound, self.game.ram_code, self.game.wram))))
        self.bin = os.path.join(home, 'bin')
        for d in (self.dir, self.bin): os.makedirs(d, exist_ok=True)
        self.alone()
        for d in (self.bin, home): # what nobody has used for a month goes
            for n in os.listdir(d):
                f = os.path.join(d, n)
                last = os.path.join(f, 'lock') if d == home else f
                if n == 'bin' or not os.path.exists(last) or time.time() - os.path.getmtime(last) < 30 * 86400: continue
                if d == home: shutil.rmtree(f, ignore_errors=True)
                else: os.remove(f)
        self.cc = os.environ.get('CC') or next((c for c in ('clang', 'cc', 'gcc') if shutil.which(c)), 'cc')
        self.write('spec.h', self.game.spec())
        self.image = os.path.join(self.dir, 'rom.bin')
        with open(self.image, 'wb') as f: f.write(self.game.image())
        self.plain = self.start = self.image # as it is in the file; as a reduction finds it
        self.sources = [os.path.join(HERE, n) for n in ('machine.h', 'engine.c', 'lifted.h', 'layer.h', 'beam.c', 'again.c', 'gpu.h', 'replay.c', 'reduce.c', 'sense.c', 'slice.h', 'plain.h', 'mmc3.h', 'choose.cl')]
        self.fast, self.translated, self.whole, self.lifted, self.hand = translated, False, None, False, None
        self.auto = 'auto' in q.text.get('ignore', '').split()
        self.own = q.lift if q.lift not in ('plain', 'no') else None
        if not self.game.sound or not self.game.ram_code or self.game.left_out: self.tries(self.dir, '--cover') # raises Needs if it lacks one
        if self.own and q.reduce != 'no': raise Mistake('reduce is for the whole game and for lift = plain')
        if self.own and self.auto: self.find_carried() # what the whole machine carries
        if q.lift != 'no': self.take_plain()
        if self.auto and not self.own: self.find_carried()
        if self.fast: self.translate()

    def reduced(self, q):
        """The programs for the same question, without the calls that make no difference to it. q.ways has what to learn from."""
        b = copy.copy(self)
        b.q, b.game, b.image, b.translated = q, lift.Game(q.rom, phase=q.phase, **self.more), self.start, False
        if b.lifted: b.game.without_reads()
        b.leave_out()
        b.first = self # it plays the winners
        if b.auto: b.find_carried()
        if b.fast: b.translate()
        return b

    def alone(self):
        """Waits for a search with the same question. The lock ends with this program."""
        if not fcntl: return
        self.lock = open(os.path.join(self.dir, 'lock'), 'w')
        try: fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print('another search has the same question: waiting for its end', file=sys.stderr)
            fcntl.flock(self.lock, fcntl.LOCK_EX)

    def write(self, name, text):
        p = os.path.join(self.dir, name)
        if not os.path.exists(p) or open(p).read() != text:
            with open(p, 'w') as f: f.write(text)
        return p

    def compile(self, name, source, extra, where=None):
        where = where or self.dir
        as_card = self.translated and self.as_card
        blocks = os.path.join(self.card if as_card else self.dir, 'blocks.inc')
        flags = ['-march=native', '-w'] + ([] if '-O1' in extra else ['-O3']) + (['-DRT_LIFTED'] if self.translated else []) + (['-DRT_CARD=1', '-DRT_MEETS=%d' % self.meets, '-DRT_STORE=%d' % self.store] if as_card else []) + (['-DRT_PLAIN'] + (['-DRT_OWN=1'] if self.own else []) if self.lifted else []) + extra
        key = digest(*(self.sources + [os.path.join(self.dir, 'spec.h'), blocks if self.translated else 'none', os.path.join(where, 'goal.h') if source != 'replay.c' else 'none', self.cc, ' '.join(flags)]))
        exe = os.path.join(self.bin, '%s-%s' % (name, key))
        if os.path.exists(exe): os.utime(exe); return exe
        apart = source in ('beam.c', 'again.c', 'sense.c') and not as_card
        parts = self.engine([f for f in flags if f not in ('-shared', '-fPIC', '-fvisibility=hidden')]) if apart else []
        self.compilers([(exe, flags + ['-DRT_ELSEWHERE'] * apart + ['-I' + where] + (['-I' + self.card] if as_card else []) + ['-I' + self.dir, '-I' + HERE, os.path.join(HERE, source)] + parts + ['-lm', '-ldl', '-lpthread'])])
        return exe

    def engine(self, flags):
        """The machine and the game's blocks as object files (engine.c): most of the work, and the same for all questions on a game."""
        n = max(2, min(PARTS, os.cpu_count() or 4)) if self.translated else 1
        flags = flags + ['-DRT_PARTS=%d' % n, '-fPIC', '-c']
        key = digest(*([os.path.join(HERE, f) for f in ('engine.c', 'machine.h', 'plain.h', 'mmc3.h', 'lifted.h')] + [os.path.join(self.dir, 'spec.h'), os.path.join(self.dir, 'blocks.inc') if self.translated else 'none', self.own or 'none', self.cc, ' '.join(flags)]))
        parts = [os.path.join(self.bin, 'engine-%s-%d.o' % (key, i)) for i in range(n)]
        for p in parts:
            if os.path.exists(p): os.utime(p)
        self.compilers([(p, flags + ['-DRT_PART=%d' % i, '-I' + self.dir, '-I' + HERE, os.path.join(HERE, 'engine.c')]) for i, p in enumerate(parts) if not os.path.exists(p)])
        return parts

    def compilers(self, jobs):
        """Runs the compiler for each (file to make, arguments), all at once."""
        fresh = lambda path: '%s.%d' % (path, os.getpid())
        running = [subprocess.Popen([self.cc] + args + ['-o', fresh(path)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) for path, args in jobs]
        said = [r.communicate()[1] for r in running]
        for r, text in zip(running, said):
            if r.returncode: raise Mistake('%s failed:\n%s' % (self.cc, text[:3000]))
        for path, _ in jobs: os.replace(fresh(path), path)

    def translate(self):
        """Which places the game runs, from the start of the question and from the movies to learn from."""
        once = os.path.join(self.dir, 'tries.once')
        seen = translate.seen_in(self.tries(self.dir, '--cover', '--once', once), len(self.game.prg))
        with open(once, 'rb') as f: once = f.read()
        self.translated = True
        t = translate.Translator(self.game, seen, plain=self.lifted)
        t.run()
        tmp = os.path.join(self.dir, 'blocks.new')
        t.write(tmp)
        os.replace(tmp, os.path.join(self.dir, 'blocks.inc'))
        self.image = os.path.join(self.dir, 'lifted.bin')
        with open(self.image, 'wb') as f: f.write(self.game.image() + t.index())
        t = translate.Translator(self.game, seen, 200, once=True, plain=self.lifted)
        t.run()
        # what a card has to interpret costs it dearly, but its compiler takes half a minute for all: only a long search gets that back
        n = self.q.numbers
        far = n['width'] * len(self.q.pads) * n['frames']
        self.hot = t.keep(0.9999, int(os.environ.get('ROUTE_LINES', 16000 if far > 2e9 and self.lifted else 8000 if far > 3e8 else 2000)), once if os.environ.get('ROUTE_MEETS') != '0' else b'')
        self.meets, self.store = t.meets, len(t.text) + 1
        print('translated for the card: %.1f %% of the instructions in %d lines, %d blocks' % (100 * self.hot[0], self.hot[1], len(t.text)), file=sys.stderr)
        self.card = os.path.join(self.dir, 'card')
        os.makedirs(self.card, exist_ok=True)
        t.write(os.path.join(self.card, 'blocks.inc'))
        with open(os.path.join(self.card, 'lifted.bin'), 'wb') as f: f.write(self.game.image() + t.index())
        if self.as_card: self.image = os.path.join(self.card, 'lifted.bin')

    def goal(self):
        text = self.q.goal_h(self.game.wram)
        where = os.path.join(self.dir, hashlib.sha256(text.encode()).hexdigest()[:16])
        os.makedirs(where, exist_ok=True)
        with open(os.path.join(where, 'goal.h'), 'w') as f: f.write(text)
        return where

    def take_plain(self):
        """The start for plain.h, and does plain.h see the same memory as the whole machine on random walks?"""
        where, fast, self.translated = self.goal(), self.translated, False
        start, self.hand = os.path.join(where, 'start.pads'), os.path.join(where, 'start.hand')
        write_pads(start, self.q.start)
        if subprocess.run([self.judge(where), self.image, start, start, '--pads', '0', '--hand', self.hand]).returncode: raise Mistake('the start cannot be played')
        size = 2048
        top = open(self.hand, 'rb').read()[2048 + self.game.wram + 5]
        skip = set(range(0x100, 0x101 + top)) # nobody has put anything there: old bytes of the stack
        exact = self.compile('replay', 'replay.c', [], where)
        self.lifted = True
        if self.own:
            # beside the question's goal.h, so that every program of this search finds it
            with open(os.path.join(self.dir, 'own.h'), 'w') as f: f.write('#include "%s"\n' % os.path.basename(self.own))
            shutil.copy(self.own, os.path.join(self.dir, os.path.basename(self.own)))
            self.sources.append(self.own)
            m = self.q.mask(2048, 0)
            skip |= {i for i in range(size) if not m[i]} # only what the search looks at
        self.game.without_reads()
        whole, self.image = self.image, os.path.join(self.dir, 'plain.bin')
        self.start = self.image
        with open(self.image, 'wb') as f: f.write(self.game.image())
        plain = self.compile('plain', 'replay.c', [], where)
        ways, a, b = (os.path.join(where, n) for n in ('ways.pads', 'exact.trace', 'plain.trace'))
        frames = same = 0
        wrong, ends = {}, {}
        for w in self.walks(16, 240):
            write_pads(ways, self.q.start + w)
            subprocess.run([exact, whole, ways, '--trace', a], capture_output=True)
            write_pads(ways, w)
            r = subprocess.run([plain, self.image, ways, '--hand', self.hand, '--trace', b], capture_output=True, text=True)
            x, y = open(a, 'rb').read()[len(self.q.start) * size:], open(b, 'rb').read()
            if 'error' in r.stdout: ends[r.stdout.split(':', 1)[1].strip()] = ends.get(r.stdout.split(':', 1)[1].strip(), 0) + 1
            for i in range(0, min(len(x), len(y)), size):
                frames += 1
                if x[i:i + size] != y[i:i + size]:
                    bad = [k for k in range(size) if x[i + k] != y[i + k] and k not in skip]
                    if bad:
                        for k in bad: wrong[k] = wrong.get(k, 0) + 1
                        break
                same += 1
        for f in (a, b): os.remove(f)
        self.translated = fast
        print('lift: %d of %d frames have the same %s as in the whole machine%s%s' % (same, frames, 'memory (as far as the question looks at it)' if self.own else 'memory',
              ', the first differences at ' + ' '.join('%04X' % k for k in sorted(wrong, key=lambda k: -wrong[k])[:12]) if wrong else '',
              '; ended with ' + ', '.join('%s (%d times)' % e for e in ends.items()) if ends else ''), file=sys.stderr)
        if same * 2 < frames and not self.own or not frames: raise Mistake('lift = %s does not fit this game from here' % ('plain' if not self.own else os.path.basename(self.own)))

    def judge(self, where):
        """beam.c on the whole machine, one instruction after another."""
        was, self.translated, self.lifted = (self.translated, self.lifted), False, False
        exe = self.compile('judge', 'beam.c', ['-O1'], where)
        self.translated, self.lifted = was
        return exe

    def tries(self, folder, extra, *more):
        """What replay.c counts on random walks, on the movies to learn from and on what else is known."""
        fast, self.translated = self.translated, False
        tool = self.compile('cover', 'replay.c', ['-DCOVER'])
        self.translated = fast
        pads, ways, out = (os.path.join(folder, 'tries.' + n) for n in ('pads', 'ways', 'out'))
        write_pads(pads, [] if self.lifted else self.q.start)
        put_ways(ways, [(0, w) for w in self.walks(16, 240)] + self.q.ways + [(0, m) for m in self.learned()])
        how = [tool, self.image if self.lifted or not self.whole else self.whole, pads, '--ways', ways, extra, out, *more]
        if self.lifted: how += ['--hand', self.hand]
        elif self.whole: how += ['--then', self.image]
        r = subprocess.run(how, capture_output=True, text=True)
        if not self.game.sound and re.search('(ends|error 4) at (....)?(4010|4015|4017)', r.stdout): raise Needs('sound')
        if not self.game.ram_code and re.search('(ends|error 2) at (0000)?[01]...(?![0-9A-F])', r.stdout): raise Needs('ram_code')
        if self.game.left_out and re.search('(ends|error [24]) at (....)?[67]...(?![0-9A-F])', r.stdout): raise Needs('wram')
        if r.returncode: raise Mistake('cannot see what the program runs: %s' % r.stdout.strip())
        with open(out, 'rb') as f: return f.read()

    def learned(self): return [read_pads(m)[len(self.q.start):] for m in self.q.learn]

    def find_niche(self, ways):
        """The bytes that decide how the score comes out: changed a little, they lead to another score after some frames. States
        that agree in all of them are in one niche."""
        tool = self.compile('sense', 'sense.c', [], self.goal())
        start, path = (os.path.join(self.dir, 'sense.' + n) for n in ('pads', 'ways'))
        write_pads(start, self.q.start)
        put_ways(path, [(0, w) for w in ways])
        m = self.q.mask(2048, 0) + bytes(0x5800) + self.q.mask(self.game.wram, 0x6000)
        r = subprocess.run([tool, self.image, self.hand or start, path, ','.join('%x' % p for p in self.q.pads), str(os.cpu_count() or 4)],
                           input=''.join('%x\n' % i for i, v in enumerate(m) if v), capture_output=True, text=True)
        if r.returncode: raise Mistake('cannot find a niche: %s' % r.stderr.strip()[:300])
        rows = [(int(a, 16), int(n), v == '1') for a, n, v in (line.split() for line in r.stdout.splitlines())]
        found = sorted((a for a, n, v in rows if v and n >= DECIDES), key=lambda a: -dict((x, n) for x, n, _ in rows)[a])[:32]
        self.q.text['niche'] = niche(', '.join(('ram[%d]' if a < 0x800 else 'wram[%d]') % a for a in found) + ',', {}) if found else '0'
        print('niche: %s' % ('the score hangs on %d bytes: %s' % (len(found), ' '.join('%04X' % a for a in found)) if found else 'no byte decides how the score comes out'), file=sys.stderr)

    def find_carried(self):
        """The memory in which one frame leaves something for a later one. States that only differ elsewhere are the same."""
        all_ = self.q.carried = self.tries(self.dir, '--carried')
        print('auto: %d bytes of memory carry something from frame to frame' % sum(all_[:0x800] + (all_[0x6000:0x6000 + self.game.wram])), file=sys.stderr)

    def leave_out(self):
        """The program without the calls. The files of the search then come from it; what the search finds is played on
        the whole program."""
        where = self.goal()
        size = len(self.game.prg)
        pads = os.path.join(where, 'start.pads')
        write_pads(pads, self.q.start)
        seen = translate.seen_in(self.tries(where, '--cover'), size)
        calls = {}
        for (p, pc), n in seen.items():
            if self.game.prg[p] == 0x20 and self.game.decode(p): calls[p] = calls.get(p, 0) + n
        order = sorted(calls, key=lambda p: (-calls[p], p))
        # the calls that matter most first: those from the frame's main line, each once a frame
        order.sort(key=lambda p: -self.weight(p, seen))
        order = [p for p in order if p not in self.q.needed] # as earlier rounds have found
        tool = self.compile('reduce', 'reduce.c', [], where)
        ways = os.path.join(where, 'known.ways')
        put_ways(ways, self.q.ways + [(0, m) for m in self.learned()], self.q.tests)
        r = subprocess.run([tool, self.image, self.hand or pads, str(RUNS), '240', '1', ','.join('%x' % p for p in self.q.pads), self.q.reduce, str(os.cpu_count() or 4), ways],
                           input=''.join('%d\n' % p for p in order), capture_output=True, text=True)
        if r.returncode: raise Mistake('the reduction failed: %s' % r.stderr[:300])
        print('reduced: ' + r.stderr.strip(), file=sys.stderr)
        prg = bytearray(self.game.prg)
        for line in r.stdout.splitlines():
            w = line.split()
            if w[0] == '=': prg[int(w[1])] = int(w[2])
            elif w[1] == '0': self.q.needed.add(int(w[0]))
        self.game.reduce(bytes(prg), 'single instructions' in r.stderr)
        self.dir, image = os.path.join(where, 'reduced-%s%s' % (self.q.reduce, '-plain' if self.lifted else '')), open(self.image, 'rb').read()
        os.makedirs(self.dir, exist_ok=True)
        self.write('spec.h', self.game.spec())
        self.image = os.path.join(self.dir, 'rom.bin')
        with open(self.image, 'wb') as f: f.write(self.game.image())
        self.whole = os.path.join(self.dir, 'whole.bin') # with room for the numbers of blocks, and none
        with open(self.whole, 'wb') as f: f.write(image + bytes(4 * size))

    def weight(self, p, seen):
        """The instructions in the straight run of code that a call leads to, times how often: a rough order."""
        t = self.game.prg[p + 1] | self.game.prg[p + 2] << 8
        return max((n for (q, pc), n in seen.items() if pc == t), default=0)

    def walks(self, n, frames):
        """Random ways to press the question's inputs, short presses and long ones: always the same."""
        import random
        r, out = random.Random(1), []
        for i in range(n):
            w = []
            while len(w) < frames:
                p = r.choice(self.q.pads)
                w += [(p & 255, p >> 8)] * r.randint(1, 6 if r.random() < 0.5 else 40)
            out.append(w[:frames])
        return out

    def kernels(self):
        """The file with the text of the card's kernels."""
        text = ('#define RT_LIFTED\n#define RT_MEETS %d\n#define RT_STORE %d\n' % (self.meets, self.store) if self.translated else '') + ('#define RT_PLAIN 1\n' + ('#define RT_OWN 1\n' if self.own else '') if self.lifted else '')
        text += inlined(os.path.join(HERE, 'layer.cl'), [self.goal()] + ([self.card] if self.translated else []) + [self.dir, HERE])
        kernel = os.path.join(self.bin, 'kernel-%s.cl' % digest(text)) # gpu.h keeps what the card's compiler makes of it beside it
        with open(kernel + '.%d' % os.getpid(), 'w') as f: f.write(text)
        os.replace(f.name, kernel)
        return kernel

    def beam(self): return self.compile('beam', 'beam.c', [], self.goal())


def read_ways(path):
    """[(n, inputs)] and [inputs]: the ways and the tests of a file (reduce.c says what they are)."""
    ways, tests, to = [], [], None
    with open(path) as f:
        for line in f:
            if line.startswith('way'): to = []; ways.append((int(line.split()[1]), to))
            elif line.startswith('test'): to = []; tests.append(to)
            elif line.strip(): to.append(tuple(int(x, 16) for x in line.split()))
    return ways, tests


def put_ways(path, ways, tests=()):
    with open(path, 'w') as f:
        for n, w in ways: f.write('way %d\n' % n + ''.join('%02x %02x\n' % p for p in w))
        for w in tests: f.write('test\n' + ''.join('%02x %02x\n' % p for p in w))


def run(b, q, a, out, *more, patient=False):
    """One search with what was built. Returns the status of beam.c. patient: a reduction may be wrong as often as it likes."""
    beam = b.beam()
    start = os.path.join(b.goal(), 'start.pads')
    write_pads(start, q.start)
    for old in (out, out + '.ways'):
        if os.path.exists(old): os.remove(old)
    cmd = [beam, b.image, start, out, '--pads', ','.join('%x' % p for p in q.pads)]
    for k in ('width', 'quota', 'frames', 'more', 'seen'): cmd += ['--' + k, str(q.numbers[k])]
    if a.threads: cmd += ['--threads', str(a.threads)]
    if a.gpu: cmd.append('--gpu')
    env = dict(os.environ)
    if b.whole:
        library = b.first.compile('again', 'again.c', ['-shared', '-fPIC', '-fvisibility=hidden'], b.first.goal())
        cmd += ['--whole', b.whole, '--again', library, '--again-rom', b.first.image] + ['--patient'] * patient
    for x, end in ((b, ''), (b.first, '_WHOLE')) if a.gpu and b.whole else ((b, ''),) if a.gpu else ():
        env['ROUTE_KERNEL' + end] = x.kernels()
        if x.translated: env['ROUTE_CARD_ROM' + end] = os.path.join(x.card, 'lifted.bin')
    if b.hand: cmd += ['--hand', b.hand]
    sys.stdout.flush()
    return subprocess.run(cmd + list(more), env=env).returncode


def scout(b, q, a):
    """A narrow search on the program as it is. Its ways show a reduction what matters later on. Returns what it found."""
    s = copy.copy(q)
    s.numbers = dict(q.numbers, width=min(q.numbers['width'], 300), more=0)
    out = os.path.join(b.dir, 'scout.pads')
    print('a narrow search on the whole program first:')
    if os.path.exists(out): os.remove(out)
    run(b, s, argparse.Namespace(threads=a.threads, gpu=False), out, '--every', '0', '--sample', out + '.sample')
    ways, tests = read_ways(out + '.sample')
    q.ways += ways
    q.tests += tests
    if not os.path.exists(out): return None
    movie = read_pads(out)
    q.tests.append(movie[len(q.start):])
    return movie


def wider(b, q, last, began):
    """The next width of a search that has `time` seconds: four times this one, or what the rest of the time and the memory allow."""
    left, width = q.numbers['time'] - (time.time() - began), q.numbers['width']
    state = 8192 + b.game.wram if not b.lifted else 2112 + b.game.wram # about
    most = (q.numbers['memory'] << 20) // (2 * state + len(q.pads) * 72)
    n = min(4 * width, int(width * 0.9 * left / max(last, 0.05)), most, 0xFFFFFFFE // len(q.pads))
    if n < width * 3 // 2: return False
    q.numbers = dict(q.numbers, width=n)
    print('%.0f seconds are left: a search of width %d for something shorter' % (left, n), flush=True)
    return True


def keep(a, q, movie, less=1):
    """Writes a movie that was played on the whole game. What is searched for from now on has to be shorter by `less` frames."""
    path = a.out or os.path.splitext(a.question)[0] + '.fm2'
    pads.write(path, q.movie._replace(pads=movie), image.read(q.rom), None if os.path.splitext(path)[1].lower() in pads.WRITE else '.fm2')
    print('%s: %d frames, checked on the whole game' % (path, len(movie)), flush=True)
    q.numbers = dict(q.numbers, frames=(len(movie) - len(q.start) - less) // q.numbers['hold'], more=q.numbers['more'] * (not less))
    return len(movie)


def reaches(judge, b, path):
    """Do these inputs reach the goal in the whole game, played instruction by instruction?"""
    start = os.path.join(b.dir, 'judge.pads')
    write_pads(start, b.q.start)
    return not subprocess.run([judge, b.plain, start, path, '--pads', '0', '--check']).returncode


def search(a):
    q = Question(a.question)
    for k in NUMBERS:
        if getattr(a, k, None) is not None: q.numbers[k] = getattr(a, k)
    if q.numbers['quota'] is None: q.numbers['quota'] = QUOTA if 'niche' in q.text else 0
    more = {}
    while True:
        try: first = b = Build(q, not a.interpret, **more); break
        except Needs as e:
            if str(e) in more: raise
            more[str(e)] = True
            print({'sound': 'the program hears of the sound chip: its counters and interrupts are played too',
                   'ram_code': 'the program also runs from RAM',
                   'wram': 'the program uses the RAM on the cartridge'}[str(e)], file=sys.stderr)
    judge = b.judge(b.goal())
    began, best, last, stale = time.time(), None, 0, q.reduce != 'no'
    if q.sense: b.find_niche(b.walks(16, 240) + b.learned())
    if q.reduce != 'no' or q.sense:
        q = copy.copy(q)
        movie = scout(b, q, a)
        along = [movie[len(q.start):]] if movie else [w for _, w in q.ways[-3:]]
        if q.sense and along: b.find_niche(along + b.learned()) # now all along the way
        if movie:
            path = b.write('scout.found', ''.join('%02X %02X\n' % p for p in movie))
            if reaches(judge, first, path): best = keep(a, q, movie, 0)
    for round_ in range(1, 41):
        if stale: b, stale = first.reduced(q), False
        work = b.goal()
        out = os.path.join(work, 'found.pads')
        t = time.time()
        r = run(b, q, a, out, *(['--every', str(a.every)] if a.every is not None else []), patient=round_ > 8)
        last = time.time() - t
        if r == 3 and b.whole:
            wrong = [w for w in read_ways(out + '.ways')[0] if w not in q.ways]
            if not wrong: raise Mistake('the reduction does not settle: use reduce = safe or no')
            q.ways += wrong
            stale = True
            print('round %d: %d ways to learn from' % (round_ + 1, len(q.ways)), file=sys.stderr)
            continue
        if best and r in (1, 5):
            print('no shorter way%s' % (': nothing was left out' if r == 5 else ' at width %d' % q.numbers['width']))
            if r == 5 or not wider(b, q, last, began): return 0
            continue
        if r not in (0, 4) or not os.path.exists(out): return 1 if r == 5 else r or 1
        # what was found counts only if the whole game, instruction by instruction, agrees
        if not reaches(judge, first, out):
            way = (0, read_pads(out)[len(q.start):])
            if not b.whole or way in q.ways: raise Mistake('the found inputs do not reach the goal in the whole game: leave out lift or reduce')
            q.ways.append(way)
            stale = True
            print('the found inputs do not reach the goal in the whole game; round %d learns from them' % (round_ + 1), file=sys.stderr)
            continue
        movie = read_pads(out)
        best = keep(a, q, movie)
        if r == 4 or q.numbers['frames'] < 1 or not wider(b, q, last, began): return 0
    if best: return 0
    raise Mistake('the reduction was still wrong after 40 rounds: use reduce = safe or no')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='what', required=True)
    s = sub.add_parser('search')
    s.add_argument('question')
    s.add_argument('-o', '--out')
    s.add_argument('--gpu', action='store_true')
    s.add_argument('--interpret', action='store_true', help='do not translate the game first')
    s.add_argument('--threads', type=int)
    s.add_argument('--every', type=int)
    for k in NUMBERS: s.add_argument('--' + k, type=int)
    a = p.parse_args()
    try: return dict(search=search)[a.what](a)
    except (Mistake, lift.Refused) as e: print('route: %s' % e, file=sys.stderr); return 2


if __name__ == '__main__': sys.exit(main())
