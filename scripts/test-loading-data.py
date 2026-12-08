#!/usr/bin/env python3
"""Validate exact streamed reconstruction against the backend authoritative map."""
import json
from pathlib import Path
from collections import deque
root=Path(__file__).resolve().parents[1]
w=json.loads((root/'backend/app/world/domain_pack/world_map.json').read_text())
W,H=w['width'],w['height']
checks=[]
for region in ['grassland','bamboo','pond','snow','forest','rainforest']:
    start=tuple(w['addressTiles'][region+':rest'][0]);seen={start};q=deque([start])
    while q:
        x,y=q.popleft()
        for nx,ny in [(x-1,y),(x+1,y),(x,y-1),(x,y+1)]:
            if not(0<=nx<W and 0<=ny<H) or (nx,ny) in seen:continue
            if w['layers']['collision'][ny][nx] or (region!='pond' and w['layers']['terrain'][ny][nx]=='water'):continue
            seen.add((nx,ny));q.append((nx,ny))
    sources=[o for o in w['objects'].values() if o.get('sourceId')]
    missing=[o['sourceId'] for o in sources if not any(tuple(t) in seen for t in o['interactTiles'])]
    assert not missing,(region,missing)
    checks.append({'region':region,'reachable':len(seen),'sources':len(sources)})
import hashlib
p=root/'frontend/public/world-v2';manifest=json.loads((p/'manifest.json').read_text());objects={};decor=[];cells=0
for index in manifest['chunks']:
    raw=(p/Path(index['url']).name).read_bytes()
    assert hashlib.sha256(raw).hexdigest()==index['sha256']
    chunk=json.loads(raw)
    for key,layer in chunk['layers'].items():
        assert layer==[row[chunk['x']:chunk['x']+chunk['width']] for row in w['layers'][key][chunk['y']:chunk['y']+chunk['height']]],(index['id'],key)
    objects.update(chunk['objects']);decor.extend(chunk['decor']);cells+=chunk['width']*chunk['height']
assert cells==W*H and objects==w['objects']
assert sorted(map(str,decor))==sorted(map(str,w['decor']))
print(json.dumps({'connectivity':checks,'chunks':len(manifest['chunks']),'cells':cells,'objects':len(objects),'decor':len(decor),'exactReconstruction':True,'passed':True},indent=2))
