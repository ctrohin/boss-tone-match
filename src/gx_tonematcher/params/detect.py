"""Detect OD / Preamp / PEQ / GEQ slots from the live temporary patch."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from gx_tonematcher.midi import sysex as sx
from gx_tonematcher.midi.device import GxMidiDevice
from gx_tonematcher.params.fx_types import (
    classify_role,
    fx_type_name,
)

log = logging.getLogger(__name__)

CHAIN_ADDR = sx.temp_chain_addr()
CHAIN_READ_SIZE = 0x40  # 7-bit clean; natural chain record is 50 bytes
# Cover fxItem(1..20): stride 0x200 each → 0x2800 request ceiling (BTS-style)
FX_BULK_SIZE = 0x2800


@dataclass
class DetectedSlot:
    slot: int  # 1-based
    type_id: int
    type_name: str
    enabled: bool
    role_hint: str | None


@dataclass
class PatchScanResult:
    chain_order: list[int]
    slots: list[DetectedSlot]
    slot_map: dict[str, int | None] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        lines = []
        if self.chain_order:
            lines.append(
                "Chain: "
                + " → ".join(
                    f"{s}:{next((x.type_name for x in self.slots if x.slot == s), '?')}"
                    for s in self.chain_order
                )
            )
        else:
            lines.append("Chain: (empty / unread)")
        typed = [s for s in self.slots if s.role_hint]
        if typed:
            lines.append(
                "Found blocks: "
                + ", ".join(f"{s.slot}:{s.type_name}" for s in typed)
            )
        for role in ("drive", "amp", "peq1", "peq2", "geq"):
            slot = self.slot_map.get(role)
            if slot:
                det = next((x for x in self.slots if x.slot == slot), None)
                name = det.type_name if det else "?"
                on = "ON" if det and det.enabled else "OFF"
                lines.append(f"  {role}: slot {slot} ({name}, {on})")
            else:
                lines.append(f"  {role}: not found")
        lines.extend(self.warnings)
        return "\n".join(lines)

    @property
    def roles_complete(self) -> bool:
        return all(
            self.slot_map.get(r) for r in ("drive", "amp", "peq1", "peq2", "geq")
        )


def parse_chain_links(data: list[int] | bytes) -> list[int]:
    """Return 1-based FX slots in chain order from the linked-list bytes."""
    buf = [int(b) & 0x7F for b in data]
    if len(buf) < 50:
        buf = buf + [0] * (50 - len(buf))
    top = buf[0]
    if top <= 0:
        return []
    order: list[int] = []
    seen: set[int] = set()
    current = top - 1
    for _ in range(49):
        if current < 0 or current > 48:
            break
        if current in seen:
            break
        seen.add(current)
        slot_1based = current + 1
        if 1 <= slot_1based <= 20:
            order.append(slot_1based)
        nxt = buf[1 + current] if (1 + current) < len(buf) else 0
        if nxt <= 0:
            break
        current = nxt - 1
    return order


def build_slot_map(
    detected: list[DetectedSlot], chain_order: list[int]
) -> tuple[dict[str, int | None], list[str]]:
    warnings: list[str] = []
    by_slot = {d.slot: d for d in detected}
    ordered = list(chain_order) if chain_order else sorted(by_slot)
    if not chain_order and by_slot:
        warnings.append("Chain list unused — assigning roles by slot number / discovery order.")

    drive = amp = geq = None
    peqs: list[int] = []
    for slot in ordered:
        det = by_slot.get(slot)
        if det is None or det.role_hint is None:
            continue
        if det.role_hint == "drive" and drive is None:
            drive = slot
        elif det.role_hint == "amp" and amp is None:
            amp = slot
        elif det.role_hint == "peq":
            if len(peqs) < 2:
                peqs.append(slot)
        elif det.role_hint == "geq" and geq is None:
            geq = slot

    # If chain order missed a role, fill from any detected typed slot
    typed_ordered = sorted(
        (d for d in detected if d.role_hint),
        key=lambda d: d.slot,
    )
    for det in typed_ordered:
        if det.role_hint == "drive" and drive is None:
            drive = det.slot
        elif det.role_hint == "amp" and amp is None:
            amp = det.slot
        elif det.role_hint == "peq" and det.slot not in peqs and len(peqs) < 2:
            peqs.append(det.slot)
        elif det.role_hint == "geq" and geq is None:
            geq = det.slot

    if drive is None:
        warnings.append("No Overdrive/Distortion/Booster block found in the patch.")
    if amp is None:
        warnings.append("No AIRD Preamp block found in the patch.")
    if len(peqs) < 2:
        warnings.append(f"Found {len(peqs)} Parametric EQ block(s); expected up to 2.")
    if geq is None:
        warnings.append("No Graphic EQ block found in the patch.")

    return (
        {
            "drive": drive,
            "amp": amp,
            "peq1": peqs[0] if len(peqs) > 0 else None,
            "peq2": peqs[1] if len(peqs) > 1 else None,
            "geq": geq,
        },
        warnings,
    )


def _seed_simulated_patch(midi: GxMidiDevice) -> None:
    types = {
        1: 0x25,
        2: 0x02,
        3: 0x14,
        4: 0x14,
        5: 0x15,
    }
    for slot, type_id in types.items():
        base = sx.addr_to_linear(sx.fx_slot_base(slot))
        midi._simulated_memory[base] = type_id
        midi._simulated_memory[base + 1] = 1
    chain = [0] * 50
    chain[0] = 1
    chain[1 + 0] = 2
    chain[1 + 1] = 3
    chain[1 + 2] = 4
    chain[1 + 3] = 5
    chain[1 + 4] = 0
    base = sx.addr_to_linear(CHAIN_ADDR)
    for i, b in enumerate(chain):
        midi._simulated_memory[base + i] = b


def _slot_from_fx_addr(addr: tuple[int, int, int, int]) -> int | None:
    """Map a DT1 address back to FX slot 1..20 if it lands on a slot base."""
    linear = sx.addr_to_linear(addr)
    base = sx.addr_to_linear(sx.FX_SLOT1_BASE)
    stride = sx.addr_to_linear(sx.FX_SLOT_STRIDE)
    if linear < base:
        return None
    delta = linear - base
    if delta % stride != 0:
        # Allow type/switch reads that aren't exactly at base (offset 0/1)
        # by flooring to slot base
        slot_index = delta // stride
    else:
        slot_index = delta // stride
    slot = slot_index + 1
    if 1 <= slot <= 20:
        return slot
    return None


def _read_all_slots(midi: GxMidiDevice) -> list[DetectedSlot]:
    """Bulk RQ1 over fxItem region, then per-slot fallback."""
    detected_by_slot: dict[int, DetectedSlot] = {}

    def _consume_slot_bytes(slot: int, data: list[int]) -> None:
        if not data:
            return
        type_id = int(data[0])
        if type_id == 0 and classify_role(type_id) is None:
            return
        detected_by_slot[slot] = DetectedSlot(
            slot=slot,
            type_id=type_id,
            type_name=fx_type_name(type_id),
            enabled=bool(data[1]) if len(data) > 1 else False,
            role_hint=classify_role(type_id),
        )

    try:
        records = midi.rq1_records(sx.FX_SLOT1_BASE, FX_BULK_SIZE, timeout_s=3.0)
        stride = sx.addr_to_linear(sx.FX_SLOT_STRIDE)
        for rec in records:
            slot = _slot_from_fx_addr(rec.address)
            if slot is None or not rec.data:
                continue
            offset = sx.addr_to_linear(rec.address) - sx.addr_to_linear(
                sx.fx_slot_base(slot)
            )
            data = list(rec.data)
            if offset == 0:
                # One DT1 may contain multiple slot records packed by stride
                if len(data) >= stride:
                    for s in range(slot, 21):
                        start = (s - slot) * stride
                        if start >= len(data):
                            break
                        _consume_slot_bytes(s, data[start : start + 2])
                else:
                    _consume_slot_bytes(slot, data)
        log.info(
            "Bulk FX RQ1 returned %s records, %s slots decoded",
            len(records),
            len(detected_by_slot),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("Bulk FX RQ1 failed: %s", exc)

    # Fill missing slots with direct 2-byte reads
    for slot in range(1, 21):
        if slot in detected_by_slot:
            continue
        try:
            data = midi.read_memory(sx.fx_slot_base(slot), 2)
        except Exception as exc:  # noqa: BLE001
            log.debug("Slot %s read failed: %s", slot, exc)
            continue
        if not data:
            continue
        type_id = int(data[0])
        if type_id == 0:
            continue
        detected_by_slot[slot] = DetectedSlot(
            slot=slot,
            type_id=type_id,
            type_name=fx_type_name(type_id),
            enabled=bool(data[1]) if len(data) > 1 else False,
            role_hint=classify_role(type_id),
        )

    return [detected_by_slot[k] for k in sorted(detected_by_slot)]


def _read_chain(midi: GxMidiDevice, detected: list[DetectedSlot]) -> tuple[list[int], list[str]]:
    warnings: list[str] = []
    try:
        chain_raw = midi.read_memory(CHAIN_ADDR, CHAIN_READ_SIZE, allow_partial=True)
        if not chain_raw:
            warnings.append("Chain read returned no data.")
            return [], warnings
        order = parse_chain_links(chain_raw)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"Chain order unavailable ({exc}).")
        return [], warnings

    by_slot = {d.slot: d for d in detected}
    # Validate: keep chain only if at least one known role appears in it
    known = [s for s in order if by_slot.get(s) and by_slot[s].role_hint]
    if order and not known:
        warnings.append(
            f"Ignoring invalid chain parse {order} (no known OD/Amp/EQ types)."
        )
        return [], warnings
    return order, warnings


def scan_temporary_patch(midi: GxMidiDevice) -> PatchScanResult:
    if midi.config.simulate and not midi._simulated_memory:
        _seed_simulated_patch(midi)

    detected = _read_all_slots(midi)
    chain_order, chain_warnings = _read_chain(midi, detected)
    slot_map, map_warnings = build_slot_map(detected, chain_order)

    warnings = list(chain_warnings)
    warnings.extend(map_warnings)
    if not detected:
        warnings.append(
            "No FX slot types decoded — check MIDI input port and that a patch is active."
        )

    return PatchScanResult(
        chain_order=chain_order,
        slots=detected,
        slot_map=slot_map,
        warnings=warnings,
    )
