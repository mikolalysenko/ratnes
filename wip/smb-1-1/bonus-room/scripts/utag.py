"""utag.py DUMP.gz SUM PC..: largest limit of a sum by kind of run at each address"""
import sys,gzip,re,collections
f,s=sys.argv[1:3];pcs=sys.argv[3:];M=collections.defaultdict(lambda:-999)
for l in gzip.open(f,'rt'):
    if not l.startswith('node'): continue
    w=l.split(' ',3)
    if w[2] not in pcs: continue
    t=re.search(r' t(\d+)\b',l);t=int(t[1])>>3 if t else -1;v=re.search(r' %s<=(-?\d+)'%s,l);v=int(v[1]) if v else 99999
    M[w[2],t]=max(M[w[2],t],v)
for p in pcs: print(p,' '.join('%s/%s:%s'%(format(t&31,'05b')[::-1],'P' if t>>5 else '-',v if v<9999 else 'lost') for (q,t),v in sorted(M.items()) if q==p))
