"""fallen.py [knock=0|1] [stomp=0|1] : a Mario who has fallen through the first ground row (B5, speed 4.00) or jumps from the second one (C0). State: height 00CE, speed 009F.0433, kind of force (up 20 1E 28, down 70 60 90), 0416 unknown (every carry).
Which (height, speed) can be there after a step, and: speed 05 below B0? height C5 or more? rising with the head in row B0 (small: BE-CD)? [CALCULATED; order of BFD7: height, speed, clamp; then DC64: head, feet]"""
import sys,collections
opt=dict(x.split('=') for x in sys.argv[1:]);KNOCK=opt.get('knock','1')=='1';STOMP=opt.get('stomp','1')=='1'
UP={'a':0x20,'b':0x1E,'c':0x28};DN={'a':0x70,'b':0x60,'c':0x90};V0={'a':-0x400,'b':-0x400,'c':-0x500}
seen={};q=collections.deque()
def add(y,v,t,d,frm):
    s=(y,v,t,d)
    if s not in seen: seen[s]=frm;q.append(s)
add(0xB5,0x400,'c',1,'fallen')
for t in V0: add(0xC0,V0[t],t,0,'jump from C0')
bad=collections.defaultdict(list)
def path(s):
    p=[]
    while isinstance(s,tuple): p.append('%02X/%s%X.%02X%s'%(s[0],'-' if s[1]<0 else '',abs(s[1])>>8,abs(s[1])&255,'' if s[3] else 'u'));s=seen[s]
    return s+': '+' '.join(reversed(p))
while q:
    s=q.popleft();y,v,t,d=s
    for up in ((1,0) if not d and v<0 else (0,)):
        f=UP[t] if up else DN[t];nd=0 if up else 1
        w=v+f
        if w>=0x400 and (w&255)>=0x80: w=0x400
        for c in ((0,1) if v&255 else (0,)):
            z=y+(v>>8)+c      # v>>8 is the byte 009F with its sign, the fraction only makes a carry
            if z<0xB1: continue      # out of the ground again: an ordinary Mario (B0-B4 falling: he lands on B0)
            if w>=0 and 0xB0<=z<=0xB4: continue
            if w>=0 and 0xC0<=z<=0xC4: continue      # lands on C0
            n=(z,w,t,nd)
            if (w>>8)==5: bad['speed 05'].append((n,s))
            if z>=0xC5: bad['height C5 or more'].append((n,s));continue
            if w<0 and 0xBE<=z<=0xCD: bad['rising with the head in row B0'].append((n,s))
            add(z,w,t,nd,s)
            if STOMP and w>=0x100: add(z,-0x400+(w&255),t,1,s)
            if KNOCK and w<0 and (z&15)>=4 and z<=0xBD: add(z,0x100+(w&255),t,nd,s)
R=collections.defaultdict(set)
for y,v,t,d in seen: R[y].add(v>>8)
print('knock',KNOCK,'stomp',STOMP,len(seen),'states')
for y in sorted(R): print('  %02X: %s'%(y,' '.join('%02X'%(x&255) for x in sorted(R[y]))),end=';')
print()
for k,l in bad.items(): print(' ',k,len(l),'times, e.g.',path(l[0][1]),'->','%02X/%s%X.%02X'%(l[0][0][0],'-' if l[0][0][1]<0 else '',abs(l[0][0][1])>>8,abs(l[0][0][1])&255))
if not bad: print('  nothing bad')
