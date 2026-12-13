"""Track incremental registrations, unresolved gaps and tombstones."""


class Registry:
    def __init__(self, is_active=bool, status_key='status', *, gap_limit=100, agents=None):
        if gap_limit < 0:
            raise ValueError('gap_limit must be nonnegative')
        self.is_active, self.status_key, self.gap_limit = is_active, status_key, gap_limit
        self.agents = {} if agents is None else agents
        self.max_id = 0
        self.gap_watch = {}
        self.pending_ids = set()
        self.tombstones = set()
        self.meta = {}

    def initialize(self, rows):
        rows = list(rows)
        self.max_id = max((r['id'] for r in rows), default=0)
        self.pending_ids = {r['id'] for r in rows if not self.is_active(r[self.status_key])}

    def track_new(self, rows):
        seen = {r['id'] for r in rows}
        if seen:
            top = max(seen)
            for gap_id in range(self.max_id + 1, top):
                if gap_id not in seen:
                    self.gap_watch[gap_id] = 0
            self.max_id = top
        return sorted(seen)

    def resolve_gaps(self, found):
        candidates = []
        for gap_id in list(self.gap_watch):
            status = found.get(gap_id)
            if status is None:
                self.gap_watch[gap_id] += 1
                if self.gap_watch[gap_id] > self.gap_limit:
                    del self.gap_watch[gap_id]
            else:
                del self.gap_watch[gap_id]
                if self.is_active(status):
                    candidates.append(gap_id)
                else:
                    self.pending_ids.add(gap_id)
        return candidates

    def resolve_pending(self, flipped):
        flipped = list(flipped)
        self.pending_ids.difference_update(flipped)
        return flipped

    def filter_candidates(self, candidates, deleted):
        self.tombstones.update(deleted)
        for agent_id in self.tombstones:
            self.meta.pop(agent_id, None)
            self.pending_ids.discard(agent_id)
            self.gap_watch.pop(agent_id, None)
        return [c for c in dict.fromkeys(candidates)
                if c not in self.tombstones and c not in self.agents]


# Legacy hosts own the fields and can replace them between calls. Borrow only
# the fields each operation needs; tombstones remain authoritative at the host.
def initialize(state, rows, is_active, status_key):
    registry = Registry(is_active, status_key)
    registry.initialize(rows)
    state._max_agent_id = registry.max_id
    state._pending_ids = registry.pending_ids


def track_new(state, candidates, rows):
    if rows:
        registry = Registry()
        registry.max_id, registry.gap_watch = state._max_agent_id, state._gap_watch
        candidates.extend(registry.track_new(rows))
        state._max_agent_id = registry.max_id


def resolve_gaps(state, candidates, found, is_active):
    registry = Registry(is_active)
    registry.gap_watch, registry.pending_ids = state._gap_watch, state._pending_ids
    candidates.extend(registry.resolve_gaps(found))


def resolve_pending(state, candidates, flipped):
    registry = Registry()
    registry.pending_ids = state._pending_ids
    candidates.extend(registry.resolve_pending(flipped))


def filter_candidates(state, candidates, deleted):
    registry = Registry(agents=state.agents)
    if deleted:
        registry.meta = state._meta
        registry.pending_ids, registry.gap_watch = state._pending_ids, state._gap_watch
        for agent_id in deleted:
            state._exp.pop(agent_id, None)
    return registry.filter_candidates(candidates, deleted or ())
