#!/usr/bin/env python3
"""clockprice.py IN.cfg OUT.cfg [scale=CELL,CELL] [zero=ROW,ROW] [plain] [no787] [pair | class]: gives a book's settings the price of the game's clock, on top of the prices that it has.
Terms (24 units = one step): 07F8 2400(9-v), 07F9 240(9-v), 07FA 24(9-v), 0787 max(0, 24-v): one unit of the clock is worth one step, and the 24 steps between two ticks are counted one unit each.
scale: these prices are multiplied by 23/24, because each step may add 24 units in all and the clock takes one of them. zero: start rows with the clock at 000. Tables: 07F8 00-04, 07F9 07FA 00-09, 0787 00-18.
pair: two links between the digits go along with every row (hundreds 4 only with tens 0 and ones 0 or 1: the start value 401), so that no state seems to have more of the clock left than there was.
class (instead of pair): the hundreds 4 stand apart from 0-3 in every row of a step's own contract and of the routines on the way to the tick, so that every way out says which it is: with 4 the tens are 0 and the ones 0 or 1. A start row with an open clock becomes two. Needed for the ways out to the dying books and to segments, where the lowest price of the row's sets counts and no link helps.
Changes only the settings; proves nothing. Private."""
import sys
a=sys.argv[1:];opt=dict(z.split('=') for z in a[2:] if '=' in z);flag={z for z in a[2:] if '=' not in z}
L=open(a[0]).read().rstrip('\n').split('\n');S=lambda *v:'%064x'%sum(1<<x for x in v);R=range
D={0x7F8:S(*R(5)),0x7F9:S(*R(10)),0x7FA:S(*R(10))};T=0x787
zero=[int(x) for x in opt.get('zero','').split(',') if x];scale=[int(x,16) for x in opt.get('scale','').split(',') if x]
out=[];rows=set();given=set()
for l in L:
    w=l.split()
    if not w: continue
    if w[0]=='price' and int(w[1]) in scale: v=[int(x) for x in w[2:]];assert all(x%24==0 for x in v),w[:4];l='price %s '%w[1]+' '.join(str(x//24*23) for x in v)
    if w[0]=='forget': w=[x for x in w if x not in [str(c) for c in list(D)+[T]]];l=' '.join(w)
    if w[0] in('top','first') and int(w[1]) in D: continue
    if w[0]=='alsofirst': rows.add(int(w[1]))
    if w[0]=='alsofirst' and int(w[2]) in D: given.add((int(w[1]),int(w[2])))      # a start row that says more than the table keeps it
    if w[0]=='top' and int(w[1])==T: l='top %d %s'%(T,S(*R(25)))
    out.append(l)
P=lambda c,f:'price %d '%c+' '.join(str(f(v)) for v in R(256))      # values outside the table count as 0 does (the most): the checker's lowest price of an exit into a member looks at known bits and row sets only
at=next(i for i,l in enumerate(out) if l.startswith('pay '))
new=[P(0x7F8,lambda v:2400*(9-v if v<5 else 9)),P(0x7F9,lambda v:240*(9-v if v<10 else 9)),P(0x7FA,lambda v:24*(9-v if v<10 else 9))]+([] if 'no787' in flag else [P(T,lambda v:max(0,24-v))])
out[at:at]=new
if not any(l.startswith('top %d '%T) for l in out): out.append('top %d %s'%(T,S(*R(25))));out.append('own %d'%T)
out+=['top %d %s'%(c,s) for c,s in D.items()]+['own '+' '.join(map(str,D)),'track '+' '.join(map(str,list(D)+[T]))]
for k in sorted(rows):
    for c,s in D.items():
        if (k,c) not in given: out.append('alsofirst %d %d %s'%(k,c,S(0) if k in zero else s))
if 'pair' in flag:
    link=[(0x7F9,S(0)),(0x7FA,S(0,1))]
    out+=['carry %d %d'%(0x7F8,q) for q,_ in link]+(['keep %d 32855 33298 44764 44778 46927 36703'%0x7F8] if any(l.startswith('keep ') for l in out) or not any(l.startswith('carry ') for l in out) else [])      # a file with other links and no word 'keep' carries them everywhere, and so these; else 8057 8212 AEDC AEEA B74F 8F5F: the routines on the way to the tick
    out+=['canon %d %d '%(0x7F8,q)+' '.join('%d %s'%(v,s if v==4 else D[q]) for v in R(5)) for q,s in link]      # one form for all rows: the checker takes a link over a call or an interrupt only under the same number
    out+=['alsopair %d %d %d '%(k,0x7F8,q)+' '.join('%d %s'%(v,s if v==4 else D[q]) for v in ([0] if k in zero else R(5))) for k in sorted(rows) for q,s in link]
if 'class' in flag:
    four={0x7F8:S(4),0x7F9:S(0),0x7FA:S(0,1)};less={0x7F8:S(0,1,2,3),0x7F9:D[0x7F9],0x7FA:D[0x7FA]};top=max(rows)+1;twice=[k for k in sorted(rows) if k not in zero and (k,0x7F8) not in given]
    for k in twice:
        for c in D: i=out.index('alsofirst %d %d %s'%(k,c,D[c]));out[i]='alsofirst %d %d %s'%(k,c,less[c])
        new=[' '.join([w[0],str(top)]+w[2:]) for w in (l.split() for l in out) if len(w)>1 and w[0].startswith('also') and w[1]==str(k)]
        new=[l if not (l.split()[0]=='alsofirst' and int(l.split()[2]) in D) else 'alsofirst %d %s %s'%(top,l.split()[2],four[int(l.split()[2])]) for l in new];out+=new;print('start row',top,'= row',k,'with the clock at 400 or 401');top+=1
    two='2 %s %s'%(S(4),S(0,1,2,3,*R(5,256)));k0=sum(l.startswith('class ') for l in out)
    out+=['class %d 0 %s'%(0x7F8,two),'mainclass %d'%k0]+['variant %d %d'%(p,k0) for p in (33298,44764,44778,46927)]+['class %d 0 %s 33298 33314 44764 44946 46927 47011'%(0x7F8,two)]      # 8212-8222, AEDC-AF92 (8223 and AF93 are routines of their own), B74F-B7A3
    way=(32855,33298,44764,44778,46927);main=sorted({int(p) for l in out if l.startswith('mainpc ') for p in l.split()[1:]}-set(way))
    out+=['skipk %d %d'%(p,k0) for p in main]      # the lane's other main routines don't look at the clock: there the class would split rows whose links are already given up
# the tick itself (B769-B792 and 8F5F with Y = 23 to 1E): whether each digit is 0 or not, else 000 minus 1 = 999 stays possible behind the test for 000
n=sum(l.startswith('class ') for l in out);nz='%s %s'%(S(0),S(*R(1,256)))
if 'plain' not in flag:
    sets={c:'2 '+nz for c in D}
    if 'pair' in flag or 'class' in flag: sets[0x7F8]='3 %s %s %s'%(S(0),S(1,2,3,*R(5,256)),S(4))
    for c in D: out+=['class %d 0 %s 46953 46994'%(c,sets[c])]
    for i,c in enumerate(D): out+=['class %d 0 %s 36703 36731 36743 36758'%(c,sets[c]),'only %d 2050 %s'%(n+3+i,S(*R(0x1E,0x24))),'variant 36703 %d'%(n+3+i)]
open(a[1],'w').write('\n'.join(out)+'\n');print('start rows',sorted(rows),'clock at 000 in',zero,'; prices',[l.split()[1] for l in out if l.startswith('price ')])
