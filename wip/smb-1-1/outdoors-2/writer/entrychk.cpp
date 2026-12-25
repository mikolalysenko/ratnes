// entrychk BOOK.rltj [N [IMAGE]]: reads a joint book the way liftcheck does and repeats, for every contract, the comparison of its
// entry with its first row (typed_side.rt pact_ok: stray, price, typed_step::meets with BY_ROW). liftcheck reports a
// failure there as "contract entry or return PC/SP" at row 0 and says no more. Also: do the bonds name contracts that exist.
// With the image as third argument also every RTI (the end of a frame) and the up to eight instructions before it that leave RAM alone: for each value of a byte that the row splits, is there an
// exit or a row of the contract that can take it. An exit that asks for bits of a byte which the row knows only as a set, and does
// not split, can't: the checker takes bits from exact values only. liftcheck reports that as "successor without a row".
// And every call of a contract with an exit outside the table (goal): does the caller's exit there promise only what can be shown.
// No proof, a helper: what it says about a book has no weight, liftcheck decides.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <string>
#include <set>
#include <map>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
using namespace std;typedef unsigned char u8;typedef unsigned short u16;typedef unsigned u32;typedef unsigned long long u64;
static const u8*B;static size_t N,at;static bool over=false;
static u8 b1(){if(at>=N){over=true;return 0;}return B[at++];}static u16 b2(){u16 l=b1();return l|b1()<<8;}static u32 b4(){u32 l=b2();return l|(u32)b2()<<16;}
struct Bt{u8 v,m;};struct One{u16 c;u32 p;};struct Two{u16 c,d;u32 r;};struct Cap{u32 q,most;};struct Load{u16 a;u32 f;};
struct St{Bt a,x,y,s,p;u16 pc;u8 known;u8 tb[5];Bt sh0,sh1;u8 dmc;u32 wait;Bt ram[2048];};
struct Row{St st;u32 g;vector<One> ones;vector<Two> twos;vector<Cap> caps;};
static const u8*sets_,*rels_;static u32 nsets,nrels;static vector<u32> kinds,weights;static vector<Two> pairs;static vector<vector<Load>> sums;static bool summed;static u32 nweights;
static Bt bt(){Bt b;b.v=b1();b.m=b1();return b;}
static void ones(vector<One>&o){o.clear();int n=b2();while(n-->0){One x;x.c=b2();x.p=b4();o.push_back(x);}}
static void twos(vector<Two>&o){o.clear();int n=b2();while(n-->0){Two x;x.c=b2();x.d=b2();x.r=b4();o.push_back(x);}}
static void state(St&s){s.a=bt();s.x=bt();s.y=bt();s.s=bt();s.p=bt();s.pc=b2();s.known=b1()==1;for(auto&t:s.tb)t=b1();s.sh0=bt();s.sh1=bt();s.dmc=b1();s.wait=b4();int n=b2();while(n-->0){int a=b2();Bt v=bt();if(a<2048)s.ram[a]=v;}}
static void row(Row&r){state(r.st);r.g=b4();ones(r.ones);twos(r.twos);r.caps.clear();if(summed){int n=b2();while(n-->0){Cap c;c.q=b4();c.most=b4();r.caps.push_back(c);}}}
static bool member(u32 p,int v){return p<nsets&&sets_[(size_t)p*32+v/8]>>(v%8)&1;}
static bool related(u32 r,int v,int w){size_t i=(size_t)v*256+w;return r<nrels&&rels_[(size_t)r*8192+i/8]>>(i%8)&1;}
static Bt peek(const St&s,int c){return c<2048?s.ram[c]:c==2048?s.a:c==2049?s.x:s.y;}
static bool in(Bt b,int v){return (v&b.m)==b.v;}
static bool within(u32 p,Bt b){for(int v=0;v<256;v++)if(in(b,v)&&!member(p,v))return false;return true;}
static bool narrower(u32 p,u32 q){if(p==q)return true;for(int v=0;v<256;v++)if(member(p,v)&&!member(q,v))return false;return true;}
static bool bound(u32 r,Bt a,Bt b){for(int v=0;v<256;v++)if(in(a,v))for(int w=0;w<256;w++)if(in(b,w)&&!related(r,v,w))return false;return true;}
static bool subs(Bt a,Bt b){return (b.m&a.m)==a.m&&(b.v&a.m)==a.v;}   // a covers b
static bool stays(const Row&e,int c,u32 p){Bt b=peek(e.st,c);if(c<2048&&b.m!=255&&kinds[c]==p)return true;if(within(p,b))return true;if(c<2048&&b.m!=255&&narrower(kinds[c],p))return true;for(auto&u:e.ones)if(u.c==c&&narrower(u.p,p))return true;return false;}
static bool tied(const vector<Two>&ts,const St&m,const Two&f){Bt a=peek(m,f.c),b=peek(m,f.d);if(a.m==255&&b.m==255)return related(f.r,a.v,b.v);for(auto&e:ts)if(e.c==f.c&&e.d==f.d&&e.r==f.r)return true;return false;}
static bool two_ok(const Row&e,const Two&f){return tied(pairs,e.st,f)||tied(e.twos,e.st,f)||bound(f.r,peek(e.st,f.c),peek(e.st,f.d));}
static u32 weigh(u32 f,int v){return f<nweights?weights[(size_t)f*256+v]:0;}
static string setof(u32 p){string s;char b[20];int n=0;for(int v=0;v<256;v++)if(member(p,v)){int w=v;while(w<255&&member(p,w+1))w++;snprintf(b,20,w>v?"%s%02X-%02X":"%s%02X",n?",":"",v,w);if(n++<12)s+=b;v=w;}return s.size()?s:"nothing";}
static string show(Bt b){char s[20];if(b.m==255)snprintf(s,20,"%02X",b.v);else snprintf(s,20,"%02X/%02X",b.v,b.m);return s;}
static string cell(int c){char b[9];if(c==2048)return "A";if(c==2049)return "X";if(c==2050)return "Y";snprintf(b,9,"%03X",c);return b;}
static bool in(Bt b,int v);
struct Mask{u64 w[4];bool has(int v)const{return w[v>>6]>>(v&63)&1;}bool none()const{return !(w[0]|w[1]|w[2]|w[3]);}Mask operator&(const Mask&o)const{Mask r;for(int i=0;i<4;i++)r.w[i]=w[i]&o.w[i];return r;}};
static Mask setm(u32 p){Mask r;memset(&r,0,sizeof r);if(p<nsets)memcpy(r.w,sets_+(size_t)p*32,32);return r;}
static Mask cube(Bt b){Mask r;if(!b.m){memset(&r,255,sizeof r);return r;}memset(&r,0,sizeof r);if(b.m==255)r.w[b.v>>6]=1ull<<(b.v&63);else for(int v=0;v<256;v++)if(in(b,v))r.w[v>>6]|=1ull<<(v&63);return r;}
static Mask maskof(const Row&r,int c){Bt b=peek(r.st,c);Mask m=cube(b);if(c<2048&&b.m!=255)m=m&setm(kinds[c]);for(auto&u:r.ones)if(u.c==c)m=m&setm(u.p);return m;}
// the most that term z can be in the entry; everything is kept, since both speak of the same moment
static void view(const Row&e,int c,bool*o){Bt b=peek(e.st,c);for(int v=0;v<256;v++){o[v]=in(b,v);if(o[v]&&c<2048&&b.m!=255&&!member(kinds[c],v))o[v]=false;if(o[v])for(auto&u:e.ones)if(u.c==c&&!member(u.p,v))o[v]=false;}}
template<class F>static void eachv(const Mask&m,F f){for(int i=0;i<4;i++)for(u64 w=m.w[i];w;w&=w-1)f(i*64+__builtin_ctzll(w));}
static u32 most(const Row&e,const Row&r,Load z){Mask o=maskof(e,z.a);for(auto&u:r.ones)if(u.c==z.a)o=o&setm(u.p);u32 m=0;eachv(o,[&](int v){u32 w=weigh(z.f,v);if(w>m)m=w;});return m;}
static u32 least(const Row&e,Load z){u32 m=0xFFFFFFFF;eachv(maskof(e,z.a),[&](int v){u32 w=weigh(z.f,v);if(w<m)m=w;});return m;}
static bool cap_ok(const Row&e,const Row&r,const Cap&n,u64&direct){if(n.q>=sums.size())return false;auto&zs=sums[n.q];direct=0;for(auto&z:zs)direct+=most(e,r,z);if(direct<=n.most)return true;
  for(auto&o:e.caps)if(o.q<sums.size()&&sums[o.q].size()==zs.size()){auto&ys=sums[o.q];u64 pay=o.most,gain=n.most;for(size_t i=0;i<zs.size();i++){if(ys[i].a!=zs[i].a){pay+=most(e,r,zs[i]);gain+=least(e,ys[i]);continue;}if(ys[i].f==zs[i].f)continue;bool v[256];view(e,zs[i].a,v);u32 up=0,dn=0xFFFFFFFF;bool rise=false;for(int k=0;k<256;k++)if(v[k]){u32 a=weigh(ys[i].f,k),b=weigh(zs[i].f,k);if(b>a&&b-a>up)up=b-a;if(b>=a)dn=0;else if(a-b<dn)dn=a-b;}if(up)pay+=up;else gain+=dn;}if(pay<=gain)return true;}
  return false;}
