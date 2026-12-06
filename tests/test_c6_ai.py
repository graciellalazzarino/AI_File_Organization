"""C6 local-model adapter - FR-07, NFR-01, NFR-14 (no real model needed).

Expected results (AGENTS.md rule 6): rows 1-5 follow the author's written
requirement NFR-14 ("inference uses only a configured local model on
loopback"), not the current code; row 6 was answered by the author on
2026-12-06.
"""

import pytest

from wooa.ai import OllamaClient, assert_loopback
from wooa.models import ScanLimits


@pytest.mark.parametrize("endpoint,expected_allowed", [
    pytest.param("http://127.0.0.1:11434", True, id="1-this-computer-number"),
    pytest.param("http://localhost:11434", True, id="2-this-computer-name"),
    pytest.param("http://[::1]:11434", True, id="3-this-computer-ipv6"),
    pytest.param("http://192.168.1.10:11434", False, id="4-other-computer-on-wifi"),
    pytest.param("https://api.example.com", False, id="5-internet-server"),
])
def test_endpoint_policy(endpoint, expected_allowed):
    allowed = True
    try:
        assert_loopback(endpoint)
    except ValueError:
        allowed = False
    assert allowed == expected_allowed


def test_6_gate_when_runtime_not_running():
    """Uses a loopback port where nothing should be listening."""
    gate = OllamaClient("http://127.0.0.1:1", "llama3.2:1b").gate(ScanLimits())
    # Author: if Ollama isn't running, the AI is reported as unavailable.
    assert gate.ok is False
