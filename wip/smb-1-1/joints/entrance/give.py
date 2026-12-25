"""give.py: what the chain e00/e05 hands to the room's book at its two ends, over both versions and all 8 phases: control.end and clock.end (2048 values, 2048 masks: a bit is known if all ends agree) and start.txt (sets per byte). Calculated."""
import collections
E=[]
for n in ('e00','e05'):
    d=open(n+'.end','rb').read();E+=[(d[i:i+2048],d[i+2048:i+4096]) for i in range(0,len(d),4096)]
noise=lambda c:0x100<=c<0x200 or 0xF0<=c<0x100 or 0x7B0<=c<0x7D0 or 0x7A7<=c<0x7AE or 0x200<=c<0x300 or 0x500<=c<0x6A0
def runs(L):
    out=[]
    for c in L:
        if out and out[-1][1]==c-1: out[-1][1]=c
        else: out.append([c,c])
    return ' '.join('%04X'%a if a==b else '%04X-%04X'%(a,b) for a,b in out)
T=['Ends of the chain "pipe touched outside -> first step of control in the room" (joint/entry, e00.rlft 0762 = 00, e05.rlft 0762 = 05), frame start 8057, S = FF. CHECKER: the chain; this list is read from its ends.','Left out: the map 0500-069F (exact, in the .end files), 0100-02FF, 00F0-00FF and the sound cells 07A7-07AD, 07B0-07CF (open).']
for w,name in ((8,'control'),(11,'clock')):
    S=[e for e in E if e[0][0xE]==w];v=bytearray(2048);m=bytearray(2048);one=collections.defaultdict(list);sets=[];part=[];opened=[]
    for c in range(2048):
        a=S[0][0][c];k=255
        for x,y in S: k&=y[c]&~(x[c]^a)&255
        v[c],m[c]=a&k,k;full=all(y[c]==255 for x,y in S);z=sorted({x[c] for x,y in S})
        if noise(c): continue
        if full and len(z)==1: one[a].append(c)
        elif full: sets.append((c,z))
        elif k: part.append((c,a&k,k))
        else: opened.append(c)
    open(name+'.end','wb').write(bytes(v)+bytes(m));T+=['','== %s (000E = %02X), %d ends'%(name,w,len(S)),'exact: '+'; '.join('%02X at %s'%(a,runs(L)) for a,L in sorted(one.items())),'sets: '+'; '.join('%04X in {%s}'%(c,' '.join('%02X'%q for q in z)) for c,z in sets),'known bits only: '+'; '.join('%04X = %02X/%02X'%q for q in part),'open: '+runs(opened)]
    g=collections.defaultdict(set)
    for x,y in S: g[x[0x300]].add((x[9]&7,x[0x301],x[0x307],x[0x30E],x[0x6D4]))
    T.append('by 0300: '+'; '.join('%02X: (0009 mod 8, 0301, 0307, 030E, 06D4) %s'%(k,' '.join('(%d %02X %02X %02X %02X)'%q for q in sorted(z))) for k,z in sorted(g.items())))
open('start.txt','w').write('\n'.join(T)+'\n')
