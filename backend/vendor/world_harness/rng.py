"""Deterministic streams and hash rolls; seed formatting belongs to the host."""
from hashlib import sha256
import random


class RngService:
    def __init__(self, seed_for):
        self._seed_for = seed_for

    def stream(self, domain, key):
        return random.Random(self._seed_for(domain, key))

    def choice(self, domain, key, values):
        """Choose from a sequence with a fresh stream for this key."""
        return self.stream(domain, key).choice(values)

    def shuffle(self, domain, key, values):
        """Return a shuffled list without changing the input."""
        result = list(values)
        self.stream(domain, key).shuffle(result)
        return result

    def roll(self, domain, key):
        return int(sha256(self._seed_for(domain, key).encode()).hexdigest()[:8], 16)


def weighted_pick(pick, choices, weights, *, error='weights must sum to 100'):
    for choice, weight in zip(choices, weights):
        if pick < weight:
            return choice
        pick -= weight
    raise AssertionError(error)
