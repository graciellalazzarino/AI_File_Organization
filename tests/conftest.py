"""Pytest fixtures. Helpers live in tests/helpers.py."""

import pytest

from wooa.store import Store


# ----------------------------------------------------------------------- C8
@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "test.db")
    yield s
    s.close()
