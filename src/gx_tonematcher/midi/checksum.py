"""Roland/Boss 7-bit SysEx checksum helpers."""

from __future__ import annotations


def roland_checksum(bytes_: list[int] | bytes) -> int:
    """Return checksum = (128 - (sum(bytes) mod 128)) mod 128."""
    total = sum(int(b) & 0x7F for b in bytes_)
    return (128 - (total % 128)) % 128


def verify_checksum(address_and_data: list[int] | bytes, checksum: int) -> bool:
    return roland_checksum(address_and_data) == (checksum & 0x7F)
