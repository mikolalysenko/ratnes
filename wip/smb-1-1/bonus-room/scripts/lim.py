"""lim.py DUMP.gz PC [CELL[=VAL] ..]: the rows at PC: contract, tag, limits of the sums (S4..), sets of the cells; with =VAL only rows whose set prints as VAL"""
import sys,gzip,re
pc=sys.argv[2];q=[a.split('=') for a in sys.argv[3:]];cur=None;out={}
for l in gzip.open(sys.argv[1],'rt'):
    if l.startswith('CONTRACT'): cur=l.split()[1:3]
    elif l.startswith('node') and l.split(' ',3)[2]==pc:
        g=lambda c:(re.search(r'[ |]%s:(\S+)'%c,l) or [0,'-'])[1]
        if any(len(x)>1 and g(x[0])!=x[1] for x in q): continue
        t=re.search(r' t(\d+)\b',l);t=int(t[1])>>3 if t else -1
        lims=dict(re.findall(r'(\b[A-Z]+[0-9A-F])<=(-?\d+)',l))
        k=(cur[1],format(t,'05b')[::-1] if t>=0 else '-',' '.join('%s:%s'%x for x in sorted(lims.items())),' '.join('%s:%s'%(x[0],g(x[0])[:40]) for x in q));out[k]=out.get(k,0)+1
for k in sorted(out): print(out[k],*k)
