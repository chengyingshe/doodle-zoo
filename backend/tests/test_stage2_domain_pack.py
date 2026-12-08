import asyncio
from app.world.domain_pack import ZOO_PACK, NEED_DECAY, NEED_OVERRIDES, ENVIRONMENT_RULES
from world_harness.economy import NullEconomy, EconomyPlugin
from world_harness.harness import NPCHarness


def test_frozen_config_and_registration():
    from app.world.animal_harness import AnimalHarness
    assert AnimalHarness.tick is NPCHarness.tick
    assert AnimalHarness.advance_paths is NPCHarness.advance_paths
    assert ZOO_PACK.world_map()['version'] == 3
    assert {d.key for d in ZOO_PACK.activities()} >= {'forage', 'gather', 'craft'}
    assert NEED_DECAY['satiety'] == {'sleep': .4, 'move': 1.6, None: 1.2}
    assert NEED_OVERRIDES == (('satiety', 35, 'forage'), ('energy', 25, 'rest'), ('mood', 35, 'drink'))
    assert ENVIRONMENT_RULES['feed_main'][0]['satiety'] == 30
    instance = AnimalHarness.__new__(AnimalHarness)
    assert instance.persona_factory({'species': 'cat', 'voice': 'soft', 'state': {}}) == {'species': 'cat', 'voice': 'soft'}


def test_null_economy_is_inert():
    async def exercise():
        plugin: EconomyPlugin = NullEconomy()
        agent, ctx = {}, {}
        assert plugin.target_recipe(agent) is None
        assert await plugin.try_start(agent, ctx) is None
        assert await plugin.complete(agent, ctx) == []
        assert await plugin.release(agent, ctx) is None
        assert await plugin.quote({}, ctx) is None
        assert await plugin.trade({}, ctx) is None
        assert await plugin.ledger({}, ctx) is None
        assert agent == ctx == {}
    asyncio.run(exercise())