static vector<string> faults(const Row&e,const Row&r){vector<string> o;char b[500];auto say=[&](const char*f,auto...a){snprintf(b,500,f,a...);o.push_back(b);};
  if(e.ones.size()&&e.ones[0].c<2048){int c=e.ones[0].c;Bt x=peek(e.st,c);if(x.m==255&&!member(kinds[c],x.v))say("the entry is marked as strayed: byte %03X is %02X, outside the table's set %s",c,x.v,setof(kinds[c]).c_str());}
  if(e.g!=r.g)say("price: %u in the entry, %u in the row (it has to be the same)",e.g,r.g);
  if(e.st.pc!=r.st.pc||e.st.known!=r.st.known)say("address: %04X in the entry, %04X in the row",e.st.pc,r.st.pc);struct{const char*n;Bt x,y;}q[]={{"A",e.st.a,r.st.a},{"X",e.st.x,r.st.x},{"Y",e.st.y,r.st.y},{"S",e.st.s,r.st.s},{"P",e.st.p,r.st.p},{"shift0",e.st.sh0,r.st.sh0},{"shift1",e.st.sh1,r.st.sh1}};for(auto&t:q)if(!subs(t.y,t.x))say("%s: %s in the entry, %s in the row",t.n,show(t.x).c_str(),show(t.y).c_str());
  const char*nm[]={"nmi enabled","vblank","nmi pending","nmi inhibit","strobe"};for(int i=0;i<5;i++)if(r.st.tb[i]!=2&&e.st.tb[i]!=r.st.tb[i])say("%s: %d in the entry, %d in the row",nm[i],e.st.tb[i],r.st.tb[i]);if(r.st.dmc!=2&&e.st.dmc!=r.st.dmc)say("dmc: %d, %d",e.st.dmc,r.st.dmc);if(e.st.wait<r.st.wait)say("wait: %u in the entry, %u in the row",e.st.wait,r.st.wait);
  for(int c=0;c<2048;c++)if(!subs(r.st.ram[c],e.st.ram[c]))say("byte %03X: %s in the entry, %s in the row",c,show(e.st.ram[c]).c_str(),show(r.st.ram[c]).c_str());
  for(int c=0;c<2048;c++)if(r.st.ram[c].m!=255&&!stays(e,c,kinds[c]))say("byte %03X: %s in the entry is outside the table's set %u: %s",c,show(e.st.ram[c]).c_str(),kinds[c],setof(kinds[c]).c_str());
  auto known=[&](const Two&f){return peek(r.st,f.c).m==255&&peek(r.st,f.d).m==255;};
  for(size_t i=0;i<pairs.size();i++)if(!known(pairs[i])&&!two_ok(e,pairs[i]))say("the table's pair %zu (%s,%s), relation %u: %s and %s in the entry don't fit it",i,cell(pairs[i].c).c_str(),cell(pairs[i].d).c_str(),pairs[i].r,show(peek(e.st,pairs[i].c)).c_str(),show(peek(e.st,pairs[i].d)).c_str());
  for(auto&u:r.ones)if(!stays(e,u.c,u.p)){string s="nothing about it";for(auto&w:e.ones)if(w.c==u.c)s="set "+to_string(w.p)+": "+setof(w.p);say("byte %s: the row says set %u: %s; the entry has %s and %s",cell(u.c).c_str(),u.p,setof(u.p).c_str(),show(peek(e.st,u.c)).c_str(),s.c_str());}
  for(auto&f:r.twos)if(!known(f)&&!two_ok(e,f)){string s="none for the two";for(auto&w:e.twos)if(w.c==f.c&&w.d==f.d)s="relation "+to_string(w.r);for(auto&w:pairs)if(w.c==f.c&&w.d==f.d)s+=", the table "+to_string(w.r);say("pair (%s,%s): the row says relation %u; the entry has %s, with %s and %s",cell(f.c).c_str(),cell(f.d).c_str(),f.r,s.c_str(),show(peek(e.st,f.c)).c_str(),show(peek(e.st,f.d)).c_str());}
  for(auto&n:r.caps){u64 d=0;if(!cap_ok(e,r,n,d)){string s="no limit on it";for(auto&w:e.caps)if(w.q==n.q)s="at most "+to_string(w.most);say("sum %u: the row says at most %u; the entry has %s, and its sets allow %llu",n.q,n.most,s.c_str(),d);}}
  return o;}
