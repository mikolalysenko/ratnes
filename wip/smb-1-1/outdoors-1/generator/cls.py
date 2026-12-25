# cls.py CFG CELL.. : the classes that look at these cells, with their ranges, conditions and variants
import sys
REG={2048:'A',2049:'X',2050:'Y'};R2={'A':2048,'X':2049,'Y':2050}
def sh(h):
    m=int(h,16);v=[i for i in range(256) if m>>i&1];o=[];i=0
    while i<len(v):
        j=i
        while j+1<len(v) and v[j+1]==v[j]+1: j+=1
        o.append('%02X'%v[i] if i==j else '%02X-%02X'%(v[i],v[j]));i=j+1
    return ','.join(o) or '-'
def nm(c): return REG.get(c,'%03X'%c)
def load(f):
    K=[];only={};act={};varc={};main=[];con={}
    for l in open(f):
        w=l.split()
        if not w: continue
        if w[0]=='class':
            e,n=map(int,w[2:4]);at=list(map(int,w[4+n:]));K.append((int(w[1]),e,w[4:4+n],[(at[i],at[i+1]) for i in range(0,len(at),2)]))
        elif w[0]=='only': only.setdefault(int(w[1]),[]).append((int(w[2]),sh(w[3])))
        elif w[0]=='act': act.setdefault(int(w[1]),[]).append([int(x) for x in w[2:]])
        elif w[0]=='variant':
            for k in w[2:]: varc.setdefault(int(k),[]).append('%04X'%int(w[1]))
        elif w[0]=='conclass':
            for k in w[2:]: con.setdefault(int(k),[]).append('%04X'%int(w[1]))
        elif w[0]=='mainclass': main+=list(map(int,w[1:]))
    return K,only,act,varc,main,con
if __name__=='__main__':
    K,only,act,varc,main,con=load(sys.argv[1]);want=[R2[x] if x in R2 else int(x,16) for x in sys.argv[2:]]
    for k,(c,e,s,a) in enumerate(K):
        if c in want: print(k,nm(c),'exact' if e else '|'.join(sh(x) for x in s)[:120],' '.join('%04X-%04X'%x if x[0]!=x[1] else '%04X'%x[0] for x in a[:9]),'(%d ranges)'%len(a) if len(a)>9 else '','only '+str([(nm(q),z) for q,z in only[k]]) if k in only else '','var '+' '.join(varc[k][:8]) if k in varc else '','con '+' '.join(con[k][:8]) if k in con else '','MAIN' if k in main else '')
