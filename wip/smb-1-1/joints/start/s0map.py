"""s0map.py [look]: S0 (first step of control, page 0 and page 5, interrupt not pending n / pending p) once more, handing on what the start of play knows of the map: 0500-069F and 03F9-03FF exactly (0739 is written in this step: 03 / 0D in the exits, as before).
The values come from the start members of way8 (way:1-5 10-14 page 0, way:6-9 15-18 page 5) and have to be the same in all of them. Settings: copies of joint/s0/*.cfg. Private; proves nothing."""
import sys,os,re,subprocess
sys.path.insert(0,'$WORK/tools')
from fit import *
N='$BOOKS/';OLD=N+'joint/s0/';NEW=N+'joint/s0m/';P='$WORK/start/'
W=Seg(N+'title/solo/x/way8.rlft');C=list(range(0x500,0x6A0))+list(range(0x3F9,0x400));one=lambda v:'%064x'%(1<<v)
def known(ms):
    vs=[]
    for m in ms:
        st=W.rows[m]['st'];q=[st.ram.get(c,(0,0)) for c in C];assert all(k==255 for _,k in q),m;vs.append([v for v,_ in q])
    assert all(v==vs[0] for v in vs),'the start members differ';return dict(zip(C,vs[0]))
MAP={'0':known([1,2,3,4,5,10,11,12,13,14]),'5':known([6,7,8,9,15,16,17,18])}
if __name__=='__main__':
    print({k:'not 00: %d'%sum(1 for c,v in m.items() if v) for k,m in MAP.items()})
    os.makedirs(NEW,exist_ok=True)
    for page in '05':
        for pend in 'np':
            n='s0%s%s'%(page,pend);m=MAP[page];out=[];gone=[]
            for l in open(OLD+n+'.cfg').read().rstrip('\n').split('\n'):
                w=l.split()
                if w and w[0]=='forget': l=' '.join(z for z in w if z=='forget' or int(z) not in m)
                if w and w[0] in('top','first') and int(w[1]) in m or w and w[0]=='alsofirst' and int(w[2]) in m: gone.append(l);continue
                if l!='forget': out.append(l)
            bad=[l for l in gone if not int(l.split()[-1],16)>>m[int(l.split()[2 if l.startswith('alsofirst') else 1])]&1]
            print(n,'lines replaced',len(gone),'| old table line without the value:',[(b.split()[0],'%04X'%int(b.split()[1])) for b in bad][:6])
            end=[i for i,l in enumerate(out) if l.startswith('pay ')][0];out[end:end]=['own '+' '.join(map(str,C))]+['top %d %s'%(c,one(v)) for c,v in m.items()]+['alsofirst 0 %d %s'%(c,one(v)) for c,v in m.items()]
            open(NEW+n+'.cfg','w').write('\n'.join(out)+'\n')
            if 'look' in sys.argv: continue
            env={k:v for k,v in os.environ.items() if k not in('BWSTAT','BWSEED')};env.update(CHK_HOST='$HOST',BW_SRC=P+'bw96g.cpp',BWFORM='compact',BWSEC='120',BWMB='1000',BWLONG='1',BWEXITOWN='1',BWPAIRS='ok',BWSTEPS='60000000')
            r=subprocess.run(['nice','-n','10','python3','$WORK/bwr',NEW+n+'.cfg',P+'s0u%s.nes'%page,NEW+n+'.rltj'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,universal_newlines=True)
            open(NEW+n+'.out','w').write(r.stdout);print(n,'exit',r.returncode,'|',' | '.join(l[:110] for l in r.stdout.split('\n') if re.match('closed|NOT CLOSED|STOP|bound|entries that|bwr:|file|.*broken|pairs that',l)),flush=True)
