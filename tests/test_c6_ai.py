"""C6 local-model adapter - FR-07, NFR-01, NFR-14 (no real model needed)."""

import pytest

from tests.helpers import TODO
from wooa.ai import OllamaClient, assert_loopback
from wooa.models import ScanLimits


@pytest.mark.skip(reason=TODO)
@pytest.mark.parametrize("endpoint", [
    "http://127.0.0.1:11434",
    "http://localhost:11434",
    "http://[::1]:11434",
    "http://192.168.1.10:11434",
    "https://api.example.com",
])
def test_endpoint_policy(endpoint):
    allowed = True
    try:
        assert_loopback(endpoint)
    except ValueError:
        allowed = False
    expected = None  # TODO: True or False
    assert allowed == expected


@pytest.mark.skip(reason=TODO)
def test_gate_when_runtime_not_running():
    """Uses a loopback port where nothing should be listening."""
    gate = OllamaClient("http://127.0.0.1:1", "llama3.2:1b").gate(ScanLimits())
    expected_ok = None  # TODO: True or False
    assert gate.ok == expected_ok
