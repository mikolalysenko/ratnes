"""pathrows.py BOOK-frames.rltj [PC ..]: contracts at the given addresses (hex; default the way to the tick), their entry and their exits by 07F8 07F9 07FA and the waiting digits 0137 0138 0139"""
import sys,collections
sys.path.insert(0,'$WORK/tools')
from fit import *
from join import Piece
P=Piece(0,'k',sys.argv[1]);B=P.B;pcs=[int(x,16) for x in sys.argv[2:]] or [0x8F5F,0xB74F,0xAEEA,0xAEDC,0x8212,0x8082]
show=lambda V:' '.join('%s=%s'%('%03X'%c,text(V[c])[:14]) for c in (0x7F8,0x7F9,0x7FA,0x137,0x138,0x139))
for pc in pcs:
    G=collections.Counter()
    for r,(e,w,_) in enumerate(B.pacts):
        if e.st.pc!=pc: continue
        V=value_sets(B,e);y=text(B.view(e.st,e.ones,2050))[:12];xs=collections.Counter()
        W=set(w) if isinstance(w,list) else {int.from_bytes(w[2*i:2*i+2],"little") for i in range(len(w)//2)}
        for x in B.exits(r):
            U=value_sets(B,x);xs[show([U[c] if c in W or c>2047 else V[c]&U[c] for c in range(2048)])]+=1
        G['Y=%s %s'%(y,show(V)),'writes 7F8' if 0x7F8 in W else '-',tuple(sorted(xs))[:6]]+=1
    print('== %04X: %d kinds'%(pc,len(G)))
    for (e,w,xs),n in sorted(G.items())[:14]:
        print('%4d'%n,e,w);[print('        ->',x) for x in xs]
