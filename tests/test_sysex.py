from gx_tonematcher.midi.checksum import roland_checksum
from gx_tonematcher.midi.sysex import (
    build_dt1,
    decode_integer4x4,
    encode_integer4x4,
    fx_slot_base,
    parse_identity_reply,
)


def test_roland_checksum_example():
    # address 10 00 11 01 + data 01 → sum, checksum 5D from OpenGX docs
    body = [0x10, 0x00, 0x11, 0x01, 0x01]
    assert roland_checksum(body) == 0x5D


def test_build_dt1_fx_switch():
    msg = build_dt1((0x10, 0x00, 0x11, 0x01), [0x01], device_id=0x10)
    assert msg[0] == 0xF0
    assert msg[1] == 0x41
    assert msg[2] == 0x10
    assert msg[8] == 0x12  # DT1
    assert msg[-2] == 0x5D
    assert msg[-1] == 0xF7


def test_integer4x4_roundtrip():
    for value in (-20, 0, 50, 100, 120):
        nibbles = encode_integer4x4(value, ofs=32768)
        assert all(0 <= b <= 0x0F for b in nibbles)
        assert decode_integer4x4(nibbles, ofs=32768) == value


def test_integer4x4_zero_encoding():
    assert encode_integer4x4(0, ofs=32768) == [0x08, 0x00, 0x00, 0x00]


def test_fx_slot_stride():
    assert fx_slot_base(1) == (0x10, 0x00, 0x11, 0x00)
    assert fx_slot_base(2) == (0x10, 0x00, 0x13, 0x00)


def test_temp_chain_addr_is_roland_packed():
    from gx_tonematcher.midi.sysex import addr_add, temp_chain_addr

    # Must be 10 00 0F 0C — NOT 10 00 1E 0C (plain-hex add bug)
    assert temp_chain_addr() == (0x10, 0x00, 0x0F, 0x0C)
    assert addr_add((0x10, 0x00, 0x00, 0x00), (0x00, 0x00, 0x0F, 0x0C)) == (
        0x10,
        0x00,
        0x0F,
        0x0C,
    )


def test_identity_reply_parse():
    # F0 7E dev 06 02 41 0B 04 00 00 nn 00 vv 00 F7
    msg = [
        0xF0,
        0x7E,
        0x10,
        0x06,
        0x02,
        0x41,
        0x0B,
        0x04,
        0x00,
        0x00,
        0x01,
        0x00,
        0x02,
        0x00,
        0xF7,
    ]
    reply = parse_identity_reply(msg)
    assert reply is not None
    assert reply.is_gx_family
    assert reply.device_id == 0x10
