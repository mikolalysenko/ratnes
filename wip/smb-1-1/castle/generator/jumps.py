# jumps.py OUT: every table jump (JSR 8E04) of a run with BWLONG=1 SAYPC=8E04 SAYN=100000: the values of the index against the length of the table
import re,collections,sys
rom=open('base-v050.nes','rb').read()[16:];b=lambda a:rom[a-0x8000]
def table(site):
    t=[];p=site+3;end=0x10000
    while p<end and 0x8000<=(b(p)|b(p+1)<<8)<0xFFFA and len(t)<64:
        x=b(p)|b(p+1)<<8;t.append(x);p+=2
        if x>=p: end=min(end,x)
    return t
def vals(s):
    o=set()
    for p in s.split(','):
        if p=='-' or '..' in p: return None
        a,_,z=p.partition('-');o|=set(range(int(a,16),int(z or a,16)+1))
    return o
J=collections.defaultdict(set);bad=[];X=collections.defaultdict(list)
for l in open(sys.argv[1],errors='replace'):
    if not re.match(r'contract \d+ row \d+ 8E04 ',l) or '|' not in l: continue      # only the rows at 8E04 itself: SAYPC may name other addresses too
    h,x=l.split('|',1);f=dict(y.split(':',1) for y in x.split() if re.match(r'^[0-9A-F]+:',y));s=int(re.search(r'S=(\w+)',h)[1],16)
    lo=f.get('%X'%(0x101+s));hi=f.get('%X'%(0x102+s));a=f.get('800')
    if lo is None or hi is None: bad.append(l[:90]);continue
    site=(int(hi,16)<<8|int(lo,16))-2;v=vals(a) if a else None
    J[site]|=v if v is not None else {999}
    if v is None or max(v)>=len(table(site)): X[site].append((f.get('801'),f.get('8'),a))
n=0
for s in sorted(J):
    t=table(s);o=max(J[s])>=len(t);n+=o;print('  %04X table of %d, index %s'%(s,len(t),' '.join('%02X'%v if v<999 else 'ANY' for v in sorted(J[s]))),'   OUTSIDE at (X, 08, A) '+str(X[s][:3]) if o else '')
print('table jumps: %d places, %d with an index outside, %d rows without a return address'%(len(J),n,len(bad)))
