# claim.py OUT.rlft STATE.ram H [CELL=VALUE ..] [open=CELL,CELL]: claim file (v3) for one book alone: member 0 all states, 1 the real state of our run at the border (all RAM bits known, but for the bytes after open=), 2 the end. Book: bondto 1 2
import os,sys
sys.path.insert(0,os.path.expanduser('$REPO'));sys.dont_write_bytecode=True
from tests.test_lift_v3 import pack_cert_v3,pot_v3
from tests.test_liftcheck import KIND_ZERO,TB_TRUE,all_states_member,member_rec
GOALS=[(0x75F,7,255),(0x770,2,255)]
def member(ram,h): return member_rec(h=h,kind=1,pc=0x8057,started=TB_TRUE,s=(255,255),p=(36,52),shift0=(254,254),shift1=(254,254),nmi_enabled=1,vblank=2,nmi_pending=0,nmi_inhibit=0,strobe=0,dmc_active=0,ram=ram,default_targets=[0])
if __name__=='__main__':
    b=bytearray(open(sys.argv[2],'rb').read());h=int(sys.argv[3]);no=set()
    for z in sys.argv[4:]:
        k,v=z.split('=')
        if k=='open': no|={int(c,16) for c in v.split(',')}
        else: b[int(k,16)]=int(v,16)
    ms=[all_states_member(),member([(c,b[c],255) for c in range(2048) if c not in no],h),member_rec(h=0,kind=KIND_ZERO,started=TB_TRUE,aux0=0,aux1=0)]
    open(sys.argv[1],'wb').write(pack_cert_v3(0,GOALS,ms,[pot_v3() for _ in ms],all_states_idx=0,wait_for_start=True,require_dmc_silent=True,max_nodes=63000,prg_len=32768));print(len(ms),'members, h',h)
