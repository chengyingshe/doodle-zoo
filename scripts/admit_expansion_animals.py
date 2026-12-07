#!/usr/bin/env python3
"""Explicit, resumable upload to an operator-selected zoo endpoint."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

import httpx
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.domain.expansion_animals import ROSTER


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--art', type=Path, required=True)
    args = parser.parse_args()
    # Check the entire delivery before creating the first birth job.
    for _, _, _, _, filename in ROSTER.values():
        with Image.open(args.art / filename) as artwork:
            artwork.load()
    with httpx.Client(base_url=args.url, headers={'Authorization': 'Bearer ' + os.environ['ZOO_ADMIN_TOKEN']}, timeout=60) as client:
        graph = client.get('/api/world/graph'); graph.raise_for_status()
        known = {a['name']: a for a in graph.json()['nodes']}
        for name, (species, habitat, _, _, artwork) in ROSTER.items():
            if name in known:
                node = known[name]
                if node['species_label'] != species or node['habitat'] != habitat:
                    raise RuntimeError(f'同名但物种或栖息地不符：{name}')
                continue
            data = dict(name=name, deviceId='keeper-expansion-v1140', speciesMode='custom',
                        customSpecies=species, expansionRoster=name)
            response = client.post('/api/animals/analyze', data=data,
                                   files={'image': (artwork, (args.art / artwork).read_bytes(), 'image/png')})
            response.raise_for_status()
            aid = response.json()['animalId']
            print(json.dumps({'name': name, 'id': aid, 'status': 'queued'}, ensure_ascii=False), flush=True)
            for _ in range(180):
                status = client.get(f'/api/animals/{aid}/birth'); status.raise_for_status()
                payload = status.json()
                if payload['analysis_status'] in ('complete', 'failed'):
                    print(json.dumps(payload, ensure_ascii=False), flush=True)
                    if payload['analysis_status'] == 'failed':
                        raise RuntimeError(f'出生分析失败：{aid}')
                    break
                time.sleep(3)
            else:
                raise RuntimeError(f'入园等待超时：{aid}')


if __name__ == '__main__':
    main()
