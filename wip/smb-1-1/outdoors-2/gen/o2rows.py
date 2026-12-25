"""o2rows.py: start rows and open cells of piece O2 for coarse.py (option o2=1). apply(out, CARRY) -> new lines.
Rows: 0 = the old row, a dummy (the writer drops it as soon as start rows come from a gate file: BWFROM, BWSTARTROWS=1); 1 = restart on page 5, after the first step (start-page5.txt; with `beginpe 2` a row stands for both states of the interrupt); 2 = page 10 at control (start-page10.txt, 0301-030F open)."""
import sys,os
sys.dont_write_bytecode=True;F=(1<<256)-1;H='%064x';R=lambda a,b:sum(1<<i for i in range(a,b+1))
WIDE={c:F for c in (0x74C,0x74D,0x75D,0x764,0x777,0x779,*range(0x7A3,0x7A7),*range(0x7D7,0x7DD))};WIDE.update({c:R(0,15) for c in range(0x7DD,0x7F5)});WIDE.update({0x779:sum(1<<v for v in range(0,256,2)),0x759:3})      # nobody in 1-1 needs to know them; 0779 even (8099-80A2 clears its last bit in every interrupt), 0759 = 01 only with 000E = 0B (B7A0), 075B = 00 since the first step after any loading (9148-914A)
FIVE={c:1 for c in (0x751,0x752,0x757,0x75B,0x7A2,0x7FC,0x7FD)};FIVE[0x750]=1<<0xC2      # 0750 = C2 and 0751 = 00 from the first turn of the enemy list on (C242, C24A)
TC=[0x506+16*i for i in range(10)]+[0x64A]      # the pole's and the pipe's cells: 00 at every start
def tables(out):      # open cells, the five cells that stay 00, and who follows them; for O1 and O2 alike, so that their rows have the same table
    out=[l for l in out if not(l.startswith('top ') and int(l.split()[1]) in WIDE|FIVE)] if sys.version_info>=(3,9) else [l for l in out if not(l.startswith('top ') and (int(l.split()[1]) in WIDE or int(l.split()[1]) in FIVE))]
    for c,z in sorted({**WIDE,**FIVE}.items()):
        if z!=F: out.append('top %d '%c+H%z)
    out.append('track '+' '.join(map(str,(*sorted(FIVE),0x715,0x7F8,0x7F9,0x7FA))));return out
