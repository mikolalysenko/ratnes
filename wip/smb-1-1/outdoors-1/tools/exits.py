"""exits.py FILE-gate.rltj [CELLS] : the ways out of a book (file that the writer leaves), each with its price in steps and the main cells"""
import sys,collections
sys.dont_write_bytecode=True;sys.path.insert(0,'$WORK/gen/scouts/sub4k/wf/one-one-failures/proof/start')
import gaterows as G
def sh(z):
    v=[x for x in range(256) if z>>x&1]
    if len(v)==256: return '*'
    o=[];i=0
    while i<len(v):
        j=i
        while j+1<len(v) and v[j+1]==v[j]+1: j+=1
        o.append('%02X'%v[i] if j==i else '%02X-%02X'%(v[i],v[j]) if j>i+1 else '%02X,%02X'%(v[i],v[j]));i=j+1
    return ','.join(o)
if __name__=='__main__':
    R=G.read(sys.argv[1]);cells=[int(x,16) for x in (sys.argv[2] if len(sys.argv)>2 else 'E,725,726,71F,B5,772,398,739,300,6DE').split(',')]
    K=collections.defaultdict(list)
    for r in R: K[(r['pc'],r['pe'],r['g'])].append(r)
    print(len(R),'ways out')
    for k in sorted(K,key=lambda k:(k[2],k[0])):
        for r in K[k]: print('%04X pe%d g %d'%k,' '.join('%03X=%s'%(c,sh(r['f'][c]) if c in r['f'] else '?') for c in cells))
