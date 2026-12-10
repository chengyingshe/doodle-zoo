"""Deterministic workshop rules; hosts supply configuration and geometry."""
import hashlib
import math
import random
import time


def _animals(snapshot):
    return snapshot.get('animals', snapshot)


class WorkshopRules:
    def __init__(self, config, *, animal_sector, nearest_walkable, find_path):
        self.CONFIG = config
        self.CAPACITY = 30
        self.ITEM_CAPACITY = 12
        self.ITEMS = config['items']
        self.RECIPES = config['recipes']
        self.animal_sector = animal_sector
        self.nearest_walkable = nearest_walkable
        self.find_path = find_path

    def inventory(self, own):
        raw = own.get('inventory', {})
        if 'bag' not in raw:
            collection = {k: v for k, v in raw.items() if k in self.ITEMS and self.ITEMS[k]['tier'] >= 3}
            raw = {'bag': {k: v for k, v in raw.items() if k not in collection},
                   'collection': collection, 'version': 0}
            own['inventory'] = raw
        raw.setdefault('collection', {})
        raw.setdefault('version', 0)
        own.setdefault('crafting', None)
        return raw['bag']

    def used_slots(self, bag):
        return sum(max(0, q) for q in bag.values())

    def can_add(self, bag, item, qty=1):
        return qty >= 0 and self.used_slots(bag)+qty <= self.CAPACITY and bag.get(item, 0)+qty <= self.ITEM_CAPACITY

    def add_item(self, bag, item, qty=1):
        amount = max(0, min(int(qty), self.CAPACITY-self.used_slots(bag), self.ITEM_CAPACITY-bag.get(item, 0)))
        if amount:
            bag[item] = bag.get(item, 0)+amount
        return amount

    def efficiency(self, state, level=1):
        cfg = self.CONFIG['efficiency']
        weighted = sum(float(state.get(k, 75))/100*w for k, w in cfg['weights'].items())
        return max(cfg['minimum'], min(cfg['maximum'], weighted)) * min(cfg['levelCap'], 1+cfg['levelStep']*max(0, int(level)-1))

    def _take(self, bag, inputs):
        for key, qty in inputs.items():
            bag[key] -= qty
            if not bag[key]:
                del bag[key]

    def craft_result(self, bag, recipe, byproduct=False):
        """Compatibility pure transform; tier-three output belongs in collection."""
        spec = self.RECIPES[recipe]
        if any(bag.get(k, 0) < q for k, q in spec['inputs'].items()):
            return None
        result = dict(bag)
        self._take(result, spec['inputs'])
        if spec['tier'] == 2 and not self.add_item(result, recipe):
            return None
        return result

    def available_recipes(self, bag):
        return sorted(k for k in self.RECIPES if self.craft_result(bag, k) is not None)

    def primary_deficit(self, bag, recipe):
        """Expand missing secondary inputs, sharing available primary stock."""
        needed = {}
        for key, qty in self.RECIPES[recipe]['inputs'].items():
            missing = max(0, qty-bag.get(key, 0)) if key in self.RECIPES else qty
            if key in self.RECIPES:
                for raw, count in self.RECIPES[key]['inputs'].items():
                    needed[raw] = needed.get(raw, 0)+missing*count
            else:
                needed[key] = needed.get(key, 0)+missing
        return {k: q-bag.get(k, 0) for k, q in needed.items() if q > bag.get(k, 0)}

    def _stable_shard(self, animal_id, size):
        """Process-independent shard for otherwise equal recipe candidates."""
        digest = hashlib.sha256(str(animal_id).encode()).digest()
        return int.from_bytes(digest[:8], 'big') % size

    def _minimum_deficit(self, candidates, animal_id, near_tie=False):
        if not candidates:
            return None
        candidates.sort(key=lambda candidate: (candidate[0], candidate[1]))
        minimum = candidates[0][0]
        limit = minimum + 1 if near_tie else minimum
        tied = [key for deficit, key in candidates if deficit <= limit]
        return tied[self._stable_shard(animal_id, len(tied))] if len(tied) > 1 else tied[0]

    def target_recipe(self, bag, animal_id=0):
        # Eligibility remains the expanded primary-item quantity (<=6). Within
        # that set, the R1 near-tie band is one item above the minimum; this keeps
        # quantity-first selection while avoiding a structural single-target bias.
        eligible = []
        for key, spec in self.RECIPES.items():
            if spec['tier'] != 3:
                continue
            deficit = self.primary_deficit(bag, key)
            if sum(deficit.values()) <= 6:
                eligible.append((sum(deficit.values()), key))
        if eligible:
            return self._minimum_deficit(eligible, animal_id, near_tie=True)
        # Secondary fallback remains a true equal-deficit tie, not a near-tie.
        candidates = [(sum(self.primary_deficit(bag, k).values()), k) for k, r in self.RECIPES.items()
                      if r['tier'] == 2 and bag.get(k, 0) < 3]
        return self._minimum_deficit(candidates, animal_id)

    def persistent_target(self, own, bag, animal_id):
        """Keep a target through intermediate inventory changes (R3)."""
        current = own.get('targetRecipe')
        if current in self.RECIPES:
            spec = self.RECIPES[current]
            if spec['tier'] == 3 and sum(self.primary_deficit(bag, current).values()) <= 6:
                return current
            if spec['tier'] == 2 and bag.get(current, 0) < 3:
                return current
        return self.target_recipe(bag, animal_id)

    def next_recipe(self, bag, target):
        if not target:
            return None
        available = self.available_recipes(bag)
        if target in available:
            return target
        return next((k for k in sorted(self.RECIPES[target]['inputs'])
                     if k in available and bag.get(k, 0) < self.RECIPES[target]['inputs'][k]), None)

    def roll_byproduct(self, rng=random):
        return rng.random() < self.CONFIG['byproductChance']

    def pity_roll(self, misses, rng=random):
        hit = self.roll_byproduct(rng)  # Always draw, including guaranteed outcomes.
        hit = hit or misses >= 15
        return hit, 0 if hit else misses+1

    def resource_state(self, previous=None, now=None):
        now = time.time() if now is None else now
        previous = list(previous.values()) if isinstance(previous, dict) else previous or []
        old = {p['id']: p for p in previous}
        result = []
        for spec in self.CONFIG['resources']:
            p = {**spec, **old.get(spec['id'], {})}
            p.setdefault('stock', 5)
            p.setdefault('refilledAt', now)
            steps = max(0, int((now-p['refilledAt'])//180))  # 36 game minutes at 12x
            if steps:
                p['stock'] = min(5, p['stock']+steps)
                p['refilledAt'] += steps*180
            p.setdefault('reservations', [])
            p.update(maxStock=5, reserved=len(p['reservations']), habitat=p.get('sector'))
            result.append(p)
        return result

    def release_reservation(self, own, aid, resources):
        for p in resources:
            p['reservations'] = [x for x in p.get('reservations', []) if str(x) != str(aid)]
            p['reserved'] = len(p['reservations'])
        own.pop('resourceTarget', None)

    def gather_destination(self, own, animal, resources, animal_id=0):
        bag = self.inventory(own)
        target = self.persistent_target(own, bag, animal_id)
        own['targetRecipe'] = target
        missing = self.primary_deficit(bag, target) if target else {}
        origin = own.get('pos') or own['tile']
        candidates = sorted((p for p in resources if p['item'] in missing and
                             p['stock']-len(p.get('reservations', [])) > 0 and self.can_add(bag, p['item'])),
                            key=lambda p: (math.dist(origin, p['tile'])*(1 if p['sector'] == self.animal_sector(animal) else 2), p['id']))
        for p in candidates:
            tile = self.nearest_walkable(p['tile'], animal)
            if tile and (math.dist(origin, tile) < 1 or self.find_path(origin, [tile], animal)):
                return p, list(tile)
        return None

    def admitted(self, state, recipe):
        hunger, energy = (45, 35) if self.RECIPES[recipe]['tier'] == 3 else (40, 30)
        return state['satiety'] >= hunger and state['energy'] >= energy

    def station_assignment(self, snapshot):
        """Stable admission for all already-arrived contenders, independent of dict order."""
        animals = _animals(snapshot)
        occupied = {o['crafting']['station']: str(a) for a, o in animals.items()
                    if isinstance(o, dict) and o.get('crafting') and o['crafting'].get('state') == 'crafting'
                    and o['crafting'].get('station') is not None}
        waiting = sorted((o['workshopArrival'], int(a)) for a, o in animals.items()
                         if isinstance(o, dict) and o.get('workshopArrival') is not None
                         and str(a) not in occupied.values())
        assignments = {a: s for s, a in occupied.items()}
        free = [s for s in range(3) if s not in occupied]
        for (_, aid), station in zip(waiting, free):
            assignments[str(aid)] = station
        queue = [str(a) for _, a in waiting[len(free):len(free)+2]]
        return assignments, queue
