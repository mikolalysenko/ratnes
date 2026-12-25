# keys.py CHAIN..: which pairs make the loader's own cells exact? For every state of the chain: which values are left for each cell when only pairs (key, cell) are known
import sys,itertools
def load(f):
    L=open(f).read().split('\n');cells=[int(x,16) for x in L[0].split()[2:]];S=[]
    for l in L[1:]:
        w=l.split()
        if len(w)==len(cells)+2: S.append((int(w[0]),int(w[1]),dict(zip(cells,[int(x,16) for x in w[2:]]))))
    return cells,S
if __name__=='__main__':
    cells,S=load(sys.argv[1]);a=[i for i,s in enumerate(S) if s[1]==3];S=S[a[0]:]
    print(len(S),'states in play, steps',S[0][0],'to',S[-1][0],'| columns',16*S[0][2][0x725]+S[0][2][0x726],'to',16*S[-1][2][0x725]+S[-1][2][0x726])
    st=[s[2] for s in S];const=[c for c in cells if len({s[c] for s in st})==1];var=[c for c in cells if c not in const]
    print('constant:',' '.join('%03X=%02X'%(c,st[0][c]) for c in const));print('vary:',' '.join('%03X:%d'%(c,len({s[c] for s in st})) for c in var))
    print('different states',len({tuple(s[c] for c in var) for s in st}),'| different (725,726,71F)',len({(s[0x725],s[0x726],s[0x71F]) for s in st}))
    for keys in ((0x725,0x726,0x71F),(0x725,0x726,0x71F,0x72C),(0x72C,0x726,0x71F),(0x72C,0x6A0,0x71F),(0x725,0x6A0,0x71F,0x72C)):
        R={(k,c):{} for k in keys for c in var}
        for s in st:
            for k in keys:
                for c in var: R[k,c].setdefault(s[k],set()).add(s[c])
        amb={};worst=0
        for s in st:
            n=1
            for c in var:
                if c in keys: continue
                v=set.intersection(*[R[k,c][s[k]] for k in keys])
                if len(v)>1: amb[c]=amb.get(c,0)+1;n*=len(v)
            worst=max(worst,n)
        dk={}
        for s in st: dk.setdefault(tuple(s[k] for k in keys),set()).add(tuple(s[c] for c in var))
        print('keys',' '.join('%03X'%k for k in keys),'| key tells the state apart:',sum(len(x)==1 for x in dk.values()),'of',len(dk),'| cells left open:',' '.join('%03X:%d'%x for x in sorted(amb.items())),'| most states in one product',worst)
