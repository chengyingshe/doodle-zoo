"""Shared paths and isolated database configuration for backend tests."""
import os
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def workshop_dsn():
    dsn = os.getenv('WORKSHOP_TEST_DSN')
    if not dsn:
        pytest.skip('requires isolated WORKSHOP_TEST_DSN')
    return dsn