static u8 prg[32768];static bool image=false;static int op(const Row&r){return image&&r.st.pc>=0x8000?prg[r.st.pc-0x8000]:-1;}
// the length of an instruction that leaves RAM alone and goes on to the next one; 0: any other
static int plain(int p){if(p<0x8000||p>0xFFFD)return 0;int o=prg[p-0x8000],hi=prg[p-0x7FFE];switch(o){case 0x68:case 0x28:case 0xEA:case 0xAA:case 0xA8:case 0x8A:case 0x98:case 0xE8:case 0xC8:case 0xCA:case 0x88:case 0x18:case 0x38:case 0xD8:case 0xB8:case 0x0A:case 0x4A:case 0x2A:case 0x6A:return 1;
  case 0xA9:case 0xA2:case 0xA0:case 0x09:case 0x29:case 0x49:case 0x69:case 0xE9:case 0xC9:case 0xE0:case 0xC0:case 0xA5:case 0xA6:case 0xA4:case 0x05:case 0x25:case 0x45:case 0x65:case 0xE5:case 0xC5:case 0x24:return 2;case 0xAD:case 0xAE:case 0xAC:case 0x0D:case 0x2D:case 0x4D:case 0x6D:case 0xED:case 0xCD:case 0x2C:return 3;case 0x8D:case 0x8E:case 0x8C:return hi>=0x20?3:0;}return 0;}
