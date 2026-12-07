"""Track completed plan slots without changing the twelve-slot planner."""


def mark_completed(own, clock, plan):
    day = clock['day']
    if own.get('scheduleProgressDay') != day:
        own['scheduleProgressDay'] = day
        own['completedScheduleSlots'] = []
    item = own.get('scheduleItem') or {}
    # Needs overrides (e.g. urgent foraging) do not complete a different plan.
    if own.get('phase') != 'acting' or own.get('intent') != item.get('activity'):
        return False
    starts = {p.get('start') for p in plan if p.get('start')}
    if len(plan) != 12 or len(starts) != 12 or item.get('start') not in starts:
        return False
    done = set(own.get('completedScheduleSlots') or [])
    done.add(item['start'])
    own['completedScheduleSlots'] = sorted(done)
    return starts <= done
