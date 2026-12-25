"""fit.py: what an exit row of one piece says less than the next piece wants. The rule is gates.py (exit -> row) and links.py (exit -> member, member -> row), my copies of the checker's rules. Proves nothing. Private, never publish.
    from fit import *;  X=exits(book('x7p'),lambda q:q(0xE)=='{03}');  report('O2 -> sinking',X,rows)"""
import sys,os,collections,re
sys.dont_write_bytecode=True;sys.path.insert(0,'$WORK/tools')
from links import *
from slimbook import opened
from gates import crosses,value_sets,difference,added,stray
import chain as CH
N='$BOOKS/';D=N+'intro-1224/books/'
PATH=dict(s0u0=N+'start-way5/solo/x/s0u0.rltj',s0u5=N+'start-way5/solo/x/s0u5.rltj',o1j=N+'scouts/counts/o1j.rltj',x7p='$BOOKS/../cam-one-one/x7p.rltj',r24=N+'room/one-one-room/x/r24.rltj',u09=N+'room/one-one-room/x/u09.rltj',f6=N+'pole-1224/f6.rltj',f6f=N+'check-exits-1224/chk-f6f.rltj',f6c=N+'check-exits-1224/chk-f6c.rltj',f6r=N+'check-exits-1224/chk-f6r.rltj',o19=N+'room/sink/tree/x/o19-frames.rltj',**{'I-'+p:D+p+'-frames.rltj' for p in 'APTUWQLF'})
SEG=dict(way7=N+'start-way5/solo/x/way7.rlft',s3=N+'room/one-one-room/x/s3.rlft',u3=N+'room/one-one-room/x/u3.rlft',ends3=N+'room/one-one-room/x/end-s3.rlft',endu3=N+'room/one-one-room/x/end-u3.rlft')
_b={};_s={}
def book(n):
    if n not in _b: _b[n]=opened(PATH.get(n,n));_b[n].name=n.split('/')[-1]
    return _b[n]
def seg(n):
    if n not in _s: _s[n]=Seg(SEG.get(n,n))
    return _s[n]
def root(B): return next(iter(B.bonds.values()))[0]
def start(B): return B.pacts[root(B)][0]
def exits(B,want=lambda q:True,con=None):
    """[(number, row, values of all bytes)] of the start contract's exits for which want(q) holds; q(cell) = its set as text"""
    out=[]
    for j,x in enumerate(B.exits(root(B) if con is None else con)):
        V=value_sets(B,x)
        if want(lambda c:text(V[c])): out.append((j,x,V))
    return out
class Tally:
    """what is missing, by byte: (kind, byte or pair) -> exits, union of the values that are too many, what is wanted"""
    def __init__(s): s.n=0;s.fit=0;s.d=collections.OrderedDict()
    def add(s,key,extra,wanted): z=s.d.setdefault(key,[0,0,wanted]);z[0]+=1;z[1]|=extra
def against_row(A,x,V,B,e,T=None,quick=False):
    """bytes, pairs, limits and hardware of exit x of book A against row e of book B, as [(key, extra values, wanted)]; quick: without pairs and limits"""
    out=[]
    if stray(A,x): return [(('stray','the exit leaves its own table'),0,'')]
    h=State({},e.st.regs,e.st.pc,e.st.flags,e.st.shifts,e.st.dmc,e.st.tick);out+=[(('state',t),0,'') for t in lacks(h,x.st)]
    own={}
    for c,p in e.ones: own[c]=own.get(c,FULL)&B.set(p)
    for c in range(2048):
        w=B.kind(c)&own.get(c,FULL)&e.st.can(c);z=V[c]&~w
        if z: out.append((('table' if V[c]&~B.kind(c) else 'row',c),z,text(w)))
    if quick: return out
    bad,_=crosses(A,x,B,e)
    for t in bad:
        if t.startswith(('table pair','row pair')): k=t.split(':')[0];out.append((('pair',k),0,t.split(': ',1)[1][:90]))
        elif t.startswith('sum'): out.append((('limit',re.sub(r': \d+ by .*?, the',': the',t)),0,t[:140]))
    return out
def against_member(x,V,st,quick=False):
    """the same against a member: it only knows bits, and only the known bits of the exit count (typed_pass::leaves)"""
    out=[]
    for t in lacks(st,x.st):
        m=re.match(r'([0-9A-F]{4})=([0-9A-F]{2})/([0-9A-F]{2})',t)
        if not m: out.append((('state',t),0,''));continue
        c,v,k=(int(z,16) for z in m.groups());z=V[c]&~cube(v,k);out.append((('known' if not z else 'byte',c),z or V[c],text(cube(v,k))))
    return out
def some(l,n=14):
    """at most n exits, spread evenly over the list: enough to see which bytes are missing"""
    return l if len(l)<=n else [l[i*len(l)//n] for i in range(n)]
def nearest(l,targets,how):
    """for every exit the target with the least missing; adds up"""
    T=Tally();used=collections.Counter();best=[]
    for j,x,V in l:
        k=min((len(how(x,V,t,True)),k) for k,t in enumerate(targets))[1] if len(targets)>1 else 0;m=how(x,V,targets[k]);z=(len(m),k,m);T.n+=1;T.fit+=not z[0];used[z[1]]+=1;best.append((j,z[1],z[0]))
        for key,extra,w in z[2]: T.add(key,extra,w)
    T.used=used;T.best=best;return T
def show(T,most=40):
    print('  %d of %d fit; targets used %s'%(T.fit,T.n,dict(T.used.most_common(6))));k=0
    for (kind,c),(n,extra,w) in sorted(T.d.items(),key=lambda t:-t[1][0]):
        k+=1
        if k>most: print('    .. %d more'%(len(T.d)-most));break
        print('    %4d x %-6s %s wants %s%s'%(n,kind,'%04X'%c if isinstance(c,int) else c,w,'' if not extra else ', exit also has '+text(extra)))