static bool tail(int p){for(int i=0;i<8;i++){if(p>=0x8000&&prg[p-0x8000]==0x40)return true;int n=plain(p);if(!n)return false;p+=n;}return false;}   // the way to an RTI, up to eight instructions, RAM as it is
struct Back{Row r;u32 j;vector<int> cuts;int next=-1;};   // a row at an RTI (next -1), or on the way to it
static bool has(const vector<int>&v,int c){for(int x:v)if(x==c)return true;return false;}
static void masks(const Row&r,vector<Mask>&o){o.resize(2051);for(int c=0;c<2051;c++){Bt b=peek(r.st,c);o[c]=cube(b);if(c<2048&&b.m!=255)o[c]=o[c]&setm(kinds[c]);}for(auto&u:r.ones)if(u.c<2051)o[u.c]=o[u.c]&setm(u.p);}
struct Told{int c=-1;Mask m;};   // the byte that told a row from the one before it at the RTI, and what the row says about it
static bool apart(const vector<Mask>&a,const Row&o,const Row&b,int lo,int hi,int next,Told&t){if(next>=0?b.st.pc!=next:!a[lo].has(b.st.pc&255)||!a[hi].has(b.st.pc>>8))return true;const int top=next>=0?2048:2051;const Bt*x=o.st.ram,*z=b.st.ram;for(int c=0;c<2048;c+=128){unsigned d=0;for(int i=c;i<c+128;i++)d|=(x[i].v^z[i].v)&x[i].m&z[i].m;if(d){for(int i=c;i<c+128;i++)if((x[i].v^z[i].v)&x[i].m&z[i].m){t.c=i;t.m=cube(z[i]);break;}return true;}}   // bits first, then the sets of either side
  for(auto&u:o.ones)if(u.c<top){Bt y=peek(b.st,u.c);if(y.m&&(a[u.c]&cube(y)).none()){t.c=u.c;t.m=cube(y);return true;}}for(int c=2048;c<top;c++){Bt y=peek(b.st,c);if(y.m&&(a[c]&cube(y)).none()){t.c=c;t.m=cube(y);return true;}}for(auto&u:b.ones)if(u.c<top&&(a[u.c]&setm(u.p)).none()){t.c=u.c;t.m=setm(u.p);return true;}return false;}
