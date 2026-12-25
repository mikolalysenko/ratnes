"""form.py NAME: forms of the pair (006D,0086) by address in the printed rows (SAYPC) of a run, and the camera limits at 8057"""
import re,collections,sys
W='$WORK/gen/scouts/sub4k/wf/one-one-failures/proof/first/w/'
c=collections.defaultdict(collections.Counter);b=collections.Counter()
for l in open(W+sys.argv[1]+'.out',errors='replace'):
    if l.startswith('contract ') and ' row ' in l[:30]:
        pc=l.split()[4];d={(a,b_):z for a,b_,z in re.findall(r'\(([0-9A-F]+),([0-9A-F]+)\)\d+\{([^}]*)\}',l)}
        f=dict(x.split(':',1) for x in l.split(' | ')[1].split() if ':' in x) if ' | ' in l else {}
        c[pc][d.get(('6D','86'),'none')[:44]]+=1
        if pc=='8057': b[(re.search(r'cam<=(-?\d+)',l) or [0,'-'])[1],(re.search(r'rest<=(-?\d+)',l) or [0,'-'])[1]]+=1
for pc in sorted(c): print(' ',pc,c[pc].most_common(6))
print('  limits cam, rest at 8057:',dict(b))
