"""maxlim.py DUMP.gz TAG SUMS PC..: largest limit of each sum at each address in rows of that tag (contracts carry it), apart by 0773 and by 0009 a multiple of 8 or not"""
import sys,gzip,re,collections
f,tag,sums=sys.argv[1:4];pcs=sys.argv[4:];sums=sums.split(',');M=collections.defaultdict(dict)
for l in gzip.open(f,'rt'):
    if not l.startswith('node'): continue
    w=l.split(' ',3)
    if w[2] not in pcs or not re.search(r' t%s\b'%tag,l): continue
    g=lambda c:(re.search(r'[ |]%s:(\S+)'%c,l) or [0,'-'])[1]
    m9=g('9');k=(w[2],g('773'),'mult8' if m9.startswith('00,08') else 'other' if m9.startswith('01-07') else 'any' if m9=='-' or m9=='00-FF' else m9[:12])
    for s in sums:
        v=re.search(r' %s<=(-?\d+)'%s,l);v=int(v[1]) if v else 99999
        M[k][s]=max(M[k].get(s,-9999),v)
for k in sorted(M,key=lambda k:(pcs.index(k[0]),k)): print(*k,' '.join('%s %d'%x for x in M[k].items()))
