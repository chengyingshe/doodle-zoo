import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from app.world import find_path, interact_tiles, is_walkable, tiles_of_address, world_map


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
    world=world_map(); water=next([x,y] for y,row in enumerate(world["layers"]["terrain"]) for x,v in enumerate(row) if v=="water" and world["layers"]["collision"][y][x]==0)
    start=tiles_of_address("pond:rest")[0]
    hippo={"species":"hippo","habitat":"水池"}; lion={"species":"lion","habitat":"草原"}
    hippo_path=find_path(start,[water],hippo); lion_path=find_path(start,[water],lion)
    assert hippo_path and not lion_path
    print(f"WATER OK tile={water}: hippo path length={len(hippo_path)}, lion path length={len(lion_path)}")
