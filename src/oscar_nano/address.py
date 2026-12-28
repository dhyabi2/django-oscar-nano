"""Nano account addresses: ``nano_`` + 52 base32 characters of public key + 8 of checksum."""
from __future__ import annotations

import hashlib
import re

ALPHABET = "13456789abcdefghijkmnopqrstuwxyz"
_RE = re.compile(r"^(nano|xrb)_[13][13456789abcdefghijkmnopqrstuwxyz]{59}$")


def _decode(chars: str) -> int:
    value = 0
    for ch in chars:
        value = value * 32 + ALPHABET.index(ch)
    return value


def public_key(address: str) -> bytes:
    """The 32-byte public key of a valid address; ValueError when the address is malformed or its checksum is wrong."""
    if not isinstance(address, str) or not _RE.match(address):
        raise ValueError(f"not a Nano address: {address!r}")
    body = address.split("_", 1)[1]
    key = (_decode(body[:52])).to_bytes(33, "big")[1:]  # 260 bits, the top 4 are padding
    checksum = _decode(body[52:]).to_bytes(5, "big")
    expected = hashlib.blake2b(key, digest_size=5).digest()[::-1]
    if checksum != expected:
        raise ValueError(f"bad checksum in Nano address: {address!r}")
    return key


def is_valid(address: str) -> bool:
    try:
        public_key(address)
    except ValueError:
        return False
    return True
