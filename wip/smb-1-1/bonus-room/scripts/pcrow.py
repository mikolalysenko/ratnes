"""pcrow.py DUMP.gz PC CELL.. : the distinct (routine, tag, sets of the cells, limits S and X) at an address; env TAG=number LIM=names pattern"""
import sys,gzip,re,os,collections
pc=sys.argv[2];q=sys.argv[3:];cur=None;n=collections.Counter();T=os.environ.get('TAG');P=os.environ.get('LIM','^$')
for l in gzip.open(sys.argv[1],'rt'):
    if l.startswith('CONTRACT'): cur=l.split()[2]
    elif l.startswith('node') and l.split(' ',3)[2]==pc:
        t=re.search(r' t(\d+)\b',l);t=t[1] if t else '-'
        if T and t!=T: continue
        g=lambda c:(re.search(r'[ |]%s:(\S+)'%c,l) or [0,'-'])[1]
        n[(cur,'t'+t,' '.join('%s:%s'%(c,g(c)[:46]) for c in q),' '.join(x+'='+v for x,v in re.findall(r' ([A-Z]+[0-9A-F]*)<=(-?\d+)',l) if re.search(P,x)))]+=1
for k,v in sorted(n.items())[:int(os.environ.get('N','12'))]: print(v,*k)
