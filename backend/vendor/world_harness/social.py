"""Undirected relationship edges and proximity checks."""
from dataclasses import dataclass
from itertools import combinations
from math import dist


@dataclass
class Relationship:
    a: int
    b: int
    affinity: float
    last_interaction: int | None = None


def pairs(ids):
    return combinations(sorted(ids), 2)


def nearby(a, b, radius):
    return dist(a, b) <= radius