// the values of split bytes for which every exit and row that they could go to is closed
typedef map<int,vector<u8>> Asks;   // address -> the bits that the rows and exits there ask for, all together
static int ends(const Back&b,const vector<Row>&to,int nexit,size_t con,int show,const Asks&asks,vector<Told>&told){const Row&r=b.r;if(r.st.s.m!=255)return 0;{bool all=true;const Bt L=r.st.ram[0x100+(r.st.s.v+2&255)],H=r.st.ram[0x100+(r.st.s.v+3&255)];for(auto&a:asks)if(b.next<0?in(L,a.first&255)&&in(H,a.first>>8):a.first==b.next)for(int c=0;c<(b.next>=0?2048:2051);c++)if(a.second[c]&~peek(r.st,c).m&&!has(b.cuts,c)){all=false;break;}if(all)return 0;}   // the row has them all: nothing is closed to it
  int s=r.st.s.v,lo=0x100+(s+2&255),hi=0x100+(s+3&255),n=0;vector<int> near;vector<vector<int>> lack;static vector<Mask> own;masks(r,own);
  const int top_=b.next>=0?2048:2051;for(size_t i=0;i<to.size();i++)if((b.next<0||to[i].st.pc==b.next)&&!(told[i].c>=0&&told[i].c<top_&&(own[told[i].c]&told[i].m).none())&&!apart(own,r,to[i],lo,hi,b.next,told[i])){near.push_back(i);lack.push_back({});for(int c=0;c<(b.next>=0?2048:2051);c++)if(!has(b.cuts,c)&&!subs(peek(to[i].st,c),peek(r.st,c)))lack.back().push_back(c);}
  vector<int> by=b.cuts;if(by.empty())by.push_back(0);for(int c:by)if(c<(b.next>=0?2048:2051)){vector<Mask> w;for(int i:near)w.push_back(maskof(to[i],c));for(int k=0;k<256;k++)if(own[c].has(k)){bool open=false;int shut=-1;for(size_t i=0;i<near.size()&&!open;i++){const Row&t=to[near[i]];if(!w[i].has(k)||(b.next<0&&((c==lo&&k!=(t.st.pc&255))||(c==hi&&k!=t.st.pc>>8))))continue;if(lack[i].empty())open=true;else if(shut<0)shut=i;}
    if(!open&&shut>=0){if(n++<1&&show){string l;for(size_t z=0;z<lack[shut].size()&&z<10;z++)l+=" "+cell(lack[shut][z]);printf("END contract %zu, row %u at %04X: %s = %02X leads only to %s %d at %04X, which asks for bits of %zu bytes that the row has as sets:%s\n",con,b.j,r.st.pc,cell(c).c_str(),k,near[shut]<nexit?"exit":"row",near[shut]<nexit?near[shut]:near[shut]-nexit,to[near[shut]].st.pc,lack[shut].size(),l.c_str());}}}}
  return n>0;}
