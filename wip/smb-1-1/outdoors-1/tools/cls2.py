"""cls2.py NAME PC(hex) [CELL(hex)]: the classes of NAME.cfg that hold at address PC (by range, or as main class unless skipk), with their conditions"""
import sys
N,PC=sys.argv[1],int(sys.argv[2],16);CELL=int(sys.argv[3],16) if len(sys.argv)>3 else None
def sh(h):
    m=int(h,16);v=[i for i in range(256) if m>>i&1];o=[];i=0
    if len(v)==256: return 'all'
    while i<len(v):
        j=i
        while j+1<len(v) and v[j+1]==v[j]+1: j+=1
        o.append('%02X'%v[i] if i==j else '%02X-%02X'%(v[i],v[j]));i=j+1
    return ','.join(o[:12])+('..' if len(o)>12 else '')
k=-1;C=[];only={};main=set();var={};skip={}
for l in open(N+'.cfg'):
    w=l.split()
    if not w: continue
    if w[0]=='class':
        k+=1;n=int(w[3]);r=[int(x) for x in w[4+n:]];C.append((int(w[1]),int(w[2]),w[4:4+n],list(zip(r[::2],r[1::2]))))
    elif w[0]=='only': only.setdefault(int(w[1]),[]).append((int(w[2]),w[3]))
    elif w[0]=='mainclass': main|={int(x) for x in w[1:]}
    elif w[0]=='variant': var.setdefault(int(w[1]),set()).update(int(x) for x in w[2:])
    elif w[0]=='skipk': skip.setdefault(int(w[1]),set()).update(int(x) for x in w[2:])
for i,(c,e,s,r) in enumerate(C):
    if CELL is not None and c!=CELL: continue
    here=any(a<=PC<=b for a,b in r)
    if here or i in main or i in var.get(PC,()):
        print(i,'cell %03X'%c,'exact' if e else ' | '.join(sh(x) for x in s),'range' if here else '','main' if i in main else '','variant' if i in var.get(PC,()) else '','SKIPPED' if i in skip.get(PC,()) else '',' '.join('only %03X{%s}'%(a,sh(b)) for a,b in only.get(i,[])))
