"""dying.py F|K [3|4]: the dying books of the falling lane (fall-1224, finished there) with a price that also rises on the pages below the picture: 4 a line = 1024 a page (he falls at most 6 lines a step, so at most 24 a step).
The two `price` lines change, and 36 table lines (`top`): bytes from before play that nobody writes are opened, as S0 hands them on (BORDERS.md, note A): 074C 074D 0777 07A3-07A6 07D7-07DC any value, 07DD-07F4 00-0F, 0779 = 00, 06, 1E with any of the top three bits. F: page 02 0, 03 1024, 04 2048, 05 3072, 06-2F 4096 (he leaves on page 06 or lower); K: FF 0, 00 1024, 01 2048, 02 3072, 03 4096, 04-2F 5120 (he leaves on page 04 or lower); then 1024 a page to 80.
[READ: 000E = 06 comes at 00B5 >= 04 when dying, >= 06 when falling, as the books' own rows say.] WRITER only."""
import sys,os,subprocess
W='$WORK/other/';S='$BOOKS/fall-1224/';O='$BOOKS/joint/dying/';os.makedirs(O,exist_ok=True)
def page(n,v):
    if n=='F': return 0 if v<2 else 1024*(v-2) if v<6 else 4096 if v<0x30 else 4096+1024*(min(v,0x80)-0x2F)
    return 0 if v==255 else 1024*(v+1) if v<4 else 5120 if v<0x30 else 5120+1024*(min(v,0x80)-0x2F)
n=sys.argv[1];ver=sys.argv[2] if len(sys.argv)>2 else '4';L=open(S+n+'.cfg').read().split('\n');at=[i for i,l in enumerate(L) if l.startswith('price ')];assert [L[i].split()[1] for i in at]==['181','206']
L[at[0]]='price 181 '+' '.join(str(page(n,v)) for v in range(256));L[at[1]]='price 206 '+' '.join(str(4*v) for v in range(256))
OPEN={**{c:(1<<256)-1 for c in (0x74C,0x74D,0x777,*range(0x7A3,0x7A7),*range(0x7D7,0x7DD))},**{c:0xFFFF for c in range(0x7DD,0x7F5)},0x779:sum(1<<v for v in range(256) if v&31 in(0,6,30))}
if ver!='3': OPEN[0x7A0]=(1<<256)-1      # version 4 (24 Dec 23:40): the screen timer 07A0 open as well; no start of way8 asks for it, and the way up and the loadings can't state it
n0=len(OPEN)
for i,l in enumerate(L):
    w=l.split()
    if w[:1]==['top'] and int(w[1]) in OPEN: m=OPEN.pop(int(w[1]));assert int(w[2],16)&~m==0,l;L[i]='top %s %064x'%(w[1],m)
assert not OPEN,OPEN;print(n0,'table lines opened')
n+=ver;c=O+n+'.cfg';open(c,'w').write('\n'.join(L));e=dict(os.environ);e.pop('BWSTAT',None)
e.update(CHK_HOST=os.environ.get('HOST_','$HOST'),BW_SRC=S+'bw96g.cpp',BWFORM='compact',BWSEC='280',BWMB='3500',BWLONG='1',BWSAYPC='8057',BWSAYN='40',BWEXITOWN='1',BWPAIRS='ok',BWSTEPS='60000000')
nes=W+'lift/rom/smb.nes'      # the untouched game; the lane's own image was the same byte for byte
with open(O+n+'.out','w') as o,open(O+n+'.err','w') as r: k=subprocess.run(['nice','-n','10','python3',W+'gen/book-writer/lim.py','600','700','python3',W+'gen-fast/bw/bwr',c,nes,O+n+'.rltj'],env=e,stdout=o,stderr=r).returncode
t=[l for f in ('out','err') for l in open(O+n+'.'+f,errors='replace').read().split('\n')];keep=('closed','NOT CLOSED','STOP','table broken','pair broken','ASSUMED','bwr:','KILLED','unknown line','price')
print(n,'exit',k);print('\n'.join(l[:220] for l in t if any(l.startswith(w) or (w.isupper() and w in l) for w in keep) or 'entries that' in l or 'pairs that' in l))
