"""stat.py NAME [N] : rows per routine (from NAME.err of a run with STAT=1) and per address inside the largest ones; with the option `hit` the rows at BCED by row and column"""
import re,collections,sys
W='$WORK/gen/scouts/sub4k/wf/one-one-failures/proof/first/w/'
def stat(name,n=16):
    pc={};rows=collections.Counter();at=collections.Counter()
    for l in open(W+name+'.err',errors='replace'):
        w=l.split()
        if len(w)>3 and w[0]=='C' and w[1].isdigit(): pc[int(w[1])]=w[2]
        elif len(w)==4 and w[0]=='R' and w[1].isdigit(): rows[int(w[1])]+=int(w[3]);at[(int(w[1]),w[2])]+=int(w[3])
    tot=sum(rows.values());R=collections.Counter();V=collections.Counter()
    for k,v in rows.items(): R[pc.get(k,'main')]+=v;V[pc.get(k,'main')]+=1
    print(name,tot,'rows');print('  '+'; '.join('%s %d (%d versions)'%(k,v,V[k]) for k,v in R.most_common(n)))
    return pc,rows,at
if __name__=='__main__':
    stat(sys.argv[1],int(sys.argv[2]) if len(sys.argv)>2 and sys.argv[2].isdigit() else 16)
    if 'hit' in sys.argv:
        c=collections.Counter();z=collections.defaultdict(set)
        for l in open(W+sys.argv[1]+'.out',errors='replace'):
            if l.startswith('contract ') and ' BCED ' in l[:40]:
                f=dict(x.split(':',1) for x in l.split(' | ')[1].split() if ':' in x);c[(f.get('2'),f.get('6'),f.get('3'))]+=1;z[f.get('300')].add(f.get('784'))
        for k,v in sorted(c.items(),key=str): print('  hit row %s column %s tile %s: %d'%(k+(v,)))
        for k,v in z.items(): print('  0300 there:',k[:200] if k else k,'0784',v)
