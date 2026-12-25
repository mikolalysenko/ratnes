#!/usr/bin/env python3
"""mem.py SEGMENT.rlft [N ..]: members of a certificate: steps, kind, address, known cells, targets; without numbers a summary. Reads only."""
import sys,collections,struct
sys.dont_write_bytecode=True;sys.path.insert(0,'$WORK/tools')
from links import Seg,lacks
import chain as C
S=Seg(sys.argv[1]);T=C.targets(sys.argv[1]);print(sys.argv[1].split('/')[-1],len(S.rows),'members; goals',S.goals)
def one(m):
    z=S.rows[m];st=z['st'];r=st.ram;w=lambda c:('%02X'%r[c][0] if r[c][1]==255 else '%02X/%02X'%r[c]) if c in r else '-'
    print('member %d: h %d, started %s, pc %s, regs %s, flags %s shifts %s, %d cells known; targets %s | %s'%(m,z['h'],z.get('started'),'%04X'%st.pc if st.pc is not None else None,st.regs,st.flags,st.shifts,sum(k==255 for v,k in r.values()),T[m][:12],' '.join('%X=%s'%(c,w(c)) for c in (0x770,0x772,0xE,0xB5,0x750,0x751,0x752,0x757,0x75B,0x762,0x725,0x726,0x71F,0x7F8,0x7F9,0x7FA,0x787,0x300,0x710,0x71A,0x73D))))
if len(sys.argv)>2:
    for a in sys.argv[2:]: one(int(a))
else:
    print('h:',collections.Counter(S.rows[i]['h'] for i in range(len(S.rows))).most_common(8));print('no targets:',[i for i,t in enumerate(T) if not t][:20])
