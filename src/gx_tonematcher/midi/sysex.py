"""Roland DT1 / RQ1 framing for GX-10 / GX-100."""

from __future__ import annotations

from dataclasses import dataclass

from gx_tonematcher.midi.checksum import roland_checksum

ROLAND_ID = 0x41
MODEL_ID = (0x00, 0x00, 0x00, 0x00, 0x0B)
CMD_RQ1 = 0x11
CMD_DT1 = 0x12
DEFAULT_DEVICE_ID = 0x10

# Special command addresses (editor handshake)
ADDR_EDITOR_COMM_LEVEL = (0x7F, 0x00, 0x00, 0x00)
ADDR_EDITOR_COMM_MODE = (0x7F, 0x00, 0x00, 0x01)
ADDR_IS_RQ1_ACCEPT = (0x7F, 0x00, 0x07, 0x03)

TEMP_PATCH_BASE = (0x10, 0x00, 0x00, 0x00)
FX_SLOT1_BASE = (0x10, 0x00, 0x11, 0x00)
# Chart offsets are Roland 7-bit address tuples, not plain hex integers.
FX_SLOT_STRIDE = (0x00, 0x00, 0x02, 0x00)
# MemoryEfct block + ChainTop/Next linked-list
TEMP_EFCT_OFFSET = (0x00, 0x00, 0x0F, 0x00)
TEMP_CHAIN_OFFSET = (0x00, 0x00, 0x0F, 0x0C)


def addr_to_linear(addr: tuple[int, int, int, int] | list[int]) -> int:
    a, b, c, d = (int(x) & 0x7F for x in addr)
    return (a << 21) | (b << 14) | (c << 7) | d


def linear_to_addr(linear: int) -> tuple[int, int, int, int]:
    return (
        (linear >> 21) & 0x7F,
        (linear >> 14) & 0x7F,
        (linear >> 7) & 0x7F,
        linear & 0x7F,
    )


def addr_add(
    base: tuple[int, int, int, int] | list[int],
    offset: tuple[int, int, int, int] | list[int] | int,
) -> tuple[int, int, int, int]:
    """Add a Roland address offset (tuple) or small byte offset (int < 128)."""
    base_lin = addr_to_linear(base)
    if isinstance(offset, int):
        return linear_to_addr(base_lin + int(offset))
    return linear_to_addr(base_lin + addr_to_linear(offset))


def fx_slot_base(slot_1based: int) -> tuple[int, int, int, int]:
    if slot_1based < 1 or slot_1based > 20:
        raise ValueError(f"FX slot must be 1..20, got {slot_1based}")
    return linear_to_addr(
        addr_to_linear(FX_SLOT1_BASE)
        + (slot_1based - 1) * addr_to_linear(FX_SLOT_STRIDE)
    )


def temp_chain_addr() -> tuple[int, int, int, int]:
    """Temporary-patch effect-chain linked list (50 bytes)."""
    return addr_add(TEMP_PATCH_BASE, TEMP_CHAIN_OFFSET)


def identity_request(device_id: int = 0x7F) -> list[int]:
    return [0xF0, 0x7E, device_id & 0x7F, 0x06, 0x01, 0xF7]


@dataclass(frozen=True)
class IdentityReply:
    device_id: int
    family: tuple[int, int]
    software_rev: tuple[int, int, int, int]

    @property
    def is_gx_family(self) -> bool:
        # Device family code 0B 04 = GX-100 / GX-10 family
        return self.family == (0x0B, 0x04)


def parse_identity_reply(msg: list[int] | bytes) -> IdentityReply | None:
    data = list(msg)
    if len(data) < 15 or data[0] != 0xF0 or data[1] != 0x7E:
        return None
    if data[3] != 0x06 or data[4] != 0x02 or data[5] != ROLAND_ID:
        return None
    return IdentityReply(
        device_id=data[2] & 0x7F,
        family=(data[6], data[7]),
        software_rev=(data[10], data[11], data[12], data[13]),
    )


