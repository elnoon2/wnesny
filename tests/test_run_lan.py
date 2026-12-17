"""run_lan.py: the safety checks and the address lookup (the server itself is not started)."""

import ipaddress

import run_lan


def test_refuses_production():
    assert "production" in run_lan.check_environment("production", 5050)


def test_refuses_odd_ports():
    assert run_lan.check_environment("development", 80) is not None
    assert run_lan.check_environment("development", 70000) is not None


def test_allows_development_on_a_normal_port():
    assert run_lan.check_environment("development", 5050) is None


def test_lan_ip_is_an_ipv4_address():
    assert isinstance(ipaddress.ip_address(run_lan.lan_ip()), ipaddress.IPv4Address)
