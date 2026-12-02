"""Test safety net: no real model requests and no outbound network in ordinary (non-live) tests."""

import socket

import pytest
from pydantic_ai import models

models.ALLOW_MODEL_REQUESTS = False  # Pydantic AI refuses real provider calls

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_real_connect = socket.socket.connect


@pytest.fixture(autouse=True)
def _no_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("live"):
        return

    def guarded_connect(self: socket.socket, address: object) -> None:
        host = address[0] if isinstance(address, tuple) else address
        if host not in _LOOPBACK:  # asyncio on Windows needs a loopback socketpair
            raise RuntimeError(f"Network access to {host!r} in a non-live test")
        _real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
