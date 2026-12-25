"""vers.py NAME PC [PC..]: which main classes and variants of NAME.cfg keep the versions of a routine apart (needs a run with STAT=1)"""
import sys,collections
N=sys.argv[1];W='$WORK/gen/scouts/sub4k/wf/one-one-failures/proof/first/w/'
def sh(m):
    v=[i for i in range(256) if m>>i&1];o=[];i=0
    if len(v)==256: return 'all'
    while i<len(v):
        j=i
        while j+1<len(v) and v[j+1]==v[j]+1: j+=1
        o.append('%02X'%v[i] if i==j else '%02X-%02X'%(v[i],v[j]));i=j+1
    return ','.join(o[:7])+('..' if len(o)>7 else '')
C=[];main=[];var={}
for l in open(W+N+'.cfg'):
    w=l.split()
    if not w: continue
    if w[0]=='class': n=int(w[3]);C.append((int(w[1]),int(w[2]),[int(x,16) for x in w[4:4+n]]))
    elif w[0]=='mainclass': main+=[int(x) for x in w[1:] if int(x) not in main]
    elif w[0]=='variant': var.setdefault(int(w[1]),[]).extend(int(x) for x in w[2:] if int(x) not in var.get(int(w[1]),[]))
print('mains',len(main))
V=collections.defaultdict(list)
for l in open(W+N+'.err',errors='replace'):
    w=l.split()
    if len(w)>5 and w[0]=='C' and w[1].isdigit(): V[w[2]].append((int(w[4]),w[6:]))
for pc in sys.argv[2:]:
    L=V[pc];p=int(pc,16);vs=var.get(p,[]);print('==',pc,len(L),'versions',sum(n for n,_ in L),'rows; variants',vs)
    names=['v%d'%k for k in vs]
    n=max(len(x) for _,x in L)
    for i in range(n):
        q=collections.Counter();r=collections.Counter()
        for rows,x in L:
            if i<len(x): q[x[i]]+=1;r[x[i]]+=rows
        if len(q)<2: continue
        k=vs[i] if i<len(vs) else None
        mi=i-len(vs)
        # main positions: tokens beginning with m
        ms=[j for j,t in enumerate(max((x for _,x in L),key=len)) if t.startswith('m')]
        lab='?'
        if k is not None: lab='variant %d cell %03X %s'%(k,C[k][0],'exact' if C[k][1] else ' | '.join(sh(m) for m in C[k][2]))
        elif i in ms and ms.index(i)<len(main): k=main[ms.index(i)];lab='main %d cell %03X %s'%(k,C[k][0],'exact' if C[k][1] else ' | '.join(sh(m) for m in C[k][2]))
        print('  pos',i,lab,'::',' '.join('%s:%d/%d'%(a,q[a],r[a]) for a,_ in r.most_common(12)))
