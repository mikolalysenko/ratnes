"""vmax.py: the least function Vmax(height) for a Mario below the first ground row (B1-BF) with: speed <= Vmax(height) after every step, whatever the force (at most 90), the carry, knocks and stomps are.
The one who fell through (speed exactly 4.00, fraction 00, no carry) is a group of its own: B5 -> B9 -> BD -> C1, lands. [CALCULATED]"""
F=0x90;V={y:-1 for y in range(0xB1,0xC0)}
for y in V: V[y]=F-1                         # he turns round at any height: -0.01 + F
for y in range(0xB4,0xBE): V[y]=0x1FF        # knock at any height with low digit 4 or more: 01.xx
bad=set();ch=True;n=0
while ch:
    ch=False;n+=1
    for y in list(V):
        for v in range(0,V[y]+1):
            w=v+F
            if w>=0x400 and (w&255)>=0x80: w=0x400
            for c in (0,1):
                z=y+(v>>8)+c
                if 0xC0<=z<=0xC4 or 0xB1<=z<=0xB4: continue      # lands
                if z>=0xC5: bad.add((y,v,z));continue
                if w>V[z]: V[z]=w;ch=True
print('rounds',n,'heights C5 or more:',sorted(bad)[:3] or 'none')
print(' '.join('%02X:%X.%02X'%(y,V[y]>>8,V[y]&255) for y in V))
print('greatest distance  v+F-Vmax(new height) must be <= 0; a step before the speed is changed: max v-Vmax(new height) =',max(v-V[y+(v>>8)+c] for y in V for v in range(V[y]+1) for c in (0,1) if y+(v>>8)+c in V and not 0xB1<=y+(v>>8)+c<=0xB4))