// Goal exits: a called contract can end outside the table of sets (071A = 03). There the checker takes nothing from the sets that it lists, only its known bits, and from the caller what it knows of
// the bytes that the called contract doesn't write (typed_side::astray). An exit of the caller that promises more is refused, "contract call or return".
static bool strayed(const Row&x){if(x.ones.empty()||x.ones[0].c>=2048)return false;Bt b=x.st.ram[x.ones[0].c];return b.m==255&&!member(kinds[x.ones[0].c],b.v);}
static bool inside(const Mask&a,const Mask&b){for(int i=0;i<4;i++)if(a.w[i]&~b.w[i])return false;return true;}
struct Goal{vector<Row> x;vector<u8> w;};   // a contract's exits outside the table, and what it writes
static int tornat=-1;
static vector<int> bare(const Row&r,const Row&z,const vector<u8>&w,const Row&y){vector<int> no;for(size_t i=1;i<y.ones.size();i++){auto&o=y.ones[i];if(o.c<2048&&!inside(w[o.c]?cube(z.st.ram[o.c]):maskof(r,o.c),setm(o.p)))no.push_back(o.c);}for(int c=0;c<2048;c++)if(y.st.ram[c].m&&!subs(y.st.ram[c],(w[c]?z:r).st.ram[c]))no.push_back(c);return no;}
int main(int ac,char**av){if(ac<2){fprintf(stderr,"entrychk BOOK.rltj [how many to print [IMAGE]]\n");return 2;}int show_=ac>2?atoi(av[2]):20;int fd=open(av[1],O_RDONLY);struct stat sb;if(fd<0||fstat(fd,&sb)){perror(av[1]);return 2;}N=sb.st_size;if(ac>3){int g=open(av[3],O_RDONLY);u8 h[16];image=g>=0&&read(g,h,16)==16&&read(g,prg,32768)==32768;if(!image)printf("no image at %s: the ends of frames are not looked at\n",av[3]);}B=(const u8*)mmap(0,N,PROT_READ,MAP_PRIVATE,fd,0);
  if(b4()!=0x4A544C52){fprintf(stderr,"not a joint book\n");return 2;}u32 fmt=b4();if(fmt>4){fprintf(stderr,"a compact book: entrychk reads the old form (bw/oldform IN OUT)\n");return 2;}summed=fmt==3;if(fmt==1)b2();else{int n=b2();for(int i=0;i<n;i++){b2();at+=1024;}}b4();
  nsets=b4();sets_=B+at;at+=(size_t)nsets*32;nrels=b4();rels_=B+at;at+=(size_t)nrels*8192;for(int i=0;i<2048;i++)kinds.push_back(b4());twos(pairs);if(summed){nweights=b4();for(size_t i=0;i<(size_t)nweights*256;i++)weights.push_back(b4());u32 n=b4();for(u32 i=0;i<n;i++){int k=b2();vector<Load> t;while(k-->0){Load l;l.a=b2();l.f=b4();t.push_back(l);}sums.push_back(t);}}
  struct Pact{Row e;};vector<vector<Row>> ent;vector<vector<size_t>> exs;vector<vector<Goal>> goals;int ns=b2();static Row r;for(int s=0;s<ns&&!over;s++){at+=256+(pairs.size()+7)/8;u32 n=b4();ent.push_back({});exs.push_back({});goals.push_back({});St last;memset(&last,0,sizeof last);for(u32 i=0;i<n&&!over;i++){r.st=last;row(r);last=r.st;ent[s].push_back(r);goals[s].push_back({});Goal&gl=goals[s].back();int k=b2();gl.w.resize(2048);for(int z=0;z<k;z++){int a=b2();if(a<2048)gl.w[a]=1;}ones(r.ones);exs[s].push_back(at);k=b2();while(k-->0){r.st=last;row(r);if(strayed(r))gl.x.push_back(r);}if(gl.x.empty())vector<u8>().swap(gl.w);}}
  u32 nb=b4();int badbond=0;for(u32 i=0;i<nb&&!over;i++){u32 m=b4();for(int s=0;s<ns;s++){u32 c=b4();if(c>=ent[s].size())printf("bond of member %u: contract %u of book %d does not exist\n",m,c,s),badbond++;else if(i<6)printf("bond of member %u: book %d, contract %u at %04X\n",m,s,c,ent[s][c].st.pc);}int k=b2();at+=4*(size_t)k;}
  if(over){printf("the file ends too early\n");return 2;}int bad=0;int shut=0,shutc=0,torn=0,tornc=0;u64 rows=0;for(int s=0;s<ns;s++)for(size_t i=0;i<ent[s].size();i++){Row&e=ent[s][i];u32 n=b4();r.st=e.st;vector<string> o;vector<Back> back;const size_t from=at;for(u32 j=0;j<n&&!over;j++){row(r);u32 call=b4();int k=b1();if(call&&call<=goals[s].size())for(auto&z:goals[s][call-1].x){vector<int> best;bool any=false;for(auto&y:goals[s][i].x)if(y.st.pc==z.st.pc){auto no=bare(r,z,goals[s][call-1].w,y);if(!any||no.size()<best.size())best=no;any=true;if(no.empty())break;}if(any&&best.empty())continue;if(!torn++||(tornc<show_&&tornat!=(int)i)){string l;for(size_t q=0;q<best.size()&&q<10;q++)l+=" "+cell(best[q]);printf("GOAL contract %zu, row %u at %04X calls contract %u, which can end at %04X outside the table: %s%s\n",i,j,r.st.pc,call-1,z.st.pc,any?"the caller's exit promises what can't be shown there, bytes":"the caller has no such exit",l.c_str());}if(tornat!=(int)i){tornat=i;tornc++;}}if(!call&&image&&r.st.pc>=0x8000&&tail(r.st.pc)){Back b;b.r=r;b.j=j;b.next=op(r)==0x40?-1:r.st.pc+plain(r.st.pc);size_t w=at;for(int z=0;z<k;z++)b.cuts.push_back(b2());at=w;back.push_back(b);}at+=2*k;if(!j){o=faults(e,r);if(call)o.push_back("the first row is a call, it has to be a step");}}if(!n)o.push_back("no rows");if(back.size()&&!over){const size_t keep=at;vector<Row> to;at=exs[s][i];int k=b2();while(k-->0){r.st=e.st;row(r);to.push_back(r);}const int nx=to.size();set<int> pcs;for(auto&b:back)if(b.next>=0)pcs.insert(b.next);else if(b.r.st.s.m==255){int q=b.r.st.s.v;Bt l=b.r.st.ram[0x100+(q+2&255)],h=b.r.st.ram[0x100+(q+3&255)];bool lv[256],hv[256];view(b.r,0x100+(q+2&255),lv);view(b.r,0x100+(q+3&255),hv);for(int x=0;x<256;x++)if(hv[x])for(int y=0;y<256;y++)if(lv[y])pcs.insert(x<<8|y);}
    at=from;r.st=e.st;for(u32 j=0;j<n;j++){row(r);b4();int q=b1();at+=2*q;if(pcs.count(r.st.pc))to.push_back(r);}at=keep;Asks asks;for(auto&t:to){auto&a=asks[t.st.pc];if(a.empty())a.resize(2051);for(int c=0;c<2051;c++)a[c]|=peek(t.st,c).m;}int was=shut;vector<Told> told(to.size());for(auto&b:back)shut+=ends(b,to,nx,i,shut<show_,asks,told);shutc+=shut>was;}rows+=n;if(o.size()&&bad++<show_){printf("ENTRY book %d contract %zu at %04X S=%02X: %zu faults\n",s,i,e.st.pc,e.st.s.v,o.size());for(size_t j=0;j<o.size()&&j<12;j++)printf("  %s\n",o[j].c_str());}}
  printf("%llu rows, %d entries that the checker refuses, %d bad bonds%s%s\n",rows,bad,badbond,(image?", "+to_string(shut)+" rows at the end of a frame without a way on ("+to_string(shutc)+" contracts)"+(torn?", "+to_string(torn)+" calls whose goal exit promises too much ("+to_string(tornc)+" contracts)":string()):string()).c_str(),over?", THE FILE ENDS TOO EARLY":at<N?", bytes left over":"");return bad||badbond||over?1:shut||torn?3:0;}
