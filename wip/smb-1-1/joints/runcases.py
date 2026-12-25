"""runcases.py FOLDER LIFTCHECK [CASE ..]: runs the public checker on the cases that gate1s.py, gate1c.py, gate1l.py and join.py write (FOLDER/x/cases.json: image, args, want) and compares its verdict with what the case expects. Linux on x86-64, about 3 GB for one book."""
import json,os,subprocess,sys,time
x=os.path.join(sys.argv[1],'x');exe=sys.argv[2];only=sys.argv[3:];d=json.load(open(os.path.join(x,'cases.json')));bad=0
for c in d if isinstance(d,list) else d['cases']:
    if only and c['name'] not in only: continue
    args=[os.path.join(x,a[5:]) if str(a).startswith('file:') else str(a) for a in c['args']];t=time.time()      # an absolute path stays as it is
    r=subprocess.run([exe,os.path.join(x,c['image'])]+args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT);ok=(r.returncode==0)==(c['want']=='accept');bad+=not ok
    print('%-14s wanted %s, exit %d, %.1f s, %s | %s\n   %s'%(c['name'],c['want'],r.returncode,time.time()-t,'as expected' if ok else 'NOT AS EXPECTED',c.get('why',''),r.stdout.decode(errors='replace')[-300:].strip()))
sys.exit(bad>0)
