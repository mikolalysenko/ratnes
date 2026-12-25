#!/usr/bin/env python3
"""fx.py F-BOOK: F's exit rows by hand, in front of piece I. Every different exit of the book of F (not pending) becomes two rows with the same sets and with the bytes from before play open: at 8181, one instruction (RTI) before the exit,
and at 8057 one waiting jump before the end of the frame. Their contracts leave at 8057 not pending (no step) and pending (one step paid), and both have to fit I's start rows as exits of a book, by the rule with sets. One member per row enters it (known bits inside the sets).
Writes D/fx/H.rltj, seg.rlft, seg-more.rlft and CHAIN-fx.json for chain_i.py. Private, proves nothing by itself."""
import sys,os,struct,json,copy
H0=os.path.dirname(os.path.abspath(__file__));os.environ.setdefault('INTRO_D','$TMP/ace/intro2')
sys.dont_write_bytecode=True;sys.path.insert(0,H0);sys.path.insert(0,H0+'/..')
from hand import P32,P16,state,row
from fit import *
from join import Piece
import segment as SG
from segment import cubes,member_rec,TB_TRUE,KIND_ZERO,pack_cert_v3,pot_v3,all_states_member,GOALS,added as added_,without_last,SHARED,split
D=os.environ['INTRO_D'];_cube={}      # after the imports: fit.py has a D of its own
def cube1(m):
    if m not in _cube: _cube[m]=tuple(cubes(m)[0])
    return _cube[m]
OPEN=[0x74C,0x74D,0x75D,0x764,0x777,0x779,0x7A0]+list(range(0x7A3,0x7A7))+list(range(0x7D7,0x7F5));STEP=24;H=int(os.environ.get('H','528'))
def rows(path):
    P=Piece(0,'F',path);out={}
    for i,r,XX,to in P.bonds:
        for x in XX:
            if x.st.pc!=0x8057 or x.st.flags[2]!=0: continue
            V=value_sets(P.B,x)[:2048]
            for c in OPEN: V[c]=FULL
            assert not x.twos and not x.caps and not P.B.pairs;out[tuple(V)]=x.st
    return list(out)
def head(sets): return b'RLTJ'+P32(3)+P16(0)+P32(STEP)+P32(len(sets))+b''.join(m.to_bytes(32,'little') for m in sets)+P32(0)+P32(*[0]*2048)+P16(0)+P32(0)+P32(0)+P16(1)+b'\xff'*256
def full(h,ram,old,g,ones): b=row(h,ram,old,g);return b[:-6]+P16(len(ones))+b''.join(struct.pack('<HI',*z) for z in ones)+P16(0)+P16(0)
def book(R):
    sets=[FULL];num={};pacts=[];bonds=[];lists=[];old={}
    for k,V in enumerate(R):
        ram={};ones=[]
        for c in range(2048):
            m=V[c]
            if m==FULL: continue
            vs=[v for v in range(256) if m>>v&1];a=vs[0];b=vs[0]
            for v in vs: a&=v;b|=v
            keep=255&~(a^b)
            if keep: ram[c]=(a&keep,keep)
            if len(vs)!=1<<(8-bin(keep).count('1')):
                if m not in num: num[m]=len(sets);sets.append(m)
                ones.append((c,num[m]))
        assert ram[0x1FE]==(0x57,255) and ram[0x1FF]==(0x80,255) and ram[0x1FD][0]&4 and ram[0x1FD][1]&4,(k,ram.get(0x1FD),ram.get(0x1FE),ram.get(0x1FF))
        # two contracts for each exit: RTI at 8181 (no frame can end inside it: tick limit 100) -> 8057, not pending ; and the waiting jump at 8057 -> the frame ends, pending, one step paid
        for e,x in ((state(0x8181,0xFC,(1,2,0,0,2),100),full(state(0x8057,0xFF,(1,2,0,0,2)),ram,ram,0,ones)),(state(0x8057,0xFF,(1,2,0,0,2)),full(state(0x8057,0xFF,(1,2,1,0,2)),ram,ram,STEP,ones))):
            n=len(pacts);pacts.append(full(e,ram,old,0,ones)+P16(0)+P16(0)+P16(1)+x);old=ram;lists.append(P32(1)+full(e,ram,ram,0,ones)+P32(0)+bytes([0]));bonds.append(P32((1<<31)+n,n)+P16(1)+P32(2))
    return head(sets)+P32(len(pacts))+b''.join(pacts)+P32(len(bonds))+b''.join(bonds)+b''.join(lists),len(sets)
def table(path,R,h):
    ms=[all_states_member()]
    for V in R:
        ram=[(c,)+cube1(V[c]) for c in range(2048) if V[c]!=FULL];ram=[z for z in ram if z[2]]
        for pc,sp,tick in ((0x8181,0xFC,100),(0x8057,0xFF,0)): ms.append(member_rec(h=h,kind=1,pc=pc,started=TB_TRUE,s=(sp,255),p=(4,4),nmi_enabled=1,vblank=2,nmi_pending=0,nmi_inhibit=0,strobe=2,dmc_active=0,min_until_tick=tick,ram=ram,default_targets=(0,)))
    ms.append(member_rec(h=0,kind=KIND_ZERO,started=TB_TRUE,aux0=0,aux1=0));one=pack_cert_v3(0,GOALS,ms,[pot_v3() for _ in ms],all_states_idx=0,wait_for_start=True,require_dmc_silent=True,max_nodes=63000,prg_len=32768);out=without_last(open(SHARED,'rb').read())
    first=split(out)[0][8]
    for k in range(1,len(ms)-1): out=added_(out,one,k)
    open(path,'wb').write(out);return first,split(out)[0][8]
if __name__=='__main__':
    X=D+'/fx/';os.makedirs(X,exist_ok=True);R=rows(sys.argv[1]);b,n=book(R);open(X+'H.rltj','wb').write(b);B=opened(X+'H.rltj');print('H: %d rows, %d sets, %d bytes; read again: %d contracts, %d bonds, d %d'%(len(R),n,len(b),len(B.pacts),len(B.bonds),B.d))
    a,z=table(X+'seg.rlft',R,H);table(X+'seg-more.rlft',R,H+1);print('members',z,'; entrances',a,'to',z-1)
    C=json.load(open(H0+'/CHAIN-wide.json'));C.update(out=X[:-1],h=H,segment=X+'seg.rlft',more=X+'seg-more.rlft',enter=list(range(a,z)),mb=2600,sec=1500);C['books']=[{'name':'H','path':X+'H.rltj'}]+[dict(name=q,path='%s/%s-frames.rltj'%(D,q),**({'first':True} if q=='A' else {})) for q in 'APTUWQLF']      # first: the row that A keeps for its own member (not pending) counts as a row of the gate
    json.dump(C,open(H0+'/CHAIN-fx.json','w'),indent=1)
