# claim1.py CFG OUT [ROW] [CELL=VAL ..]: a claim file for the proved checker whose member 1 is ONE state (all 2,048 bytes given) taken from start row ROW of CFG. For small test books that don't begin at the first step of 1-1. A PLANTED state: only a test of the book's form, says nothing about what play can reach
import os,sys
sys.path.insert(0,os.environ.get('RATNES','.'));sys.dont_write_bytecode=True
from tests.test_lift_v3 import pack_cert_v3,pot_v3
from tests.test_liftcheck import KIND_ZERO,TB_TRUE,all_states_member,member_rec
GOALS=[(0x75F,7,255),(0x770,2,255)]      # the claim: neither 075F = 07 (world 8) nor 0770 = 02 (the ending) is reached
cfg,out=sys.argv[1:3];N=sys.argv[3] if len(sys.argv)>3 else '0';WANT={int(a.split('=')[0],16):int(a.split('=')[1],16) for a in sys.argv[4:]}
F=(1<<256)-1;T=[F]*2048;Q=[]
for l in open(cfg):
    w=l.split()
    if w[0]=='top': T[int(w[1])]&=int(w[2],16)
for l in open(cfg):
    w=l.split()
    if w[0]=='alsofirst' and w[1]==N: T[int(w[2])]&=int(w[3],16)
    elif w[0]=='alsopair' and w[1]==N: Q.append((int(w[2]),int(w[3]),{int(v):int(m,16) for v,m in zip(w[4::2],w[5::2])}))
low=lambda s:(s&-s).bit_length()-1
V=[]
for c in range(2048):
    v=WANT.get(c)
    if v is None: v=low(T[c])      # the lowest value the row allows
    assert T[c]>>v&1,'%03X: %02X is outside the row'%(c,v);V.append(v)
for t in range(40):
    n=0
    for p,q,R in Q:
        if not R.get(V[p],0)>>V[q]&1:
            n+=1;s=R.get(V[p],0)&T[q]
            if s and q not in WANT: V[q]=low(s)
            else: V[p]=next(v for v in sorted(R) if T[p]>>v&1 and R[v]>>V[q]&1)
    if not n: break
assert not n,'pairs left over: %d'%n
e=member_rec(h=0,kind=1,pc=0x8057,started=TB_TRUE,a=(0,0),x=(0,0),y=(0,0),s=(255,255),p=(36,52),shift0=(254,254),shift1=(254,254),nmi_enabled=1,vblank=2,nmi_pending=0,nmi_inhibit=0,strobe=0,dmc_active=0,ram=[(c,V[c],255) for c in range(2048)],default_targets=[0])
ms=[all_states_member(),e,member_rec(h=0,kind=KIND_ZERO,started=TB_TRUE,aux0=0,aux1=0)]
open(out,'wb').write(pack_cert_v3(0,GOALS,ms,[pot_v3() for _ in ms],all_states_idx=0,wait_for_start=True,require_dmc_silent=True,max_nodes=63000,prg_len=32768))
print(out,'member 1: one state; 000E %02X 00CE %02X 00B5 %02X 0725 %02X 0726 %02X 071F %02X'%tuple(V[c] for c in (0xE,0xCE,0xB5,0x725,0x726,0x71F)),'| pairs',len(Q),'| rounds',t+1)
