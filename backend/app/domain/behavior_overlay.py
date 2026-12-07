"""Weather and nocturnal plan overlays, preserving twelve schedule entries."""
import math
from .species_behavior import behavior_fields
from app.world.geometry import animal_sector, tiles_of_address, safe_destination, is_walkable


def shelter_tiles(animal: dict, position: list) -> list:
    arenas = [tiles_of_address(f'{animal_sector(animal)}:rest'), tiles_of_address('town:social')]
    arenas = [[t for t in arena if safe_destination(t) and is_walkable(*t, animal)] for arena in arenas]
    return min((arena for arena in arenas if arena),
               key=lambda arena: min(math.dist(position, t) for t in arena), default=[])


def overlay_plan(plan: list[dict], animal: dict, weather: str, season: str) -> list[dict]:
    plan = [dict(item) for item in plan]
    if behavior_fields(animal)[0]:
        slots = [
            ('00:00','social','夜间社交'), ('01:30','visit','夜里串门'),
            ('03:00','forage','深夜觅食'), ('05:00','walk','黎明回窝'),
            ('06:00','sleep','白天睡觉'), ('12:00','drink','午间饮水'),
            ('12:15','sleep','白天睡觉'), ('18:00','forage','黄昏觅食'),
            ('19:00','social','夜间社交'), ('20:00','scenic','夜游景点'),
            ('21:00','groom','梳理毛发'), ('22:00','play','月下玩耍')]
        addresses = {item['activity']:item.get('address') for item in plan if item.get('address')}
        plan = []
        for index, (start, activity, label) in enumerate(slots):
            end = int(slots[index+1][0][:2])*60+int(slots[index+1][0][3:])-1 if index < 11 else 1439
            item = dict(start=start, end=f'{end//60:02d}:{end%60:02d}', activity=activity, label=label)
            if activity in addresses:
                item['address'] = addresses[activity]
            plan.append(item)
    for item in plan:
        if weather == 'rain' and item['activity'] in {'scenic','visit'}:
            item.update(activity='shelter', label='找个地方躲雨')
            item.pop('address', None)
        if season == 'winter' and item['activity'] == 'sunbathe':
            item['label'] = '雪地玩耍' if animal_sector(animal) == 'snow' else '围炉取暖'
            item['address'] = f'{animal_sector(animal)}:activity' if animal_sector(animal) == 'snow' else 'town:social'
    return plan


def default_activity(planned: str, animal: dict, hhmm: str, state: dict) -> str:
    # Survival overrides remain in the harness and are applied after this default.
    if behavior_fields(animal)[0] and '06:00' <= hhmm < '18:00':
        return 'sleep'
    return planned
