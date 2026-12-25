# widen.py PART: puts the values of the lines "table broken" of D/PART.out into widen.txt
import sys,re,os
D=os.environ.get('INTRO_D','$TMP/intro');H=os.path.dirname(os.path.abspath(__file__));P=sys.argv[1];n=0
with open(H+'/widen.txt','a') as f:
    for l in open(D+'/%s.out'%P,errors='replace'):
        z=re.search(r'(?:table broken at \w+ byte (\w+) \{([^}]*)\}|start row: byte (\w+) has values outside the table: (\S+))',l)
        if not z: continue
        c=int(z[1] or z[3],16);m=0
        for x in (z[2] or z[4]).split(','):
            a,b=(x.split('-')+[x])[:2];m|=sum(1<<v for v in range(int(a,16),int(b,16)+1))
        f.write('%s %d %x\n'%(P,c,m));n+=1;print('%s %04X {%s}'%(P,c,z[2] or z[4]))
print(n,'lines')
