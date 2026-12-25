"""view.py DUMP.gz list | show CONTRACT [CELL ..] | at PC [CELL ..]: contracts with rows; the rows of one contract, or all rows at an address, with the given cells (hex; default: a few) and what the row knows of them"""
import sys,gzip,re,collections
f=gzip.open(sys.argv[1],'rt') if sys.argv[1].endswith('.gz') else open(sys.argv[1]);m=sys.argv[2]
def facts(l,cells):
    t=l.split(' | ',1);r=[]
    if len(t)<2: return ''
    for w in t[1].split():
        if w[0]=='(':
            a=w[1:w.index(')')].split(',')
            if a[0] in cells or a[1] in cells: r.append(w[:60])
        elif w.split(':')[0] in cells: r.append(w[:90])
    return ' '.join(r)
if m=='list':
    n=0
    for l in f:
        if l.startswith('CONTRACT'):
            w=l.split();k=int(re.search(r' rows (\d+) writes',l)[1]);n+=k;print(w[1],w[2],w[3],'rows',k,' '.join(w[4:l.split().index('writes')-2])[:90])
    print('rows in all',n)
elif m in('show','at'):
    k=sys.argv[3];cells=set(x.lstrip('0') or '0' for x in sys.argv[4:]) or {'300','773','784','787','9','86','CE','6','2','57'}
    cur=None
    for l in f:
        if l.startswith('CONTRACT'):
            w=l.split();cur=w[1]
            if m=='show' and cur==k: print(l.rstrip()[:200])
            elif m=='show' and cur is not None and int(cur)>int(k): break
        elif (m=='show' and cur==k and not l.startswith('writes')) or (m=='at' and l.startswith('node') and l.split()[2]==k):
            h=l.split(' | ',1)[0].split();print((cur+' ' if m=='at' else '')+' '.join(h[:14])[:110],'|',facts(l,cells))
