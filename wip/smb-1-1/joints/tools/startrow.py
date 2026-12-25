"""startrow.py BOOK GATE_ROW [..]: everything that a start row asks of an exit in front of it, as text: exact bytes, sets, pairs, limits. For the owners of the pieces in front."""
import sys
from fit import *
B=opened(sys.argv[1])
for g in map(int,sys.argv[2:]):
    r,_=B.bonds[2**31+g];e=B.pacts[r][0];V=[B.kind(c) for c in range(2048)]
    for c,p in e.ones: V[c]&=B.set(p)
    for c in e.st.ram: V[c]&=e.st.can(c)
    one=collections.defaultdict(list);some=[]
    for c in range(2048):
        if V[c]==FULL: continue
        if V[c]&(V[c]-1)==0: one[V[c].bit_length()-1].append(c)
        else: some.append((c,V[c]))
    run=lambda L:' '.join('%X'%a if a==b else '%X-%X'%(a,b) for a,b in runs(L))
    def runs(L):
        out=[]
        for c in L:
            if out and out[-1][1]==c-1: out[-1][1]=c
            else: out.append([c,c])
        return out
    print('# start row %d: pc %04X, interrupt pending %s, S %02X; cells not named are open'%(g,e.st.pc,e.st.flags[2],e.st.regs[3][0]))
    print('exact: '+'; '.join('%02X at %s'%(v,run(L)) for v,L in sorted(one.items())))
    grp=collections.defaultdict(list);[grp[text(m)].append(c) for c,m in some];print('sets: '+'; '.join('%s in %s'%(run(L),t) for t,L in sorted(grp.items(),key=lambda z:z[1][0])))
    print('pairs: '+'; '.join('%X with %X'%(a,b) for a,b in list(B.pairs)[:0] or [(a,b) for a,b,_ in e.twos])+' | limits %d'%len(e.caps))
