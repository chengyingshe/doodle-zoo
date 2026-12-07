import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from app.world.geometry import (find_path, interact_tiles, is_walkable, migrate_snapshot_state,
                       tiles_of_address, world_map)


def test_cross_habitat_path_and_collision():
    lion={"species":"lion","habitat":"草原"}
    start=tiles_of_address("grassland:rest")[0]
    path=find_path(start,interact_tiles("bamboo-grove"),lion)
    assert path
    world=world_map()
    assert all(is_walkable(x,y,lion) for x,y in path)
    sectors=[]
    for x,y in [start,*path]:
        value=world["layers"]["sector"][y][x] or "path"
        if not sectors or sectors[-1]!=value: sectors.append(value)
    print(f"PATH OK lion grassland rest -> bamboo interact: length={len(path)}, sectors={' -> '.join(sectors)}")


def test_water_rules():
    world=world_map(); px,py,pw,ph=next(r["rect"] for r in world["regions"] if r["id"]=="pond")
    water=next([x,y] for y,row in enumerate(world["layers"]["terrain"]) for x,v in enumerate(row) if px<=x<px+pw and py<=y<py+ph and v=="water" and world["layers"]["collision"][y][x]==0)
    start=tiles_of_address("pond:rest")[0]
    hippo={"species":"hippo","habitat":"水池"}; lion={"species":"lion","habitat":"草原"}
    hippo_path=find_path(start,[water],hippo); lion_path=find_path(start,[water],lion)
    assert hippo_path and not lion_path
    print(f"WATER OK tile={water}: hippo path length={len(hippo_path)}, lion path length={len(lion_path)}")


def test_expanded_world_routes_and_sources():
    world=world_map()
    assert (world["width"],world["height"],world["version"]) == (240,212,3)
    sources=[o for o in world["objects"].values() if o.get("sourceId")]
    assert len(sources)==28 and all(o["interactTiles"] for o in sources)
    routes=[("grassland:rest","oasis:drink",{"habitat":"草原"}),
            ("snow:rest","orchard:activity",{"habitat":"雪地"})]
    for start,end,animal in routes:
        path=find_path(tiles_of_address(start)[0],tiles_of_address(end),animal)
        assert path and all(is_walkable(x,y,animal) for x,y in path)
        print(f"CROSS MAP {start} -> {end}: length={len(path)}")


def test_world_version_migration_preserves_needs():
    for previous_version in (1, 2):
        state={"worldVersion":previous_version,"tile":[999,999],"path":[[3,3]],"state":{"satiety":12,"energy":44}}
        assert migrate_snapshot_state(state,{"habitat":"林地"})
        assert state["worldVersion"]==3 and state["path"]==[] and state["state"]=={"satiety":12,"energy":44}
        assert state["tile"] in tiles_of_address("forest:rest")
        assert not migrate_snapshot_state(state,{"habitat":"林地"})


def test_fix2_bamboo_placement_and_landmark_labels():
    import math
    world = world_map()
    layers = world['layers']
    bamboo = [o for o in world['objects'].values() if o['type'] == 'bamboo'
              and layers['sector'][o['tiles'][0][1]][o['tiles'][0][0]] == 'bamboo']
    assert len(bamboo) >= 40
    reserved = {tuple(t) for o in world['objects'].values() if o.get('sourceId') for t in o['interactTiles']}
    for obj in bamboo:
        if obj.get('sourceId'):
            continue
        for x, y in obj['tiles']:
            assert layers['terrain'][y][x] == 'bamboo-floor'
            assert not layers['arena'][y][x]
            assert (x, y) not in reserved
    landmarks = [o for o in world['objects'].values() if len(o['tiles']) >= 6
                 or o['type'] in {'waterfall', 'fountain', 'hut', 'cabin'}]
    for region in world['regions']:
        x, y = region['labelAnchor']
        for obj in landmarks:
            dx = max(min(t[0] for t in obj['tiles'])-.2-x, 0, x-max(t[0] for t in obj['tiles'])-1.2)
            dy = max(min(t[1] for t in obj['tiles'])-1.1-y, 0, y-max(t[1] for t in obj['tiles'])-1)
            assert math.hypot(dx, dy) >= 4


def test_expansion_habitat_sources_and_resource_refill():
    from app.domain import workshop
    from app.domain.legacy import SOURCE_MAP
    world = world_map()
    scenarios = [('coast', 'coast-fish', '水池', 'pond'), ('snow-camp', 'camp-grass', '雪地', 'snow'),
                 ('tea-house', 'tea-bamboo', '竹林', 'bamboo'), ('lake-island', 'island-fish', '水池', 'pond')]
    for region, food, habitat, sector in scenarios:
        assert habitat in SOURCE_MAP[food]['habitats']
        start = tiles_of_address(f'{sector}:rest')[0]
        assert find_path(start, interact_tiles(food), {'habitat': habitat})
        point = next(r for r in workshop.resource_state(now=0) if r['id'].startswith(region+'-'))
        assert point['stock'] == 5 and point['label']
        assert find_path(start, [point['tile']], {'habitat': habitat})
        point['stock'] = 2
        for after, expected in [(179, 2), (180, 3), (1000, 5)]:
            assert next(r for r in workshop.resource_state([point], now=after) if r['id'] == point['id'])['stock'] == expected
