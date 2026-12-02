import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from app.world import (find_path, interact_tiles, is_walkable, migrate_snapshot_state,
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
    assert (world["width"],world["height"],world["version"]) == (240,160,2)
    sources=[o for o in world["objects"].values() if o.get("sourceId")]
    assert len(sources)==21 and all(o["interactTiles"] for o in sources)
    routes=[("grassland:rest","oasis:drink",{"habitat":"草原"}),
            ("snow:rest","orchard:activity",{"habitat":"雪地"})]
    for start,end,animal in routes:
        path=find_path(tiles_of_address(start)[0],tiles_of_address(end),animal)
        assert path and all(is_walkable(x,y,animal) for x,y in path)
        print(f"CROSS MAP {start} -> {end}: length={len(path)}")


def test_world_version_migration_preserves_needs():
    state={"worldVersion":1,"tile":[999,999],"path":[[3,3]],"state":{"satiety":12,"energy":44}}
    assert migrate_snapshot_state(state,{"habitat":"林地"})
    assert state["worldVersion"]==2 and state["path"]==[] and state["state"]=={"satiety":12,"energy":44}
    assert state["tile"] in tiles_of_address("forest:rest")
