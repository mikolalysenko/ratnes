"""startcontrol.py CFG [one]: the room's book starts at the first step of control instead of the end of the loading: every start set (`alsofirst 0`) takes the values of the chain's ends "control"; a second start row (number 1) those of the ends "clock" (clock at 000: 000E = 0B).
Table: 00EB and 06D5 get the few values more that the chain can't exclude (both are scratch bytes of the drawing). `one`: without the second row. Changes CFG in place. Reads e00.end, e05.end next to this script."""
import sys,os
p=sys.argv[1];D=os.path.dirname(os.path.abspath(__file__))+'/';s=open(p).read().rstrip('\n').split('\n');E=[]
for n in ('e00','e05'):
    d=open(D+n+'.end','rb').read();E+=[(d[i:i+2048],d[i+2048:i+4096]) for i in range(0,len(d),4096)]
def allowed(w,c):
    U=0
    for v,m in E:
        if v[0xE]!=w: continue
        for x in range(256):
            if (x^v[c])&m[c]==0: U|=1<<x
    return U
A,B={},{}
for i,l in enumerate(s):
    w=l.split()
    if w[:1]==['top'] and int(w[1]) in (0xEB,0x6D5): s[i]='top %s %064x'%(w[1],int(w[2],16)|allowed(8,int(w[1]))|allowed(11,int(w[1])))
top={int(l.split()[1]):int(l.split()[2],16) for l in s if l.startswith('top ')};F=(1<<256)-1
cells=[int(l.split()[2]) for l in s if l.startswith('alsofirst 0 ')]+[0x750,0x751];pair=[l for l in s if l.startswith('alsopair 0 ')];inpair={int(x) for l in pair for x in l.split()[2:4]}
out=[l for l in s if not l.startswith('alsofirst 0 ')];n=0
for k,w in ((0,8),(1,11)):
    if k and 'one' in sys.argv: break
    for c in dict.fromkeys(cells):
        U=allowed(w,c)&top.get(c,F);assert allowed(w,c)&~top.get(c,F)==0,('%X'%c,'the ends are wider than the table');out.append('alsofirst %d %d %064x'%(k,c,U));n+=1
    if k: out+=[l.replace('alsopair 0 ','alsopair 1 ',1) for l in pair]
open(p,'w').write('\n'.join(out)+'\n');print(n,'start sets in',1 if 'one' in sys.argv else 2,'rows,',len(pair),'pairs each')