def rows(out,CARRY):
    T=[F]*2048
    for l in out:
        if l.startswith('top '): w=l.split();T[int(w[1])]=int(w[2],16)
    out=[l for l in out if not(l.split(None,2)[0] in('alsofirst','alsopair') and l.split(None,2)[1]!='0')]
    CN={}
    for l in out:
        w=l.split()
        if w[0]=='canon': CN[int(w[1]),int(w[2])]={int(v):int(m,16) for v,m in zip(w[3::2],w[4::2])}      # the last form of a pair is its widest
    def add(n,f,what):
        f={c:f.get(c,T[c])&T[c] for c in range(2048) if not 0x100<=c<0x200};again=True
        while again:      # a value whose partner the common form of the pair rules out can't be (e.g. 0739 = 09 with 073B = 01: two page marks in a row)
            again=False
            for p,q in CARRY:
                R=CN.get((p,q))
                if not R: continue
                a=sum(1<<v for v in range(256) if f[p]>>v&1 and f[q]&R.get(v,0));b=f[q]&__import__('functools').reduce(lambda x,y:x|y,(R.get(v,0) for v in range(256) if a>>v&1),0)
                assert a and b,'%s: pair %03X,%03X has no value left'%(what,p,q)
                if (a,b)!=(f[p],f[q]): f[p]=a;f[q]=b;again=True
        for c,z in f.items():
            assert z,'%s: %03X has no value left'%(what,c)
            if z!=T[c]: out.append('alsofirst %d %d '%(n,c)+H%z)
        for p,q in CARRY: out.append('alsopair %d %d %d '%(n,p,q)+' '.join('%d %s'%(v,H%(f[q]&CN.get((p,q),{}).get(v,F if (p,q) not in CN else 0))) for v in range(256) if f[p]>>v&1))
        print('start row %d: %s, %d cells narrower than the table'%(n,what,sum(z!=T[c] for c,z in f.items())))
    v={int(l.split()[0],16):int(l.split()[1],16) for l in open('start-page5.txt')};bad=[c for c in v if v[c]&~T[c] and not 0x100<=c<0x200 and not 0x500<=c<0x6A0]
    assert not bad,'page 5 outside the table: '+' '.join('%03X{%s}'%(c,'%064x'%v[c]) for c in bad)
    v.update({c:T[c] for c in range(0x500,0x6A0)});v.update({c:1 for c in TC});v.update(FIVE);v[0x759]=1      # the map as wide as the table, so that the piece before fits
    def chain(f,page,what):      # loader cells the given list leaves open although the loader's own state there is one: asked of the piece before
        CL=[l.split() for l in open('chain3.txt') if l.strip()];HD=CL[0][2:];o=[]
        W=[dict(zip(HD,w[2:])) for w in CL[1:] if w[1]=='3'];W=[d for d in W if (int(d['725'],16),int(d['726'],16),int(d['71F'],16))==(page,8,0)];assert len(set(tuple(d.items()) for d in W))==1,len(W)
        for k,x in W[0].items():
            q=int(k,16);x=1<<int(x,16);s=f.get(q,T[q])&T[q]
            if q!=0x75D and s!=x and s&x: f[q]=x;o.append(k)
        print('   asked of the piece before (%s), exact as in the loader:'%what,' '.join(o) or 'nothing')
    chain(v,6,'page 5');add(1,v,'page 5 after the first step')
    Z={int(l.split()[0],16):int(l.split()[1],16) for l in open('start-page10.txt')};Z.update({c:F for c in range(0x301,0x310)});Z.update({0xE:1<<8,0x9F:1,0x747:1});Z.pop(0x779,0)      # 000E = 0B (clock at 000) is an end already
    Z.update({c:T[c] for c in range(0x500,0x6A0)});Z.update({c:1 for c in TC});Z.update(FIVE);Z[0x759]=1
    chain(Z,0xB,'page 10');add(2,Z,'page 10 at control');return out

def wide(out,CARRY,N=1):      # small test books (option lpage=PAGE): one more start row, Mario playing anywhere on page 01, the rest as in row 0
    B2=sum(1<<v for v in range(0x55));T0=next(int(l.split()[3],16) for l in out if l.startswith('alsofirst 0 832 '));out=[l for l in out if not l.startswith(('alsofirst 0 832 ','alsofirst 0 1907 ','alsofirst 0 1881 '))]+['alsofirst 0 1881 '+H%1,'alsofirst 0 832 '+H%(T0&B2),'alsofirst 0 1907 '+H%1]      # nothing of the second buffer is waiting at the start: 0773 = 00, 0340 = 00 or a byte of a long first buffer (at most 54). With 56-85 as well the first column of the test page went over the table (p66)
    T=[F]*2048;f={};P={}
    for l in out:
        w=l.split(None,3)
        if w[0]=='top': T[int(w[1])]=int(w[2],16)
        elif w[0]=='alsofirst' and w[1]=='0': f[int(w[2])]=int(w[3],16)
        elif w[0]=='alsopair' and w[1]=='0': v=l.split();P[int(v[2]),int(v[3])]=l.split(None,4)[4]
    M={0xE:1<<8,0x1D:7,0x9F:R(0,3)|R(0xFB,0xFF),0xB5:2,0xCE:R(0,0xCD),0x433:F,0x791:T[0x791],0x709:T[0x709]&~1,0x70A:T[0x70A]&~1,0x747:1,0x70B:1,0x70D:1,0x79E:T[0x79E],0x759:1}
    f.update(M)
    for c,z in sorted(f.items()): out.append('alsofirst %d %d '%(N,c)+H%z)
    for p,q in CARRY:
        if p in M: s=' '.join('%d %s'%(v,H%f.get(q,T[q])) for v in range(256) if M[p]>>v&1)
        else: s=P[p,q].strip()
        out.append('alsopair %d %d %d %s'%(N,p,q,s))
    return out