def build_dt1(
    address: tuple[int, int, int, int] | list[int],
    data: list[int] | bytes,
    *,
    device_id: int = DEFAULT_DEVICE_ID,
) -> list[int]:
    addr = [int(x) & 0x7F for x in address]
    payload = [int(b) & 0x7F for b in data]
    body = addr + payload
    checksum = roland_checksum(body)
    return (
        [0xF0, ROLAND_ID, device_id & 0x7F, *MODEL_ID, CMD_DT1]
        + body
        + [checksum, 0xF7]
    )


def size_to_bytes(nbytes: int) -> tuple[int, int, int, int]:
    """Encode RQ1 size as raw 4-byte big-endian (each byte must be <= 0x7F)."""
    if nbytes < 0 or nbytes > 0x7F7F7F7F:
        raise ValueError(f"size out of range: {nbytes}")
    raw = int(nbytes).to_bytes(4, "big")
    if any(b > 0x7F for b in raw):
        raise ValueError(
            f"size {nbytes:#x} has a byte > 0x7F; use a 7-bit-clean size "
            "(e.g. 0x100 instead of 0x80)"
        )
    return (raw[0], raw[1], raw[2], raw[3])


# Back-compat alias
def size_to_addr(nbytes: int) -> tuple[int, int, int, int]:
    return size_to_bytes(nbytes)


def build_rq1(
    address: tuple[int, int, int, int] | list[int],
    size: tuple[int, int, int, int] | list[int] | int,
    *,
    device_id: int = DEFAULT_DEVICE_ID,
) -> list[int]:
    addr = [int(x) & 0x7F for x in address]
    if isinstance(size, int):
        sz = list(size_to_bytes(size))
    else:
        sz = [int(x) & 0x7F for x in size]
    body = addr + sz
    checksum = roland_checksum(body)
    return (
        [0xF0, ROLAND_ID, device_id & 0x7F, *MODEL_ID, CMD_RQ1]
        + body
        + [checksum, 0xF7]
    )


@dataclass(frozen=True)
class Dt1Reply:
    address: tuple[int, int, int, int]
    data: list[int]


def parse_dt1_reply(msg: list[int] | bytes) -> Dt1Reply | None:
    """Parse a Roland DT1 SysEx reply (F0 41 … 12 addr data sum F7)."""
    data = list(msg)
    if len(data) < 14 or data[0] != 0xF0 or data[-1] != 0xF7:
        return None
    if data[1] != ROLAND_ID:
        return None
    # F0 41 dev 00 00 00 00 0B 12 aa bb cc dd …
    if len(data) < 15:
        return None
    if tuple(data[3:8]) != MODEL_ID or data[8] != CMD_DT1:
        return None
    addr = (data[9], data[10], data[11], data[12])
    payload = data[13:-2]  # exclude checksum + F7
    checksum = data[-2]
    if roland_checksum(list(addr) + payload) != (checksum & 0x7F):
        return None
    return Dt1Reply(address=addr, data=payload)


def encode_integer4x4(display_value: int, ofs: int = 32768) -> list[int]:
    """Encode a signed/unsigned display value as four nibble bytes (MSB first)."""
    wire = int(display_value) + int(ofs)
    if wire < 0 or wire > 0xFFFF:
        raise ValueError(f"INTEGER4x4 out of range: display={display_value} ofs={ofs}")
    return [(wire >> 12) & 0x0F, (wire >> 8) & 0x0F, (wire >> 4) & 0x0F, wire & 0x0F]


def decode_integer4x4(nibbles: list[int] | bytes, ofs: int = 32768) -> int:
    vals = [int(b) & 0x0F for b in nibbles]
    if len(vals) != 4:
        raise ValueError("INTEGER4x4 requires 4 bytes")
    wire = (vals[0] << 12) | (vals[1] << 8) | (vals[2] << 4) | vals[3]
    return wire - ofs


def encode_integer1x7(display_value: int, ofs: int = 0) -> list[int]:
    return [(int(display_value) + int(ofs)) & 0x7F]
