"""gate_controls.py BOOK-frames.rltj IMAGE.nes OUTFOLDER pipe: one section alone for the proved checker, and controls that it has to refuse. Decides nothing itself.
All rows of the section's gate (every frame start, every start row) are served and nobody enters: so what is checked is that every contract is right, that every row fits its contract and that every way out fits a row of the gate or a member that promises nothing.
The claim is the largest that all ways out to such members allow. Needs in the environment: CHAIN_TOOLS (folder with links.py, gates.py, chainfile.py, gatefile.py of the joining work), RATNES (a checkout), OPENING (a one-step opening certificate), PREFIX (folder of the certificate from power-on to the start of 1-1).
Every control file is compared with the accepted one; if they are the same the script stops.
Writes OUTFOLDER/x/cases.json: name, image, arguments of liftcheck, accept or reject."""
import sys,os,json,struct,collections,shutil,hashlib,copy
sys.dont_write_bytecode=True;sys.path[:0]=[os.environ['CHAIN_TOOLS'],os.environ['RATNES']]
from links import *
from gates import value_sets
from chainfile import Gate,settle,table_bytes
from gatefile import name,packed,with_g,gates_bytes,bond_bytes
from tests.test_lift_v3 import pack_cert_v3,pot_v3,pack_pot_v3
from tests.test_liftcheck import KIND_ZERO,TB_TRUE,all_states_member,member_rec
def owners(path):
    """sets the owner bit of every byte that has a set in the table but no owner, in place"""
    b=bytearray(open(path,'rb').read());at=4
    def u(n):
        nonlocal at
        v=int.from_bytes(b[at:at+n],'little');at+=n;return v
    form=u(4);kd=form-4 if form>4 else form;n=u(2);at+=1026*n;at+=4;n=u(4);sets=[int.from_bytes(b[at+32*i:at+32*i+32],'little') for i in range(n)];at+=32*n;n=u(4);at+=8192*n;kinds=struct.unpack_from('<2048I',b,at);at+=8192;n=u(2);at+=8*n
    if kd==3:
        n=u(4);at+=1024*n
        for _ in range(u(4)): n=u(2);at+=6*n
    assert u(2)==1;miss=[c for c in range(2048) if sets[kinds[c]]!=FULL and not b[at+(c>>3)]>>(c&7)&1]
    for c in miss: b[at+(c>>3)]|=1<<(c&7)
    if miss: open(path,'wb').write(b)
    return miss
def opening(most,p=os.environ.get('OPENING','one-section-1.rlft')):
    """(goals, members 0 to 9) of that file: 0 all states, 1 and 2 from the marked point to 8057, 3 and 5 idle until the next frame, 4 and 6 to 9 promise nothing. Its member 10 (a new start) is left out: no exit of the section goes there."""
    b=open(p,'rb').read();h=struct.unpack_from('<4sHHIIIIIIIIII16s',b,0);ng,n,nr,nd,nt=h[7:12];assert nd==0;goals=[struct.unpack_from('<HBB',b,64+4*i) for i in range(ng)];at=64+4*ng;r=at+56*n;t=r+4*nr;assert b[t+4*nt:]==pack_pot_v3(pot_v3())*n;to=struct.unpack_from('<%dI'%nt,b,t);out=[]
    for i in range(10):
        q=struct.unpack_from('<IBBHHBB14B6BIIHHIII',b,at+56*i);two=lambda k:(q[k],q[k+1]);w=q[27:34];ram=[struct.unpack_from('<HBB',b,r+4*(w[1]+j)) for j in range(w[2])]
        out.append(member_rec(h=q[0],kind=q[1],pc=q[3] if q[2] else None,stop_pc=q[4],split_bit=q[5],started=q[6],a=two(7),x=two(9),y=two(11),s=two(13),p=two(15),shift0=two(17),shift1=two(19),nmi_enabled=q[21],vblank=q[22],nmi_pending=q[23],nmi_inhibit=q[24],strobe=q[25],dmc_active=q[26],min_until_tick=w[0],ram=ram,default_targets=list(to[w[5]:w[5]+w[3]]) if q[1] else (),aux0=w[4],aux1=0))
    assert most<len(out) and all(t<len(out) for m in out for t in m['default_targets']);return goals,out
