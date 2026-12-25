"""digits.py BOOK-frames.rltj: gate rows and ways out of a book by the clock's digits 07F8 07F9 07FA (sets, and what the links leave of 07F9/07FA when 07F8 = 04)"""
import sys,collections
sys.path.insert(0,'$WORK/tools')
from fit import *
from join import Piece
P=Piece(0,'k',sys.argv[1]);B=P.B;G=collections.Counter()
def at4(r,V,q):
    m=V[q]
    if not V[0x7F8]>>4&1: return '-'
    for c,d,z in list(r.twos)+list(B.pairs):
        if (c,d)==(0x7F8,q): m&=B.rel(z)>>(256*4)&FULL
    return text(m)
def key(k,r): V=value_sets(B,r);return (k,'000E',text(V[0xE])[:14],'07F8',text(V[0x7F8]),'at 04:',at4(r,V,0x7F9),at4(r,V,0x7FA),'pending',r.st.flags[2])
for i,r in enumerate(P.rows): G[key('row',r)]+=1
for i,r,XX,to in P.bonds:
    for x,t in zip(XX,to):
        if t<2**31: G[key('out',x)]+=1
for k,n in sorted(G.items(),key=str): print('%4d'%n,*k)
