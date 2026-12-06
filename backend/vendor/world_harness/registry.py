"""Track incremental registrations, unresolved gaps and tombstones."""


def initialize(state, rows, is_active, status_key):
    state._max_animal_id = max((r["id"] for r in rows), default=0)
    state._pending_ids = {r["id"] for r in rows if not is_active(r[status_key])}


def track_new(state, candidates, rows):
    if rows:
        seen = {r["id"] for r in rows}
        top = max(seen)
        for gap_id in range(state._max_animal_id + 1, top):
            if gap_id not in seen:
                state._gap_watch[gap_id] = 0
        state._max_animal_id = top
        candidates.extend(sorted(seen))


def resolve_gaps(state, candidates, found, is_active):
    for gap_id in list(state._gap_watch):
        status = found.get(gap_id)
        if status is None:
            state._gap_watch[gap_id] += 1
            if state._gap_watch[gap_id] > 100:
                del state._gap_watch[gap_id]
        else:
            del state._gap_watch[gap_id]
            if is_active(status):
                candidates.append(gap_id)
            else:
                state._pending_ids.add(gap_id)


def resolve_pending(state, candidates, flipped):
    state._pending_ids -= set(flipped)
    candidates.extend(flipped)


def filter_candidates(state, candidates, deleted):
    if deleted:
        for agent_id in deleted:
            state._meta.pop(agent_id, None)
            state._exp.pop(agent_id, None)
            state._pending_ids.discard(agent_id)
            state._gap_watch.pop(agent_id, None)
        candidates = [c for c in candidates if c not in deleted]
    return [c for c in dict.fromkeys(candidates) if c not in state.agents]
