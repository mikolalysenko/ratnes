"""taglen.py DUMP.gz PC [routine]: for each tag at an address: number of rows, largest 0300, sets of 0773"""
import sys,gzip,re,collections
pc=sys.argv[2];R=sys.argv[3] if len(sys.argv)>3 else None;cur=None;n=collections.defaultdict(lambda:[0,-1,set()])
for l in gzip.open(sys.argv[1],'rt'):
    if l.startswith('CONTRACT'): cur=l.split()[2]
    elif l.startswith('node') and l.split(' ',3)[2]==pc and (not R or cur==R):
        t=re.search(r' t(\d+)\b',l);t=int(t[1])>>3 if t else -1
        g=lambda c:(re.search(r'[ |]%s:(\S+)'%c,l) or [0,None])[1]
        s=g('300');hi=max(int(x.split('-')[-1],16) for x in s.split(',')) if s and s!='-' else 0xE2
        r=n[t];r[0]+=1;r[1]=max(r[1],hi);r[2].add(g('773') or '-')
for t in sorted(n): print('S',format(t&31,'05b')[::-1],'P',format(t>>5,'05b')[::-1],'rows',n[t][0],'0300 <= %02X (%d)'%(n[t][1],n[t][1]),'773',' '.join(sorted(n[t][2]))[:60])
