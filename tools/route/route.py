#!/usr/bin/env python3
"""Finds the inputs that reach a goal in a game in the fewest frames: docs/route.md.

  route.py probe GAME [--buttons A,B,R]         find RAM bytes that respond to input
  route.py check GAME [--movie INPUT] [--frames N]   compare RAM with ratnes before searching
  route.py search QUESTION [-o OUT.fm2] [--gpu] [--width N] [--frames N] ...
  route.py improve QUESTION MOVIE [-o OUT.fm2]    makes a run shorter that is there already

A question is a text file of "name = value" lines:

  rom    = game.nes
  start  = start.fm2             inputs from power-on to where the search begins
  inputs = R+B R+A+B R -         what may be pressed ("-": nothing)
  let x  = word(0x86, 0x6D)      names for later lines; word: low byte, high byte
  score  = x * 4 + s8(ram[0x57]) the larger the better
  stage  = x >= 200              on the way, before the goal: one line for each place to come by, in their order
  goal   = x >= 430              reached?
  dead   = ram[0x0E] == 11       not worth going on?
  niche  = ram[0xCE] // 16       keep some of each (quota says how many), or auto: found by trying,
                                 or learn: from a narrow search that goes first
  share  = 30                    niches count over all layers: one that had more than that goes behind new ones
  ignore = auto 0x200-0x2FF 0x7E0  memory that doesn't make two states different; auto: all that no
                                 frame reads after an earlier one wrote it, as far as tries show
  lift   = plain                 search with the program alone, without picture and sound, and without a clock
                                 if the game does without one; clock: always with it;
                                 or, with the name of a C file, with a step of your own
  reduce = safe                  leave out calls that change nothing (safe), or nothing that
                                 score, goal, dead and niche show (bold)
  width = 20000, time, budget, seed, quota, hold, frames, more, learn: numbers; see docs/route.md

Whatever the search finds is played again from power-on before it is written. The files it makes from the
game are kept in a private folder ($ROUTE_CACHE, else ~/.cache/ratnes-route), because they contain the game."""
import argparse, ast, copy, hashlib, os, re, shutil, subprocess, sys, time, weakref

try: import fcntl
except ImportError: fcntl = None

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import improve, lift, translate
from tools.kit import image, pads

BUTTONS = dict(A=1, B=2, SELECT=4, START=8, SEL=4, ST=8, S=4, T=8, UP=16, DOWN=32, LEFT=64, RIGHT=128, U=16, D=32, L=64, R=128)
RUNS = 32 # so many random runs show a reduction what matters
QUOTA = 3 # so many states of a niche go on, if the question doesn't say
PARTS = 9 # into so many files a game is compiled, if there are as many cores
STALL = 200 # `niche = learn`: the narrow search that it learns from ends when the score hasn't risen for so many layers
HOLDS = 50 # ... of what was held out, what it learned has to explain so many thousandths, or it doesn't count
SHARE = 900 # ... the bytes that make up so many thousandths of what it explains make the niche, but for those that the score reads
STEPS = 4 # ... together with the score, in steps of so many layers' progress
SMALL, WIDE = 990, 32 # ... with `share`: of 1,000 changes so many are by 16 or less; so many different values
DECIDES = 80 # `niche = auto`: in so many of 1,000 tries a byte has to change the score to count
LIFTS = 'no', 'plain', 'clock'
NUMBERS = dict(width=10000, quota=None, share=0, hold=1, frames=1000, more=0, picture=0, seen=256, time=0, budget=0, seed=1, memory=4096)
MEND = 10 # the least width of the searches that begin within a run
KEEP = 8 # with `time` or a `budget` the first search chooses an input only in every so many layers


class Mistake(Exception): pass


class Needs(Exception):
    """The machine was built without something that the program uses: 'sound' for the sound chip's counters and their
    interrupts, 'ram_code' for programs in RAM, 'wram' for the RAM on the cartridge."""


# ---- formulas: Python's grammar, C's 32-bit numbers

PAD_VALUE = '((i32)pad)'


class Formula(ast.NodeVisitor):
    """An expression over ram[..], wram[..], word(low, high), s8(..), min, max, abs, bit(value, n), pad and names, as C."""
    OPS = {ast.Add: '+', ast.Sub: '-', ast.Mult: '*', ast.BitAnd: '&', ast.BitOr: '|', ast.BitXor: '^', ast.LShift: '<<', ast.RShift: '>>'}
    TESTS = {ast.Eq: '==', ast.NotEq: '!=', ast.Lt: '<', ast.LtE: '<=', ast.Gt: '>', ast.GtE: '>='}

    def __init__(self, names, score=False): self.names, self.score = names, score # may it speak of the score?

    def generic_visit(self, node): raise Mistake('a formula cannot have "%s"' % ast.unparse(node) if hasattr(ast, 'unparse') else type(node).__name__)

    def visit_Expression(self, n): return self.visit(n.body)

    def visit_Constant(self, n):
        if isinstance(n.value, bool) or not isinstance(n.value, int) or abs(n.value) > 0x7FFFFFFF: raise Mistake('only whole numbers of 32 bits')
        return '%d' % n.value

    def visit_Name(self, n):
        if n.id == 'pad': return PAD_VALUE
        if n.id == 'stage': return '((i32)STAGE(s))'
        if n.id == 'score' and self.score: return 'seek_score(s, pad)'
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


def formula(text, names, score=False):
    try: return Formula(names, score).visit(ast.parse(text.strip(), mode='eval'))
    except SyntaxError: raise Mistake('cannot read the formula "%s"' % text)


def mixed(text, names, out='1u'):
    """The values of several formulas, with commas between them, in one number. Or None if there is only one, without a comma."""
    try: t = ast.parse('(%s)' % text.strip(), mode='eval').body
    except SyntaxError: raise Mistake('cannot read the formula "%s"' % text)
    if not isinstance(t, ast.Tuple): return None
    for x in t.elts: out = 'seek_mix(%s, %s)' % (out, Formula(names, True).visit(x))
    return out


def niche(text, names):
    """One formula is a number below 65,536. Several, with commas, are mixed into one: states are in the same niche if all agree."""
    out = mixed(text, names)
    return '(i32)%s' % out if out else formula(text, names, True)


