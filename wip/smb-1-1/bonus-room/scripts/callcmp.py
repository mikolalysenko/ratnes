"""callcmp.py BOOK(old form) K NODE: compares the calling row with the entry of the contract that it calls, and every exit with the caller's rows at that address: sets, pairs, limits"""
import sys,os,struct
sys.path[:0]=[os.environ['CHAIN_TOOLS']];sys.dont_write_bytecode=True
from links import *
B=Book(sys.argv[1]);K,N=int(sys.argv[2]),int(sys.argv[3]);NAMES=[l.split()[1] for l in open(sys.argv[1].replace('.rltj','.cfg')) if l.startswith('psum ')];b=B.b
TAB=[B.kind(c) for c in range(2048)]
def sets(r):
    s={c:v for c,v in enumerate(TAB) if v!=FULL}
    for x,p in r.ones: s[x]=s.get(x,FULL)&B.set(p)
    for c,(v,m) in r.st.ram.items(): s[c]=s.get(c,FULL)&cube(v,m)
    for i,c in enumerate((2048,2049,2050)): s[c]=s.get(c,FULL)&r.st.can(c)
    return s
R=[]
for i in range(K+1):
    n=B.u(4);old=B.pacts[i][0].st.ram
    for j in range(n):
        if i<K: B.skip();B.at+=4;q=b[B.at];B.at+=1+2*q;continue
        r=B.row(old);old=r.st.ram;call=B.u(4);q=B.u(1);B.at+=2*q;R.append((r,call))
r,call=R[N];Q=call-1;e,w,_=B.pacts[Q];W=set(struct.unpack('<%dH'%(len(w)//2),w))
nm=lambda c:{2048:'A',2049:'X',2050:'Y'}.get(c,'%X'%c)
def regs(st): return 'S %02X/%02X P %02X/%02X flags %s shifts %s dmc %s'%(*st.regs[3],*st.regs[4],st.flags,st.shifts,st.dmc)
def cmp(a,sa,la,ta,x,what,extra=''):
    sx=sets(x);bad=[c for c in sx if sa.get(c,FULL)&~sx[c]];print(what,'| caller',regs(a.st),'| wanted',regs(x.st),extra)
    for c in bad[:12]: print('   ',nm(c),'has',text(sa.get(c,FULL))[:70],'wanted',text(sx[c])[:70],'written by callee' if c in W else '')
    d=dict(la)
    for q,l in x.caps:
        if d.get(q,10**9)>l: print('    limit',NAMES[q],'has',d.get(q),'wanted',l)
    for t in x.twos:
        if t not in ta: print('    pair',nm(t[0]),nm(t[1]),t[2],'has',[y for y in ta if y[:2]==t[:2]])
print('table pairs',[(nm(a),nm(c),f) for a,c,f in B.pairs][:12])
cmp(r,sets(r),r.caps,r.twos,e,'ENTRY of %d'%Q)
for k,x in enumerate(B.exits(Q)):
    sc,sx=sets(r),sets(x);cand=[(j,y) for j,(y,_) in enumerate(R) if y.st.pc==x.st.pc and y.st.regs[3]==x.st.regs[3]];print('exit',k,'%04X'%x.st.pc,'candidates',[j for j,_ in cand])
    for j,y in cand[:6]:
        sy=sets(y);bad=[]
        for c in sy:
            own=sc.get(c,FULL) if c not in W and c<2048 else FULL
            if own&~sy[c] and sx.get(c,FULL)&~sy[c]: bad.append(c)
        print('  row',j,'| exit',regs(x.st),'| row',regs(y.st));[print('     ',nm(c),'caller',text(sc.get(c,FULL))[:50],'exit',text(sx.get(c,FULL))[:50],'wanted',text(sy[c])[:50],'W' if c in W else '') for c in bad[:10]]
        d=dict(x.caps);[print('      limit',NAMES[q],'exit',d.get(q),'wanted',l) for q,l in y.caps if d.get(q,10**9)>l];[print('      pair',nm(t[0]),nm(t[1]),t[2],'caller has',t in r.twos,'exit has',t in x.twos,'written',[nm(c) for c in t[:2] if c in W]) for t in y.twos if not(t in x.twos or t in r.twos and not(set(t[:2])&W))]

def bits(r,c): return r.st.ram.get(c,(0,0))
print('KNOWN BITS: entry');[print('  ',nm(c),'caller %02X/%02X wanted %02X/%02X'%(*bits(r,c),v,m)) for c,(v,m) in e.st.ram.items() if m&~bits(r,c)[1] or (v^bits(r,c)[0])&m]
for k,x in enumerate(B.exits(Q)):
    for j,(y,_) in enumerate(R):
        if y.st.pc==x.st.pc and y.st.regs[3]==x.st.regs[3]:
            L=[]
            for c,(v,m) in y.st.ram.items():
                h=bits(x,c) if c in W else bits(r,c)
                if m&~h[1] or (v^h[0])&m: L.append('%s caller %02X/%02X exit %02X/%02X wanted %02X/%02X%s'%(nm(c),*bits(r,c),*bits(x,c),v,m,' W' if c in W else ''))
            print('exit',k,'row',j,'bits not known:',L[:12])
