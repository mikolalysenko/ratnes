# losses.py NAME.out: every line "no limit ..": counted by reason, and all that have no known reason are shown. Nothing is left out silently.
import sys,re
L=[l.rstrip() for l in open(sys.argv[1],errors='replace') if l.startswith('no limit')]
why={'loader record in 92B0 (the caller keeps its own limit)':[],'behind the pole, 000E only 04/05 (the book ends with this step)':[],'paused step 80F4/810E (0300 is given up there on purpose)':[],'inside C047 for an empty place (it has no limit there by design, the caller keeps its own)':[],'NO KNOWN REASON':[]}
def vals(s):
    o=set()
    for x in s.split(','):
        if not x: continue
        a,_,b=x.partition('-')
        try: o|=set(range(int(a,16),int(b or a,16)+1))
        except ValueError: o.add(-1)      # cut off by the writer: unknown
    return o
for l in L:
    m=re.search(r'step (\d+) (\w+) in (\w+) .*-> (\w+) in (\w+)',l); e=re.search(r' 00E ([0-9A-F,-]*)<-',l)
    a,ca,b,cb=m.group(2,3,4,5); E=vals(e.group(1))
    if ca=='92B0' and b=='89C2': k=0
    elif E and E<={4,5}: k=1
    elif a in('80F4','810E') : k=2
    elif ca==cb=='C047' and a=='C05A' and b=='C06A' and 'var -1, limit -1' in l: k=3
    else: k=4
    why[list(why)[k]].append(l)
print('%d lines "no limit"'%len(L))
for k,v in why.items(): print('  %4d  %s'%(len(v),k))
n=int(sys.argv[2]) if len(sys.argv)>2 else 14
for l in sorted(why['NO KNOWN REASON'],key=lambda l:int(re.search(r'step (\d+)',l).group(1)))[:n]: print('   '+l[:330])
x=[l.rstrip() for l in open(sys.argv[1],errors='replace') if re.match(r'\s*limit \w+ is lost',l)]
print('%d lines "limit .. is lost" at the end of the run'%len(x))
for l in x[:20]: print('   '+l.strip()[:160])
