from gx_tonematcher.midi.device import DeviceConfig, GxMidiDevice
from gx_tonematcher.params.detect import (
    parse_chain_links,
    scan_temporary_patch,
)


def test_parse_chain_links_linear():
    # top=1 (slot1), 1→2→3→0
    buf = [0] * 50
    buf[0] = 1
    buf[1] = 2
    buf[2] = 3
    buf[3] = 0
    assert parse_chain_links(buf) == [1, 2, 3]


def test_scan_simulated_patch_maps_roles():
    midi = GxMidiDevice(config=DeviceConfig(simulate=True))
    midi.open()
    result = scan_temporary_patch(midi)
    midi.close()
    assert result.chain_order == [1, 2, 3, 4, 5]
    assert result.slot_map["drive"] == 1
    assert result.slot_map["amp"] == 2
    assert result.slot_map["peq1"] == 3
    assert result.slot_map["peq2"] == 4
    assert result.slot_map["geq"] == 5
    assert not result.warnings
