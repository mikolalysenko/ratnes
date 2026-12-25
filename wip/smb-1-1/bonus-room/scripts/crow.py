"""crow.py DUMP.gz CONTRACT CELLS LIMITS [FROM TO]: rows of one contract in the order of the address: sets of the cells and the limits named (comma lists)"""
import sys,gzip,re
f,k,cs,ls=sys.argv[1:5];lo,hi=(int(x,16) for x in (sys.argv[5:7] or ('0','FFFF')));on=False;R=[]
for l in gzip.open(f,'rt'):
    if l.startswith('CONTRACT'):
        if on: break
        on=l.split()[1]==k
        if on: print(l[:200].rstrip())
    elif on and l.startswith('node'):
        pc=int(l.split(' ',3)[2],16)
        if lo<=pc<=hi: R.append((pc,l))
    elif on and l.startswith('exit'): R.append((0x10000,l))
for pc,l in R:
    g=lambda c:(re.search(r'[ |]%s:(\S+)'%c,l) or [0,'-'])[1][:34]
    w=l.split();print('%-5s %-14s'%(w[2] if pc<0x10000 else 'exit',' '.join(w[3:5])[:14] if pc<0x10000 else ' '.join(w[1:4])[:14]),' '.join('%s:%s'%(c,g(c)) for c in cs.split(',')),' '.join(n+'<='+((re.search(r' %s<=(-?\d+)'%n,l) or [0,'lost'])[1]) for n in ls.split(',') if n))
