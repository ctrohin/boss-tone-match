"""DI reference tones: 8-string open, 5th, 7th, and 12th frets (F#–E)."""

from __future__ import annotations

import numpy as np

# Standard 8-string (low → high): F# B E A D G B E
EIGHT_STRING_OPEN_HZ: tuple[float, ...] = (
    46.25,  # F#1
    61.74,  # B1
    82.41,  # E2
    110.0,  # A2
    146.83,  # D3
    196.0,  # G3
    246.94,  # B3
    329.63,  # E4
)

STRING_NAMES: tuple[str, ...] = (
    "F#1",
    "B1",
    "E2",
    "A2",
    "D3",
    "G3",
    "B3",
    "E4",
)

# Frets included on every string (open + fretted)
PALETTE_FRETS: tuple[int, ...] = (0, 5, 7, 12)

FRET_SUFFIX: dict[int, str] = {
    0: "open",
    5: "5th",
    7: "7th",
    12: "12th",
}


def _fret_hz(open_hz: float, fret: int) -> float:
    return open_hz * (2.0 ** (fret / 12.0))


def palette_entries() -> tuple[tuple[str, float, int], ...]:
    """(label, hz, fret) for each palette tone in play order."""
    entries: list[tuple[str, float, int]] = []
    for name, open_hz in zip(STRING_NAMES, EIGHT_STRING_OPEN_HZ, strict=True):
        for fret in PALETTE_FRETS:
            label = f"{name} {FRET_SUFFIX[fret]}"
            entries.append((label, _fret_hz(open_hz, fret), fret))
    return tuple(entries)


def palette_frequencies_hz() -> tuple[float, ...]:
    return tuple(hz for _, hz, _ in palette_entries())


EIGHT_STRING_LABELS: tuple[str, ...] = tuple(label for label, _, _ in palette_entries())


def _tone_burst(
    sample_rate: int,
    f0: float,
    *,
    fret: int,
    rng: np.random.Generator,
) -> np.ndarray:
    if fret >= 12:
        duration_s = 0.12
        decay = 14.0
        bright, h3, h4 = 0.62, 0.32, 0.18
    elif fret >= 7:
        duration_s = 0.13
        decay = 12.0
        bright, h3, h4 = 0.5, 0.26, 0.12
    elif fret >= 5:
        duration_s = 0.14
        decay = 11.0
        bright, h3, h4 = 0.44, 0.22, 0.08
    else:
        duration_s = 0.16
        decay = 10.0
        bright, h3, h4 = 0.38, 0.2, 0.06

    length = int(sample_rate * duration_s)
    if length < 16:
        length = 16
    t = np.arange(length) / sample_rate
    two_pi = 2 * np.pi
    env = np.exp(-np.linspace(0, decay, length))
    pick = int(min(length, 0.003 * sample_rate))
    if pick > 0:
        env[:pick] *= np.linspace(0.3, 1.0, pick)

    partials = (
        np.sin(two_pi * f0 * t)
        + bright * np.sin(two_pi * 2 * f0 * t)
        + h3 * np.sin(two_pi * 3 * f0 * t)
        + h4 * np.sin(two_pi * 4 * f0 * t)
    )
    noise = rng.normal(0, 0.02, size=length)
    gap = int(0.008 * sample_rate)
    return np.concatenate(
        [
            (partials + noise).astype(np.float32) * env,
            np.zeros(gap, dtype=np.float32),
        ]
    )


def build_eight_string_di_palette(
    sample_rate: int,
    *,
    seed: int = 17,
) -> np.ndarray:
    """Concatenate all strings at open, 5th, 7th, and 12th frets."""
    rng = np.random.default_rng(seed)
    segments: list[np.ndarray] = []
    for _, f0, fret in palette_entries():
        segments.append(_tone_burst(sample_rate, f0, fret=fret, rng=rng))
    out = np.concatenate(segments).astype(np.float32)
    peak = float(np.max(np.abs(out))) + 1e-9
    return (0.55 * out / peak).astype(np.float32)


def palette_duration_s(sample_rate: int) -> float:
    return len(build_eight_string_di_palette(sample_rate)) / sample_rate