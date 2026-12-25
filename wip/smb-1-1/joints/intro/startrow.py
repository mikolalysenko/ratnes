#!/usr/bin/env python3
"""startrow.py PART ROW,ROW [OUT]: rows of the gate of D/PART-frames.rltj byte by byte: the registers, the interrupt state, and for each cell the values that known bits, row set and table allow together (gates.value_sets).
With OUT: the union of these rows as OUT.sets (2048 x 32 bytes, little endian, form of gen/room/T15q.sets) and OUT.pairs.txt (cell, partner, value, mask; empty if the table and the rows have no pairs). Reads only."""
import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from bonds import *
def rows(p,ks):
    G=Gate(0,'%s/%s-frames.rltj'%(D,p),True);return G,[G.rows[k] for k in ks]
def runs(V):
    """cells with the same set, neighbours joined"""
    out=[];i=0
    while i<2048:
        j=i
        while j+1<2048 and V[j+1]==V[i]: j+=1
        out.append((i,j,V[i]));i=j+1
    return out
if __name__=='__main__':
    p=sys.argv[1];ks=[int(k) for k in sys.argv[2].split(',')];G,R=rows(p,ks);B=G.B
    print('part',p,'rows',ks,'of',len(G.rows),'| d',B.d,'| prices at',['%03X'%c for c,_ in B.terms],'| table pairs',len(B.pairs),'| table sums',len(B.sums))
    for k,r in zip(ks,R): print('row %d: pc %04X regs A,X,Y,S,P (value,mask) %s flags %s shifts %s dmc %s tick %s g %d row pairs %d caps %d'%(k,r.st.pc,r.st.regs,r.st.flags,r.st.shifts,r.st.dmc,r.st.tick,r.g,len(r.twos),len(r.caps)))
    U=[0]*2048;same=True
    for r in R:
        V=value_sets(B,r)[:2048];same&=U==[0]*2048 or U==V;U=[a|b for a,b in zip(U,V)]
    print('the rows have the same sets' if same else 'the rows differ')
    one=[c for c in range(2048) if bin(U[c]).count('1')==1];al=[c for c in range(2048) if U[c]==FULL]
    print('cells with one value %d, open %d, in between %d'%(len(one),len(al),2048-len(one)-len(al)))
    if len(sys.argv)>3:
        open(sys.argv[3]+'.sets','wb').write(b''.join(m.to_bytes(32,'little') for m in U))
        open(sys.argv[3]+'.pairs.txt','w').write(''.join('%03X %03X\n'%(c,d) for c,d,q in B.pairs))
        print('written',sys.argv[3]+'.sets')
    for a,b,m in runs(U): print('%s %s'%('%04X'%a if a==b else '%04X-%04X'%(a,b),sh(m)))
