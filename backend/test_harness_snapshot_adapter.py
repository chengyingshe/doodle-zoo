from app.world.harness_snapshot import kernel_snapshot, zoo_snapshot


def test_extensions_and_legacy_record_round_trip():
    flat = {'1': {'tile': [1, 2], 'inventory': {'bag': {'wood': 2}},
                  'completedIntentAt': {'rest': 42}, 'ext': {'existing': True}},
            'visitor:7': {'name': 'guest', 'path': []}}
    expected = {key: record.copy() for key, record in flat.items()}
    view = kernel_snapshot(flat)
    assert view['1']['ext']['inventory']['bag'] == {'wood': 2}
    assert view['1']['ext']['completedIntentAt'] == {'rest': 42}
    assert view['visitor:7']['ext'] == {'name': 'guest'}
    assert zoo_snapshot(view, flat) is flat
    assert flat == expected
