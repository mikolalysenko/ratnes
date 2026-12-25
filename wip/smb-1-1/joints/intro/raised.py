#!/usr/bin/env python3
"""raised.py: after "chain_i.py CHAIN-wide.json build": keep the cases chain and more and add three in which one single wide start promises one step too much. Writes D/wide/x/cases.json"""
import json,copy
X='$TMP/intro/wide/';f=X+'x/cases.json';C=json.load(open(f));base=next(c for c in C if c['name']=='chain');keep=[c for c in C if c['name'] in('chain','more')]
for m,row,why in ((53,6,'any 077F, no interrupt pending, 529 instead of 528'),(25,6,'077F = 07, 529 instead of 528'),(97,0,'any 077F, interrupt pending, 528 instead of 527')):
    c=copy.deepcopy(base);a=c['args'];i=a.index('--segment')+1;assert a[i].endswith('/seg.rlft'),a[i];a[i]=a[i].replace('/seg.rlft','/seg-up-%d.rlft'%m);c.update(name='up-%d'%m,want='refuse',at='gate=0 row=%d'%row,why='ONE START PROMISES ONE STEP TOO MUCH, member %d: %s'%(m,why));keep.append(c)
json.dump(keep,open(f,'w'),indent=1);print([c['name'] for c in keep])
