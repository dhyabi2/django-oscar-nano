"""A small JSON-RPC client for a Nano node."""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

import requests


def is_local(host: str) -> bool:
    """True for localhost and loopback, private, link-local and shared (CGNAT) addresses."""
    host = (host or "").strip("[]").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return (
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip in ipaddress.ip_network("100.64.0.0/10")
    )


def check_node_url(url: str) -> str:
    """Accept https anywhere, plain http only for a node on this machine or a private network."""
    parts = urlsplit(url or "")
    if parts.username or parts.password:
        raise ValueError("put node credentials in node_headers, not in the URL")
    if parts.scheme == "https" and parts.hostname:
        return url
    if parts.scheme == "http" and parts.hostname and is_local(parts.hostname):
        return url
    raise ValueError("node_url must be https, or http to a local or private address")


class NodeError(Exception):
    pass


class NanoRPC:
    def __init__(self, url: str, headers: dict | None = None, timeout: float = 15.0, session=None) -> None:
        self.url = check_node_url(url)
        self.headers = dict(headers or {})
        self.timeout = timeout
        self.session = session or requests.Session()

    def call(self, action: str, **params) -> dict:
        body = {"action": action, **{k: str(v) if isinstance(v, int) else v for k, v in params.items()}}
        try:
            response = self.session.post(self.url, json=body, headers=self.headers, timeout=self.timeout)
            response.raise_for_status()
            data = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise NodeError(f"node request {action} failed") from exc
        if not isinstance(data, dict):
            raise NodeError(f"node answered {action} with a non-object")
        if "error" in data:
            raise NodeError(f"node refused {action}: {data['error']}")
        return data
