"""hits12.py OUT: lists the rows at BCED (a block is hit) that may touch ground row 12, from the writer's output made with SAYPC=BCED. "rest" = the list at 0300 may stand at 39 or 3E, where a hit would spoil 0340; "H0" = it can't"""
import re,sys
def has(s,v):
    if s is None or s=='*': return True
    for x in s.split(','):
        a,_,b=x.partition('-');b=b or a
        if int(a,16)<=v<=int(b,16): return True
    return False
K={}
for l in open(sys.argv[1],errors='replace'):
    m=re.match(r'contract (\d+) row (\d+) (\w+) (\w+)',l)
    if not m or m[3]!='BCED': continue
    c=dict(re.findall(r' ([0-9A-F]{1,3}):(\S+)',l))
    if not has(c.get('2'),0xC0): continue
    k=tuple(c.get(x,'*') for x in('E','747','1D','CE','9F','70B','2','773'));K.setdefault(k,[]).append((m[1],c.get('300','*')))
for k,v in sorted(K.items()): print(len(v),dict(zip(('E','747','1D','CE','9F','70B','2','773'),k)),'| rest' if any(has(x[1],0x39) for x in v) else '| H0', v[0][0], sorted(set(x[1][:60] for x in v))[:3])
