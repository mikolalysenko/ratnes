"""rise.py: v26 = v25 (way up on page 10, lane lane coins, finished) with 30 more bytes held in the table, so that its second way out (clock at 000: he dies in the step of control) fits the start of K3.
Bytes: 0757 = 07A2 = 07FC = 07FD = 00, 0762 only 00 or 05, 07A0 at most 12, 07DD-07F4 at most 0F. Nobody writes them on the way up (07A0 only counts down); u3 has to hand them over. WRITER only."""
import sys,os,subprocess
W='$WORK/other/';C='$BOOKS/coins-1224/';O='$BOOKS/joint/rise/';os.makedirs(O,exist_ok=True);n=sys.argv[1] if len(sys.argv)>1 else 'v26'
HOLD={0x757:1,0x762:0x21,0x7A0:(1<<0x13)-1,0x7A2:1,0x7FC:1,0x7FD:1,**{c:0xFFFF for c in range(0x7DD,0x7F5)}}
if n!='v26': HOLD.pop(0x7A0)      # v27: the screen timer stays open; the loading can't state it, and K4 doesn't ask for it any more
L=open(C+'v25.cfg').read().split('\n');left=dict(HOLD);last=0;own=[i for i,l in enumerate(L) if l.startswith('own ')];assert len(own)==1
for i,l in enumerate(L):
    w=l.split()
    if w[:1]==['top']:
        last=i if last==0 or i==last+1 else last
        if int(w[1]) in left: m=left.pop(int(w[1]));assert m&~int(w[2],16)==0,l;L[i]='top %s %064x'%(w[1],m)
have={int(x) for x in L[own[0]].split()[1:]};L[own[0]]+=''.join(' %d'%c for c in sorted(HOLD) if c not in have);L[last:last+1]=[L[last]]+['top %d %064x'%(c,m) for c,m in sorted(left.items())]
print(len(HOLD)-len(left),'lines tightened,',len(left),'new');c=O+n+'.cfg';open(c,'w').write('\n'.join(L));e=dict(os.environ);e.pop('BWSTAT',None)
e.update(CHK_HOST=os.environ.get('HOST_','$HOST'),BW_SRC=C+'bw96f.cpp',BWFORM='compact',BWSEC='480',BWMB='3000',BWLONG='1',BWSAYPC='8057',BWSAYN='40',BWEXITOWN='1',BWPAIRS='ok',BWLOST='9',BWSTEPS='90000000')
with open(O+n+'.out','w') as o,open(O+n+'.err','w') as r: k=subprocess.run(['nice','-n','10','python3',W+'gen/book-writer/lim.py','600','700','python3',W+'gen-fast/bw/bwr',c,W+'lift/rom/smb.nes',O+n+'.rltj'],env=e,stdout=o,stderr=r).returncode
t=[l for f in ('out','err') for l in open(O+n+'.'+f,errors='replace').read().split('\n')];keep=('closed','NOT CLOSED','STOP','table broken','pair broken','ASSUMED','bwr:','KILLED','unknown line','price')
print(n,'exit',k,'broken facts',sum('table broken' in l or 'pair broken' in l for l in t));print('\n'.join(l[:220] for l in t if any(l.startswith(w) or (w.isupper() and w in l) for w in keep) or 'entries that' in l or 'pairs that' in l or 'entrychk' in l or '[bwr' in l))
