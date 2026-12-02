"""Sixteen DI reference tones: 8-string opens + 12th-fret notes (F#–E)."""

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

EIGHT_STRING_LABELS: tuple[str, ...] = (
    "F#1 open",
    "B1 open",
    "E2 open",
    "A2 open",
    "D3 open",
    "G3 open",
    "B3 open",
    "E4 open",
    "F#2 (12th)",
    "B2 (12th)",
    "E3 (12th)",
    "A3 (12th)",
    "D4 (12th)",
    "G4 (12th)",
    "B4 (12th)",
    "E5 (12th)",
)


def palette_frequencies_hz() -> tuple[float, ...]:
    opens = EIGHT_STRING_OPEN_HZ
    twelfth = tuple(h * 2.0 for h in opens)
    return opens + twelfth


def _tone_burst(
    sample_rate: int,
    f0: float,
    *,
    twelfth_fret: bool,
    rng: np.random.Generator,
) -> np.ndarray:
    duration_s = 0.12 if twelfth_fret else 0.16
    length = int(sample_rate * duration_s)
    if length < 16:
        length = 16
    t = np.arange(length) / sample_rate
    two_pi = 2 * np.pi
    decay = 14.0 if twelfth_fret else 10.0
    env = np.exp(-np.linspace(0, decay, length))
    pick = int(min(length, 0.003 * sample_rate))
    if pick > 0:
        env[:pick] *= np.linspace(0.3, 1.0, pick)

    bright = 0.62 if twelfth_fret else 0.38
    h3 = 0.32 if twelfth_fret else 0.2
    h4 = 0.18 if twelfth_fret else 0.06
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
    """Concatenate 16 tones (opens then 12th-fret positions on the same strings)."""
    rng = np.random.default_rng(seed)
    freqs = palette_frequencies_hz()
    segments: list[np.ndarray] = []
    for i, f0 in enumerate(freqs):
        segments.append(
            _tone_burst(
                sample_rate,
                f0,
                twelfth_fret=i >= 8,
                rng=rng,
            )
        )
    out = np.concatenate(segments).astype(np.float32)
    peak = float(np.max(np.abs(out))) + 1e-9
    return (0.55 * out / peak).astype(np.float32)


def palette_duration_s(sample_rate: int) -> float:
    return len(build_eight_string_di_palette(sample_rate)) / sample_rate