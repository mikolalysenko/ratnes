"""hand.py SEGMENT.rlft SEGMENT.json OUT.rltj: the hand-over book H. An exit into a member counts only known bits, and the pieces' exits know sets. H stands in between: a gate row takes the exit by its sets, and its one contract
leaves with known bits. Nothing runs in it but the waiting jump at 8057: not pending -> the frame ends (exit at 8057, interrupt pending, one step paid) ; pending -> the interrupt starts (exit at 8082, three bytes pushed).
Rows: way back after a lost life (8) and after a game over (8), loading chains s3 and u3; each not pending and pending, so 36 rows. Table: everything open. d = 24, format 3. Private, never publish; proves nothing."""
import sys,json,struct
from fit import *
D=24;P32=lambda *a:struct.pack('<%dI'%len(a),*a);P16=lambda *a:struct.pack('<%dH'%len(a),*a)
def state(pc,sp,flags,tick=0): return bytes([0,0,0,0,0,0,sp,255,4,4])+P16(pc)+bytes([1,*flags])+bytes([0,0,0,0,0])+P32(tick)      # A X Y open, S, P bit 2, pc known, five flags, two shift registers open, DMC silent, tick limit
def row(head,ram,old,g):
    ch=[(c,)+ram.get(c,(0,0)) for c in sorted(set(ram)|set(old)) if ram.get(c,(0,0))!=old.get(c,(0,0))];return head+P16(len(ch))+b''.join(struct.pack('<HBB',*z) for z in ch)+P32(g)+P16(0)+P16(0)+P16(0)
def made(S,T,names):
    """[(name, member at 8057, member at 8082)]"""
    out=[]
    for n,m in names: t=T[m];assert S.rows[m]['st'].pc==0x8057 and len(t)==1 and S.rows[t[0]]['st'].pc==0x8082,(n,m,t);out.append((n,m,t[0]))
    return out
def book(S,L):
    pacts=[];rows=[];bonds=[];lists=[];old={}
    for n,m,q in L:
        a,b=S.rows[m]['st'],S.rows[q]['st'];assert a.flags==(1,2,2,0,2) and b.flags==(1,2,0,0,2) and b.regs[3]==(252,255),(n,a.flags,b.flags);assert a.tick==0 and b.tick in(0,20000),(n,a.tick,b.tick)      # an interrupt with a silent DMC gives 20000 [READ abs_step.rt, next_min_until_tick]
        for pend in (0,1):
            e=state(0x8057,255,(1,2,pend,0,2));k=len(rows)
            if pend: x=row(state(0x8082,252,(1,2,0,0,2),b.tick),b.ram,a.ram,0);marks=[0x1FD,0x1FE,0x1FF];to=q;extra={c for c in b.ram if a.ram.get(c)!=b.ram[c]};assert extra<={0x1FD,0x1FE,0x1FF},(n,['%X'%c for c in extra])
            else: x=row(state(0x8057,255,(1,2,1,0,2)),a.ram,a.ram,D);marks=[];to=m
            pacts.append(row(e,a.ram,old,0)+P16(len(marks),*marks)+P16(0)+P16(1)+x);old=a.ram;lists.append(P32(1)+row(e,a.ram,a.ram,0)+P32(0)+bytes([0]));rows.append((n+('p' if pend else ''),to));bonds.append(P32((1<<31)+k,k)+P16(1)+P32(to))
    head=b'RLTJ'+P32(3)+P16(0)+P32(D)+P32(1)+b'\xff'*32+P32(0)+P32(*[0]*2048)+P16(0)+P32(0)+P32(0)+P16(1)+b'\xff'*256
    return head+P32(len(pacts))+b''.join(pacts)+P32(len(bonds))+b''.join(bonds)+b''.join(lists),rows
ENT=[(0,0,0),(5,0,0),(0,5,0),(5,5,0),(0,0,10),(5,0,10),(0,5,10),(5,5,10)]      # 075B 0762 0751 of the entrances 19-26 and 27-34 of the way back
if __name__=='__main__':
    seg,js,out=sys.argv[1:4];S=Seg(seg);T=CH.targets(seg);N=json.load(open(js))['names'];names=[('life %02X %02X %02X'%k,N['way:%d'%(19+i)]) for i,k in enumerate(ENT)]+[('over %02X %02X %02X'%k,N['way:%d'%(27+i)]) for i,k in enumerate(ENT)]+[(n,N[n+':1']) for n in('s3','u3') if n+':1' in N]
    for i,(n,m) in enumerate(names[:16]): r=S.rows[m]['st'].ram;assert tuple(r[c][0] for c in (0x75B,0x762,0x751))==ENT[i%8] and r[0x770][0]==(1 if i<8 else 3),(n,m)
    b,rows=book(S,made(S,T,names));open(out,'wb').write(b);B=opened(out);print('%s: %d rows, %d bytes; read again: %d contracts, %d bonds, d %d'%(out.split('/')[-1],len(rows),len(b),len(B.pacts),len(B.bonds),B.d));json.dump(rows,open(out[:-5]+'.json','w'))
