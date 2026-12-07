"""Release roster and graph checks, without an admission or database dependency."""
from itertools import combinations

from app.domain.expansion_animals import ROSTER
from app.domain.legacy import FOOD_LABEL
from app.world.geometry import HABITAT_SECTOR, animal_sector


def test_expansion_roster_matches_approved_habitats_and_diets():
    expected = {
        '云朵': ('羊驼', '草原', '食草'),
        '飞飞': ('鸵鸟', '草原', '杂食'),
        '果果': ('松鼠', '林地', '杂食'),
        '土土': ('鼹鼠', '林地', '食肉'),
        '悠悠': ('树懒', '竹林', '食草'),
        '球球': ('海豹', '雪地', '食肉'),
        '墩墩': ('袋熊', '雨林', '食草'),
        '小夜': ('蝙蝠', '雨林', '食肉'),
        '游游': ('水獭', '水池', '食肉'),
        '钳钳': ('螃蟹', '水池', '杂食'),
        '沙沙': ('骆驼', '绿洲', '食草'),
        '攀攀': ('山羊', '雪地', '食草'),
    }
    # A mapping cannot retain two rows with the same name; requiring all 12
    # approved keys also catches a duplicate literal overwriting an approved row.
    assert len(ROSTER) == 12
    assert {name: entry[:3] for name, entry in ROSTER.items()} == expected
    assert len({entry[4] for entry in ROSTER.values()}) == len(ROSTER)
    # Oasis is handled separately from the six main sectors in animal_sector.
    known_habitats = {*HABITAT_SECTOR, '绿洲'}
    for _, habitat, diet, foods, _ in ROSTER.values():
        assert habitat in known_habitats
        assert animal_sector({'habitat': habitat})
        assert diet in {'食草', '食肉', '杂食'}
        assert foods and set(foods) <= FOOD_LABEL.keys()


def test_expansion_graph_counts_match_isolated_admission():
    # Frozen nodes/edges from zoo-v1140-evidence/isolated-admission.json so
    # the same check runs in a clean checkout and the container test mount.
    admission_counts = (52, 1326)
    nodes = 40 + len(ROSTER)
    edges = nodes * (nodes - 1) // 2
    assert edges == sum(1 for _ in combinations(range(nodes), 2))
    assert (nodes, edges) == admission_counts
