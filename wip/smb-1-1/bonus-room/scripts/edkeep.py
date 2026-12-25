# edkeep.py CFG: filter for the lines of edrops.py: a routine that carries the limit on list 1 has to know the loader's phase 071F at its entry (the rules of the limit ask for it), so 071F is not dropped there
import sys
C=set()
for l in open(sys.argv[1]):
    if l.startswith('famcarry 0 '): C|=set(map(int,l.split()[2:]))
for l in open(sys.argv[1]):      # a routine that carries the limit only under a second name (8A6D, 8A97 below a hit) needs 071F at its real address too
    w=l.split()
    if w and w[0] in('alias','aliasin') and int(w[3]) in C: C.add(int(w[1]))
    if w and w[0]=='aliasat' and int(w[4]) in C: C.add(int(w[1]))
for l in sys.stdin:
    w=l.split()
    if w and w[0]=='edrop' and int(w[1]) in C: w=[x for x in w if x not in('1823','777','1906')]
    if len(w)>2 or w and w[0]!='edrop': print(' '.join(w))
