"""seedset.py IN.seed OUT.seed CELL=v,v ..: narrows loop values: every row gets the set for the cell (cut with what it had). For a byte that an old run had open although it is always known at the waiting loop (0759 = 00: 01 comes only together with 000E = 0B, a way out). Loop values only make sets larger, nothing false can get in."""
import sys,struct
b=open(sys.argv[1],'rb').read();at=0;W={int(z.split('=')[0],16):sum(1<<int(v,16) for v in z.split('=')[1].split(',')) for z in sys.argv[3:]}
def u():
    global at
    v=struct.unpack_from('<I',b,at)[0];at+=4;return v
def st():
    global at
    k=u();s=b[at:at+k];at+=k;return s
assert u()==0x31445342,'no loop values file';size=u();places=32+(size-248)//4;st()
for _ in range(3):
    for _ in range(struct.unpack('<I',st())[0]): st()
n=u();at+=8192*n;head=at;rows=u();out=[];gone=0
for _ in range(rows):
    a=at;at+=size;k=u();f={struct.unpack_from('<I',b,at+36*i)[0]:int.from_bytes(b[at+36*i+4:at+36*i+36],'little') for i in range(k)};h=b[a:a+size];at+=36*k;r=at;nr=u();at+=49*nr;rest=b[r:at];ok=True
    for c,m in W.items(): f[c]=f.get(c,(1<<256)-1)&m;ok&=f[c]>0
    if ok: out.append(h+struct.pack('<I',len(f))+b''.join(struct.pack('<I',c)+m.to_bytes(32,'little') for c,m in sorted(f.items()))+rest)
    else: gone+=1
assert at==len(b),(at,len(b));open(sys.argv[2],'wb').write(b[:head]+struct.pack('<I',len(out))+b''.join(out));print(rows,'rows ->',len(out),'; without a common value',gone)
