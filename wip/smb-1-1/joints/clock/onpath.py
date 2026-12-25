"""onpath.py BOOK-frames.rltj CELL[,CELL]: the entry addresses of all contracts in which one of these bytes is written or which call such a one (their pairs have to go through the entry rows). Proves nothing."""
import sys
sys.path.insert(0,'$WORK/tools')
from fit import *
B=opened(sys.argv[1]);C=[int(x,16) for x in sys.argv[2].split(',')]
P={}
for e,w,_ in B.pacts:
    pc=e.st.pc if hasattr(e.st,'pc') else None
    n=P.setdefault(pc,[0,0]);n[0]+=1;n[1]+=any(c in w for c in C)
print(' '.join('%04X:%d/%d'%(p,b,a) for p,(a,b) in sorted(P.items(),key=lambda t:-1 if t[0] is None else t[0]) if b))
