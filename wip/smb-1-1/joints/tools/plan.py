"""plan.py: what number chain 1 (to the touch of the pole) gives with the pieces as planned, and which exit limits it. A model of the promises, no books: CALCULATED, proves nothing.
Q = steps of the loader (0725 0726 071F). A lost life sets the own halfway page by 071A (below 5: 0, else 5), then a game for two swaps 075B and 0762, a game for one doesn't. s(a,b): start of play with 075B = a, 0762 = b.
U(row) - price = promise of a state, in steps. Each exit: U(from) - price <= gain + promise(to)."""
POLE,PIPE,BORDER,UP=794,230,66*4,736;Q0,Q5=96,416;BACK=151;ROUTE=440      # ROUTE: pipe touched -> s3, room, u3, way up -> O2 at UP
def solve(D,t1=0,split=False,rows='joined',tz=0,tw=0,Q2=BORDER):
    """D: steps the dying book counts beyond what it loses at its start; t1: price of 0762 = 05 in S0 and O1; split: O1's deaths leave apart by 0762;
    rows of D: 'joined' (071A and 0762 open), 'A' = joined and a second one with 071A < 5 and 0762 = 00; tz, tw: price terms in D for 0762 = 05 and for 071A >= 5; Q2: the least Q that O2 knows at a death with 071A >= 5"""
    U=dict(O1=10**6,O2=10**6,D=10**6);w={}
    if rows=='A': U['A']=10**6
    s=lambda a,b:(U['O1']-t1*(b==5)-Q0) if a==0 else U['O2']-Q5
    nxt=lambda own,z:[(s(own,z),'one player, 0762=%d'%z),(s(z,own),'two players, 0762=%d'%z)]
    for _ in range(20000):
        L=[('O2',POLE,0,'pole'),('O1',BORDER,U['O2']-BORDER,'column 66')]
        for z in (0,5):
            p=t1*(z==5);L.append(('O1',PIPE+p,ROUTE+U['O2']-UP,'pipe'))
            to=('A' if rows=='A' and split and z==0 else 'D');L.append(('O1',Q0+p,U[to]-tz*(z==5),'death at the start, 0762=%d'%z)) if split or rows!='A' or z==5 else L.append(('O1',Q0,U['D'],'death at the start, not apart'))
            for own in (0,5):
                L.append(('O2',Q2 if own else BORDER,U['D']-tz*(z==5)-tw*(own==5),'death, 071A%s5, 0762=%d'%('>=' if own else '<',z)))
                L+=[('D',tz*(z==5)+tw*(own==5),D+BACK+v,'own page %d, %s'%(own,t)) for v,t in nxt(own,z)]
        if rows=='A': L+=[('A',0,D+BACK+s(0,0),'own page 0')]
        ch=False
        for a,q,v,t in L:
            if v+q<U[a]: U[a]=v+q;w[a]=t;ch=True
        if not ch: break
        if min(U.values())<-3000: return None,w
    return 152+U['O1']-Q0,w
if __name__=='__main__':
    P=[('as the books are now',{}),('O1 with a term on 0762',dict(t1=168)),('the same term in D too',dict(t1=168,tz=168)),('terms on 0762 and 071A in D',dict(t1=127,tz=127,tw=127)),('the same, O2 knows 071A with 0725',dict(t1=127,tz=127,tw=127,Q2=Q5)),
       ('second row A in D, O1 deaths apart, no term',dict(split=True,rows='A')),('second row A, O1 deaths apart, term 168 in O1',dict(split=True,rows='A',t1=168)),('... and O2 knows 071A with 0725',dict(split=True,rows='A',t1=168,Q2=Q5))]
    for n,k in P: print('%-48s'%n+' | '.join('D %2d: %s'%(D,r[0] if r[0] else 'falls') for D in (-21,0,1,42,86,129)      # 86: the least that die counts from page 01 (86.7) and fall from page 03 (86.5), always rounded down; 129: fall from page 02
                                                                                    for r in [solve(D,**k)])+' | limited by '+str(solve(1,**k)[1]))
