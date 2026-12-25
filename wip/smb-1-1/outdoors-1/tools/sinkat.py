"""sinkat.py NAME PC..: the limits sink and b5 by address, height and speed in the printed rows (SAYPC) of a run"""
import re,sys,collections
W='$WORK/gen/scouts/sub4k/wf/one-one-failures/proof/first/w/'
C=collections.Counter()
for l in open(W+sys.argv[1]+'.out',errors='replace'):
    if not(l.startswith('contract ') and ' row ' in l[:30]): continue
    w=l.split()
    if w[4] not in sys.argv[2:]: continue
    f=dict(x.split(':',1) for x in l.split(' | ')[1].split() if ':' in x)
    a=re.search(r'sink<=(-?\d+)',l);b=re.search(r'b5<=(-?\d+)',l)
    C[w[4],f.get('E','-'),f.get('B5','-'),f.get('CE','-'),f.get('9F','-'),a and int(a[1]),b and int(b[1])]+=1
for k,v in sorted(C.items(),key=str): print('%5d '%v,k[0],'E:%s B5:%s CE:%s 9F:%s'%k[1:5],'sink<=%s b5<=%s'%k[5:])
