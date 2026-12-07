"""Live birth + derivative cleanup. Run in backend with python - (stdin).
Only creates/deletes its own UUID-labelled animal; keeps it alive for browser checks.
"""
import asyncio, io, json, os, time, uuid
import asyncpg, httpx
from PIL import Image, ImageDraw
from app.infra.storage import minio_client

async def main():
    db = await asyncpg.connect(os.environ['DATABASE_URL'].replace('postgresql+asyncpg://','postgresql://'))
    baseline = {r['id'] for r in await db.fetch('SELECT id FROM animals')}
    device = 'thumbs-smoke-' + uuid.uuid4().hex
    image = Image.new('RGBA', (256,256)); draw = ImageDraw.Draw(image)
    draw.ellipse((70,90,190,215), fill='#f4d9bd', outline='#382b21', width=5)
    for x in [80,140]: draw.ellipse((x,15,x+30,120),fill='#f4d9bd',outline='#382b21',width=5)
    for x in [103,148]: draw.ellipse((x,127,x+10,139),fill='black')
    draw.ellipse((127,149,137,159),fill='#cc7777')
    buf=io.BytesIO(); image.save(buf,format='PNG'); aid=None; keys=[]
    storage=minio_client(); bucket=os.environ['MINIO_BUCKET']
    before={o.object_name for o in storage.list_objects(bucket,prefix='thumbs/',recursive=True)}
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8000',timeout=300) as c:
        login=await c.post('/api/v1/auth/admin-login',json={'username':os.environ['ADMIN_USERNAME'],'password':os.environ['ADMIN_PASSWORD']}); login.raise_for_status()
        headers={'Authorization':'Bearer '+login.json()['access_token']}
        try:
            r=await c.post('/api/animals/analyze',files={'image':('rabbit.png',buf.getvalue(),'image/png')},data={'name':'图片瘦身出生验收','deviceId':device,'guestSessionId':device,'speciesMode':'preset','speciesKey':'rabbit','randomName':'false'},headers=headers)
            r.raise_for_status(); aid=r.json()['animalId']; print('SUBMITTED',aid,flush=True)
            deadline=time.monotonic()+600
            while time.monotonic()<deadline:
                birth=(await c.get(f'/api/animals/{aid}/birth')).json()
                status=await db.fetchval('SELECT birth_status FROM animals WHERE id=$1',aid)
                print('BIRTH',status,{k:birth.get(k) for k in ['analysis_status','frames_status','relationships_status']},flush=True)
                if status=='born' and birth['frames_status'] in ('complete','partial') and birth['relationships_status'] in ('complete','partial'): break
                if status=='failed': raise AssertionError('birth failed')
                await asyncio.sleep(5)
            else: raise AssertionError('birth timeout')
            # API processes discover worker-generated objects via the bounded-age index.
            for _ in range(15):
                panel=await c.get(f'/api/animals/{aid}/panel',headers=headers); panel.raise_for_status()
                listing=await c.get('/api/listAnimals'); listing.raise_for_status()
                animal=next(a for a in listing.json()['animals'] if a['id']==aid)
                assert panel.json()['animal']['mediumUrl']==animal['mediumUrl']
                if animal.get('frameThumbs') and all('/thumbs/' in u for u in animal['frameThumbs'].values()): break
                await asyncio.sleep(5)
            assert '/thumbs/' in animal['mediumUrl'] and '/thumbs/' in animal['thumbUrl'],animal
            assert animal['frameThumbs'] and all('/thumbs/' in u for u in animal['frameThumbs'].values()),animal
            for url in [animal['mediumUrl'],animal['thumbUrl'],*animal['frameThumbs'].values()]:
                key=url.split('/img/'+bucket+'/')[1]; obj=storage.stat_object(bucket,key); assert obj.content_type=='image/webp'; keys.append(key)
            print('BROWSER_READY',json.dumps({'id':aid,'derivativeKeys':keys,'animal':animal},ensure_ascii=False),flush=True)
            await asyncio.sleep(int(os.getenv('THUMBS_HOLD_SECONDS','180')))
        finally:
            if aid:
                assert aid not in baseline
                r=await c.delete(f'/api/v1/admin/animals/{aid}',headers=headers); r.raise_for_status()
                remaining={o.object_name for o in storage.list_objects(bucket,prefix='thumbs/',recursive=True)}
                assert not set(keys)&remaining
                # Dedicated run: no other birth/backfill should be running during acceptance.
                print('ADMIN_CLEANUP',r.status_code,'derivative_residue',sorted(remaining-before),flush=True)
                assert remaining<=before,remaining-before
            assert {r['id'] for r in await db.fetch('SELECT id FROM animals')}==baseline
            print('PASS baseline preserved',len(baseline),flush=True)
            await db.close()

asyncio.run(main())
