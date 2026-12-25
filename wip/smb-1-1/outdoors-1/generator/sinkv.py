"""sinkv.py: V(height) for the sum  256 x 009F (with sign) + 0433 - V(00CE) <= 0  at the end of every step (000E not 03 0B, 00B5 = 01).
Above the ground no limit. B1-B3: never falling (he lands in the same step). B4: at most 01.xx (a knock). B5: at most 4.00 and never 03 (the one who fell through has exactly 4.00, so no carry). Force at most 90; every other carry, knock (low digit of the height 4 or more, up to BD) and stomp may happen. The cut at 04.80 is only used as "a speed is at most 4.7F when a step begins"."""
BIG=1535;F=0x90
def table():
    V={y:-1 for y in range(0xB1,0xC0)}
    for y in range(0xB4,0xBE): V[y]=0x1FF
    V[0xB5]=0x400;V[0xB0]=0xFF;V[0xC0]=0xFF
    ch=True;high=set()
    for y in range(0xB5,0xC0): V[y]=max(V[y],F-1)      # turns round there
    while ch:
        ch=False
        for y in range(0xB1,0xC0):
            for v in range(0,min(V[y],0x47F)+1):
                if y==0xB5 and v>>8==3: continue
                for c in ((0,) if y==0xB5 and v>>8==4 else (0,1)):
                    z=y+(v>>8)+c
                    if z<=0xB4 or z>=0xC0: high.add(z);continue
                    if z==0xB5 and v+F>=0x300: raise SystemExit('B5 with 03 or more from %02X %X'%(y,v))
                    if v+F>V[z]: V[z]=v+F;ch=True
    return [V[y] if y in V else -1 if 0xC1<=y<=0xC4 else BIG for y in range(256)],max(high)
if __name__=='__main__':
    T,h=table();print(' '.join('%02X:%s'%(y,'-' if T[y]<0 else '%X.%02X'%(T[y]>>8,T[y]&255)) for y in range(0xB0,0xC5)),'| lowest place reached %02X'%h)
