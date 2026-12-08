"""Pure configurable experience and level calculations."""
from math import isqrt


def capped_gain(exp, amount, used, cap, total_used, total_cap, max_exp):
    return max(0, min(amount, cap-used, total_cap-total_used, max_exp-exp))


def quadratic_level(exp, *, step, max_level, max_exp):
    exp = max(0, min(max_exp, int(exp)))
    level = min(max_level, isqrt(exp // step) + 1)
    to_next = max(0, step * level * level - exp) if level < max_level else 0
    return exp, level, to_next
