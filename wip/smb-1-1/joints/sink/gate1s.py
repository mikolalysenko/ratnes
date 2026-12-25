"""onegate.py BOOK-frames.rltj IMAGE.nes OUTFOLDER: one section alone at the proved checker, with a real acceptance. Proves nothing itself: the checker decides.
All rows of the section's gate (every frame start, every start row) are served and nobody enters: so what is checked is that every contract is right, that every row fits its contract, and that every exit fits a row of the gate or a member that promises nothing.
The claim is the largest that all exits to members allow. The prefix is p152 (power-on to the start of 1-1); behind it stands the opening of the gates agent's one-section-1.rlft (one real step, --remaining 1; 0 is refused by ring.rt header()) and members that promise nothing. Also sets missing owners (see owners())."""
import sys,os,json,struct,collections,shutil,hashlib,copy
sys.dont_write_bytecode=True;sys.path[:0]=['$WORK/tools',os.path.expanduser('$REPO')]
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
def opening(most,p='$BOOKS/gates/one-section-1.rlft'):
    """(goals, members 0 to 9) of that file: 0 all states, 1 and 2 from the marked point to 8057, 3 and 5 idle until the next frame, 4 and 6 to 9 promise nothing. Its member 10 (a new start) is left out: no exit of the section goes there."""
    b=open(p,'rb').read();h=struct.unpack_from('<4sHHIIIIIIIIII16s',b,0);ng,n,nr,nd,nt=h[7:12];assert nd==0;goals=[struct.unpack_from('<HBB',b,64+4*i) for i in range(ng)];at=64+4*ng;r=at+56*n;t=r+4*nr;assert b[t+4*nt:]==pack_pot_v3(pot_v3())*n;to=struct.unpack_from('<%dI'%nt,b,t);out=[]
    for i in range(10):
        q=struct.unpack_from('<IBBHHBB14B6BIIHHIII',b,at+56*i);two=lambda k:(q[k],q[k+1]);w=q[27:34];ram=[struct.unpack_from('<HBB',b,r+4*(w[1]+j)) for j in range(w[2])]
        out.append(member_rec(h=q[0],kind=q[1],pc=q[3] if q[2] else None,stop_pc=q[4],split_bit=q[5],started=q[6],a=two(7),x=two(9),y=two(11),s=two(13),p=two(15),shift0=two(17),shift1=two(19),nmi_enabled=q[21],vblank=q[22],nmi_pending=q[23],nmi_inhibit=q[24],strobe=q[25],dmc_active=q[26],min_until_tick=w[0],ram=ram,default_targets=list(to[w[5]:w[5]+w[3]]) if q[1] else (),aux0=w[4],aux1=0))
    assert most<len(out) and all(t<len(out) for m in out for t in m['default_targets']);return goals,out
# coins: what differs between the two books: controls (false fact in a start row, changed game) and the names of the ways out
CLOCK=dict(changes=[('start-06DE',(0,0x6DE,0x50)),('start-0759',(0,0x759,2))],
 images=[('game-B787',0xB786,bytes([0xA9,0x18]),bytes([0xA9,0x17])),('game-8F8B',0x8F8A,bytes([0xA9,9]),bytes([0xA9,8])),('game-B78E',0xB78D,bytes([0xA9,0xFF]),bytes([0xA9,0xFE]))],name=lambda V:'side pipe' if V[0x752]==4 and V[0x772]==1 else 'other')
