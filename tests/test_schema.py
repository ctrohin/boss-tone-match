from gx_tonematcher.params.schema import ParameterSchema, default_schema_path


def test_default_schema_loads():
    schema = ParameterSchema.load(default_schema_path())
    roles = {p.slot_role for p in schema.parameters}
    assert roles == {"drive", "amp", "peq1", "peq2", "geq"}
    assert schema.default_slot_map["drive"] == 1
    assert schema.default_slot_map["amp"] == 2
    assert schema.default_slot_map["peq1"] == 3
    assert schema.default_slot_map["peq2"] == 4
    assert schema.default_slot_map["geq"] == 5


def test_amp_and_drive_params():
    schema = ParameterSchema.load(default_schema_path())
    amp_gain = schema.by_id("amp.gain")
    assert amp_gain.encoding == "INTEGER4x4"
    assert amp_gain.raw_min == 0
    assert amp_gain.raw_max == 120
    drive = schema.by_id("drive.drive")
    assert drive.slot_role == "drive"
    assert drive.raw_max == 120


def test_dual_peq_and_geq_addresses():
    schema = ParameterSchema.load(default_schema_path())
    schema.slot_map = {"drive": 1, "amp": 2, "peq1": 3, "peq2": 4, "geq": 5}
    # slot3 base 10 00 15 00 + offset 3
    assert schema.by_id("peq1.low-gain").resolve_address(3) == (0x10, 0x00, 0x15, 0x03)
    # slot4 base 10 00 17 00 + offset 3
    assert schema.by_id("peq2.low-gain").resolve_address(4) == (0x10, 0x00, 0x17, 0x03)
    # slot5 base 10 00 19 00 + offset 7 (63Hz)
    assert schema.by_id("geq.63hz").resolve_address(5) == (0x10, 0x00, 0x19, 0x07)


def test_stage_filters_respect_slot_map():
    schema = ParameterSchema.load(default_schema_path())
    schema.slot_map = {"drive": 1, "amp": 2, "peq1": 3, "peq2": None, "geq": 5}
    stage1 = {p.id for p in schema.enabled_for_stage(1)}
    stage2 = {p.id for p in schema.enabled_for_stage(2)}
    assert "amp.gain" in stage1
    assert "drive.tone" in stage1
    assert "peq1.low-gain" in stage2
    assert "peq2.low-gain" not in stage2
    assert "geq.1khz" in stage2


def test_build_updates_clamps():
    schema = ParameterSchema.load(default_schema_path())
    schema.slot_map = {"drive": None, "amp": 1, "peq1": None, "peq2": None, "geq": None}
    updates = schema.build_dt1_updates({"amp.gain": 999})
    assert len(updates) == 1
    addr, data = updates[0]
    assert addr == (0x10, 0x00, 0x11, 0x07)
    assert len(data) == 4
