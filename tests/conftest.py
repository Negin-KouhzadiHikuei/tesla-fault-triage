import socket

import pytest


@pytest.fixture(autouse=True)
def _block_network(monkeypatch):
    """Fail loudly if any test tries to open a real network connection."""

    def guard(*args, **kwargs):
        raise RuntimeError("Network access is disabled during tests")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket.socket, "connect_ex", guard)
    monkeypatch.setattr(socket, "create_connection", guard)
