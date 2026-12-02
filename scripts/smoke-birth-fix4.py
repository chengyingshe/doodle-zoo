"""Run via docker compose exec -T backend python - < scripts/smoke-birth-fix4.py."""
import asyncio, io, json, os, time, uuid
import asyncpg, httpx
from PIL import Image, ImageDraw

async def main():
    db = await asyncpg.connect(os.environ['DATABASE_URL'].replace('postgresql+asyncpg://','postgresql://'))
    baseline = {r['id'] for r in await db.fetch('SELECT id FROM animals')}
    device='fix4-birth-'+uuid.uuid4().hex
    image=Image.new('RGBA',(256,256),(255,255,255,0)); draw=ImageDraw.Draw(image)
    draw.ellipse((70,90,190,215),fill='#f4d9bd',outline='#382b21',width=5)
    draw.ellipse((80,15,110,120),fill='#f4d9bd',outline='#382b21',width=5)
    draw.ellipse((140,15,170,120),fill='#f4d9bd',outline='#382b21',width=5)
    draw.ellipse((103,127,113,139),fill='black'); draw.ellipse((148,127,158,139),fill='black')
    draw.ellipse((127,149,137,159),fill='#cc7777')
    buf=io.BytesIO();image.save(buf,format='PNG'); aid=None
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8000',timeout=300) as c:
        login=await c.post('/api/v1/auth/admin-login',json={'username':os.environ['ADMIN_USERNAME'],'password':os.environ['ADMIN_PASSWORD']});login.raise_for_status()
        headers={'Authorization':'Bearer '+login.json()['access_token']}
        try:
            r=await c.post('/api/animals/analyze',files={'image':('rabbit.png',buf.getvalue(),'image/png')},data={'name':'修复四出生冒烟','deviceId':device,'guestSessionId':device,'speciesMode':'preset','speciesKey':'rabbit','randomName':'false'},headers=headers)
            r.raise_for_status();aid=r.json()['animalId'];print('SUBMITTED',r.status_code,'id',aid,flush=True)
            deadline=time.monotonic()+480
            while time.monotonic()<deadline:
                birth=(await c.get(f'/api/animals/{aid}/birth')).json()
                status=await db.fetchval('SELECT birth_status FROM animals WHERE id=$1',aid)
                print('BIRTH',status,{k:birth.get(k) for k in ['analysis_status','frames_status','relationships_status']},flush=True)
                if status=='born' and birth['frames_status'] in ('complete','partial') and birth['relationships_status'] in ('complete','partial'):
                    print('PASS born + pipeline complete',flush=True); break
                if status=='failed':raise AssertionError('birth failed')
                await asyncio.sleep(10)
            else:raise AssertionError('birth pipeline timeout')
        finally:
            if aid:
                assert aid not in baseline
                r=await c.delete(f'/api/v1/admin/animals/{aid}',headers=headers);r.raise_for_status();print('ADMIN CLEANUP',r.status_code,flush=True)
            assert not await db.fetchval('SELECT 1 FROM animals WHERE id=$1',aid or -1)
            print('FINAL animal count',await db.fetchval('SELECT count(*) FROM animals'),flush=True)
            await db.close()

asyncio.run(main())
