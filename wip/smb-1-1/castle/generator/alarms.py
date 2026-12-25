# alarms.py OUT ..: the places where a store left a claimed set, one line per instruction: how many cells, which values
import sys,re,collections
for f in sys.argv[1:]:
    A=collections.OrderedDict();other=[]
    for l in open(f,errors='replace'):
        m=re.match(r'\s*(table|pair) broken at ([0-9A-F]{4}) (?:byte )?(\S+)(.*)',l)
        if m: A.setdefault((m[1],m[2]),[]).append((m[3],m[4].strip()))
        else: other.append(l.rstrip())
    print('==',f,len(A),'places')
    for (k,p),v in A.items():
        cs=sorted({c for c,_ in v});vs=sorted({x for _,x in v})
        print(' ',k,p,len(cs),'cells',cs[0],'..',cs[-1],'|',' ; '.join(vs)[:160])
    print('\n'.join(x[:300] for x in other if not x.startswith('  widen') )[-2500:])
