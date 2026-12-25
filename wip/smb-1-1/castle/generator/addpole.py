"""addpole.py IN.cfg OUT.cfg : the price of piece F (touch of the pole to B2FD) in front of a config of my book, after addprice.py.
24 for every unit of the clock and for every change of the stage 0746 from 2 on (2 -> 3 -> 4 -> 5; 0 -> 1 -> 2 comes in one step, B2EE and D30E, and the main rows hold 0746 as one set) and of 0772 (3 -> 0); 24 a step can be paid. No terms of the loader and none of 0787 (FACTS.md, P, warning 1)."""
import sys
D=lambda k:lambda v:k*(9-v) if v<=9 else 0
T={0x7F8:D(2400),0x7F9:D(240),0x7FA:D(24),0x746:lambda v:{0:0,1:0,2:0,3:24,4:48,5:72}.get(v,72),0x772:lambda v:0 if v>=3 else 24}
if 'cf' in sys.argv[3:]: T[0xCF]=lambda v:24*(0x90-v) if 0x71<=v<=0x90 else 0      # only for a book in which place 0 holds the flag (kind 31): D354 lowers its height by one a step
L=['price %d '%c+' '.join(str(f(v)) for v in range(256)) for c,f in T.items()]+['pay 24']
s=open(sys.argv[1]).read()
if '\npay ' in s or s.startswith('pay '): sys.exit('the config has a price already')
st=lambda *v:'%064x'%sum(1<<x for x in v)
FULL='f'*64;Q=(0x7F8,0x7F9,0x7FA)
A=['track 307 308 309 310 311 312 313 2040 2041 2042 1862']
n=sum(l.startswith('class ') for l in s.split('\n'));R='36703 36758';Z='0 2 %s %s'%(st(0),st(*range(1,10)));Y=st(*range(0x1E,0x24));V=[]
for c in (311,312,313,0x746): A+=['class %d 1 0 %s'%(c,R),'only %d 2050 %s'%(n,Y)];V.append(n);n+=1
for c in Q: A+=['class %d %s %s'%(c,Z,R),'only %d 2050 %s'%(n,Y)];V.append(n);n+=1
A+=['widen %d 1 %s'%(c,st(*range(10))) for c in Q]
A+=['variant 36703 '+' '.join(map(str,V))]
W=[]
for c in Q: A+=['class %d %s 46953 46999'%(c,Z),'class %d %s %d %d %d %d'%(c,Z,0xD30E,0xD30E,0xD312,0xD349)];W.append(n+1);n+=2      # B769-B797 the tick in play, D312-D349 the countdown, D30E its end
A+=['variant %d '%0xD312+' '.join(map(str,W))]
open(sys.argv[2],'w').write('\n'.join(L)+'\n'+s.rstrip('\n')+'\n'+'\n'.join(A)+'\n')
