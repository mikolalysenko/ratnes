"""ends.py NAME [0E]: the end states of the chain NAME (rise2's ENDF): what is the same in all ends with this 000E, what differs, what is open. Calculated."""
import sys,collections
d=open(sys.argv[1]+'.end','rb').read();E=[(d[i:i+2048],d[i+2048:i+4096]) for i in range(0,len(d),4096)];want=int(sys.argv[2],16) if len(sys.argv)>2 else 8
by=collections.Counter(v[0xE] for v,m in E);print(len(E),'ends, by 000E:',{'%02X'%k:n for k,n in by.items()});S=[(v,m) for v,m in E if v[0xE]==want];noise=lambda c:0x100<=c<0x200 or 0xF0<=c<0x100 or 0x7B0<=c<0x7D0 or 0x7A7<=c<0x7AE or 0x200<=c<0x300
def runs(L):
    out=[]
    for c in L:
        if out and out[-1][1]==c-1: out[-1][1]=c
        else: out.append([c,c])
    return ' '.join('%X'%a if a==b else '%X-%X'%(a,b) for a,b in out)
same=collections.defaultdict(list);diff=[];part=[];opened=[]
for c in range(2048):
    z={(v[c]&m[c],m[c]) for v,m in S}
    if noise(c): continue
    if z=={(0,0)}: opened.append(c)
    elif len(z)==1 and next(iter(z))[1]==255: same[next(iter(z))[0]].append(c)
    elif len(z)==1: part.append('%X=%02X/%02X'%((c,)+next(iter(z))))
    else: diff.append('%X: %s'%(c,' '.join('%02X/%02X'%q if q[1]!=255 else '%02X'%q[0] for q in sorted(z))))
print('the same in all',len(S),':','; '.join('%02X at %s'%(v,runs(L)) for v,L in sorted(same.items()) if not all(0x500<=c<0x6A0 for c in L) or 1)[:3800]);print('partly known:',' '.join(part));print('differ:','; '.join(diff));print('open:',runs(opened))
