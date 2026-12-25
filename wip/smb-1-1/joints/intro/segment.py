#!/usr/bin/env python3
"""segment.py OUT.rlft STATE.ram H [CELL=VALUE ..] [open=CELL,CELL] [alone]: the table with our start state for chain_i.py and the proved checker.
The start member: the idle loop after B2FD's own step (all RAM bits known but for the bytes after open=), promises H steps and enters gate 0 of the chain.
Default: the shared table one-section-1.rlft (members 1, 2 = the two cuts of the prefix p152, 4 = an end that promises nothing) less its last member (an exit for --hand), with the start member as number 10.
  Members 1 and 2 promise one step from the start of play and are checked with everything else, so with --remaining 1 the untouched prefix p152 fits and the run can be accepted.
alone: 0 all states | 1 the start member | 2 an end that promises nothing. For a second table (--also) beside a table 0 that is really proved: then the run can be accepted.
Accepted means: from the start member no ending of the game (075F = 07 with 0770 = 02) within fewer than H steps, and none at all before an end member, which only stands at control in 1-2."""
import sys,os,struct
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from claim import *
SHARED=os.path.expanduser('$BOOKS/gates/one-section-1.rlft')
def split(b):
    h=list(struct.unpack_from('<4sHHIIIIIIIIII16s',b,0));at=64;out=[]
    for n,size in ((h[7],4),(h[8],56),(h[9],4),(h[10],16),(h[11],4),(h[8],80)): out.append(b[at:at+n*size]);at+=n*size
    assert at==len(b),(at,len(b));return h,out
def without_last(b):
    """the table less its last member (in the shared table an exit for --hand that nothing here leads to)"""
    h,(goals,mem,ram,inp,tar,pot)=split(b);n=h[8]-1;q=struct.unpack_from('<IBBHHBB14B6BIIHHIII',mem,56*n);t=struct.unpack('<%dI'%h[11],tar);assert n not in t and q[28]+q[29]==h[9],(t,q[28:33],h[9])
    h[8]=n;h[9]=q[28];return struct.pack('<4sHHIIIIIIIIII16s',*h)+goals+mem[:56*n]+ram[:4*q[28]]+tar+pot[:80*n]
def added(shared,one,k=1):
    """the table shared with the member number k of the table one behind its members"""
    h,(goals,mem,ram,inp,tar,pot)=split(shared);o,(g2,m2,r2,_,_,p2)=split(one);assert goals==g2 and inp==b'' and h[2]==o[2] and h[12]==o[12]
    q=list(struct.unpack_from('<IBBHHBB14B6BIIHHIII',m2,56*k));r=r2[4*q[28]:4*(q[28]+q[29])];q[28]=h[9];q[30:33]=[1,q[31],h[11]]
    h[8]+=1;h[9]+=len(r)//4;h[11]+=1
    return struct.pack('<4sHHIIIIIIIIII16s',*h)+goals+mem+struct.pack('<IBBHHBB14B6BIIHHIII',*q)+ram+r+tar+struct.pack('<I',0)+pot+p2[80*k:80*k+80]
def promise(q):
    """steps above 528 from the idle loop with 077F = q (NOTES.md: 0747 open, so 06 gets nothing)"""
    return 0 if q==6 else q-7 if 7<=q<=0x80 else q+14 if q<=5 else 14
def cubes(m):
    """the set m of bytes as few (value, mask): greedy, largest first, may overlap"""
    left={v for v in range(256) if m>>v&1};out=[];every=sorted(((bin(k).count('1'),k) for k in range(256)))
    while left:
        for n,k in every:
            z=next((v for v in sorted(left) if v&k==v&k and all(m>>w&1 for w in range(256) if w&k==v&k)),None)
            if z is not None: out.append((z&k,k));left-={w for w in left if w&k==z&k};break
    return out
def wide(more=0,only=None):
    """members that cover the start rows 0 and 6 of A (startrow.py): registers, shift registers and all open cells open; one for each interrupt state, value 00 to 14 of 077F (and one for all 256 values), and cube of the small sets.
    more: so many steps above the promise, for the member number only (or for all)"""
    import itertools
    from startrow import rows,value_sets,FULL
    G,R=rows('A',[0,6]);V=value_sets(G.B,R[0])[:2048];assert V==value_sets(G.B,R[1])[:2048]
    fixed=[(c,cubes(V[c])) for c in range(2048) if V[c]!=FULL and c!=0x77F];base=[(c,)+k[0] for c,k in fixed if len(k)==1];split_=[[(c,)+z for z in k] for c,k in fixed if len(k)>1];out=[];say=[]
    for pending in (0,1):
        for q in list(range(21))+[None]:
            for z in itertools.product(*split_):
                h=528-pending+(0 if q is None else promise(q))+(more if only in (None,len(out)) else 0)
                ram=sorted(base+list(z)+([] if q is None else [(0x77F,q,255)]))
                out.append(member_rec(h=h,kind=1,pc=0x8057,started=TB_TRUE,s=(255,255),p=(4,4),nmi_enabled=1,vblank=2,nmi_pending=pending,nmi_inhibit=0,strobe=2,dmc_active=0,ram=ram,default_targets=(0,)));say.append((h,pending,q,z))
    return out,say
if __name__=='__main__':
    if sys.argv[2]=='wide':     # OUT wide MORE [ONLY]: our exact state (h 540) as member 10 and the wide members behind it
        ours=open(sys.argv[1].rsplit('/',1)[0]+'/ours.ram','rb').read();more=int(sys.argv[3]);only=int(sys.argv[4]) if len(sys.argv)>4 else None;W,say=wide(more,only)
        ms=[all_states_member(),member([(c,ours[c],255) for c in range(2048)],540+(more if only is None else 0))]+W+[member_rec(h=0,kind=KIND_ZERO,started=TB_TRUE,aux0=0,aux1=0)]
        one=pack_cert_v3(0,GOALS,ms,[pot_v3() for _ in ms],all_states_idx=0,wait_for_start=True,require_dmc_silent=True,max_nodes=63000,prg_len=32768);out=without_last(open(SHARED,'rb').read())
        for k in range(1,len(ms)-1): out=added(out,one,k)
        open(sys.argv[1],'wb').write(out);print(sys.argv[1].split('/')[-1],split(out)[0][8],'members; wide ones from number 11 on:',len(W));print('first and last:',say[0],say[-1]) if more==0 else print('changed:',only,say[only or 0]);sys.exit()
    b=bytearray(open(sys.argv[2],'rb').read());h=int(sys.argv[3]);no=set();alone=False
    for z in sys.argv[4:]:
        if z=='alone': alone=True;continue
        k,v=z.split('=')
        if k=='open': no|={int(c,16) for c in v.split(',')}
        else: b[int(k,16)]=int(v,16)
    ms=[all_states_member(),member([(c,b[c],255) for c in range(2048) if c not in no],h),member_rec(h=0,kind=KIND_ZERO,started=TB_TRUE,aux0=0,aux1=0)]
    out=pack_cert_v3(0,GOALS,ms,[pot_v3() for _ in ms],all_states_idx=0,wait_for_start=True,require_dmc_silent=True,max_nodes=63000,prg_len=32768)
    if not alone: out=added(without_last(open(SHARED,'rb').read()),out)
    open(sys.argv[1],'wb').write(out);print(sys.argv[1].split('/')[-1],split(out)[0][8],'members, h',h)
