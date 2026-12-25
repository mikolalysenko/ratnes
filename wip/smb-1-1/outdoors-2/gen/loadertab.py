# loadertab.py CHAIN2: labels and pair tables of the real loader. Label 1 = phase of 071F (5 sets), label 2 = stretch of the level by 072C (its last set covers everything behind the end), key = 06A0
import sys
from keys import load
P5=((3,),(2,7),(1,6),(0,4),(5,8))
def ph(v): return [i for i,p in enumerate(P5) if v in p][0]
def tables(f):
    cells,S=load(f);st=[s[2] for s in S];var=[c for c in cells if len({s[c] for s in st})>1 and c not in(0x75D,0x6A0)];const={c:st[0][c] for c in cells if len({s[c] for s in st})==1}
    order=[]
    for s in st:
        if s[0x72C] not in order: order.append(s[0x72C])
    order.sort();n=len(order)
    # states per (phase, 06A0) in a stretch of 072C values: how many different ones, 075D apart (its two worlds count as one)
    def worst(vals):
        d={}
        for s in st:
            if s[0x72C] in vals: d.setdefault((ph(s[0x71F]),s[0x6A0],s[0x75D] if False else 0),set()).add(tuple(s[c] for c in var if not 0x6A1<=c<=0x6AD))
        return max(map(len,d.values()))
    parts=[];i=0
    while i<n:
        j=i
        while j+1<n and order[j+1]!=order[-1] and worst(order[i:j+2])==1: j+=1
        parts.append(order[i:j+1]);i=j+1
    return cells,st,var,const,parts,worst
if __name__=='__main__':
    cells,st,var,const,parts,worst=tables(sys.argv[1])
    print(len(st),'states,',len({tuple(s[c] for c in var) for s in st}),'different; vary:',' '.join('%03X'%c for c in var));print('constant:',' '.join('%03X=%02X'%x for x in const.items()))
    for p in parts:
        q=[s for s in st if s[0x72C] in p];cs=sorted({16*s[0x725]+s[0x726] for s in q});print('stretch',' '.join('%02X'%x for x in p),'| columns %d to %d'%(cs[0],cs[-1]),'| keys',len({(ph(s[0x71F]),s[0x6A0]) for s in q}),'| most states a key',worst(p))
    end=parts[-1];d={}
    for s in st:
        if s[0x72C] in end: 
            for c in var: d.setdefault(c,{}).setdefault((ph(s[0x71F]),s[0x6A0]),set()).add(s[c])
    print('behind the pole, cells with more than one value for a key:',' '.join('%03X:%d'%(c,max(map(len,x.values()))) for c,x in d.items() if max(map(len,x.values()))>1))
    for c in (0x71F,0x720,0x721,0x726,0x72A,0x72B,0x72C,0x72D,0x72E,0x72F,0x730,0x731,0x732,0x734,0x735): print('%03X'%c,sorted({'%02X'%s[c] for s in st})[:40])
