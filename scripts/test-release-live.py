#!/usr/bin/env python3
"""Live release acceptance. Only UUID-tagged, high-ID fixtures are mutated."""
import asyncio, base64, io, json, os, sys, uuid, traceback
from pathlib import Path

if not os.getenv('RELEASE_LIVE_IN_CONTAINER'):
    import subprocess
    baseline = Path('/home/ubuntu/zoo-fix4-baseline-ids.txt').read_text().split()
    proc = subprocess.run(['docker','compose','-f','/home/ubuntu/zoo/docker-compose.yml','exec','-T',
        '-e','RELEASE_LIVE_IN_CONTAINER=1','-e','PYTHONPATH=/app','-e','RELEASE_BASELINE='+','.join(baseline),
        'backend','python','-'], input=Path(__file__).read_text(), text=True, capture_output=True)
    try:
        result = json.loads(proc.stdout)
    except Exception:
        result = {'passed':False,'runner_exit':proc.returncode,'stdout':proc.stdout,'stderr':proc.stderr}
    Path('/home/ubuntu/zoo-fix4-release-api.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    sys.exit(0 if result.get('passed') else 1)

import asyncpg, httpx, redis.asyncio as redis
from app.domain.core import POSES
from app.infra.storage import minio_client
from app.domain.accounts import create_token
from app.infra.thumbnails import generate_thumbnails, derivative_prefix
from PIL import Image

async def main():
    tag='release-live-'+uuid.uuid4().hex
    base=800000000000+int(uuid.uuid4().hex[:8],16)*10
    ids=[base+i for i in range(4)]
    users=[base+10,base+11]
    protected=list(map(int,os.environ['RELEASE_BASELINE'].split(',')))+[89]
    assert not set(ids+users)&set(protected)
    report={'run':tag,'transport':'real HTTP to deployed backend localhost:8000 (container exec)','fixture_ids':ids,'protected_ids':protected,'checks':[],'passed':False}
    conn=await asyncpg.connect(os.environ['DATABASE_URL'].replace('postgresql+asyncpg://','postgresql://'))
    for typ in ['json','jsonb']:
        await conn.set_type_codec(typ,schema='pg_catalog',encoder=json.dumps,decoder=json.loads)
    red=redis.from_url(os.environ['REDIS_URL'],decode_responses=True)
    storage=minio_client(); bucket=os.environ['MINIO_BUCKET']
    png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aX1cAAAAASUVORK5CYII=')
    # Valid RGBA input also exercises actual WebP encoding, not fake suffixes.
    image_buffer=io.BytesIO()
    Image.new('RGBA',(32,24),(230,80,40,160)).save(image_buffer,format='PNG')
    png=image_buffer.getvalue()
    keys=[]; derived_keys={}; events=[]; task=None
    def check(name,ok,**evidence):
        report['checks'].append({'name':name,'passed':bool(ok),**evidence})
        if not ok: raise AssertionError(name)
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8000',timeout=30) as api:
      try:
        before=await conn.fetch('SELECT id,name,image_key,image_url,frames,owner_user_id FROM animals WHERE id=ANY($1::bigint[]) ORDER BY id',protected)
        report['protected_present_before']=[r['id'] for r in before]
        login=await api.post('/api/v1/auth/admin-login',json={'username':os.environ['ADMIN_USERNAME'],'password':os.environ['ADMIN_PASSWORD']})
        check('admin_login',login.status_code==200,status=login.status_code)
        admin={'Authorization':'Bearer '+login.json()['access_token']}
        for uid in users:
            await conn.execute('INSERT INTO users(id,email,nickname) VALUES($1,$2,$3)',uid,f'{tag}-{uid}@example.invalid',tag)
        owner={'Authorization':'Bearer '+create_token({'id':users[0],'role':'user'})}
        other={'Authorization':'Bearer '+create_token({'id':users[1],'role':'user'})}
        for i,aid in enumerate(ids):
            drawing=f'drawings/{tag}-{aid}.png'; frames={p:f'/img/{bucket}/frames/{aid}-{p}.png' for p in POSES}
            objects=[drawing]+[f'frames/{aid}-{p}.png' for p in POSES]
            for key in objects:
                storage.put_object(bucket,key,io.BytesIO(png),len(png),content_type='image/png'); keys.append(key)
                generated=generate_thumbnails(key,png,client=storage)
                check(f'derivatives_generated_{key}',generated['created']==2,**generated)
                # Keep an older content-hash version too: deletion must remove
                # every version, not only the currently selected derivative.
                old_buffer=io.BytesIO()
                Image.new('RGBA',(32,24),(40,80,230,160)).save(old_buffer,format='PNG')
                generate_thumbnails(key,old_buffer.getvalue(),client=storage)
                derived_keys[key]=[o.object_name for o in storage.list_objects(bucket,prefix=derivative_prefix(key),recursive=True)]
                check(f'derivative_versions_exist_{key}',len(derived_keys[key])==4,objects=derived_keys[key])
            await conn.execute('''INSERT INTO animals(id,name,species,species_label,habitat,image_url,image_key,frames,device_id,owner_user_id,guest_created,guest_released,guest_session_id,last_heartbeat_at,birth_status)
                VALUES($1,$2,'cat','猫','林地',$3,$4,$5,$6,$7,$8,$9,$10,now(),$11)''',aid,tag+str(i),f'/img/{bucket}/{drawing}',drawing,frames,tag+str(i),users[0] if i<2 else None,i>=2,i==3,tag+'session' if i!=3 else None,'queued' if i==1 else 'born')
            await conn.execute("INSERT INTO personas(animal_id,diet,source_image_key) VALUES($1,'杂食',$2)",aid,drawing)
            await conn.execute("INSERT INTO birth_jobs(animal_id,analysis_status,frames_status,relationships_status,completed_at) VALUES($1,'complete','complete','complete',now())",aid)
            await conn.execute('INSERT INTO agent_states(animal_id) VALUES($1)',aid)
            await conn.execute('INSERT INTO attr_snapshots(animal_id,snapshot_date) VALUES($1,current_date)',aid)
            await conn.execute('INSERT INTO daily_plans(animal_id,plan_date) VALUES($1,current_date)',aid)
            await conn.execute("INSERT INTO animal_memories(animal_id,content) VALUES($1,'release fixture')",aid)
            await conn.execute("INSERT INTO animal_reflections(animal_id,reflection_date,thought) VALUES($1,current_date,'release fixture')",aid)
        await conn.execute("INSERT INTO relationships(a_id,b_id,kind) VALUES($1,$2,'friend')",ids[0],ids[2])
        eid=await conn.fetchval("INSERT INTO world_events(actor_id,target_id,action) VALUES($1,$2,'release_fixture') RETURNING id",ids[0],ids[2])
        await conn.execute("INSERT INTO animal_memories(animal_id,event_id,content) VALUES($1,$2,'cross fixture')",ids[2],eid)
        await conn.execute('UPDATE animal_reflections SET target_id=$1 WHERE animal_id=$2',ids[0],ids[2])
        async with red.lock('lock:world:snapshot',timeout=20,blocking_timeout=20):
            snap=json.loads(await red.get('world:snapshot') or '{}')
            for aid in ids: snap[str(aid)]={'state':{'hunger':50,'energy':80,'mood':70},'position':{'x':0,'y':0},'habitat':'林地'}
            await red.set('world:snapshot',json.dumps(snap))
        check('fixture_original_and_four_frames_exist',all(storage.stat_object(bucket,k).size==len(png) for k in keys),objects=len(keys))
        ready=asyncio.Event()
        async def listen():
            async with httpx.AsyncClient(timeout=None) as stream_client:
                async with stream_client.stream('GET','http://127.0.0.1:8000/api/world/stream') as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        ready.set()
                        if line.startswith('data: '): events.append(json.loads(line[6:]))
        task=asyncio.create_task(listen()); await asyncio.wait_for(ready.wait(),20)
        async def release(aid,headers=None,body=None):
            assert aid in ids or aid==base+99
            return await api.post(f'/api/animals/{aid}/release',headers=headers,json=body or {})
        r=await release(ids[0],other); check('non_owner_403',r.status_code==403,status=r.status_code,body=r.json())
        r=await release(ids[1],owner); check('birth_409',r.status_code==409,status=r.status_code,body=r.json())
        r=await release(base+99,owner); check('missing_404',r.status_code==404,status=r.status_code)
        check('denials_keep_fixtures',await conn.fetchval('SELECT count(*) FROM animals WHERE id=ANY($1::bigint[])',ids)==4)
        for i in [0,2,3]:
            aid=ids[i]
            if i>=2:
                r=await release(aid,body={'deviceId':'wrong-'+tag,'guestSessionId':tag+'session'})
                check(f'guest_wrong_device_{i}_403',r.status_code==403,status=r.status_code)
            r=await release(aid,owner if i==0 else None,{'deviceId':tag+str(i),'guestSessionId':tag+'session'})
            check(['owner_200','','guest_200','claimable_200'][i],r.status_code==200,status=r.status_code,body=r.json())
            if i>=2:
                r=await api.post('/api/animals/analyze',data={'deviceId':tag+str(i),'guestSessionId':tag+'newsession','speciesMode':'preset','speciesKey':'cat','name':tag},files={'image':('fixture.png',png,'image/png')})
                check(f'guest_quota_after_release_{i}_403',r.status_code==403,status=r.status_code,body=r.json())
                check(f'device_quota_{i}_retained',await conn.fetchval('SELECT guest_created FROM devices WHERE device_id=$1',tag+str(i)) is True)
        await asyncio.sleep(.5)
        for i in [0,2,3]: check(f'sse_farewell_{i}',any(e.get('type')=='animal_farewell' and e.get('animalId')==ids[i] and e.get('name')==tag+str(i) for e in events))
        report['farewell_events']=[e for e in events if e.get('animalId') in ids]
        aid=ids[0]; counts={}
        for table,column in [('animals','id'),('personas','animal_id'),('animal_memories','animal_id'),('animal_reflections','animal_id'),('daily_plans','animal_id'),('agent_states','animal_id'),('attr_snapshots','animal_id'),('birth_jobs','animal_id'),('animal_deletions','animal_id')]:
            counts[table]=await conn.fetchval(f'SELECT count(*) FROM {table} WHERE {column}=$1',aid)
        for table,clause in [('relationships','a_id=$1 OR b_id=$1'),('world_events','actor_id=$1 OR target_id=$1'),('animal_reflections','target_id=$1')]:
            counts[table+'_references']=await conn.fetchval(f'SELECT count(*) FROM {table} WHERE {clause}',aid)
        counts['cross_memory']=await conn.fetchval('SELECT count(*) FROM animal_memories WHERE event_id=$1',eid)
        check('all_related_tables_deleted',not any(counts.values()),counts=counts)
        for path,field in [('/api/state','animals'),('/api/world/snapshot','animals'),('/api/world/graph','nodes')]:
            r=await api.get(path,headers=owner); check(path+'_200',r.status_code==200,status=r.status_code)
            payload=r.json()[field]; present=set(map(int,payload)) if isinstance(payload,dict) else {int(a['id']) for a in payload}
            check(path+'_released_absent',not set([ids[0],ids[2],ids[3]])&present)
        statuses=[]; anonymous=[]
        for key in keys[:5]:
            r=await api.get(f'http://minio:9000/{bucket}/{key}'); anonymous.append(r.status_code)
            r=await api.get(storage.presigned_get_object(bucket,key)); statuses.append(r.status_code)
        check('minio_original_four_frames_404',statuses==[404]*5,signed_http_statuses=statuses,anonymous_http_statuses=anonymous)
        released_keys=[key for i in [0,2,3] for key in keys[i*5:(i+1)*5]]
        derivative_statuses=[]
        for source in released_keys:
            remaining_versions=[o.object_name for o in storage.list_objects(bucket,prefix=derivative_prefix(source),recursive=True)]
            check(f'derivative_prefix_empty_{source}',not remaining_versions,remaining=remaining_versions)
            for key in derived_keys[source]:
                response=await api.get(storage.presigned_get_object(bucket,key))
                derivative_statuses.append(response.status_code)
        check('minio_all_released_derivative_versions_404',
              len(derivative_statuses)==60 and all(status==404 for status in derivative_statuses),
              objects=len(derivative_statuses),signed_http_statuses=derivative_statuses)
        # The denied queued fixture must retain its derivatives until admin cleanup.
        retained=[key for source in keys[5:10] for key in derived_keys[source]]
        check('denied_fixture_derivatives_retained',all(storage.stat_object(bucket,key).size>0 for key in retained),objects=len(retained))
        final_snap=json.loads(await red.get('world:snapshot') or '{}')
        check('redis_snapshot_removed',all(str(ids[i]) not in final_snap for i in [0,2,3]))
        report['passed']=True
      except Exception:
        report['error']=traceback.format_exc()
      finally:
        if task:
            task.cancel()
            try: await task
            except asyncio.CancelledError: pass
        # Cleanup exclusively this run's high-ID fixtures via deployed admin API.
        for aid in ids:
            if await conn.fetchval('SELECT 1 FROM animals WHERE id=$1 AND name LIKE $2',aid,tag+'%'):
                r=await api.delete(f'/api/v1/admin/animals/{aid}',headers=admin)
                report.setdefault('cleanup_responses',[]).append({'id':aid,'status':r.status_code})
        remaining=await conn.fetchval('SELECT count(*) FROM animals WHERE id=ANY($1::bigint[])',ids)
        report['fixture_animals_remaining']=remaining
        if not remaining:
            await conn.execute('DELETE FROM users WHERE id=ANY($1::bigint[]) AND nickname=$2',users,tag)
            await conn.execute('DELETE FROM devices WHERE device_id=ANY($1::text[])',[tag+str(i) for i in range(4)])
        after=await conn.fetch('SELECT id,name,image_key,image_url,frames,owner_user_id FROM animals WHERE id=ANY($1::bigint[]) ORDER BY id',protected)
        report['protected_identity_and_assets_unchanged']=[dict(r) for r in before]==[dict(r) for r in after]
        report['protected_present_after']=[r['id'] for r in after]
        leftovers=[o.object_name for o in storage.list_objects(bucket,prefix='drawings/'+tag)]
        for aid in ids: leftovers.extend(o.object_name for o in storage.list_objects(bucket,prefix=f'frames/{aid}-'))
        for source in keys:
            leftovers.extend(o.object_name for o in storage.list_objects(bucket,prefix=derivative_prefix(source),recursive=True))
        report['fixture_derivatives_created']=sum(map(len,derived_keys.values()))
        report['fixture_objects_remaining']=leftovers
        report['passed']=report['passed'] and not remaining and not leftovers and report['protected_identity_and_assets_unchanged']
        await conn.close(); await red.aclose()
    print(json.dumps(report,ensure_ascii=False,default=str))

asyncio.run(main())