SINK=dict(add=[(0x6DE,240)],changes=[('start-06DE',(0,0x6DE,0x2F))],images=[('game-B20F',0xB20E,bytes([0xD0,0x0E]),bytes([0xD0,0x00])),('game-B20B',0xB20B,bytes([0xCE,0xDE,6]),bytes([0xEA,0xEA,0xEA]))],name=lambda V:'loading' if V[0x772]==1 else 'border')
SETS=dict(sink=SINK,first=dict(add=[(0x725,24*400)],changes=[],images=[],name=lambda V:text(V[0xE])),pipe=dict(changes=[('start-06DE',(0,0x6DE,0x50)),('start-0759',(0,0x759,2)),('start-0752',(0,0x752,2))],images=[('game-B20B',0xB20B,bytes([0xCE,0xDE,6]),bytes([0xEA,0xEA,0xEA])),('game-91E3',0x91E3,bytes([0xA9,3]),bytes([0xA9,2]))],name=lambda V:'side pipe' if V[0x752]==4 and V[0x772]==1 else 'lost life'),
 clock=CLOCK,up=dict(changes=[('start-00CE',(0,0xCE,0x90)),('start-0739',(0,0x739,3)),('start-0087',(0,0x87,0x40))],images=[('game-B0A0',0xB0A0,bytes([0xA9,0xFF]),bytes([0xA9,0xFE])),('game-C765',0xC765,None,bytes([0xEA,0xEA]))],name=lambda V:{1<<8:'control',1<<11:'clock at 000'}.get(V[0xE],'other')))
