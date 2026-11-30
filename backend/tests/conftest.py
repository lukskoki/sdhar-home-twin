"""Fixtures for the twin's tests: synthetic messages, no broker, no dataset, no model needed."""
from __future__ import annotations

import json

import pytest

from backend.tests.helpers import BASELINES
from backend.twin import limits as limits_mod
from backend.twin.state import initial_state


@pytest.fixture(scope="session")
def meta() -> dict:
    return json.loads(limits_mod.META_FILE.read_text())


@pytest.fixture(scope="session")
def limits(meta):
    return limits_mod.from_dicts(meta, BASELINES, {"hall_rule": {"exit_room": "hallway"}})


@pytest.fixture
def empty(limits):
    """The state before any message."""
    return initial_state(limits)


