#!/usr/bin/env python3
"""Compile deterministic JSON region packs into tile world v3."""
from __future__ import annotations
import argparse, hashlib, json, math
from collections import deque
from pathlib import Path

W,H,TILE=240,212,32
WORLD_DIR="world-v3-expansion"
ATLAS_DIR="atlases-v3-expansion"
WORKSHOP_TILE=[88,76]
ROOT=Path(__file__).resolve().parents[1]; REGION_DIR=Path(__file__).with_name("world")/"regions"; TILE_DIR=ROOT/"public"/"tiles"
HABITATS={"grassland","bamboo","pond","snow","forest","rainforest"}
def matrix(v): return [[v for _ in range(W)] for _ in range(H)]
def cells(x,y,w,h): return ((xx,yy) for yy in range(y,y+h) for xx in range(x,x+w))
def unit(*v): return int.from_bytes(hashlib.sha256(":".join(map(str,v)).encode()).digest()[:8],"big")/2**64

def stamp(op,ox=0,oy=0):
 k=op["op"]
 if k in ("fill","scatter_mix"):
  x,y,w,h=op["rect"]; yield from cells(ox+x,oy+y,w,h)
 elif k in ("ellipse","ring"):
  cx,cy=ox+op["center"][0],oy+op["center"][1]; rx,ry=op["radius"]; inner=op.get("inner",.72)
  for y in range(math.floor(cy-ry),math.ceil(cy+ry)+1):
   for x in range(math.floor(cx-rx),math.ceil(cx+rx)+1):
    d=((x+.5-cx)/rx)**2+((y+.5-cy)/ry)**2
    if d<=1 and (k!="ring" or d>=inner**2): yield x,y
 elif k=="path":
  pts=[(ox+x,oy+y) for x,y in op["points"]]; r=max(0,op.get("width",1)//2)
  for (ax,ay),(bx,by) in zip(pts,pts[1:]):
   n=max(abs(bx-ax),abs(by-ay),1)
   for i in range(n+1):
    x,y=round(ax+(bx-ax)*i/n),round(ay+(by-ay)*i/n); yield from cells(x-r,y-r,2*r+1,2*r+1)

def load_regions():
 packs=[]; required={"id","name","rect","kind","terrain","objects","arenas","gates","decor","fence"}
 for path in sorted(REGION_DIR.glob("*.json")):
  p=json.loads(path.read_text()); missing=required-p.keys()
  if missing: raise ValueError(f"{path.name}: missing {sorted(missing)}")
  packs.append(p)
 if len(packs)!=16 or len({p['id'] for p in packs})!=16: raise ValueError("expected 16 unique region packs")
 return packs

def build_world():
 packs=load_regions(); terrain,collision=matrix("grass"),matrix(0); sector,arena,obj_layer=matrix(""),matrix(""),matrix("")
 objects={}; food_sources=[]; decor=[]; lamps=[]; gates={}; ground={"grass","grass-flowers","grass-pebbles","dirt-path","worn-dirt"}; sprites=set()
 for y in range(H):
  for x in range(W):
   r=unit("base",x,y); terrain[y][x]="grass-flowers" if r<.15 else "grass-pebbles" if r<.25 else "grass"
 for x in range(W): collision[0][x]=collision[-1][x]=1
 for y in range(H): collision[y][0]=collision[y][-1]=1
 def paint(x,y,v):
  if 0<=x<W and 0<=y<H: terrain[y][x]=v; ground.add(v)
 # avenues + worn edges + inner edge loop
 for x,y,w,h in ((2,3,W-4,3),(2,H-6,W-4,3),(3,2,3,H-4),(W-6,2,3,H-4)):
  for xx,yy in cells(x,y,w,h): paint(xx,yy,"dirt-path"); arena[yy][xx]="path"
 for cy in (52,104):
  for xx,yy in cells(2,cy-1,W-4,3): paint(xx,yy,"dirt-path"); arena[yy][xx]="path"
  for yy in (cy-2,cy+2):
   for xx in range(2,W-2): paint(xx,yy,"worn-dirt")
 for cx in (62,122,182):
  for xx,yy in cells(cx-1,2,3,H-4): paint(xx,yy,"dirt-path"); arena[yy][xx]="path"
  for xx in (cx-2,cx+2):
   for yy in range(2,H-2): paint(xx,yy,"worn-dirt")
 def add(oid,typ,x,y,w=1,h=1,source=None,name="",blocking=True):
  if oid in objects: raise ValueError(f"duplicate {oid}")
  occupied=list(cells(x,y,w,h))
  for xx,yy in occupied:
   if not(0<=xx<W and 0<=yy<H) or obj_layer[yy][xx]: raise ValueError(f"bad object placement {oid}")
   obj_layer[yy][xx]=oid
   if blocking: collision[yy][xx]=1
  sprites.add(typ); objects[oid]={"type":typ,"sprite":typ,"tiles":[list(t) for t in occupied],"sourceId":source,"name":name or typ,"interactTiles":[]}
 regions=[]
 for p in packs:
  rid=p["id"]; ox,oy,rw,rh=p["rect"]; regions.append({"id":rid,"name":p["name"],"kind":p["kind"],"rect":p["rect"],"center":[ox+rw/2,oy+rh/2]})
  if p.get("affinitySectors"): regions[-1]["affinitySectors"]=p["affinitySectors"]
  for yy in range(oy,oy+rh):
   for xx in range(ox,ox+rw): sector[yy][xx]=rid
  for op in p["terrain"]:
   value=op.get("type","grass")
   for xx,yy in stamp(op,ox,oy):
    if 0<=xx<W and 0<=yy<H:
     if op["op"]=="scatter_mix":
      value=op.get("base","grass"); r=unit(rid,xx,yy); total=0
      for choice,ratio in op.get("mix",{}).items():
       total+=ratio
       if r<total: value=choice; break
     paint(xx,yy,value)
     if value=="water": collision[yy][xx]=0
  for a in p["arenas"]:
   op={"op":"ellipse","center":a["ellipse"][:2],"radius":a["ellipse"][2:]} if "ellipse" in a else {"op":"fill","rect":a["rect"]}
   for xx,yy in stamp(op,ox,oy):
    if ox<=xx<ox+rw and oy<=yy<oy+rh: arena[yy][xx]=a["kind"]
  gates[rid]=[[ox+g["x"],oy+g["y"]] for g in p["gates"]]
  # clear a one-tile orthogonal connector from each gate to the region center
  for gx,gy in gates[rid]:
   cx,cy=round(ox+rw/2),round(oy+rh/2)
   for xx,yy in stamp({"op":"path","points":[[gx,gy],[gx,cy],[cx,cy]],"width":1}):
    if ox<=xx<ox+rw and oy<=yy<oy+rh: collision[yy][xx]=0; arena[yy][xx]=arena[yy][xx] or "path"
  if p["fence"]:
   boundary=list(cells(ox,oy,rw,1))+list(cells(ox,oy+rh-1,rw,1))+list(cells(ox,oy,1,rh))+list(cells(ox+rw-1,oy,1,rh)); openings={tuple(g) for g in gates[rid]}
   for xx,yy in dict.fromkeys(boundary): collision[yy][xx]=0 if (xx,yy) in openings else 1
  for i,o in enumerate(p["objects"]):
   x,y=ox+o["x"],oy+o["y"]; oid=o.get("sourceId") or o.get("id") or f"{rid}-{o['type']}-{i}"
   add(oid,o["type"],x,y,o.get("w",1),o.get("h",1),o.get("sourceId"),o.get("name",""),o.get("blocking",True))
   if o.get("food"):
    food_sources.append(dict(id=o["sourceId"], label=o["name"], food=o["food"], emoji=o["emoji"], habitats=o["habitats"]))
   if o["type"]=="lamp-post": lamps.append([x,y])
  for rule in p["decor"]:
   eligible=[(x,y) for y in range(oy+1,oy+rh-1) for x in range(ox+1,ox+rw-1) if terrain[y][x] in rule["on"] and not obj_layer[y][x] and not collision[y][x] and arena[y][x] not in {"rest","activity","forage","drink","social"}]
   count=min(len(eligible),round(len(eligible)*rule["density"])); sprites.add(rule["type"])
   decor += [{"type":rule["type"],"x":x,"y":y,"region":rid} for x,y in sorted(eligible,key=lambda q:unit(rid,rule["type"],*q))[:count]]
 # Data-driven label placement, clear of the full landmark footprint (plus canopy).
 landmarks=[o for o in objects.values() if len(o['tiles'])>=6 or o['type'] in {'waterfall','fountain','hut','cabin'}]
 def label_clear(point):
  x,y=point
  return all(math.hypot(max(min(t[0] for t in o['tiles'])-.2-x,0,x-max(t[0] for t in o['tiles'])-1.2),max(min(t[1] for t in o['tiles'])-1.1-y,0,y-max(t[1] for t in o['tiles'])-1))>=4 for o in landmarks)
 for p,r in zip(packs,regions):
  ox,oy,rw,rh=p['rect']; local=p.get('labelAnchor',[rw/2,2]); preferred=[ox+local[0],oy+local[1]]
  candidates=[preferred]+sorted(([x,y] for y in range(oy+2,oy+rh-2) for x in range(ox+6,ox+rw-6)),key=lambda q:math.dist(q,preferred))
  r['labelAnchor']=next((q for q in candidates if label_clear(q)),None)
  if r['labelAnchor'] is None: raise ValueError(f"No clear label anchor: {r['id']}")
 # shore transition only replaces sand touching water
 water={(x,y) for y in range(H) for x in range(W) if terrain[y][x]=="water"}
 for x,y in water:
  for nx,ny in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
   if 0<=nx<W and 0<=ny<H and terrain[ny][nx]=="sand": paint(nx,ny,"beach-sand")
 # habitat fence visuals
 n=0
 for p in packs:
  if not p["fence"]: continue
  ox,oy,rw,rh=p["rect"]; boundary=list(cells(ox,oy,rw,1))+list(cells(ox,oy+rh-1,rw,1))+list(cells(ox,oy,1,rh))+list(cells(ox+rw-1,oy,1,rh))
  for x,y in dict.fromkeys(boundary):
   if collision[y][x] and not obj_layer[y][x]: add(f"fence-{n}","fence",x,y,name="围栏"); n+=1
 # Outer collision ring stays unchanged; render every boundary tile, including corners.
 for x,y in dict.fromkeys(list(cells(0,0,W,1))+list(cells(0,H-1,W,1))+list(cells(0,0,1,H))+list(cells(W-1,0,1,H))):
  add(f"perimeter-{x}-{y}","fence",x,y,name="动物园外围围栏")
 for p in packs:
  if p["fence"]:
   for x,y in gates[p["id"]]: add(f"gate-{p['id']}-{x}-{y}","gate",x,y,name="栖息地入口",blocking=False)
 for obj in objects.values():
  occupied={tuple(t) for t in obj["tiles"]}; adjacent=set()
  for x,y in occupied:
   for nx,ny in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
    if 0<=nx<W and 0<=ny<H and (nx,ny) not in occupied and collision[ny][nx]==0: adjacent.add((nx,ny))
  obj["interactTiles"]=[list(t) for t in sorted(adjacent,key=lambda q:(q[1],q[0]))]
 addresses={}
 for y in range(H):
  for x in range(W):
   if sector[y][x] and arena[y][x]: addresses.setdefault(f"{sector[y][x]}:{arena[y][x]}",[]).append([x,y])
 for obj in objects.values():
  if obj.get("sourceId"):
   x,y=obj["tiles"][0]; addresses.setdefault(f"{sector[y][x]}:forage:{obj['type']}",[]).extend(obj["interactTiles"])
 return {"version":3,"width":W,"height":H,"tileSize":TILE,"layers":{"terrain":terrain,"collision":collision,"sector":sector,"arena":arena,"object":obj_layer},"decor":decor,"objects":objects,"addressTiles":addresses,"regions":regions,"lamps":lamps,"sectorRects":{r['id']:r['rect'] for r in regions},"gates":gates,"foodSources":food_sources,"assets":{"ground":sorted(ground),"objects":sorted(sprites)}}

def reachable(world,start,aquatic=False):
 seen={start}; q=deque([start]); terrain=world["layers"]["terrain"]; collision=world["layers"]["collision"]
 while q:
  x,y=q.popleft()
  for p in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
   nx,ny=p
   if 0<=nx<W and 0<=ny<H and p not in seen and not collision[ny][nx] and (aquatic or terrain[ny][nx]!="water"): seen.add(p); q.append(p)
 return seen

def validate(world,verbose=True):
 wx,wy=WORKSHOP_TILE
 if world['layers']['collision'][wy][wx] or world['layers']['terrain'][wy][wx]=='water': raise AssertionError('workshop tile is not walkable')
 addresses=world["addressTiles"]; objects=world["objects"]; target_arenas=[(k,v) for k,v in addresses.items() if k.rsplit(":",1)[-1] in {"activity","social"}]; source_targets=[(f"food {oid}",o["interactTiles"]) for oid,o in objects.items() if o.get("sourceId")]
 for label,t in source_targets:
  if not t: raise AssertionError(f"{label}: empty interactTiles")
 for sid in HABITATS:
  starts=addresses.get(f"{sid}:rest",[])
  if not starts: raise AssertionError(f"{sid}: no rest")
  seen=reachable(world,tuple(starts[0]),sid=="pond"); targets=[("workshop",[WORKSHOP_TILE])]+target_arenas+source_targets+[(f"gate {g}",[g]) for gs in world["gates"].values() for g in gs]; failed=[label for label,t in targets if not any(tuple(x) in seen for x in t)]
  if failed: raise AssertionError(f"{sid} cannot reach {failed[:5]}")
  if verbose: print(f"CONNECTIVITY {sid}: {len(target_arenas)} activity/social + {len(source_targets)} food + {sum(map(len,world['gates'].values()))} gates")
 pond=reachable(world,tuple(addresses["pond:rest"][0]),True); water=[(x,y) for y,row in enumerate(world["layers"]["terrain"]) for x,v in enumerate(row) if v=="water" and not world["layers"]["collision"][y][x]]
 if not any(t in pond for t in water): raise AssertionError("pond cannot reach water")
 missing=[f"{folder}/{name}.png" for kind,names in world["assets"].items() for name in names for folder in ["ground" if kind=="ground" else "objects"] if not (TILE_DIR/folder/f"{name}.png").is_file()]
 if missing: raise AssertionError(f"missing assets {missing}")
 if verbose: print(f"ASSETS OK: {len(world['assets']['ground'])} ground + {len(world['assets']['objects'])} objects; pond water {len(water)} tiles")

CHUNK_SIZE=40
TERRAIN_PALETTE={"water":"#397aa2","ice":"#b7dcea","snow":"#e9f0ee","sand":"#d9bd78","beach-sand":"#caa866","dune":"#c99d51","cobble":"#8d8b7d","cliff":"#66675f","flower-meadow":"#78a850","forest-floor":"#49623d","rainforest-floor":"#315b3d","bamboo-floor":"#678650","dirt-path":"#9a7148","worn-dirt":"#af8b60","bridge":"#946b42"}

def json_bytes(value):
 return json.dumps(value,ensure_ascii=False,separators=(",",":")).encode()

def immutable_write(path,content):
 # A published version must never silently change under an immutable cache URL.
 if path.exists() and path.read_bytes()!=content:
  raise ValueError(f"Immutable asset changed: {path}; publish a new version directory")
 path.parent.mkdir(parents=True,exist_ok=True)
 path.write_bytes(content)

def export_chunks(world,output):
 from collections import Counter
 width,height=world['width'],world['height']; types=world['assets']['ground']; chunks=[]; object_chunks={oid:[] for oid in world['objects']}
 for y in range(0,height,CHUNK_SIZE):
  for x in range(0,width,CHUNK_SIZE):
   cx,cy=x//CHUNK_SIZE,y//CHUNK_SIZE; cid=f'{cx}-{cy}'; w,h=min(CHUNK_SIZE,width-x),min(CHUNK_SIZE,height-y)
   objects={oid:o for oid,o in world['objects'].items() if any(x<=tx<x+w and y<=ty<y+h for tx,ty in o['tiles'])}
   for oid in objects: object_chunks[oid].append(cid)
   chunk={'version':3,'id':cid,'cx':cx,'cy':cy,'x':x,'y':y,'width':w,'height':h,'layers':{k:[row[x:x+w] for row in layer[y:y+h]] for k,layer in world['layers'].items()},'decor':[d for d in world['decor'] if x<=d['x']<x+w and y<=d['y']<y+h],'objects':objects}
   content=json_bytes(chunk); filename=f'chunk-{cid}.json'; immutable_write(output/filename,content)
   chunks.append({k:chunk[k] for k in ('id','cx','cy','x','y','width','height')}|{'url':f'/{output.name}/{filename}','bytes':len(content),'sha256':hashlib.sha256(content).hexdigest()})
 preview_size=4
 preview=[[types.index(Counter(world['layers']['terrain'][yy][xx] for yy in range(y,min(y+preview_size,height)) for xx in range(x,min(x+preview_size,width))).most_common(1)[0][0]) for x in range(0,width,preview_size)] for y in range(0,height,preview_size)]
 manifest={'version':3,'width':width,'height':height,'tileSize':world['tileSize'],'chunkSize':CHUNK_SIZE,'chunks':chunks,'terrainTypes':types,'objectTypes':world['assets']['objects'],'sectorTypes':sorted({v for row in world['layers']['sector'] for v in row}),'arenaTypes':sorted({v for row in world['layers']['arena'] for v in row}),'terrainPalette':{t:TERRAIN_PALETTE.get(t,'#568453') for t in types},'preview':{'cellSize':preview_size,'width':math.ceil(width/preview_size),'height':math.ceil(height/preview_size),'terrain':preview},'regions':world['regions'],'lamps':world['lamps'],'gates':world['gates'],'sectorRects':world['sectorRects'],'sources':{o['sourceId']:{'objectId':oid,**{k:o[k] for k in ('type','name','tiles','interactTiles')},'chunkIds':object_chunks[oid]} for oid,o in world['objects'].items() if o.get('sourceId')},'foodSources':world['foodSources'],'atlas':f'/{ATLAS_DIR}/atlas-index.json'}
 immutable_write(output/'manifest.json',json_bytes(manifest))
 print(f"CHUNKS: {len(chunks)}, manifest {len(json_bytes(manifest))} bytes")

def main():
 ap=argparse.ArgumentParser(); ap.add_argument("--output",default="backend/app/world/domain_pack/world_map.json"); ap.add_argument("--validate-only",action="store_true"); ap.add_argument("--skip-workshop-config",action="store_true",help="Do not rewrite workshop configuration during concurrent recipe editing"); args=ap.parse_args(); world=build_world(); validate(world)
 if not args.validate_only:
  # Bundle region-authored resources with backend assets (Docker copies app/).
  # Updating a region JSON and running this generator needs no rule-code change.
  workshop_path=ROOT/'backend/app/workshop_config.json'
  if workshop_path.exists() and not args.skip_workshop_config:
   workshop=json.loads(workshop_path.read_text()); workshop['resources']=[point for pack in load_regions() for point in pack.get('resourcePoints',[])]
   workshop.setdefault('workshop',{})['tile']=WORKSHOP_TILE
   # Read the existing planting catalogue without importing backend dependencies.
   import ast
   tree=ast.parse((ROOT/'backend/app/domain/planting.py').read_text())
   crops=next(ast.literal_eval(node.value) for node in tree.body if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='CROPS' for t in node.targets))
   workshop['crops']=crops
   for crop,spec in crops.items():
    key=spec['item_key']; existing=workshop['items'].get(key,{})
    workshop['items'][key]={**existing,'label':existing.get('label',spec['label']),'tier':1,'edible':True,'satiety':spec['satiety']}
   workshop_path.write_text(json.dumps(workshop,ensure_ascii=False,indent=2)+'\n')
  export_chunks(world,ROOT/'frontend/public'/WORLD_DIR)
  out=ROOT/args.output; out.write_text(json.dumps(world,ensure_ascii=False,separators=(",",":"))); print(f"WROTE {out}: {W}x{H}, version 3, {len(world['regions'])} regions, {sum(bool(o.get('sourceId')) for o in world['objects'].values())} food sources")
if __name__=="__main__": main()