def ram(y): return y.st.ram
def main(src,img,out,which):
    CHANGES,IMAGES,label=SETS[which]['changes'],SETS[which]['images'],SETS[which]['name']
    x=os.path.abspath(out)+'/x/';os.makedirs(x,exist_ok=True);assert not os.path.exists(x+'book.rltj'),'the folder is in use';shutil.copyfile(src,x+'own.rltj');print('owner added for',['%04X'%c for c in owners(x+'own.rltj')])
    for cell,add in SETS[which].get('add',[]):      # a constant on a price list: a gate has to promise more than nothing, and some ways out come early; the differences of the prices stay as they are
        f=dict(Gate(0,x+'own.rltj',False).B.terms)[cell];bk=open(x+'own.rltj','rb').read();old=struct.pack('<H256I',cell,*f);assert bk[:12000].count(old)==1;open(x+'own.rltj','wb').write(bk[:12000].replace(old,struct.pack('<H256I',cell,*[y+add for y in f]))+bk[12000:])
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
        if change: r,c,v=change;rr[r].st.ram=dict(rr[r].st.ram);rr[r].st.ram[c]=(v,255);rr[r].ones=[(p,q) for p,q in rr[r].ones if p!=c]
        if change: w=rr[r];w.tail=w.tail[:4]+b''.join(struct.pack('<H',len(l))+b''.join(struct.pack(t,*z) for z in l) for t,l in(('<HI',w.ones),('<HHI',w.twos),('<II',w.caps)))      # packed() copies the old tail: without this line a change of sets, links or limits never reaches the file
        z=[struct.pack('<H',len(B.terms))]+[struct.pack('<H256I',c,*f) for c,f in B.terms]+[struct.pack('<IQ',d,claim),table_bytes(B),struct.pack('<I',len(rr))];o={}
        for r in rr: z.append(packed(r,o));o=r.st.ram
        return gates_bytes([b''.join(z)],[])
    goals,ms=opening(max(t for i,v,t in members))
    open(x+'opening.rlft','wb').write(pack_cert_v3(0,goals,ms,[pot_v3() for _ in ms],all_states_idx=0,wait_for_start=True,require_dmc_silent=True,max_nodes=63000,prg_len=32768));shutil.copyfile(img,x+'image.nes')
    S='file:$BOOKS/dress/s5c/x/';sha=hashlib.sha256(open(img,'rb').read()[16:16+32768]).hexdigest()
    args=[S+'p152-meta.rlft','--blocks',S+'p152-pages.rblk','--jobs','1','--via','0770&FF=01,0772&FF=02,075F&FF=00,075C&FF=00','--via-delay','152','--segment','file:'+x+'opening.rlft','--remaining','1','--gates','0','file:'+x+'gate.rlg','--gate-joint','file:'+x+'book.rltj',
        '--expect-shifts','any','--expect-clock','from-start','--expect-flags','3','--expect-dmc-silent','1','--expect-prg-len','32768','--expect-goals','075F&FF=07,0770&FF=02','--expect-prg-sha256',sha]
    cases=[dict(name='section',image=x+'image.nes',args=args,want='accept',why='one section alone: all contracts, all rows of its gate and their exits; image '+sha[:8])]
    def more(nm,why,rlg=None,img_=None,book=None):
        a=list(args)
        if (rlg is None or rlg==open(x+'gate.rlg','rb').read()) and (book is None or book==open(x+'book.rltj','rb').read()) and (img_ is None or img_==rom): sys.exit('control %s is the accepted version, byte for byte: it tests nothing'%nm)
        if book is not None: open(x+nm+'.rltj','wb').write(book);a[a.index('file:'+x+'book.rltj')]='file:'+x+nm+'.rltj'
        if rlg is not None: open(x+nm+'.rlg','wb').write(rlg);a[a.index('file:'+x+'gate.rlg')]='file:'+x+nm+'.rlg'
        if img_ is not None: open(x+nm+'.nes','wb').write(img_);a[a.index(sha)]=hashlib.sha256(img_[16:16+32768]).hexdigest()
        cases.append(dict(name=nm,image=x+(nm if img_ is not None else 'image')+'.nes',args=a,want='reject',why=why))
    assert gate(most-low)==open(x+'gate.rlg','rb').read();more('more','CONTROL the claim one higher',gate(most-low+1))
    for nm,c in CHANGES: more(nm,'CONTROL one false fact in a start row: row %d, %04X = %02X'%c,gate(most-low,c))
    rom=open(img,'rb').read()
    for nm,p,old_,new_ in IMAGES: k=16+p-0x8000;old_=old_ or rom[k:k+len(new_)];assert rom[k:k+len(old_)]==old_,(nm,rom[k:k+4].hex());more(nm,'CONTROL changed game: %04X %s instead of %s'%(p,new_.hex(),old_.hex()),None,rom[:k]+new_+rom[k+len(new_):])
    if which=='clock':
        # one unit too much in the price list of one digit, for one value, in the book and in its gate
        for c,v in ((0x7F9,5),(0x7FA,0),(0x787,24)):
            f=dict(B.terms)[c];old=struct.pack('<H256I',c,*f);new=struct.pack('<H256I',c,*[y+(i==v) for i,y in enumerate(f)]);bk=open(x+'book.rltj','rb').read();gt=gate(most-low);assert bk[:12000].count(old)==1 and gt.count(old)==1
            more('price-%04X'%c,'CONTROL the price list of %04X counts one unit too much for the value %02X'%(c,v),gt.replace(old,new),None,bk[:12000].replace(old,new)+bk[12000:])
        # the link between the digits said too widely, in the book and in its gate: hundreds 4 with one value more of the tens or ones
        form=lambda q,four:b''.join((sum(1<<z for z in (four if v==4 else range(10))) if v<5 else 0).to_bytes(32,'little') for v in range(256))
        for q,four,add in ((0x7F9,(0,),3),(0x7FA,(0,1),5)):
            old=form(q,four);new=form(q,four+(add,));bk=open(x+'book.rltj','rb').read();gt=gate(most-low);n=(bk.count(old),gt.count(old))
            if n==(1,1): more('link-%04X'%q,'CONTROL the link says that %04X may also be %02X while 07F8 = 04'%(q,add),gt.replace(old,new),None,bk.replace(old,new))
            else: print('no link for %04X in the book:'%q,n)
    json.dump(cases,open(x+'cases.json','w'),indent=1);open(x+'stubs.json','w').write('[]');return
    json.dump([dict(name='section',image=x+'image.nes',args=args,want='accept',why='one section alone: all contracts, all rows of its gate and their exits; image '+sha[:8])],open(x+'cases.json','w'),indent=1);open(x+'stubs.json','w').write('[]')
if __name__=='__main__': main(*sys.argv[1:5])
