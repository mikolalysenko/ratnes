"""exitrow.py FILE-gate.rltj CFG OUT.txt : the main way out (loader 04/02/07, not pipe, dying or falling) with every cell of page 0-7: set of the row, cut with the table (`top`) of the config; then the pairs"""
import sys
sys.dont_write_bytecode=True;sys.path.insert(0,'$WORK/gen/scouts/sub4k/wf/one-one-failures/proof/first/src')
import exits as X
FULL=(1<<256)-1;T={}
for l in open(sys.argv[2]):
    w=l.split()
    if w and w[0]=='top': T[int(w[1])]=int(w[2],16)
R=X.G.read(sys.argv[1]);o=[]
for r in R:
    f=r['f'];g=lambda c:f.get(c,FULL)&T.get(c,FULL)
    if X.sh(g(0x725))!='04' or X.sh(g(0x726))!='02' or X.sh(g(0x71F))!='07' or X.sh(g(0xE)) in ('03','0B') or X.sh(g(0xB5))!='00,01': continue
    o.append('ROW pc %04X, interrupt %s'%(r['pc'],'pending' if r['pe'] else 'not pending'))
    for c in range(2048):
        s=X.sh(g(c))
        if s!='*': o.append('%04X %s'%(c,s))
    o.append('open: '+' '.join('%04X'%c for c in range(2048) if X.sh(g(c))=='*' and not 0x140<=c<0x200))
    o.append('pairs: '+' '.join(sorted({'%04X/%04X'%(p,q) for p,q,_ in r['rel']})))
open(sys.argv[3],'w').write('\n'.join(o)+'\n');print(len(o),'lines')