# controls that the checker has to refuse: false facts in a start row, changes of the game (address, new bytes)
SETS=dict(pipe=dict(changes=[('start-06DE',(0,0x6DE,0x50)),('start-0759',(0,0x759,2)),('start-0752',(0,0x752,2))],images=[('no-sinking',0xB20B,None,bytes([0xEA,0xEA,0xEA])),('play-state-02',0x91E3,None,bytes([0xA9,2])),('coin-stays',0xDE20,None,bytes([0xEA,0xEA])),('coin-15-bytes',0x8EFB,None,bytes([3]))],name=lambda V:'side pipe' if V[0x752]==4 and V[0x772]==1 else 'lost life'))
LOWER=[('limit-S5','S5'),('limit-S7','S7'),('limit-P5','P5'),('limit-P6','P6'),('limit-U','U'),('limit-V','V'),('limit-R0','R0'),('limit-Z5','Z5'),('limit-Y9','Y9')]
def ram(y): return y.st.ram
def main(src,img,out,which):
    CHANGES,IMAGES,label=SETS[which]['changes'],SETS[which]['images'],SETS[which]['name']
    x=os.path.abspath(out)+'/x/';os.makedirs(x,exist_ok=True);assert not os.path.exists(x+'book.rltj'),'the folder is in use';shutil.copyfile(src,x+'own.rltj');print('owner added for',['%04X'%c for c in owners(x+'own.rltj')])
    g=Gate(0,x+'own.rltj',False);B=g.B;d=B.d;ways=[];members=[];n=collections.Counter()
    g.bonds=[(i,root,[4 if t in (2,3) else t for t in to]) for i,root,to in g.bonds]      # fall: the ends lead to member 4, which is any state and promises nothing (member 2 of this opening is one fixed state)
    for i,root,to in g.bonds:
        e=B.pacts[root][0]
        for y,t in zip(B.exits(root),to):
            if isinstance(t,tuple): ways.append(((0,i),t,y.g-e.g));n['rows of the gate']+=1
            else: members.append((i,y.g-e.g+B.low(y.st,y.ones),t));n['member %d'%t]+=1
    g.enters=[(0,i) for i in range(len(g.rows))];G,ring=settle([g],ways);g.enters=[]
    kinds=collections.defaultdict(list)
    for i,root,to in g.bonds:
        e=B.pacts[root][0]
        for y,t in zip(B.exits(root),to):
            if not isinstance(t,tuple): kinds[label(value_sets(B,y))].append((y.g-e.g+B.low(y.st,y.ones)+G[0,i],i))
    print('ends, lowest (g + price):',{k:(min(v),len(v)) for k,v in kinds.items()},'g of the rows',{i:G[0,i] for i in range(len(g.rows))})
    if ring: sys.exit('no prices: the circle of rows %s gains'%ring)
    assert len(G)==len(g.rows);low=min(G.values());most=min(d+v+G[0,i] for i,v,t in members);rows=[with_g(r,G[0,i]-low) for i,r in enumerate(g.rows)];print('%d rows, %d contracts, %d bonds, exits to'%(len(rows),len(B.pacts),len(g.bonds)),dict(n),'| claim',most-low,'g up to',max(G.values())-low)
    assert most-low>0;b=[struct.pack('<H',len(B.terms))]+[struct.pack('<H256I',c,*f) for c,f in B.terms]+[struct.pack('<IQ',d,most-low),table_bytes(B),struct.pack('<I',len(rows))];old={}
    for r in rows: b.append(packed(r,old));old=r.st.ram
    open(x+'gate.rlg','wb').write(gates_bytes([b''.join(b)],[]));was=bond_bytes([(m,r,to) for m,(r,to) in B.bonds.items()]);a=B.end-len(was);assert bytes(B.b[a:B.end])==was
    new=bond_bytes([(name(0,i),root,[name(0,t[1]) if isinstance(t,tuple) else t for t in to]) for i,root,to in g.bonds]);open(x+'book.rltj','wb').write(bytes(B.b[:a])+new+bytes(B.b[B.end:]))
    def gate(claim,change=None):      # the same gate with another claim or with one false fact in one row: change = (row, cell, value)
        rr=copy.deepcopy([with_g(r,G[0,i]-low) for i,r in enumerate(g.rows)])      # copies: the rows share their states with the book
        if change and change[0]=='cap': _,r,q=change;rr[r].caps=[(p,l-1 if p==q else l) for p,l in rr[r].caps]
        elif change and change[0]=='set': _,r,c,p2=change;rr[r].ones=[(a,p2 if a==c else q) for a,q in rr[r].ones]
        elif change: r,c,v=change;rr[r].st.ram=dict(rr[r].st.ram);rr[r].st.ram[c]=(v,255);rr[r].ones=[(p,q) for p,q in rr[r].ones if p!=c]
        if change:      # packed() copies the row's own bytes (r.tail), so a changed limit or set has to be written there
            r=rr[change[1] if change[0] in('cap','set') else change[0]];was_=r.tail
            r.tail=struct.pack('<IH',r.g,len(r.ones))+b''.join(struct.pack('<HI',*q) for q in r.ones)+struct.pack('<H',len(r.twos))+b''.join(struct.pack('<HHI',*q) for q in r.twos)+struct.pack('<H',len(r.caps))+b''.join(struct.pack('<II',*q) for q in r.caps)
            assert (r.tail!=was_) or change[0] not in('cap','set'),change
        z=[struct.pack('<H',len(B.terms))]+[struct.pack('<H256I',c,*f) for c,f in B.terms]+[struct.pack('<IQ',d,claim),table_bytes(B),struct.pack('<I',len(rr))];o={}
        for r in rr: z.append(packed(r,o));o=r.st.ram
        return gates_bytes([b''.join(z)],[])
    goals,ms=opening(max(t for i,v,t in members))
    open(x+'opening.rlft','wb').write(pack_cert_v3(0,goals,ms,[pot_v3() for _ in ms],all_states_idx=0,wait_for_start=True,require_dmc_silent=True,max_nodes=63000,prg_len=32768));shutil.copyfile(img,x+'image.nes')
    S='file:'+os.environ['PREFIX']+'/';sha=hashlib.sha256(open(img,'rb').read()[16:16+32768]).hexdigest()
    args=[S+'p152-meta.rlft','--blocks',S+'p152-pages.rblk','--jobs','1','--via','0770&FF=01,0772&FF=02,075F&FF=00,075C&FF=00','--via-delay','152','--segment','file:'+x+'opening.rlft','--remaining','1','--gates','0','file:'+x+'gate.rlg','--gate-joint','file:'+x+'book.rltj',
        '--expect-shifts','any','--expect-clock','from-start','--expect-flags','3','--expect-dmc-silent','1','--expect-prg-len','32768','--expect-goals','075F&FF=07,0770&FF=02','--expect-prg-sha256',sha]
    cases=[dict(name='section',image=x+'image.nes',args=args,want='accept',why='one section alone: all contracts, all rows of its gate and their exits; image '+sha[:8])]
    def more(nm,why,rlg=None,img_=None):
        a=list(args)
        assert rlg is None or rlg!=open(x+'gate.rlg','rb').read(),'no control: the same file as the accepted gate, '+nm
        if rlg is not None: open(x+nm+'.rlg','wb').write(rlg);a[a.index('file:'+x+'gate.rlg')]='file:'+x+nm+'.rlg'
        if img_ is not None: open(x+nm+'.nes','wb').write(img_);a[a.index(sha)]=hashlib.sha256(img_[16:16+32768]).hexdigest()
        cases.append(dict(name=nm,image=x+(nm if img_ is not None else 'image')+'.nes',args=a,want='reject',why=why))
    assert gate(most-low)==open(x+'gate.rlg','rb').read();more('more','CONTROL the claim one higher',gate(most-low+1))
    for nm,c in CHANGES: more(nm,'CONTROL one false fact in a start row: row %d, %04X = %02X'%c,gate(most-low,c))
    names=[l.split()[1] for l in open(src.replace('-frames.rltj','.cfg')) if l.startswith('psum ')]
    # limits: a row and a sum where some way out needs the full limit (its own limit and the largest value that its sets allow are both not below the row's limit); lowered by one the row has to be refused
    top=collections.defaultdict(list);all_=collections.Counter();long=[]
    for i,root,to in g.bonds:
        for y,t in zip(B.exits(root),to):
            if not isinstance(t,tuple): continue
            j=t[1];own=collections.defaultdict(lambda:1<<60)
            for q,l in y.caps: own[q]=min(own[q],l)
            for q,l in g.rows[j].caps:
                all_[q]+=1
                if own[q]>=l and B.peak(q,y.st,y.ones)>=l: top[q].append((l,j,i))
            long.append((value_sets(B,y)[0x300],j,i))
    print('ways out that need the full limit:',' '.join('%s:%d/%d'%(names[q],len(top[q]),all_[q]) for q in sorted(all_)))
    # the checker also derives a limit from a limit on another sum (typed_gate.rt, follows()): own limit of that sum plus the most by which the one sum can lie above the other. best() is the smallest limit found that way.
    def cells(q):
        o=collections.defaultdict(list)
        for c,f in B.sums[q]: o[c].append(B.table(f))
        return o
    CELLS=[cells(q) for q in range(len(B.sums))];memo={}
    def far(q,p,V):      # the most by which sum q can lie above sum p with the value sets V
        n=0
        for c in set(CELLS[q])|set(CELLS[p]):
            k=(q,p,c,V[c])
            if k not in memo: memo[k]=max((sum(f[v] for f in CELLS[q].get(c,()))-sum(f[v] for f in CELLS[p].get(c,())) for v in vals(V[c])),default=0)
            n+=memo[k]
        return n
    def best(q,y): V=value_sets(B,y);return min([l+far(q,p,V) for p,l in y.caps]+[B.peak(q,y.st,y.ones)])
    ex={(i,t[1]):y for i,root,to in g.bonds for y,t in zip(B.exits(root),to) if isinstance(t,tuple) and any(names[p] in dict(LOWER).values() for p,_ in g.rows[t[1]].caps)}
    for nm,s_ in LOWER:
        q=names.index(s_) if s_ in names else -1
        if not top[q]: print('no control for',s_);continue
        by=collections.defaultdict(list);n=0;pick=None
        for l,i,k in sorted(top[q],reverse=True)[:400]:
            n+=1
            if best(q,ex[k,i])>=l: pick=(l,i,k);break
        if not pick: print('no control for',s_,': in',n,'ways out tried, another limit gives a smaller one');continue
        print('control for',s_,'found after',n);l,i,k=pick;more(nm,'CONTROL one limit lowered by one: row %d of %d, sum %s, %d in the file instead of %d; the way out from row %d needs it'%(i,len(g.rows),s_,l-1,l,k),gate(most-low,('cap',i,q)))
    # the length itself: in one row of the gate the set of 0300 is replaced by a set of the table without its largest value, which a way out can have
    best=None
    for v,j,k in long:
        have=[(p,B.set(p)) for c,p in g.rows[j].ones if c==0x300]
        if len(have)!=1 or not v: continue
        m=v.bit_length()-1
        for p,w in enumerate(B.sets):
            if w and not w&~have[0][1] and w!=have[0][1] and not w>>m&1 and (best is None or (m,bin(w).count('1'))>best[:2]): best=(m,bin(w).count('1'),j,k,have[0][0],p)
    print('longest list at the gate',max(value_sets(B,r)[0x300].bit_length()-1 for r in g.rows),'behind a way out',max(v.bit_length()-1 for v,_,_ in long))
    if best: m,_,j,k,p,p2=best;more('limit-0300','CONTROL the length without its largest value: row %d of %d, set of 0300 without %d (largest value left %d); the way out from row %d can have it'%(j,len(g.rows),m,B.set(p2).bit_length()-1,k),gate(most-low,('set',j,0x300,p2)))
    rom=open(img,'rb').read()
    for nm,p,old_,new_ in IMAGES: k=16+p-0x8000;old_=old_ or rom[k:k+len(new_)];assert rom[k:k+len(old_)]==old_,(nm,rom[k:k+4].hex());more(nm,'CONTROL changed game: %04X %s instead of %s'%(p,new_.hex(),old_.hex()),None,rom[:k]+new_+rom[k+len(new_):])
    json.dump(cases,open(x+'cases.json','w'),indent=1);open(x+'stubs.json','w').write('[]');return
    json.dump([dict(name='section',image=x+'image.nes',args=args,want='accept',why='one section alone: all contracts, all rows of its gate and their exits; image '+sha[:8])],open(x+'cases.json','w'),indent=1);open(x+'stubs.json','w').write('[]')
if __name__=='__main__': main(*sys.argv[1:5])
