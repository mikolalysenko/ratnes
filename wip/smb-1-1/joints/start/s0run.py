"""s0run.py: the first step of control in the common form: d = 24, a step paid (format 3 by itself, the settings have sums); page 0 and page 5, interrupt not pending (n) and pending (p): four small books from the start lane's settings s0u0/s0u5 and its writer. Private"""
import subprocess,os,re,sys
P='$WORK/start/';O='$BOOKS/joint/s0/'
for page in '05':
    s=open(P+'s0u%s.cfg'%page).read();assert s.count('\nbeginpe 2')==1 and '\npay' not in s and '\nfmt3' not in s
    for pend in (0,1):
        n='s0%s%s'%(page,'np'[pend]);open(O+n+'.cfg','w').write(s.replace('\nbeginpe 2','\nbeginpe %d'%pend).rstrip('\n')+'\npay 24\n')
        env={k:v for k,v in os.environ.items() if k not in('BWSTAT','BWSEED')};env.update(CHK_HOST='$HOST',BW_SRC=P+'bw96g.cpp',BWFORM='compact',BWSEC='120',BWMB='1000',BWLONG='1',BWEXITOWN='1',BWPAIRS='ok',BWSTEPS='60000000')
        r=subprocess.run(['nice','-n','10','python3','$WORK/bwr',O+n+'.cfg',P+'s0u%s.nes'%page,O+n+'.rltj'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,universal_newlines=True)
        open(O+n+'.out','w').write(r.stdout);print(n,'exit',r.returncode,'|',' | '.join(l[:110] for l in r.stdout.split('\n') if re.match('closed|NOT CLOSED|STOP|bound|entries that|bwr:|file',l)),flush=True)
