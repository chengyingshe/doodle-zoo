"""Persistent rule calendar execution. The caller owns the snapshot lock."""
import json
import math

from world_harness.rng import RngService
from world_harness.tick import window_status
from app.domain.calendar import events_for_date, LABELS, roll
from app.world.geometry import tiles_of_address, spawn_state
from .species_behavior import species_key


async def event_memory(conn, aid, event_id, text, importance=3):
    await conn.execute('''INSERT INTO animal_memories(animal_id,importance,content,metadata)
        SELECT $1,$2,$3,jsonb_build_object('calendarEvent',$4::bigint)
        WHERE NOT EXISTS (SELECT 1 FROM animal_memories WHERE animal_id=$1
        AND metadata->>'calendarEvent'=$4::text)''', aid, importance, text, event_id)


_EVENT_RNG = RngService(lambda domain, key: f'{key[0]}:{key[1]}')


def visitor_state(payload, eid, minute):
    from app.world.geometry import animal_sector, world_map, is_walkable, start_path, advance_movement
    rng=_EVENT_RNG.stream('visitor', (eid, minute//10))
    own=spawn_state(payload,rng)
    sector=animal_sector(payload)
    region=next(r for r in world_map()['regions'] if r['id']==sector)
    x,y,w,h=region['rect']
    edge=[t for t in tiles_of_address(f'{sector}:path') if min(abs(t[0]-x),abs(t[0]-(x+w-1)),abs(t[1]-y),abs(t[1]-(y+h-1)))<=5 and is_walkable(*t,payload)]
    if edge:
        tile=rng.choice(edge);own.update(tile=tile,pos=list(map(float,tile)))
        target=rng.choice(edge);start_path(own,[target],payload)
    own.update(habitat=payload['habitat'],name=payload['name'],speciesLabel=payload['speciesLabel'],temporary=True,intent='walk',phaseLabel='野外来客',action='move' if own['path'] else 'rest')
    return own


async def execute_calendar(harness, day, clock, world, animals, snapshot):
    minute = int(clock['hhmm'][:2])*60+int(clock['hhmm'][3:])
    directives, active, announcements = {}, [], []
    for key in list(snapshot):
        if str(key).startswith('visitor:'): snapshot.pop(key)
        else: snapshot[key].pop('eventBubble', None)
    async with harness.pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('world-calendar'))")
        for event in events_for_date(day, world['weather'], list(animals.values())):
            if event['event_type'] in {'peacock_show','turtle_race','hummingbird_tour'}:
                exists=await conn.fetchval('SELECT EXISTS(SELECT 1 FROM world_events_calendar WHERE game_date=$1 AND event_type=$2 AND start_game_min=$3)',day,event['event_type'],event['start_game_min'])
                count=await conn.fetchval("SELECT count(*) FROM world_events_calendar WHERE game_date=$1 AND event_type IN ('peacock_show','turtle_race','hummingbird_tour','parrot_echo')",day)
                if not exists and count>=2: continue
            await conn.execute('''INSERT INTO world_events_calendar(game_date,event_type,start_game_min,end_game_min,payload)
                VALUES($1,$2,$3,$4,$5::jsonb) ON CONFLICT DO NOTHING''',
                day,event['event_type'],event['start_game_min'],event['end_game_min'],event['payload'])
        rows = await conn.fetch("SELECT * FROM world_events_calendar WHERE status<>'done' ORDER BY game_date,start_game_min,id FOR UPDATE")
        for row in rows:
            e=dict(row); kind=e['event_type']; payload=dict(e['payload']); eid=e['id']
            label=LABELS[kind]
            if kind=='plaza_party' and world['weather']=='rain': label='🎉 小镇屋檐派对'
            if kind=='morning_chorus' and (world['weather']=='rain' or payload.get('cancelled')):
                payload['cancelled']='rain'
                await conn.execute("UPDATE world_events_calendar SET status='done',payload=$2::jsonb WHERE id=$1",eid,payload)
                continue
            status = window_status(day, minute, e['game_date'], e['start_game_min'], e['end_game_min'])
            if status == 'ended':
                await conn.execute("UPDATE world_events_calendar SET status='done' WHERE id=$1",eid)
                if e['status']=='active' and kind=='turtle_race' and payload.get('entrants'):
                    for entrant in payload['entrants']:
                        if str(entrant) in snapshot: snapshot[str(entrant)]['speed']=2.5
                    winner=max(payload['entrants'],key=lambda aid:payload.get('raceSpeeds',{}).get(str(aid),0))
                    label=f"🏆 {animals.get(winner,{}).get('name','伙伴')}赢得了乌龟慢跑赛"
                    await event_memory(conn,winner,eid,label,4)
                    await conn.execute("UPDATE animal_memories SET importance=4,content=$3 WHERE animal_id=$1 AND metadata->>'calendarEvent'=$2",winner,str(eid),label)
                if e['status']=='active':
                    announcements.append(dict(type='world_event',eventType=kind,phase='end',label=label,gameTime=clock))
                continue
            if status != 'open': continue
            goals=tiles_of_address('town:social'); participants=[]
            if kind=='plaza_party':
                participants=[aid for aid,a in animals.items() if not (a.get('nocturnal') and snapshot.get(str(aid),{}).get('intent')=='sleep')]
            elif kind=='morning_chorus':
                participants=[aid for aid,a in animals.items() if species_key(a) in {'bird','owl','parrot','duck','frog'}]
                goals=tiles_of_address('meadow:social')
            elif kind=='anniversary':
                for honoree in payload.get('honorees',[payload]):
                    aid=honoree['animalId']; participants.append(aid)
                    friends=await conn.fetch('''SELECT CASE WHEN a_id=$1 THEN b_id ELSE a_id END id
                        FROM relationships WHERE a_id=$1 OR b_id=$1 ORDER BY affinity DESC LIMIT 3''',aid)
                    participants.extend(r['id'] for r in friends)
                goals=[snapshot.get(str(payload['animalId']),{}).get('tile',goals[0])]
                label=f"🎂 今天是{payload.get('name','伙伴')}入园第{payload.get('days',30)}天"
            elif kind=='peacock_show':
                center=snapshot.get(str(payload['animalId']),{}).get('tile',goals[0]);goals=[center]
                participants=[aid for aid in animals if math.dist(snapshot.get(str(aid),{}).get('tile',[0,0]),center)<=6]
            elif kind=='hummingbird_tour':
                participants=[payload['animalId']]
                stage=min(2,(minute-e['start_game_min'])//20)
                goals=tiles_of_address(['meadow:social','orchard:activity','mushroom-forest:social'][stage])
                center=snapshot.get(str(payload['animalId']),{}).get('pos',goals[0])
                rewarded=set(payload.get('rewarded',[]))
                for aid in animals:
                    own=snapshot.get(str(aid),{})
                    if aid not in rewarded and math.dist(own.get('pos',own.get('tile',[0,0])),center)<=6:
                        state=own.setdefault('state',{});state['mood']=min(100,float(state.get('mood',70))+2)
                        await event_memory(conn,aid,eid,label)
                        rewarded.add(aid)
                payload['rewarded']=sorted(rewarded)
                await conn.execute('UPDATE world_events_calendar SET payload=$2::jsonb WHERE id=$1',eid,payload)
            elif kind=='turtle_race':
                entrants=payload.get('entrants')
                if not entrants:
                    others=sorted(aid for aid in animals if aid!=payload['animalId'])
                    others.sort(key=lambda aid:roll(day,f'race:{aid}'))
                    entrants=[payload['animalId']]+others[:2];payload['entrants']=entrants
                    payload['raceSpeeds']={str(aid):(0.6 if species_key(animals[aid])=='turtle' else 1.2)+roll(day,f'speed:{aid}')%100/100 for aid in entrants}
                for aid in entrants:
                    if str(aid) in snapshot: snapshot[str(aid)]['speed']=payload['raceSpeeds'][str(aid)]
                center=goals[0]
                participants=entrants+[aid for aid in animals if math.dist(snapshot.get(str(aid),{}).get('pos',snapshot.get(str(aid),{}).get('tile',[0,0])),center)<=6]
                goals=tiles_of_address('town:activity') or goals
                elapsed=minute-e['start_game_min']
                if elapsed>=30: goals=list(reversed(goals))
            elif kind=='wild_visitor':
                key=f"visitor:{eid}"
                snapshot[key]=visitor_state(payload,eid,minute)
            participants=sorted(set(participants)&set(animals))
            if e['status']=='scheduled':
                await conn.execute("UPDATE world_events_calendar SET status='active',payload=$2::jsonb WHERE id=$1",eid,payload)
                await conn.execute("""INSERT INTO npc_director_jobs(game_day,kind,event_id,hhmm,label)
                    VALUES($1,'comment',$2,$3,$4) ON CONFLICT DO NOTHING""", day, eid, clock['hhmm'], label)
                announcements.append(dict(type='world_event',eventType=kind,phase='start',label=label,gameTime=clock))
                for aid in participants:
                    importance=5 if kind=='anniversary' and aid in {x['animalId'] for x in payload.get('honorees',[payload])} else 3
                    await event_memory(conn,aid,eid,label,importance)
                rewards=([aid for aid in animals if aid not in participants] if kind=='morning_chorus' else participants if kind=='peacock_show' else [])
                for aid in rewards:
                    state=snapshot.get(str(aid),{}).get('state',{})
                    state['mood']=min(100,float(state.get('mood',70))+(3 if kind=='morning_chorus' else 4))
            marker=dict(type=kind,label=label,endsAtGameMin=e['end_game_min'],tile=(snapshot[f'visitor:{eid}']['tile'] if kind=='wild_visitor' else goals[0]),id=eid)
            active.append(marker)
            for aid in participants:
                if kind=='anniversary' and aid in {x['animalId'] for x in payload.get('honorees',[payload])}:
                    snapshot.get(str(aid),{})['eventBubble']='🎂 今天是我的入园纪念日'
                directives[aid]=dict(goals=([goals[-1]] if kind=='turtle_race' and aid in payload.get('entrants',[]) else goals),label=label,id=eid,eventType=kind,animation='hop' if kind=='turtle_race' and aid in payload.get('entrants',[]) else 'note' if kind=='morning_chorus' else 'sparkle')
    for announcement in announcements: await harness.publish(announcement)
    world['activeEvent']=active[0] if active else None
    world['activeEvents']=active
    await harness.redis.set('world:state',json.dumps(world,ensure_ascii=False))
    return directives
