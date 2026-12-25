"""vers.py NAME.out NAME.cfg ROUTINE..: for the versions of a routine: which part of the version string takes how many values, with the class behind it"""
import sys,collections
out,cfg=sys.argv[1:3];cl=[];only=collections.defaultdict(list);var=collections.defaultdict(list);main=[]
def sh(h):
    m=int(h,16);v=[x for x in range(256) if m>>x&1]
    if len(v)>128: return 'not '+sh('%x'%(((1<<256)-1)&~m))
    r=[];
    for x in v:
        if r and r[-1][1]==x-1: r[-1][1]=x
        else: r.append([x,x])
    return ','.join('%02X'%a if a==b else '%02X-%02X'%(a,b) for a,b in r)
for l in open(cfg):
    w=l.split()
    if not w: continue
    if w[0]=='class': cl.append(w)
    elif w[0]=='only': only[int(w[1])].append((int(w[2]),sh(w[3])))
    elif w[0]=='mainclass': main+=[int(x) for x in w[1:]]
    elif w[0]=='variant': var[int(w[1])]+=[int(x) for x in w[2:]]
R={int(a,16) for a in sys.argv[3:]};V=collections.defaultdict(list)
for l in open(out,errors='replace'):
    w=l.split()
    if len(w)>5 and w[0]=='C' and w[1].isdigit() and int(w[2],16) in R: V[int(w[2],16)].append((int(w[4]),w[6:]))
for r,L in V.items():
    print('%04X: %d versions, %d rows'%(r,len(L),sum(n for n,_ in L)));n=max(len(v) for _,v in L)
    for i in range(n):
        c=collections.Counter(v[i] if i<len(v) else '' for _,v in L)
        if len(c)>1:
            k=var[r][i] if i<len(var[r]) else None
            z=L[0][1]
            if i<len(z) and z[i][:1]=='m': k=main[sum(1 for q in z[:i] if q[:1]=='m')]
            d='' if k is None else 'class %d: %03X %s'%(k,int(cl[k][1]),'exact' if cl[k][2]=='1' else ' | '.join(sh(x)[:30] for x in cl[k][4:4+int(cl[k][3])]))+' only '+' '.join('%03X in %s'%o for o in only[k])
            print('  %2d %-60s %s'%(i,' '.join('%s x%d'%x for x in c.most_common(7)),d[:170]))
