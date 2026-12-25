"""exitclass.py CFG: rows on the way out (0772 = 00) apart by 075B and by 0762, so that every way out has one value of each, as the starts of way8 ask (the same six lines as in the falling lane's F.cfg; `endbits` alone only turns sets into bits). Changes CFG in place."""
import sys
p=sys.argv[1];s=open(p).read().rstrip('\n').split('\n');n=sum(l.startswith('class ') for l in s);one='%064x'%1
for c in (0x75B,0x762): s+=['class %d 1 0'%c,'only %d 1906 %s'%(n,one),'mainclass %d'%n];n+=1
have={int(x) for l in s if l.startswith('track ') for x in l.split()[1:]};new=[c for c in (0x75B,0x762) if c not in have]
if new: s.append('track '+' '.join(map(str,new)))
open(p,'w').write('\n'.join(s)+'\n');print('classes',n-2,n-1,'tracked',new)
