"""gatesel.py IN-gate.rltj [OUT-gate.rltj CELL=SET ..]: the exit rows of a book, counted by kind; with OUT only the rows whose cells lie inside the given sets (hex, e.g. E=6-A,C 725=4), the bytes of a row unchanged"""
import sys,struct,collections
def hexset(t):
    s=0
    for p in t.split(','):
        a,_,b=p.partition('-');b=b or a
        for v in range(int(a,16),int(b,16)+1): s|=1<<v
    return s
def sh(m):
    v=[i for i in range(256) if m>>i&1];o=[];i=0
    if len(v)==256: return '*'
    while i<len(v):
        j=i
        while j+1<len(v) and v[j+1]==v[j]+1: j+=1
        o.append('%02X'%v[i] if i==j else '%02X-%02X'%(v[i],v[j]));i=j+1
    return ','.join(o)
def load(path):
    b=open(path,'rb').read();at=0
    def num():
        nonlocal at
        v=struct.unpack_from('<I',b,at)[0];at+=4;return v
    assert num()==0x31445342;size=num();places=32+(size-248)//4;at+=4+struct.unpack_from('<I',b,at)[0]
    for _ in range(3):
        n=struct.unpack_from('<I',b,at+4)[0];at+=4+struct.unpack_from('<I',b,at)[0]
        for _ in range(n): at+=4+struct.unpack_from('<I',b,at)[0]
    n=num();at+=8192*n;cnt=at;n=num();R=[]
    for _ in range(n):
        a=at;at+=48+places*4+72;f={}
        for _ in range(num()):
            c=num();f[c]=int.from_bytes(b[at:at+32],'little');at+=32
        for _ in range(num()): at+=8+37+4
        R.append((a,at,f))
    assert at==len(b),(at,len(b));return b,cnt,R
if __name__=='__main__':
    b,cnt,R=load(sys.argv[1]);W={int(w.split('=')[0],16):hexset(w.split('=')[1]) for w in sys.argv[3:]};F=(1<<256)-1
    keep=[r for r in R if all(r[2].get(c,F)&~m==0 for c,m in W.items())]
    K=collections.Counter(tuple(sh(r[2].get(c,F))[:20] for c in (0xE,0x725,0x726,0x71F,0x772,0x770)) for r in keep)
    for k,v in sorted(K.items()): print(v,'000E %s 0725 %s 0726 %s 071F %s 0772 %s 0770 %s'%k)
    print(len(R),'rows,',len(keep),'kept')
    if len(sys.argv)>2: open(sys.argv[2],'wb').write(b[:cnt]+struct.pack('<I',len(keep))+b''.join(b[x:y] for x,y,_ in keep))
