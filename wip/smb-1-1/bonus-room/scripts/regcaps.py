"""regcaps.py BOOK(old form): contracts that ask for (entry) or promise (exit) a limit on a sum with a register in it that their own sets don't give; the checker can't hand such a limit over at a call or a return (typed_step.rt untouched)"""
import sys,os,collections
sys.path[:0]=[os.environ['CHAIN_TOOLS']];sys.dont_write_bytecode=True
from links import *
B=Book(sys.argv[1]);NAMES=[l.split()[1] for l in open(sys.argv[1].replace('.rltj','.cfg')) if l.startswith('psum ')];REGS={i for i,t in enumerate(B.sums) if any(c>2047 for c,f in t)};n=collections.Counter()
for i,(e,w,at) in enumerate(B.pacts):
    for what,r in [('entry',e)]+[('exit',x) for x in B.exits(i)]:
        for q,l in r.caps:
            if q in REGS and B.peak(q,r.st,r.ones)>l: n['%04X %s %s'%(e.st.pc,what,NAMES[q])]+=1
for k,v in sorted(n.items()): print(v,k)
print('done')
