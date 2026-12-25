"""plan3.py: what number chain 3 (the clock counted, to the first step of control in 1-2) gives with the pieces as planned, and which exit limits it. Model of the promises like plan.py, no books: CALCULATED, proves nothing.
Units: 24 = one step. Price of a state = 23 a step of the loader (Q) + 24 a unit of the clock that is gone (K, from 400 at the start). Each exit: U(from) - price <= 24 x steps behind it + promise(to).
The clock at a death: known (K >= 0) or only the table's 499 (K = -99)."""
import sys
POLE,PIPE,BORDER,UP=794,230,66*4,736;Q0,Q5=96,416;BACK=151
def solve(D=86,TAIL=4+528,CLOCK=400,sink=48,load=42,walk=57,side=162,u3=24,up=97,lost=0,dead=0,Q2=BORDER,split=False,t1=0,upper='gate'):
    """lost: units lost on the pipe's way, where the clock stands still while 0787 runs out; dead: units of the clock that a death may seem to have back (24 x 99 without a link between the digits);
    Q2: least Q that O2 knows at a death with 071A >= 5; split: O1's deaths leave apart by 0762, t1: term on 0762 = 05 in O1; upper: 'gate' = the clock goes through the pipe's pieces, 'member' = it starts anew behind them"""
    U=dict(O1=10**7,O2=10**7,D=10**7,A=10**7);w={}
    route=24*(sink+load+walk+side+u3+up)-lost
    s=lambda a,b:(U['O1']-t1*(b==5)-23*Q0) if a==0 else U['O2']-23*Q5
    for _ in range(100000):
        L=[('O2',23*POLE,24*(TAIL+CLOCK),'pole, clock and I'),('O1',23*BORDER,U['O2']-23*BORDER,'column 66')]
        for z in (0,5):
            p=t1*(z==5);L.append(('O1',23*PIPE+p,route+U['O2']-23*UP,'pipe'))
            to='A' if split and z==0 else 'D';L.append(('O1',23*Q0+p-dead,U[to],'death at the start, 0762=%d'%z))
            for own in (0,5):
                L.append(('O2',23*(Q2 if own else BORDER)-dead,U['D'],'death, 071A%s5, 0762=%d'%('>=' if own else '<',z)))
                L+=[('D',0,24*(D+BACK)+v,'own page %d, %s'%(own,t)) for v,t in ((s(own,z),'one player, 0762=%d'%z),(s(z,own),'two players, 0762=%d'%z))]
        if split: L+=[('A',0,24*(D+BACK)+s(0,0),'own page 0')]
        ch=False
        for a,q,v,t in L:
            if v+q<U[a]: U[a]=v+q;w[a]=t;ch=True
        if not ch: break
        if U['O1']<-100000: return None,w
    return 152+(U['O1']-23*Q0)/24,w
if __name__=='__main__':
    for n,k in (('all as hoped: nothing lost, digits linked at a death',{}),
        ('  the pieces with a price of their own at 23 a step (sinking, side pipe, way up): 307 units',dict(lost=48+162+97)),
        ('  only one step lost for each stretch in which the clock stands still (2 stretches)',dict(lost=48)),
        ('  walk in the room counted with 50 steps, not 57',dict(walk=50,lost=48)),
        ('a death may seem to have 99 units of the clock back',dict(lost=48,dead=24*99)),
        ('  the same, O2 knows 071A with 0725',dict(lost=48,dead=24*99,Q2=Q5)),
        ('  the same, and O1 deaths apart by 0762 with a term of 168',dict(lost=48,dead=24*99,Q2=Q5,split=True,t1=24*168)),
        ('  digits linked, O2 knows 071A with 0725',dict(lost=48,Q2=Q5)),
        ('  digits linked, O1 deaths apart, term 168',dict(lost=48,split=True,t1=24*168))):
        r=solve(**k);print('%-95s'%n,'falls' if r[0] is None else '%.1f'%r[0],'| limited by',{a:b for a,b in r[1].items() if a!='A' or k.get('split')})
