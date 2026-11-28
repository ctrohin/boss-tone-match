"""GX FX type IDs used for temporary-patch slot detection."""

from __future__ import annotations

# From Boss Tone Studio / gx10-re effect catalog
FX_TYPE_NAMES: dict[int, str] = {
    0x02: "AIRD PREAMP",
    0x03: "BASS AIRD PREAMP",
    0x14: "PARAMETRIC EQUALIZER",
    0x15: "GRAPHIC EQUALIZER",
    0x24: "BOOSTER",
    0x25: "OVERDRIVE",
    0x26: "BASS OVERDRIVE",
    0x27: "DISTORTION",
    0x28: "BASS DISTORTION",
    0x2B: "X OVERDRIVE",
    0x2C: "X BASS OVERDRIVE",
    0x2D: "X DISTORTION",
    0x2E: "METAL DISTORTION",
    0x2F: "BASS METAL DISTORTION",
}

AMP_TYPES = {0x02, 0x03}
PEQ_TYPES = {0x14}
GEQ_TYPES = {0x15}
# Drive family: booster + OD/distortion variants (share continuous knob offsets)
DRIVE_TYPES = {0x24, 0x25, 0x26, 0x27, 0x28, 0x2B, 0x2C, 0x2D, 0x2E, 0x2F}


def fx_type_name(type_id: int) -> str:
    return FX_TYPE_NAMES.get(int(type_id), f"TYPE {int(type_id)}")


def classify_role(type_id: int) -> str | None:
    t = int(type_id)
    if t in AMP_TYPES:
        return "amp"
    if t in DRIVE_TYPES:
        return "drive"
    if t in PEQ_TYPES:
        return "peq"
    if t in GEQ_TYPES:
        return "geq"
    return None
