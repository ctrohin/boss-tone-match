"""Audio device enumeration helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass

import sounddevice as sd

GX_HINT = re.compile(r"GX[- ]?(10|100)|BOSS", re.IGNORECASE)
MAIN_HINT = re.compile(r"\bMAIN\b", re.IGNORECASE)
DRY_HINT = re.compile(r"\bDRY\b", re.IGNORECASE)


@dataclass(frozen=True)
class AudioDeviceInfo:
    index: int
    name: str
    max_input_channels: int
    max_output_channels: int
    default_samplerate: float
    hostapi: int
    is_gx: bool
    is_main: bool
    is_dry: bool


def list_audio_devices() -> list[AudioDeviceInfo]:
    devices = sd.query_devices()
    result: list[AudioDeviceInfo] = []
    for i, d in enumerate(devices):
        name = str(d["name"])
        result.append(
            AudioDeviceInfo(
                index=i,
                name=name,
                max_input_channels=int(d["max_input_channels"]),
                max_output_channels=int(d["max_output_channels"]),
                default_samplerate=float(d["default_samplerate"]),
                hostapi=int(d["hostapi"]),
                is_gx=bool(GX_HINT.search(name)),
                is_main=bool(MAIN_HINT.search(name)),
                is_dry=bool(DRY_HINT.search(name)),
            )
        )
    return result


def _prefer_same_hostapi(
    candidates: list[AudioDeviceInfo], peer_hostapi: int | None
) -> list[AudioDeviceInfo]:
    if peer_hostapi is None:
        return candidates
    same = [d for d in candidates if d.hostapi == peer_hostapi]
    return same or candidates


def suggest_gx_io() -> tuple[int | None, int | None]:
    """Suggest MAIN (capture) input + DRY (re-amp) output on the same host API."""
    devices = list_audio_devices()
    gx = [d for d in devices if d.is_gx]

    main_ins = [d for d in gx if d.is_main and d.max_input_channels > 0]
    dry_outs = [d for d in gx if d.is_dry and d.max_output_channels > 0]
    any_ins = [d for d in gx if d.max_input_channels > 0]
    any_outs = [d for d in gx if d.max_output_channels > 0]

    # Prefer pairing MAIN-in with DRY-out on the same host API (WASAPI/MME/etc.)
    if dry_outs:
        out = dry_outs[0]
        mains = _prefer_same_hostapi(main_ins or any_ins, out.hostapi)
        in_dev = mains[0] if mains else None
        return (in_dev.index if in_dev else None), out.index

    if main_ins:
        in_dev = main_ins[0]
        outs = _prefer_same_hostapi(any_outs, in_dev.hostapi)
        out = outs[0] if outs else None
        return in_dev.index, (out.index if out else None)

    in_dev = any_ins[0] if any_ins else None
    out = any_outs[0] if any_outs else None
    return (in_dev.index if in_dev else None), (out.index if out else None)
