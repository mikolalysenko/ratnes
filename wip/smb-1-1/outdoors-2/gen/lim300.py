"""lim300.py: ONE limit (format 3) on the length of buffer 1 (0300) in play, 0772 = 03. It replaces the two sums of limits300.py.
   g(0300) + a(012C) + a(012D) + a(0131) + c(0009) + k(0787) + b(0784) + h(0747) <= K
The tables depend on the phase rho = RHO[071F] (steps after this one until the NMI empties 0300) and on the place in the step.
At the end of a step the limit is only carried if 0773 = 06; otherwise the next NMI empties 0300 and the sum starts again (directly, from 0300 = 00)."""
import os
# AWARDS=5: the stage behind camera 511. The pair at x = 864 (camera 561) can stand in slots 2 and 3, so 012E and 012F count too. Not 0130: entry k of the enemy list goes into slot k-1 at most, and the fifth entry is due at camera 977.
# K = 141, and the longest buffer ends at 0397 (0398 is the vine's flag). There is no term of 0739 that would give back the 113 before the pair: at every new start of the sum the rows would have to know 012E = 012F = 00 for it
SLOTS5=True      # book-safety11: all six places can pay
CELLS=(0x300,0x12C,0x12D,0x131,0x009,0x787,0x784,0x747)+(0x12E,0x12F,0x130)
RHO={3:3, 2:2,7:2, 6:1,1:1, 5:0,4:0,0:0,8:0}
W=int(os.environ.get('HITW','24'));CL=int(os.environ.get('CLK','6'));K=10+7+7+CL+W+84      # put-back 10, colours 7 and 7, clock 6, a hit 24 (10 and 14), six scores of 14: 138
M=CL-6
BIG=10000
G=[10]+list(range(1,256))                                  # a put-back (10) needs an empty list
POS=('E','N1','N2','N3','P0','P1','P2','P3','P4')+('S3','S4','S5')      # S3: slot 3's turn (P2 is slot 2's then), S4: the turn of slots 4 and 5
WHERE={
 'E' :'end of the step (92BF, 0773 = 06) .. waiting loop .. NMI up to 80FB; also the start after 80D5 has set 0300 to 00',
 'N1':'after 80F9/80FB (0747 done)', 'N2':'timer loop 810E-8117 after X = 07', 'N3':'timer loop after X = 04, up to 8119',
 'P0':'after 8119 (0009 done) .. AEEA, B04A, DC64, B624, C047 and 84C3 with X = 00',
 'P1':'AF0B .. C047 and 84C3 with X = 01', 'P2':'the same with X = 02..05', 'P3':'after the loop (AF10) .. BED4, BB96, B74F, 89E1',
 'P4':'after 89E1 (AF3B) .. 92BF; the same tables as E of the next phase'}
def tab(rho,pos):
    e=pos=='E'; r=rho
    seen={'E':-1,'N1':-1,'N2':-1,'N3':-1,'P0':0,'P1':1,'P2':2,'P3':3,'P4':3}.get(pos)
    if SLOTS5: seen={'P0':0,'P1':1,'P2':2,'S3':3,'S4':4,'S5':5,'P3':6,'P4':6}.get(pos,-1)      # how many slots have had their turn
    last=5
    aw=lambda i:[14 if 0x2B<=t<=0x2B+r-(1 if seen>i else 0) else 0 for t in range(256)]
    lo,hi=((1,r+1) if pos[0] in 'EN' else (1,r) if pos=='P4' else (0,r))
    t7=r+1 if e or pos in('N1',) else r; t4=r+1 if pos in('E','N1','N2') else r; hh=0xFC+r+(1 if e else 0)
    return [G,aw(0),aw(1),aw(last),[7 if lo<=(-v)%8<=hi else 0 for v in range(256)],[6+M if v<=t7 else 0 for v in range(256)],
            [W if v<=t4 else 0 for v in range(256)],[7 if v<hh else 0 for v in range(256)]]+[aw(2),aw(3),aw(4)]
LMAX=max(L for L in range(256) if G[L]<=K); LSET=[L for L in range(256) if G[L]<=K]
def lines():
    """config lines: one table block per phase and place; equal blocks appear once"""
    ids={};out=[]
    for r in range(4):
        for p in POS:
            if p=='P4' and r==0 and False: continue
            t=tuple(map(tuple,tab(r,p)))
            if t not in ids:
                ids[t]=len(ids)
                for c,y in zip(CELLS,t): out.append('sum300 %d %d '%(ids[t],c)+' '.join(map(str,y)))
            out.append('sum300at %d %s %d'%(r,p,ids[t]))
    return ['sum300k %d'%K,'sum300phase %d '%0x71F+' '.join('%d:%d'%x for x in sorted(RHO.items()))]+out
if __name__=='__main__':
    l=lines(); open('sum300.cfg','w').write('\n'.join(l)+'\n')
    print('K',K,'| different sums',len({x.split()[1] for x in l if x.startswith('sum300 ')}),'| largest 0300',LMAX,'= %02X'%LMAX,'| largest address of a store 0301+0300+13 = %04X'%(0x301+LMAX+13))
