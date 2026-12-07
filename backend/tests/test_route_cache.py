from app.world import geometry as world


def test_route_cache_keeps_ties_terrain_and_caller_ownership(monkeypatch):
    grid = {'width': 12, 'height': 12, 'layers': {
        'collision': [[0] * 12 for _ in range(12)],
        'terrain': [['grass'] * 12 for _ in range(12)]}}
    grid['layers']['terrain'][5][4] = 'water'
    grid['layers']['collision'][4][4] = 1
    monkeypatch.setattr(world, 'world_map', lambda: grid)
    goals = [(5, 5), (3, 7)]
    # Let the public entry point invalidate caches for the replacement map
    # before calling its private routing implementation directly.
    world.find_path((3, 5), goals)
    for animal in ({'sector': 'forest'}, {'sector': 'pond'}):
        for start in ((3, 5), (4, 4), (6, 6)):
            anchor = world.nearest_walkable(start, animal)
            expected = [list(t) for t in world._cached_route.__wrapped__(
                anchor, frozenset(goals), animal['sector'] == 'pond')]
            path = world.find_path(start, goals, animal)
            assert path == expected
            hits = world._cached_route.cache_info().hits
            path[0][0] = -1
            assert world.find_path(start, reversed(goals), animal) == expected
            assert world._cached_route.cache_info().hits == hits + 1
    monkeypatch.setattr(world, 'world_map', lambda: {**grid})
    world.find_path((3, 5), goals)
    assert world._cached_route.cache_info().hits == 0
