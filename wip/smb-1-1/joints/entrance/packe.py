"""packe.py NAME OUT.rlft: the chain NAME.mem of rise2 for segs.py: member 0 = all states, 1..N the pieces, then two members for every end (8057, interrupt not pending with bound 1, pending with bound 0). The rules for the
records are packm.py's (proof/room/load). Prints the `ends` for the part of a chain file and writes OUT.json: end -> member. Private, never publish; proves nothing: the checker decides."""
import sys,os,struct,json,collections
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))));from segs import opened,REC
R='$BOOKS/room/one-one-room/x/';n,out=sys.argv[1:3];A=opened(R+'s3.rlft');E=opened(R+'end-s3.rlft');ANY=2;NO=2**32-1;S_READ=22
ends=open(n+'.end','rb').read();ends=[(ends[i:i+2048],ends[i+2048:i+4096]) for i in range(0,len(ends),4096)]
L=[l.rstrip('\n').split(' ') for l in open(n+'.mem')];N=len(L);head=[int(t[0]) for t in L];slot=[int(t[1]) for t in L];to=[[int(q) for q in t[12].split(',') if q] for t in L];assert slot[0]==-1 and sum(s==-1 for s in slot)==1
todo=list(to[0]);after=set()          # heads right behind the entrance: shift registers and strobe aren't known before the next read of the joypads
while todo:
    q=todo.pop()
    if q>=0 and head[q] not in after:
        after.add(head[q])
        if L[q][3]=='4' and slot[q]==0: todo+=to[q]
# a split takes no time, so the checker wants its two children behind it: entrance, then the split pieces (parents first), then the rest
rank={}
def depth(i):
    if L[i][3]!='4': return 0
    if i not in rank: rank[i]=0;rank[i]=1+max(depth(q) for q in to[i])
    return rank[i]
sys.setrecursionlimit(10000);order=[0]+sorted((i for i in range(1,N) if L[i][3]=='4'),key=lambda i:-depth(i))+[i for i in range(1,N) if L[i][3]!='4'];place={i:k for k,i in enumerate(order)};L=[L[i] for i in order];to=[[place[q] if q>=0 else q for q in to[i]] for i in order]
recs=[];rams=[];tos=[];seen={};nr=0
def put(r,F,T):
    global nr
    b=b''.join(struct.pack('<HBB',*f) for f in F);r=list(r)
    if b not in seen: seen[b]=nr;nr+=len(F);rams.append(b)
    r[28],r[29]=seen[b],len(F)
    if r[1] in(1,2,3): r[30],r[32]=len(T),len(tos);tos.extend(T)
    recs.append(r)
z=list(A['rec'][0]);assert z[29]==0;put(z,[],[0]*z[30])
end=lambda k:N+1+2*k
for i,t in enumerate(L):
    h,s,hh,kind,pc,stop,bit=map(int,t[:7]);regs=[int(q) for w in t[7:12] for q in w.split(',')];F=[tuple(map(int,q.split(':'))) for q in t[13].split(',') if q];T=to[i];idle=pc==0x8057;inside=s!=0 and not idle
    sh=[0xFE]*4 if s>=S_READ or (s==0 and h not in after) else [0]*4;fl=[0 if inside else 1,2,ANY if s==-1 else 0,2 if inside else 0,0 if sh[0] else ANY,0]
    if any(q<0 for q in T): assert all(q<0 for q in T) and kind==1,(i,T);kind,stop=3,0x8057;T=[m for q in T for m in (end(-1-q),end(-1-q)+1)]
    else: T=[q+1 for q in T]
    if s==-1: hh-=1
    put([hh,kind,1,pc,stop,bit,1]+regs+sh+fl+[20000 if s==0 else 0,0,0,0,T[0] if kind==4 else NO,T[1] if kind==4 else 0,0],F,T)
names={};e0=E['rec'][1]
for k,(v,m) in enumerate(ends):
    F=[(c,v[c]&m[c],m[c]) for c in range(2048) if m[c] and not 0x1FD<=c<=0x1FF];w='%s%d'%({8:'control',11:'clock'}[v[0xE]],sum(x[0].startswith({8:'control',11:'clock'}[v[0xE]]) for x in names.items()))
    for pend,h in ((0,1),(1,0)): r=list(e0);r[0]=h;r[1]=1;r[23]=pend;put(r,F,[0])
    names[w]=end(k)
hd=list(A['h']);hd[8],hd[9],hd[11]=len(recs),nr,len(tos);hd[4]=1;hd[5]=0;pot=A['b'][A['pots'][0]:A['pots'][0]+(A['pots'][1]-A['pots'][0])//len(A['rec'])]
with open(out,'wb') as f:
    f.write(struct.pack('<4sHHIIIIIIIIII16s',*hd)+A['goals']+b''.join(struct.pack(REC,*r) for r in recs))
    for b in rams: f.write(b)
    f.write(struct.pack('<%dI'%len(tos),*tos)+pot*len(recs))
json.dump(names,open(out[:-5]+'.json','w'),indent=1);print('%d members, %d facts, %.0f MB; bound at the entrance %d; ends %s'%(len(recs),nr,os.path.getsize(out)/1e6,recs[1][0],names))
json.dump([[int(t[0]),int(t[1]),int(t[2])] for t in L],open(n+'.where.json','w'))
