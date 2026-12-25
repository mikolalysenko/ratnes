"""nodes.py BOOK(old form) K [FROM TO]: the inner rows of contract K as the file holds them for the checker: number, address, known sets, limits, the call (contract number) and the bytes to split"""
import sys,os,struct
sys.path[:0]=[os.environ['CHAIN_TOOLS']];sys.dont_write_bytecode=True
from links import *
B=Book(sys.argv[1]);K=int(sys.argv[2]);a,z=(int(x) for x in (sys.argv[3:5] or (0,10**9)))
NAMES=[l.split()[1] for l in open(sys.argv[1].replace('.rltj','.cfg')) if l.startswith('psum ')];at0=B.at;SHOW=os.environ.get('C','').split()
def sets(r):
    s={}
    for x,p in r.ones: s[x]=s.get(x,FULL)&B.set(p)
    for c,(v,m) in r.st.ram.items(): s[c]=s.get(c,FULL)&cube(v,m)
    for i,c in enumerate((2048,2049,2050)): s[c]=s.get(c,FULL)&r.st.can(c)
    return s
b=B.b
for i in range(K+1):
    n=B.u(4);old=B.pacts[i][0].st.ram
    for j in range(n):
        if i<K: B.skip();B.at+=4;q=b[B.at];B.at+=1+2*q;continue
        r=B.row(old);old=r.st.ram;call=B.u(4);q=B.u(1);cuts=[B.u(2) for _ in range(q)]
        if a<=j<=z:
            s=sets(r);print('node',j,'%04X'%r.st.pc,'P %02X/%02X'%r.st.regs[4],'g',r.g,'call',call-1 if call else '-','split',['%X'%c for c in cuts],'|',' '.join('%s=%s'%({2048:'A',2049:'X',2050:'Y'}.get(c,'%X'%c),text(v)[:70]) for c,v in sorted(s.items()) if v!=FULL and (not SHOW or '%X'%c in SHOW or c>2047)),'|',' '.join('%s<=%d'%(NAMES[x],l) for x,l in r.caps))