def bytes_at(places):
    """These bytes of memory as formulas with commas."""
    return ', '.join(('ram[%d]' if a < 0x800 else 'wram[%d]') % a for a in places) + ','


def read_by(text, lets):
    """The bytes of memory at fixed places that a formula, as C, reads, also by the names in it."""
    names = [lets[n] for n in re.findall(r'v_(\w+)\(s, pad\)', text)]
    return {int(a) for a in re.findall(r'RAM_AT\(\(u32\)\((\d+)\)\)', text)}.union(*(read_by(t, lets) for t in names))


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
        self.sense = self.picks = False # is the niche to be found? And are some of what was found to be picked?
        self.bytes = None # those that decide how the score comes out, once they are known
        self.threads = None # how many the tools may take; None: one for each core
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
                if let and name in ('stage', 'pad', 'ram', 'wram', 'score'): raise Mistake('"%s" has a meaning already' % name)
                if let: self.lets[name] = formula(value, self.lets)
                elif name in NUMBERS: self.numbers[name] = int(value, 0)
                elif name == 'niche':
                    self.sense, self.picks = value in ('auto', 'learn'), value == 'learn'
                    self.text[name] = '0' if self.sense else niche(value, self.lets)
                elif name == 'stage': self.stages.append(formula(value, self.lets))
                elif name in ('score', 'goal', 'dead'): self.text[name] = formula(value, self.lets)
                elif name in ('rom', 'start', 'inputs', 'ignore'): self.text[name] = value
                elif name == 'reduce':
                    if value not in ('safe', 'bold', 'no'): raise Mistake('reduce is safe, bold or no')
                    self.reduce = value
                elif name == 'lift':
                    self.lift = value if value in LIFTS else self.file(value)
                    if value not in LIFTS and not os.path.isfile(self.lift): raise Mistake('lift is plain, clock, no or a file, and there is no file %s' % value)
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
        # A question can observe a pad even when the game skips its read.
        # Include let and stage expressions and ignore the generated pad
        # arguments passed through to other expressions.
        expressions = [self.text.get(k, '') for k in ('score', 'goal', 'dead', 'niche')]
        uses_pad = any(PAD_VALUE in c for c in expressions + self.stages + list(self.lets.values()))
        f = ['/* made by route.py */', '#define SEEK_HOLD %d' % self.numbers['hold'], '#define SEEK_PICTURE %d' % self.numbers['picture'], '#define SEEK_SHARE %du' % self.numbers['share'],
             '#define SEEK_PAD %d' % uses_pad,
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
    for f in files:
        if os.path.exists(f):
            with open(f, 'rb') as source: h.update(source.read())
        else: h.update(f.encode())
        h.update(b'\0')
    return h.hexdigest()[:16]


def contents(files, mode=''):
    """Include the boundaries between inputs, even when some are empty."""
    h = hashlib.sha256(mode.encode())
    for name in files:
        with open(name, 'rb') as f: h.update(hashlib.sha256(f.read()).digest())
    return h.hexdigest()


def reusable(record, key, outputs):
    """The question's lock is held. A partial write or a lost file means a fresh run."""
    try:
        with open(record, 'rb') as f: saved = f.read(129)
        return saved[:64] == key.encode() and saved[64:] == contents(outputs).encode()
    except FileNotFoundError:
        return False


def remember(record, key, outputs):
    with open(record + '.new', 'wb') as f: f.write((key + contents(outputs)).encode())
    os.replace(record + '.new', record)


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


def compiler():
    requested = os.environ.get('CC')
    candidates = [requested] if requested else ['clang', 'cc', 'gcc']
    cc = next(filter(None, map(shutil.which, candidates)), None)
    if not cc:
        raise Mistake('the translated planner needs Clang or GCC. Set CC to the compiler or use ratnes search')
    return os.path.abspath(cc)


class Build:
    """The programs for one question. A reduced one is made of another, by `reduced`."""
    def __init__(self, q, translated=True, **more):
        self.q, self.more = q, more
        self.as_card = os.environ.get('ROUTE_FORM') == 'card' # the processor runs the translated code in its form for a card: for the tests
        self.for_card = self.as_card or getattr(q, 'gpu', True)
        self.game = lift.Game(q.rom, phase=q.phase, **more)
        if self.game.left_out and any('wram' in str(v) for v in q.text.values()): raise Needs('wram')
        home = os.path.join(cache(), self.game.sha[:16])
        # a folder for each question, so that two searches in one game don't meet; what is compiled they share
        self.dir = os.path.join(home, digest(str((q.text, q.lets, q.lift, q.reduce, q.numbers, q.start, q.phase,
                                                 translated, self.game.sound, self.game.ram_code, self.game.wram))))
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
        self.cc = compiler()
        self.write('spec.h', self.game.spec())
        self.image = os.path.join(self.dir, 'rom.bin')
        with open(self.image, 'wb') as f: f.write(self.game.image())
        self.plain = self.start = self.image # as it is in the file; as a reduction finds it
        self.sources = [os.path.join(HERE, n) for n in ('host.h', 'machine.h', 'engine.c', 'lifted.h', 'layer.h', 'beam.c', 'mend.h', 'again.c', 'gpu.h', 'replay.c', 'reduce.c', 'sense.c', 'learn.c', 'slice.h', 'plain.h', 'clock.h', 'mmc3.h', 'choose.cl')]
        self.fast, self.translated, self.whole, self.lifted, self.clock, self.hand = translated, False, None, False, False, None
        self.auto = 'auto' in q.text.get('ignore', '').split()
        self.own = q.lift if q.lift not in LIFTS else None
        if not self.game.sound or not self.game.ram_code or self.game.left_out: self.tries(self.dir) # raises Needs if it lacks one
        if q.lift == 'clock' and self.game.mapper == 4: raise Mistake('lift = clock does not know the counter of the MMC3: use lift = plain or no')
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
        """Wait for a search with the same question. A reduced build holds its original build alive."""
        self.lock = open(os.path.join(self.dir, 'lock'), 'a+b')
        weakref.finalize(self, self.lock.close)
        if os.name == 'nt':
            import msvcrt
            self.lock.seek(0)
            try: msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
            except PermissionError:
                print('another search has the same question: waiting for its end', file=sys.stderr)
                while True:
                    try:
                        msvcrt.locking(self.lock.fileno(), msvcrt.LK_LOCK, 1)
                        break
                    except PermissionError: continue
            return
        if not fcntl: return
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
        flags = ['-march=native', '-w'] + ([] if '-O1' in extra else ['-O3']) + (['-DRT_LIFTED'] if self.translated else []) + (['-DRT_CARD=1', '-DRT_MEETS=%d' % self.meets, '-DRT_STORE=%d' % self.store] if as_card else []) + (['-DRT_PLAIN'] + ['-DRT_OWN=1'] * bool(self.own) + ['-DRT_CLOCK'] * self.clock if self.lifted else []) + extra
        key = digest(*(self.sources + [os.path.join(self.dir, 'spec.h'), blocks if self.translated else 'none', os.path.join(where, 'goal.h') if source != 'replay.c' else 'none', self.cc, ' '.join(flags)]))
        suffix = ('.dll' if '-shared' in extra else '.exe') if os.name == 'nt' else ''
        exe = os.path.join(self.bin, '%s-%s%s' % (name, key, suffix))
        if os.path.exists(exe): os.utime(exe); return exe
        apart = source in ('beam.c', 'again.c', 'sense.c') and not as_card
        parts = self.engine([f for f in flags if f not in ('-shared', '-fPIC', '-fvisibility=hidden')]) if apart else []
        libs = [] if os.name == 'nt' else ['-lm', '-ldl', '-lpthread']
        self.compilers([(exe, flags + ['-DRT_ELSEWHERE'] * apart + ['-I' + where] + (['-I' + self.card] if as_card else []) + ['-I' + self.dir, '-I' + HERE, os.path.join(HERE, source)] + parts + libs)])
        return exe

    def engine(self, flags):
        """The machine and the game's blocks as object files (engine.c): most of the work, and the same for all questions on a game."""
        n = max(2, min(PARTS, os.cpu_count() or 4)) if self.translated else 1
        flags = flags + ['-DRT_PARTS=%d' % n, '-fPIC', '-c']
        key = digest(*([os.path.join(HERE, f) for f in ('engine.c', 'machine.h', 'plain.h', 'clock.h', 'mmc3.h', 'lifted.h')] + [os.path.join(self.dir, 'spec.h'), os.path.join(self.dir, 'blocks.inc') if self.translated else 'none', self.own or 'none', self.cc, ' '.join(flags)]))
        parts = [os.path.join(self.bin, 'engine-%s-%d.o' % (key, i)) for i in range(n)]
        for p in parts:
            if os.path.exists(p): os.utime(p)
        self.compilers([(p, flags + ['-DRT_PART=%d' % i, '-I' + self.dir, '-I' + HERE, os.path.join(HERE, 'engine.c')]) for i, p in enumerate(parts) if not os.path.exists(p)])
        return parts

    def compilers(self, jobs):
        """Runs the compiler for each (file to make, arguments), all at once."""
        def fresh(path):
            # Windows linkers add .exe to extensionless output names.
            root, ext = os.path.splitext(path)
            return '%s.%d%s' % (root, os.getpid(), ext)
        if os.name == 'nt':
            jobs = [(path, ['-std=gnu11'] + [f for f in flags if f not in ('-fPIC', '-fvisibility=hidden')])
                    for path, flags in jobs]
        running = [subprocess.Popen([self.cc] + args + ['-o', fresh(path)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) for path, args in jobs]
        said = [r.communicate()[1] for r in running]
        for r, text in zip(running, said):
            if r.returncode: raise Mistake('%s failed:\n%s' % (self.cc, text[:3000]))
        for path, _ in jobs:
            try: os.replace(fresh(path), path)
            except PermissionError:
                # Another question can already be running this exact build.
                if os.name != 'nt' or not os.path.isfile(path): raise
                os.remove(fresh(path))

    def translate(self):
        """Which places the game runs, from the start of the question and from the movies to learn from."""
        profile = self.tries(self.dir)
        blocks, image, record = (os.path.join(self.dir, name) for name in ('blocks.inc', 'lifted.bin', 'blocks.key'))
        plain = self.lifted and not self.clock
        # The program may have been reduced. Identify the actual machine and
        # bytes in use, including the marks for waiting loops and the coverage.
        sources = [__file__, translate.__file__, lift.__file__, lift.m6502.__file__, lift.m6502.cpu.__file__]
        key = contents(sources + [os.path.join(self.dir, 'spec.h'), self.image, profile['cover']], str(plain))
        outputs = [blocks, image]
        seen = None
        if not reusable(record, key, outputs):
            seen = translate.seen_in(profile['cover'], len(self.game.prg))
            t = translate.Translator(self.game, seen, plain=plain)
            t.run()
            t.write(blocks + '.new')
            os.replace(blocks + '.new', blocks)
            with open(image, 'wb') as f: f.write(self.game.image() + t.index())
            remember(record, key, outputs)
        self.translated = True
        self.image = image
        if not self.for_card: return
        if seen is None: seen = translate.seen_in(profile['cover'], len(self.game.prg))
        with open(profile['once'], 'rb') as f: once = f.read()
        t = translate.Translator(self.game, seen, 200, once=True, plain=plain)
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
        """The start for plain.h or clock.h, and does it see the same memory as the whole machine on random walks?"""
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
        # without the clock a state is shorter and a frame less work, so it is there only where the memory depends on it
        tried = []
        for self.clock in [self.q.lift == 'clock'] + [True] * (self.q.lift == 'plain' and self.game.mapper != 4):
            tried.append(self.compare(exact, whole, where, skip) + (self.clock,))
            if tried[-1][0]: break
        fits, same, frames, self.clock = max(tried, key=lambda t: t[:2])
        self.translated = fast
        if same * 2 < frames and not self.own or not frames: raise Mistake('lift = %s does not fit this game from here' % (self.q.lift if not self.own else os.path.basename(self.own)))

    def compare(self, exact, whole, where, skip):
        """Plays random walks on the whole machine and on the lift: (does the lift fit, frames with the same memory, all). It fits
        if no byte differs, and if nothing ends a walk but work that takes longer than a frame."""
        size = 2048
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
            if 'error' in r.stdout:
                end = r.stdout.split(':', 1)[1].strip()
                ends[end] = ends.get(end, 0) + 1
            for i in range(0, min(len(x), len(y)), size):
                frames += 1
                if x[i:i + size] != y[i:i + size]:
                    bad = [k for k in range(size) if x[i + k] != y[i + k] and k not in skip]
                    if bad:
                        for k in bad: wrong[k] = wrong.get(k, 0) + 1
                        break
                same += 1
        for f in (a, b): os.remove(f)
        print('lift%s: %d of %d frames have the same %s as in the whole machine%s%s' % (' with a clock' if self.clock else '', same, frames, 'memory (as far as the question looks at it)' if self.own else 'memory',
              ', the first differences at ' + ' '.join('%04X' % k for k in sorted(wrong, key=lambda k: -wrong[k])[:12]) if wrong else '',
              '; ended with ' + ', '.join('%s (%d times)' % e for e in ends.items()) if ends else ''), file=sys.stderr)
        long_ = [end for end in ends if end.startswith('error 7 ')]
        if long_ and frames: print("in some frames the work doesn't fit into a frame, and they are given up: lift = clock plays them", file=sys.stderr)
        return not wrong and len(ends) == len(long_) and frames > 0, same, frames

    def judge(self, where):
        """beam.c on the whole machine, one instruction after another."""
        was, self.translated, self.lifted = (self.translated, self.lifted), False, False
        exe = self.compile('judge', 'beam.c', ['-O1'], where)
        self.translated, self.lifted = was
        return exe

    def tries(self, folder):
        """What replay.c counts on random walks, on the movies to learn from and on what else is known."""
        fast, self.translated = self.translated, False
        tool = self.compile('cover', 'replay.c', ['-DCOVER'])
        self.translated = fast
        stem = os.path.join(folder, 'tries.' if not self.lifted else 'tries.lift.')
        pads, ways, record = (stem + n for n in ('pads', 'ways', 'key'))
        write_pads(pads, [] if self.lifted else self.q.start)
        put_ways(ways, [(0, w) for w in self.walks(16, 240)] + self.q.ways + [(0, m) for m in self.learned()])
        # A single replay collects both tables. A card also needs instruction
        # order. The learning movies can change in place between searches.
        tables = dict(cover=stem + 'cover', carried=stem + 'carried')
        if self.fast and self.for_card: tables['once'] = stem + 'once'
        start = self.image if self.lifted or not self.whole else self.whole
        option, data = '', []
        if self.lifted: option, data = '--hand', [self.hand]
        elif self.whole: option, data = '--then', [self.image]
        key = contents([__file__, tool, start, pads, ways] + data, option + ' ' + ' '.join(tables))
        if reusable(record, key, tables.values()): return tables
        how = [tool, start, pads, '--ways', ways]
        if option: how += [option, *data]
        for name, path in tables.items(): how += ['--' + name, path]
        r = subprocess.run(how, capture_output=True, text=True)
        if not self.game.sound and re.search('(ends|error 4) at (....)?(4010|4015|4017)', r.stdout): raise Needs('sound')
        if not self.game.ram_code and re.search('(ends|error 2) at (0000)?[01]...(?![0-9A-F])', r.stdout): raise Needs('ram_code')
        if self.game.left_out and re.search('(ends|error [24]) at (....)?[67]...(?![0-9A-F])', r.stdout): raise Needs('wram')
        if r.returncode: raise Mistake('cannot see what the program runs: %s' % r.stdout.strip())
        if not r.stdout.strip(): remember(record, key, tables.values())
        return tables

    def learned(self): return [read_pads(m)[len(self.q.start):] for m in self.q.learn]

    def deciding(self, ways):
        """The bytes that decide how the score comes out: changed a little, they lead to another score after some frames."""
        tool = self.compile('sense', 'sense.c', [], self.goal())
        start, path = (os.path.join(self.dir, 'sense.' + n) for n in ('pads', 'ways'))
        write_pads(start, self.q.start)
        put_ways(path, [(0, w) for w in ways])
        m = self.q.mask(2048, 0) + bytes(0x5800) + self.q.mask(self.game.wram, 0x6000)
        given, inputs = ''.join('%x\n' % i for i, v in enumerate(m) if v), ','.join('%x' % p for p in self.q.pads)
        if self.q.numbers['share'] and not self.q.picks:
            r = subprocess.run([tool, self.image, self.hand or start, path, inputs, str(self.q.threads or os.cpu_count() or 4), '--place'],
                               input=given, capture_output=True, text=True)
            if r.returncode: raise Mistake('cannot find a niche: %s' % r.stderr.strip()[:300])
            self.find_place(r.stdout.splitlines())
            return None
        kept = os.path.join(self.bin, 'sensed-' + digest(tool, self.image, self.hand or start, path, inputs, given)) # it takes long, and says the same each time
        if os.path.exists(kept): os.utime(kept)
        else:
            r = subprocess.run([tool, self.image, self.hand or start, path, inputs, str(self.q.threads or os.cpu_count() or 4)], input=given, capture_output=True, text=True)
            if r.returncode: raise Mistake('cannot find a niche: %s' % r.stderr.strip()[:300])
            with open(kept + '.%d' % os.getpid(), 'w') as f: f.write(r.stderr.split()[-1] + '\n' + r.stdout)
            os.replace(f.name, kept)
        with open(kept) as f:
            print('%.1f million frames to find the bytes on which the score hangs' % (int(f.readline()) / 1e6), file=sys.stderr)
            rows = [(int(a, 16), int(n), v == '1') for a, n, v in (line.split() for line in f)]
        return sorted((a for a, n, v in rows if v and n >= DECIDES), key=lambda a: -dict((x, n) for x, n, _ in rows)[a])[:32]

    def find_niche(self, ways):
        """States that agree in all bytes that decide are in one niche."""
        found = self.q.bytes = self.deciding(ways)
        if found is None: return
        self.q.text['niche'] = niche(bytes_at(found), {}) if found else '0'
        print('niche: %s' % ('the score hangs on %d bytes: %s' % (len(found), ' '.join('%04X' % a for a in found)) if found else 'no byte decides how the score comes out'), file=sys.stderr)

    def pick_niche(self, told):
        """Of the bytes that find_niche found, those that tell how a state of the narrow search did later on: learn.c. States that agree in
        them, and in the score to some layers' progress, are in one niche. The bytes that the score reads are left out: they would
        make those steps fine again. False if there is nothing to pick: then the niche stays as it is."""
        found, own = self.q.bytes, read_by(self.q.text['score'], self.q.lets)
        r = subprocess.run([self.compile('learn', 'learn.c', ['-ffp-contract=off']), told, str(len(found))], capture_output=True, text=True)
        if r.returncode: raise Mistake('cannot learn a niche: %s' % r.stderr.strip()[:300])
        (_, usual), (_, holds), *worth = ((a, int(b)) for a, b in (line.split() for line in r.stdout.splitlines()))
        most, sum_ = [], 0
        for k, part in worth:
            if sum_ >= SHARE: break
            most.append(found[int(k)])
            sum_ += part
        picked = [a for a in most if a not in own]
        if holds < HOLDS or not picked:
            print('niche: the narrow search tells nothing of it: %.1f %% of what was held out, by %d bytes that the score does not read' % (holds / 10, len(picked)), file=sys.stderr)
            return False
        self.q.text['niche'] = '(i32)(%s & 0xFFFFu)' % mixed(bytes_at(picked), {}, 'seek_mix(1u, over(seek_score(s, pad), %d))' % (STEPS * usual))
        print('niche: learned: the score in steps of %d, and %d of the %d bytes; the trees explain %.0f %% of what was held out: %s' % (STEPS * usual, len(picked), len(found), holds / 10, ' '.join('%04X' % a for a in picked)), file=sys.stderr)
        return True

    def find_place(self, lines):
        """A niche for `share`: few and wide, or none is ever full. The score says how far a state is, in steps that a good run takes
        in 8 frames. Beside it stands one byte that differs between states with the same score at the same time, and over a wide
        range: in a game seen from the side the height. Places change by small steps, speeds jump."""
        step, rows = int(lines[0]), [(int(a, 16), int(apart), int(small), int(values)) for a, apart, small, values in (l.split() for l in lines[1:])]
        rows = [x for x in rows if x[2] >= SMALL and x[3] >= WIDE and x[1]]
        parts, told = ['score // %d' % step], ''
        if rows:
            at, _, _, values = max(rows, key=lambda x: (x[1] * x[3], -x[0])) # of copies the first
            parts.append('%s[%d] // %d' % ('ram' if at < 0x800 else 'wram', at, values // 8))
            told = ' and byte %04X in steps of %d' % (at, values // 8)
        self.q.text['niche'] = niche(', '.join(parts) + ',', {})
        print('niche: the score in steps of %d%s' % (step, told), file=sys.stderr)

    def find_carried(self):
        """The memory in which one frame leaves something for a later one. States that only differ elsewhere are the same."""
        with open(self.tries(self.dir)['carried'], 'rb') as f: all_ = self.q.carried = f.read()
        print('auto: %d bytes of memory carry something from frame to frame' % sum(all_[:0x800] + (all_[0x6000:0x6000 + self.game.wram])), file=sys.stderr)

    def leave_out(self):
        """The program without the calls. The files of the search then come from it; what the search finds is played on
        the whole program."""
        where = self.goal()
        size = len(self.game.prg)
        pads = os.path.join(where, 'start.pads')
        write_pads(pads, self.q.start)
        seen = translate.seen_in(self.tries(where)['cover'], size)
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
        r = subprocess.run([tool, self.image, self.hand or pads, str(RUNS), '240', '1', ','.join('%x' % p for p in self.q.pads), self.q.reduce, str(self.q.threads or os.cpu_count() or 4), ways],
                           input=''.join('%d\n' % p for p in order), capture_output=True, text=True)
        if r.returncode: raise Mistake('the reduction failed: %s' % r.stderr[:300])
        print('reduced: ' + r.stderr.strip(), file=sys.stderr)
        prg = bytearray(self.game.prg)
        for line in r.stdout.splitlines():
            w = line.split()
            if w[0] == '=': prg[int(w[1])] = int(w[2])
            elif w[1] == '0': self.q.needed.add(int(w[0]))
        self.game.reduce(bytes(prg), 'single instructions' in r.stderr)
        self.dir, image = os.path.join(where, 'reduced-%s%s' % (self.q.reduce, '-clock' if self.clock else '-plain' if self.lifted else '')), open(self.image, 'rb').read()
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
        # measured on an RTX 5090: with 64 registers three whole machines were 1.13 to 1.42 times as fast, `plain` ones 0.83 to 1.08 times
        most = os.environ.get('ROUTE_REGISTERS', '0' if self.lifted else '64')
        text = '/* registers: %d */\n' % int(most) + ('#define RT_LIFTED\n#define RT_MEETS %d\n#define RT_STORE %d\n' % (self.meets, self.store) if self.translated else '') + ('#define RT_PLAIN 1\n' + '#define RT_OWN 1\n' * bool(self.own) + '#define RT_CLOCK 1\n' * self.clock if self.lifted else '')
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


def order(b, q, out, numbers):
    """A call of beam.c with what was built."""
    start = os.path.join(b.goal(), 'start.pads')
    write_pads(start, q.start)
    cmd = [b.beam(), b.image, start, out, '--pads', ','.join('%x' % p for p in q.pads)]
    for k, v in numbers.items(): cmd += ['--' + k, str(v)]
    if b.whole:
        library = b.first.compile('again', 'again.c', ['-shared', '-fPIC', '-fvisibility=hidden'], b.first.goal())
        cmd += ['--whole', b.whole, '--again', library, '--again-rom', b.first.image]
    if b.hand: cmd += ['--hand', b.hand]
    return cmd


def run(b, q, a, out, *more, patient=False):
    """One search with what was built. Returns the status of beam.c. patient: a reduction may be wrong as often as it likes."""
    for old in (out, out + '.ways'):
        if os.path.exists(old): os.remove(old)
    cmd = order(b, q, out, {k: q.numbers[k] for k in ('width', 'quota', 'frames', 'more', 'seen')})
    if a.threads: cmd += ['--threads', str(a.threads)]
    if a.gpu: cmd.append('--gpu')
    env = dict(os.environ)
    if b.whole and patient: cmd.append('--patient')
    for x, end in ((b, ''), (b.first, '_WHOLE')) if a.gpu and b.whole else ((b, ''),) if a.gpu else ():
        env['ROUTE_KERNEL' + end] = x.kernels()
        if x.translated: env['ROUTE_CARD_ROM' + end] = os.path.join(x.card, 'lifted.bin')
    sys.stdout.flush()
    with subprocess.Popen(cmd + list(more), env=env, stdout=subprocess.PIPE, text=True) as p:
        for line in p.stdout:
            print(line, end='', flush=True)
            m = re.match(r'(\d+) layers, (\d+) frames', line)
            if m: a.layers, a.played = int(m.group(1)), a.played + int(m.group(2))
    return p.returncode


def scout(b, q, a, *more, tell=False):
    """A narrow search on the program as it is. Its ways show a reduction what matters later on. Returns what it found."""
    s = copy.copy(q)
    s.numbers = dict(q.numbers, width=min(q.numbers['width'], 300), more=0)
    out = os.path.join(b.dir, 'scout.pads')
    print('a narrow search on the whole program first:')
    if os.path.exists(out): os.remove(out)
    if tell: more += '--tell', out + '.told', '--told', ','.join('%x' % p for p in b.q.bytes), '--stall', str(STALL)
    alone = argparse.Namespace(threads=a.threads, gpu=False, played=0)
    run(b, s, alone, out, '--every', '0', '--sample', out + '.sample', *more)
    a.played += alone.played
    ways, tests = read_ways(out + '.sample')
    q.ways += ways
    q.tests += tests
    if not os.path.exists(out): return None
    movie = read_pads(out)
    q.tests.append(movie[len(q.start):])
    return movie


def learn(b, q, a):
    """A narrow search, and a niche that is learned from it. Returns what it found, and whether there is such a niche."""
    told = os.path.join(b.dir, 'scout.pads.told')
    movie = scout(b, q, a, tell=True)
    picked = b.pick_niche(told)
    os.remove(told)
    return movie, picked


def left(a, q):
    """The share of `time` and `budget` that is left: 0 or less if one of them is used up, or if there is none."""
    used = [(time.time() - a.began, q.numbers['time']), (a.played, 1e6 * q.numbers['budget'])]
    return min((1 - u / most for u, most in used if most), default=0)


def wider(b, q, a, last, played):
    """The next width of a search that has `time` or a `budget`: four times this one, or what is left of them and the memory allow.
    The last one took so many seconds and played so many frames."""
    n, width = q.numbers, q.numbers['width']
    state = 8192 + b.game.wram if not b.lifted else 2112 + b.game.wram # about
    most = (n['memory'] << 20) // (2 * state + len(q.pads) * 72)
    to = min(4 * width, most, 0xFFFFFFFE // len(q.pads))
    if n['time']: to = min(to, int(width * 0.9 * (n['time'] - time.time() + a.began) / max(last, 0.05)))
    if n['budget']: to = min(to, int(width * (1e6 * n['budget'] - a.played) / max(played, 1)))
    if to < width * 3 // 2: return False
    q.numbers = dict(n, width=to)
    print('%s are left: a search of width %d for something %s' % ('%.0f seconds' % (n['time'] - time.time() + a.began) if n['time'] else '%.1f million frames' % (n['budget'] - a.played / 1e6),
          to, 'shorter' if a.found else 'at the goal'), flush=True)
    return True


def keep(a, q, movie, less=1):
    """Writes a movie that was played on the whole game. What is searched for from now on has to be shorter by `less` frames."""
    path = a.out or os.path.splitext(a.question)[0] + '.fm2'
    pads.write(path, q.movie._replace(pads=movie), image.read(q.rom), None if os.path.splitext(path)[1].lower() in pads.WRITE else '.fm2')
    print('%s: %d frames, checked on the whole game' % (path, len(movie)), flush=True)
    a.found = True
    q.numbers = dict(q.numbers, frames=(len(movie) - len(q.start) - less) // q.numbers['hold'], more=q.numbers['more'] * (not less))
    return len(movie)


def reaches(judge, b, path):
    """Do these inputs reach the goal in the whole game, played instruction by instruction?"""
    start = os.path.join(b.dir, 'judge.pads')
    write_pads(start, b.q.start)
    return not subprocess.run([judge, b.plain, start, path, '--pads', '0', '--check']).returncode


def arrival(judge, b, movie):
    """The movie up to the frame in which the whole machine is at the goal, or None. That may be before the last input was held for long enough."""
    for less in range(b.q.numbers['hold'] - 1, -1, -1):
        part = movie[:len(movie) - less]
        if reaches(judge, b, b.write('arrival.pads', ''.join('%02X %02X\n' % p for p in part))): return part
    return None


def ready(a):
    """The question, and the programs for it."""
    q = Question(a.question)
    q.threads = a.threads
    q.gpu = getattr(a, 'gpu', False)
    for k in NUMBERS:
        if getattr(a, k, None) is not None: q.numbers[k] = getattr(a, k)
    if q.numbers['quota'] is None: q.numbers['quota'] = QUOTA if 'niche' in q.text else 0
    if q.numbers['share'] < 0 or q.numbers['share'] and (q.numbers['quota'] < 1 or 'niche' not in q.text): raise Mistake('share needs a niche, and a quota of at least 1')
    more = {}
    while True:
        try:
            b = Build(q, not a.interpret, **more)
            a.played, a.layers, a.found = 0, 0, False
            return q, b
        except Needs as e:
            if str(e) in more: raise
            more[str(e)] = True
            print({'sound': 'the program hears of the sound chip: its counters and interrupts are played too',
                   'ram_code': 'the program also runs from RAM',
                   'wram': 'the program uses the RAM on the cartridge'}[str(e)], file=sys.stderr)


class Windows:
    """The searches that begin within the best run (improve.py), for a search with `time` or a `budget` and for `improve`."""
    def __init__(self, a, q, judge, first):
        self.a, self.q, self.judge, self.first = a, q, judge, first
        self.best = None # so many layers has the shortest run that reaches the goal in the whole game
        self.last = 0 # so many frames had been played when a run got better
        self.counted = 0 # the mender's frames that are in a.played
        self.mender = improve.Mender(self.order(q), os.path.join(first.dir, 'windows'), [], [], a.threads or os.cpu_count() or 4, self.agrees, q.numbers['seed'], q.numbers['hold'])

    def order(self, q):
        """Always the program without a reduction: that may stop where the whole one goes on, and here nobody would learn from it."""
        return order(self.first, q, 'OUT', {'frames': 1 << 20})

    def movie(self, run): return self.q.start + [p for p in run for _ in range(self.q.numbers['hold'])]

    def arrival(self, run): return arrival(self.judge, self.first, self.movie(run))

    def whole(self, run):
        """The highest score after each input on the whole machine, up to where the run ends there, and whether it arrives."""
        start, path = os.path.join(self.first.dir, 'judge.pads'), os.path.join(self.first.dir, 'windows.run')
        write_pads(start, self.q.start)
        write_pads(path, run)
        r = subprocess.run([self.judge, self.first.plain, start, os.devnull, '--pads', '0', '--run', path, '--window', '0', '--width', '1', '--seen', '0'], capture_output=True, text=True)
        if r.returncode: raise Mistake('the whole machine cannot play the run: %s' % r.stderr.strip()[:300])
        self.mender.frames += int(re.search(r'layers, (\d+) frames', r.stdout).group(1))
        return [int(x) for x in re.search(r'top:(.*)', r.stdout).group(1).split()], "doesn't arrive" not in r.stdout

    def agrees(self, run, top, arrives):
        """Does the whole machine reach the goal with this run, or else the same score?"""
        return self.arrival(run) is not None if arrives else self.whole(run)[0] == top

    def take(self, movie):
        """A run that another search has found, or that somebody brought."""
        m, hold = self.mender, self.q.numbers['hold']
        run = movie[len(self.q.start)::hold]
        if self.movie(run)[:len(movie)] != movie: raise Mistake('the run does not hold each of its inputs for %d frames' % hold)
        value, played, top = m.worth(run)
        theirs, arrives = self.whole(run)
        if arrives: self.best = min(self.best or len(run), len(theirs) - 1)
        if top != theirs[:len(top)] or not value[0] and (not arrives or len(top) != len(theirs)): # a frame that is too long for the console, for example, which a lift doesn't always see
            n = next((i for i, (x, y) in enumerate(zip(top, theirs)) if x != y), min(len(top), len(theirs)))
            n = max(n - improve.SPAN, 0)
            print('after about %d of its %d inputs this run is another one in the whole game: only what comes before is of use' % (n, len(run)))
            value, played, top = m.worth(run[:n])
        elif arrives and value[0]: print('with this lift the run stops after %d of its %d inputs, so another way is looked for from there' % (len(played), len(run)))
        if value < m.value: m.take(played)

    def go(self, q, enough):
        """Searches until enough() says so. Writes what is shorter and reaches the goal. Returns whether there was such a run."""
        m, known, found = self.mender, self.first.q, False
        if known.bytes is None: known.bytes = self.first.deciding(([self.movie(m.run)[len(q.start):]] if m.run else self.first.walks(16, 240)) + self.first.learned())
        m.order, m.memory = self.order(q), known.bytes
        print('searches within a run of %d inputs, %s; the score hangs on %d bytes' % (len(m.run), 'which arrives' if m.arrives else 'which does not arrive yet', len(known.bytes)), flush=True)
        began, refused = self.counted, m.refused
        while not enough() and not m.idle():
            better = m.round(MEND)
            self.a.played += m.frames - self.counted
            self.counted = m.frames
            if not better: continue
            self.last = self.a.played
            if m.arrives and (self.best is None or len(m.run) < self.best):
                self.best, found = len(m.run), True
                print('goal after %d inputs, %.2f million frames in all' % (len(m.run), self.a.played / 1e6))
                keep(self.a, q, self.arrival(m.run))
        if m.refused > refused: print('%d better runs were given up, because they are others in the whole game' % (m.refused - refused))
        if m.idle(): print('this run is nowhere slower than at its best, so there is no place to begin at')
        print('0 layers, %d frames in searches within the run' % (self.counted - began), flush=True)
        return found


def better(a):
    """Makes a run shorter that somebody has already."""
    if os.path.realpath(a.out or os.path.splitext(a.question)[0] + '.fm2') == os.path.realpath(a.movie): raise Mistake('the new run needs another name than %s: give it with -o' % a.movie)
    q, first = ready(a)
    if not q.numbers['time'] and not q.numbers['budget']: q.numbers['time'] = 600
    movie = read_pads(a.movie)
    if movie[:len(q.start)] != q.start: raise Mistake('%s does not begin with the inputs of the start' % a.movie)
    w = Windows(a, q, first.judge(first.goal()), first)
    a.began = time.time() # everything for the search is compiled
    w.take(movie)
    if w.best is None: print('this movie does not reach the goal in the whole game')
    if q.sense: first.find_niche([movie[len(q.start):]] + first.learned())
    if not w.go(q, lambda: left(a, q) <= 0): print('nothing shorter was found')
    return 0 if w.best is not None else 1


def search(a):
    q, first = ready(a)
    b, judge = first, first.judge(first.goal())
    best, stale = None, q.reduce != 'no'
    turns = max(q.numbers['time'], q.numbers['budget']) > 0 # wide searches and those within the best run
    windows = Windows(a, q, judge, first) if turns else None
    a.began = time.time() # everything for the first search is compiled
    if q.sense: b.find_niche(b.walks(16, 240) + b.learned())
    again = q.sense and not q.numbers['share'] # with `share` the niche from the random runs stays: one from the way found did worse
    if turns:
        # First a way that is found quickly, by states that keep an input for some layers. Then the searches within it, or within
        # a run of no inputs if there is none, until they have gone on for as long as they took for the best, and found nothing
        q = copy.copy(q)
        movie = scout(b, q, a, '--hold', str(KEEP))
        if movie:
            there = arrival(judge, first, movie)
            if there: best = keep(a, q, there)
            windows.take(movie)
        best = windows.go(q, lambda: left(a, q) <= 0 or a.played > 2 * max(windows.last, 500000)) or best
        along = windows.movie(windows.mender.run)[len(q.start):]
        if left(a, q) <= 0 or best and not q.numbers['frames']: return 0 if best else 1
        if along:
            q.ways.append((0, along))
            q.tests.append(along)
            if again: b.find_niche([along] + b.learned())
        if q.picks and b.q.bytes: # one more narrow search, to learn from
            movie, _ = learn(b, q, a)
            there = movie and arrival(judge, first, movie)
            if there:
                best = keep(a, q, there)
                windows.take(there)
            if left(a, q) <= 0 or best and not q.numbers['frames']: return 0 if best else 1
        n = q.numbers
        if n['budget']: # the first wide search may take half of what is left
            most = int((1e6 * n['budget'] - a.played) / 2 / (len(q.pads) * n['frames'] * n['hold']))
            q.numbers = dict(n, width=max(1, min(n['width'], most)))
    elif q.reduce != 'no' or again or q.picks:
        q = copy.copy(q)
        movie, picked = learn(b, q, a) if q.picks and b.q.bytes else (None, False)
        if not (picked or movie): movie = scout(b, q, a) # as with `auto`; the search to learn from may have ended early
        along = [movie[len(q.start):]] if movie else [w for _, w in q.ways[-3:]]
        if again and along and not picked: b.find_niche(along + b.learned()) # now all along the way
        if movie:
            there = arrival(judge, first, movie)
            if there: best = keep(a, q, there, 0)
    for round_ in range(1, 41):
        if stale: b, stale = first.reduced(q), False
        work = b.goal()
        out = os.path.join(work, 'found.pads')
        order(b, q, out, {}) # compiles what is missing, which is not the search's time
        t, played = time.time(), a.played
        r = run(b, q, a, out, *(['--every', str(a.every)] if a.every is not None else []), patient=round_ > 8)
        last, played, layers = time.time() - t, a.played - played, a.layers
        if r == 3 and b.whole:
            wrong = [w for w in read_ways(out + '.ways')[0] if w not in q.ways]
            if not wrong: raise Mistake('the reduction does not settle: use reduce = safe or no')
            q.ways += wrong
            stale = True
            print('round %d: %d ways to learn from' % (round_ + 1, len(q.ways)), file=sys.stderr)
            continue
        if (best or turns) and r in (1, 5):
            print('no %s way%s' % ('shorter' if best else 'such', ': nothing was left out' if r == 5 else ' at width %d' % q.numbers['width']))
            if r == 5: return 0 if best else 1
        elif r not in (0, 4) or not os.path.exists(out): return 1 if r == 5 else r or 1
        elif turns and not b.whole and not arrival(judge, first, read_pads(out)):
            print('the found inputs do not reach the goal in the whole game')
            windows.take(read_pads(out))
        else:
            # what was found counts only if the whole game, instruction by instruction, agrees
            movie = arrival(judge, first, read_pads(out))
            if not movie:
                way = (0, read_pads(out)[len(q.start):])
                if not b.whole or way in q.ways: raise Mistake('the found inputs do not reach the goal in the whole game: leave out lift or reduce')
                q.ways.append(way)
                stale = True
                print('the found inputs do not reach the goal in the whole game; round %d learns from them' % (round_ + 1), file=sys.stderr)
                continue
            best = keep(a, q, movie)
            if turns: windows.take(movie)
            if r == 4 or q.numbers['frames'] < 1: return 0
        if left(a, q) <= 0: return 0 if best else 1
        # as long as this search took: in seconds if they are what counts, since a card is much faster than the processor
        until = time.time() + last if q.numbers['time'] else a.played + played
        best = windows.go(q, lambda: (time.time() if q.numbers['time'] else a.played) >= until or left(a, q) <= 0) or best
        longer = max(1, q.numbers['frames'] / max(layers, 1)) # the next search may not end as early as this one, for want of states
        if not wider(b, q, a, last * longer, played * longer):
            best = windows.go(q, lambda: left(a, q) <= 0) or best
            return 0 if best else 1
    if best: return 0
    raise Mistake('the reduction was still wrong after 40 rounds: use reduce = safe or no')


def main():
    from tools.sentar import __version__
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--version', action='version', version='ratnes-route ' + __version__)
    sub = p.add_subparsers(dest='what', required=True)
    b = sub.add_parser('probe', help='find RAM changes from controller inputs using ratnes')
    b.add_argument('game', help='cartridge image, ZIP or ZIP:member')
    b.add_argument('--start-movie', help='replay this movie before trying inputs')
    b.add_argument('--start-frames', type=int, help='movie frames or idle frames before testing (default: entire movie or 60 idle)')
    b.add_argument('--buttons', default='A,B,R,L,U,D,T,S', help='moves like A,B,R,RA,R/R to compare with idle')
    b.add_argument('--hold', type=int, default=1, help='how many frames to press each button set')
    b.add_argument('--after', type=int, default=0, help='additional idle frames before reading RAM')
    b.add_argument('--scan', type=int, default=0, help='try later windows with up to N extra idle frames')
    b.add_argument('--limit', type=int, default=32, help='maximum rows to show (default: 32)')
    b.add_argument('--ratnes', help='path to the ratnes executable')
    b.add_argument('--json', action='store_true', help='output JSON with hexadecimal addresses and numeric values')
    c = sub.add_parser('check', help='compare per-frame RAM with ratnes before searching')
    c.add_argument('game', help='cartridge image, ZIP or ZIP:member')
    c.add_argument('--movie', help='use this input sequence instead of a deterministic sample')
    c.add_argument('--frames', type=int, help='frames from power-on (default: whole movie or 1200)')
    c.add_argument('--ratnes', help='path to the ratnes executable (default: RATNES or the bundled program)')
    c.add_argument('--interpret', action='store_true', help='only check the interpreter')
    for what in 'search', 'improve':
        s = sub.add_parser(what, help='search for a route' if what == 'search' else 'shorten a movie')
        s.add_argument('question')
        if what == 'improve': s.add_argument('movie')
        s.add_argument('-o', '--out')
        s.add_argument('--gpu', action='store_true')
        s.add_argument('--interpret', action='store_true', help='do not translate the game first')
        s.add_argument('--threads', type=int)
        s.add_argument('--every', type=int)
        for k in NUMBERS: s.add_argument('--' + k, type=int)
    a = p.parse_args()
    try:
        if a.what == 'probe':
            import routeprobe
            return routeprobe.probe(a)
        if a.what == 'check':
            import routecheck
            movie = read_movie(a.movie) if a.movie else None
            try: start = phase(movie, a.movie) if movie else (0, 0)
            except ValueError as e: raise Mistake('bad movie phase: %s' % e)
            return routecheck.check(a, movie, start, compiler)
        return dict(search=search, improve=better)[a.what](a)
    except (Mistake, lift.Refused) as e: print('route: %s' % e, file=sys.stderr); return 2


if __name__ == '__main__': sys.exit(main())
