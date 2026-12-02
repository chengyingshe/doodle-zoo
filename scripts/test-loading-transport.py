#!/usr/bin/env python3
"""Inspect real response headers and compressed wire sizes, without auto-decompression."""
import subprocess,json,urllib.request,gzip
from pathlib import Path
def host(service):
    return json.loads(subprocess.check_output(['docker','inspect',f'zoo-prod-{service}-1']))[0]['NetworkSettings']['Networks']['zoo-prod-net']['IPAddress']
front='http://'+host('frontend');back='http://'+host('backend')+':8000'
results=[]
for base,path in [(front,'/'),(front,'/index.html'),(front,'/world-v2/manifest.json'),(front,'/world-v2/chunk-0-0.json'),(front,'/atlases-v2/atlas-index.json'),(front,'/atlases-v2/ground.webp'),(front,'/atlases-v2/objects.webp'),(back,'/api/world/map')]:
    req=urllib.request.Request(base+path,headers={'Accept-Encoding':'gzip'})
    with urllib.request.urlopen(req,timeout=30) as response:
        body=response.read();encoding=response.headers.get('Content-Encoding','identity')
        decoded=gzip.decompress(body) if encoding=='gzip' else body
        row={'path':path,'status':response.status,'encoding':encoding,'cache':response.headers.get('Cache-Control'),'vary':response.headers.get('Vary'),'wireBodyBytes':len(body),'decodedBytes':len(decoded)}
        results.append(row)
        if '/world-v2/' in path or '/atlases-v2/' in path:assert row['cache']=='public, max-age=31536000, immutable',row
        if path.endswith('.json') or path=='/api/world/map':assert encoding=='gzip',row
assert next(r for r in results if r['path']=='/api/world/map')['wireBodyBytes']<250000
print(json.dumps({'passed':True,'responses':results},indent=2))
