#!/usr/bin/env python3
"""mkload.py s3|u3 PART OUT.cfg [noclock]: settings of one part of a loading behind a pipe as gate books for the writer bw96i (proof/intro). Parts: A = first step (0772 = 00, everything up to 074B cleared, READ 8FE4-9060), L = until 0772 = 03 (23 steps), F = the fall into the room until 000E = 08 or 0B (18 steps, s3 only).
Built from proof/intro/mk.py (its functions exact, start, ..), with the tables of prep.py's planted runs. The clock (07F8-07FA) goes along as a price that stays the same until the tick in F's last step; its hundreds 4 stand apart from 0-3 in every row of a step's own contract, so that every way out says which it is (class form, see clock/clockprice.py). Proves nothing. Private."""
import sys,os
name,part,outf=sys.argv[1:4];CLK='noclock' not in sys.argv
HERE_=os.path.dirname(os.path.abspath(__file__));I=HERE_+'/../../intro/';D_=os.environ.get('LOAD_D','$TMP/ace/load')+'/'+name
os.environ['INTRO_D']=D_;os.environ['LOAD_ORDER']={'s3':'ALF','u3':'AL'}[name]
def once(s,a,b): assert s.count(a)==1,(s.count(a),a);return s.replace(a,b)
src=open(I+'mk.py').read();src=once(src,"ORDER='APTUWQLF'","ORDER=os.environ['LOAD_ORDER']");src=once(src,"HERE=os.path.dirname(os.path.abspath(__file__))","HERE="+repr(D_))
M={'__name__':'mk','__file__':I+'mk.py'};exec(compile(src,'mk.py','exec'),M);S,R,hx,FULL=M['S'],M['R'],M['hx'],M['FULL']
CL=[0x7F8,0x7F9,0x7FA];kept=CL+[0x74F,0x751,0x762,0x779]
# bytes that the pieces behind ask for and that nobody writes on the way: held with the start row's set (digits at most 0F, five bytes 00); behind u3 also the sprites, which the last step has moved away
START={int(l.split()[0],16):[int(v,16) for v in l.split()[1:]] for l in open(D_+'/start.txt')}
HOLD=list(range(0x7DD,0x7F5))+[0x7A2,0x7AE,0x7AF,0x7FC,0x7FD];SPR=list(range(0x200,0x300)) if name=='u3' else []
M['OPEN'][:]=[c for c in M['OPEN'] if c not in kept+HOLD+SPR]+[0x77F];M['FORGET'][:]=[c for c in M['FORGET'] if c not in CL+HOLD+SPR]
digits={0x7F8:S((0,4)),0x7F9:S((0,9)),0x7FA:S((0,9))};four={0x7F8:S(4),0x7F9:S(0),0x7FA:S(0,1)};less={0x7F8:S((0,3)),0x7F9:S((0,9)),0x7FA:S((0,9))};two=[S(4),S((0,3),(5,255))]
def inputs(p,old=M['inputs']):
    I_,V=old(p)
    for l in open(D_+'/inputs0.txt'):
        w=l.split()
        if w[0]=='V' and w[1]==p: V=M['cells'](w[2]) if len(w)>2 else []
    return I_,V
M['inputs']=inputs
def cfg(p):
    c=M['Cfg'](p);c.add(*M['GOALS']);c.top.__setitem__(0x787,c.top[0x787]|S((0,0x18)))
    for x,m in digits.items(): c.top[x]=m
    for x in HOLD: c.top[x]=S(*START[x])
    for x in SPR: c.top[x]=FULL
    c.open(0x74C,0x74D)      # from before play: nobody writes them, any value
    c.top[0x779]=S(*range(0,256,2))      # copy of 2001: any even value (bit 0 = grey picture, which the room's table does not take)
    if CLK: c.price(0x7F8,lambda v:2400*(9-v if v<5 else 9));c.price(0x7F9,lambda v:240*(9-v if v<10 else 9));c.price(0x7FA,lambda v:24*(9-v if v<10 else 9))
    return c
def clock(c,tick):
    k0=c.cls(0x7F8,0,two,main=True);c.add('track '+' '.join(map(str,CL+[0x787])))
    if tick:
        way=(33298,44764,44778,46927);c.add(*['variant %d %d'%(p,k0) for p in way]);c.add('mainpc '+' '.join(map(str,way)));c.cls(0x7F8,0,two,(33298,33314),(44764,44946),(46927,47011))
        nz=[S(0),S((1,255))];sets={0x7F8:[S(0),S(1,2,3,(5,255)),S(4)],0x7F9:nz,0x7FA:nz}
        for x in CL: c.cls(x,0,sets[x],(46953,46994))
        for x in CL: k=c.cls(x,0,sets[x],(36703,36731),(36743,36758));c.add('only %d 2050 %s'%(k,hx(S((0x1E,0x23)))),'variant 36703 %d'%k)
def ends(c,cell,vals): c.add('endgate 32855 1 %d %s'%(cell,hx(S(*vals))))
def A():
    c=cfg('A');exactlow=[int(l.split()[0],16) for l in open(D_+'/start.txt')]
    c.open(0x77F,0x774);c.open(*range(0x74C));c.open(*[x for x in R(0x780,0x7A1) if x not in exactlow]);c.wide(0x776,0x80)
    no=M['exact'](c,skip=(0x8EDD,0x8EED),more=R(0x780,0x7A3)+[0x776,0x774]);B=M['border'](0)
    # the list at 0301 may hold anything (the last step before the loading may have written one): it is only read, through a pointer that nobody knows
    c.cls(2048,0,[S((0,0x7F)),S((0x80,255))],(0x8EA3,0x8EA9),(0x8EED,0x8EF0))
    c.add('enter 36573 0 1 1912','vkey 36573 0 1','enter 36589 2048 2050','vkey 36589','loadany '+' '.join(map(str,(0x8E96,0x8E9C,0x8EB9,0x8EE2))),'wide 36578 0 1 2050','wide 36534 2049 2050','wide 36498 0 1 2050',*['rless %d 0 1 2048 2049 2050'%p for p in range(0x8E92,0x8EF4)])
    if CLK: clock(c,False)
    f=[(x,B[x]) for x in range(0x74C,0x7A2) if x not in c.free and c.top[x]!=FULL and B[x]!=c.top[x]]+[(0x722,S(0)),(0x773,S(0)),(0x776,S(0,0x80))];f=[z for z in f if z[0] not in CL+[0x779]]
    for k,sets in enumerate((less,four) if CLK else (digits,)): c.add(*['alsofirst %d %d %s'%(k,x,hx(m)) for x,m in f+sorted(sets.items())])
    c.add('beginpe 1','alsowait','rall '+' '.join('%d %d'%(p,p) for p in (0x90CC,)));c.l=['pleak 24' if l.startswith('pleak ') else l for l in c.l];ends(c,0x772,[1]);return c
def L():
    c=cfg('L');c.open(*M['LIST']);no=M['exact'](c);M['start'](c,1,no)
    if CLK: clock(c,False)
    ends(c,0x772,[3]);return c
def F():
    c=cfg('F');c.open(*M['LIST']);no=M['exact'](c);M['start'](c,2,no);c.cls(0x776,0,[S(*range(0,256,2)),S(*range(1,256,2))],(0x80F0,0x8171))
    if CLK: clock(c,True)
    ends(c,14,[8,0xB]);return c
{'A':A,'L':L,'F':F}[part]().write(outf)
