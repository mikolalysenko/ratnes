"""seedclock.py IN.seed OUT.seed: loop values of a lane without the clock (bw-seeds/NAME.seed) for its version with the clock in class form: every row twice, once with 07F8 = 04, 07F9 = 00, 07FA = 00-01, once with 07F8 = 00-03.
Without it the class {04} would start with every value of the tens and ones (the old book had the digits open) and keep them. Loop values only make sets larger, nothing false can get in."""
import sys,struct
b=open(sys.argv[1],'rb').read();at=0
def u():
    global at
    v=struct.unpack_from('<I',b,at)[0];at+=4;return v
def st():
    global at
    k=u();s=b[at:at+k];at+=k;return s
assert u()==0x31445342,'no loop values file';size=u();places=32+(size-248)//4;st()
for _ in range(3):
    for _ in range(struct.unpack('<I',st())[0]): st()
n=u();at+=8192*n;head=at;rows=u();out=[];S=lambda *v:sum(1<<x for x in v).to_bytes(32,'little');all_=lambda r:S(*r)
for _ in range(rows):
    a=at;at+=size;k=u();facts=[(struct.unpack_from('<I',b,at+36*i)[0],b[at+36*i+4:at+36*i+36]) for i in range(k)];h=b[a:a+size];at+=36*k;r=at;nr=u();at+=49*nr;rest=b[r:at];old=dict(facts)
    for new in ({0x7F8:S(4),0x7F9:S(0),0x7FA:S(0,1)},{0x7F8:S(0,1,2,3),0x7F9:S(*range(10)),0x7FA:S(*range(10))}):
        f=dict(old);ok=True
        for c,m in new.items():
            z=int.from_bytes(m,'little')&int.from_bytes(old.get(c,b'\xff'*32),'little');ok&=z>0;f[c]=z.to_bytes(32,'little')
        if ok: out.append(h+struct.pack('<I',len(f))+b''.join(struct.pack('<I',c)+m for c,m in sorted(f.items()))+rest)
assert at==len(b),(at,len(b));open(sys.argv[2],'wb').write(b[:head]+struct.pack('<I',len(out))+b''.join(out));print(rows,'rows ->',len(out))
