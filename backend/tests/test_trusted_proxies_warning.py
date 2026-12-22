"""Startup warning for a TRUSTED_PROXIES value that lets too many peers vouch
for the client address.

Behind Caddy, only Caddy's own address should be trusted. A range that holds
Docker's default bridge gateway, a wide private range, or a private range that
holds its own gateway (where the host and published ports connect from) lets
other containers, machines or host processes set the address that sign-in
limits and the audit log use, so startup names it in the log.
"""

import logging

import pytest

from app.config import settings
from app.main import DOCKER_BRIDGE_GATEWAY, check_trusted_proxies


def _warnings(monkeypatch, caplog, value):
    monkeypatch.setattr(settings, "TRUSTED_PROXIES", value)
    with caplog.at_level(logging.WARNING, logger="app.main"):
        check_trusted_proxies()
    return [r.getMessage() for r in caplog.records if r.name == "app.main"]


def test_the_gateway_constant_is_dockers_default():
    assert str(DOCKER_BRIDGE_GATEWAY) == "172.17.0.1"


@pytest.mark.parametrize("value", [
    "",
    "192.0.2.10",
    "192.0.2.10/32",
    "198.51.100.7",
    "192.0.2.10/32, 2001:db8::/64",
])
def test_narrow_ranges_start_quietly(monkeypatch, caplog, value):
    assert _warnings(monkeypatch, caplog, value) == []


@pytest.mark.parametrize("value", ["172.17.0.1", "172.17.0.1/32", "172.17.0.0/16", "0.0.0.0/0"])
def test_warns_when_the_docker_bridge_gateway_is_trusted(monkeypatch, caplog, value):
    messages = _warnings(monkeypatch, caplog, value)
    assert len(messages) == 1
    assert "172.17.0.1" in messages[0]
    assert "CADDY_IP" in messages[0]


@pytest.mark.parametrize("value,named", [
    ("10.0.0.0/8", "10.0.0.0/8"),
    ("192.168.0.0/16", "192.168.0.0/16"),
    ("fd00::/8", "fd00::/8"),
    ("192.0.2.10/32,10.0.0.0/8", "10.0.0.0/8"),
])
def test_warns_on_a_wide_private_range(monkeypatch, caplog, value, named):
    messages = _warnings(monkeypatch, caplog, value)
    assert len(messages) == 1
    assert named in messages[0]
    assert "192.0.2.10" not in messages[0]
    assert "CADDY_IP" in messages[0]


@pytest.mark.parametrize("value,gateway", [
    ("192.0.2.8/29", "192.0.2.9"),
    ("198.51.100.0/24", "198.51.100.1"),
    ("192.0.2.10/32, 203.0.113.0/30", "203.0.113.1"),
])
def test_warns_on_a_range_that_holds_its_own_gateway(monkeypatch, caplog, value, gateway):
    """A Docker network's gateway is its first address. The host, and anything
    reaching the app through a published port, connects from it, so trusting
    the whole edge network lets them set the client address."""
    messages = _warnings(monkeypatch, caplog, value)
    assert len(messages) == 1
    assert gateway in messages[0]
    assert "CADDY_IP" in messages[0]
