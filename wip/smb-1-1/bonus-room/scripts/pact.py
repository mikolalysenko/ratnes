"""pact.py BOOK-frames.rltj N [exits]: contract N as the checker numbers it: its entry row (known bytes, sets, pairs, limits of the sums by name), the contracts it calls; with 'exits' its ways out"""
import sys,os
sys.path[:0]=[os.environ['CHAIN_TOOLS']];sys.dont_write_bytecode=True
from links import *
B=Book(sys.argv[1]);n=int(sys.argv[2]);NAMES=[l.split()[1] for l in open(sys.argv[1].replace('.rltj','.cfg')) if l.startswith('psum ')]
def nm(i): return NAMES[i] if i<len(NAMES) else 's%d'%i
def show(r):
    st=r.st;s={}
    for x,p in r.ones: s[x]=s.get(x,FULL)&B.set(p)
    for c,(v,m) in st.ram.items(): s[c]=s.get(c,FULL)&cube(v,m)
    for i,c in enumerate((2048,2049,2050)): s[c]=s.get(c,FULL)&st.can(c)
    print('pc %s S %02X/%02X P %02X/%02X g %d pend? %s'%('%04X'%st.pc if st.pc is not None else '-',*st.regs[3],*st.regs[4],r.g,st.flags))
    print(' '.join('%s=%s'%({2048:'A',2049:'X',2050:'Y'}.get(c,'%X'%c),text(v)[:60]) for c,v in sorted(s.items()) if v!=FULL)[:int(os.environ.get('W','2600'))])
    print('limits',' '.join('%s<=%d'%(nm(i),l) for i,l in r.caps),'| own maximum',' '.join('%s:%d'%(nm(i),B.peak(i,st,r.ones)) for i in range(len(B.sums)))[:900])
e,w,at=B.pacts[n];show(e);import struct as S
print('calls',S.unpack('<%dH'%(len(w)//2),w)[:40])
if 'exits' in sys.argv:
    for x in B.exits(n): print('EXIT');show(x)
