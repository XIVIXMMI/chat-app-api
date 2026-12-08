"""Shared fixtures: every test gets a fresh in-memory store and connection
manager, so tests never leak state into each other."""

import sys
from pathlib import Path

import pytest

# Make the project root importable no matter where pytest is invoked from.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.main as main_module  # noqa: E402
from app.storage import RoomStore  # noqa: E402
from app.ws import ConnectionManager  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_state():
    """Replace the module-level singletons with fresh ones for each test."""
    main_module.store = RoomStore()
    main_module.manager = ConnectionManager()
    yield


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    with TestClient(main_module.app) as test_client:
        yield test_client
