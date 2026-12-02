#!/usr/bin/env python3
"""Run inside backend container: python - < scripts/test-loading-api.py.
Uses a unique test device inventory; performs one requested collect/feed regression.
"""
import json,urllib.request,uuid
base='http://127.0.0.1:8000';device='loading-check-'+uuid.uuid4().hex
results=[]
def request(path,body=None):
    req=urllib.request.Request(base+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=30) as r:
        data=json.load(r);results.append({'path':path.split('?')[0],'status':r.status});return data
request('/api/state?deviceId='+device)
request('/api/world/graph')
animals=request('/api/listAnimals?deviceId='+device)['animals']
animal=next((a for a in animals if a.get('species')=='lion'),animals[0])
request(f"/api/animals/{animal['id']}/panel?deviceId={device}")
request('/api/collectFood',{'deviceId':device,'sourceId':'hunting-ground'})
request('/api/interactAnimal',{'deviceId':device,'animalId':animal['id'],'action':'feed','foodId':'meat','nickname':'加载验收'})
print(json.dumps({'checks':results,'passed':True},ensure_ascii=False,indent=2))
