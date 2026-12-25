"""forms.py NAME: per address the forms of the pair (006D,0086) in the printed rows, only where they change"""
import re,collections,sys
W='$WORK/gen/scouts/sub4k/wf/one-one-failures/proof/first/w/'
c=collections.defaultdict(collections.Counter)
for l in open(W+sys.argv[1]+'.out',errors='replace'):
    if l.startswith('contract ') and ' row ' in l[:30]:
        d=re.findall(r'\(6D,86\)\d+\{([^}]*)\}',l);c[l.split()[4]][d[0][:22] if d else 'none']+=1
last=None
for pc in sorted(c):
    k=tuple(sorted(c[pc]))
    if k!=last or len(sys.argv)>2: print(pc,dict(c[pc]))
    last=k
