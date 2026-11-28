"""Round-trip USB audio latency calibration via click + cross-correlation."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from gx_tonematcher.audio.io import AudioSession


@dataclass(frozen=True)
class LatencyResult:
    samples: int
    milliseconds: float
    correlation: float


def make_click(sample_rate: int, duration_s: float = 0.5) -> np.ndarray:
    n = int(sample_rate * duration_s)
    click = np.zeros(n, dtype=np.float32)
    # Short band-limited impulse near the start
    impulse_at = int(0.05 * sample_rate)
    width = max(2, int(0.001 * sample_rate))
    t = np.arange(width, dtype=np.float32)
    window = np.sin(np.pi * t / width) ** 2
    click[impulse_at : impulse_at + width] = window * 0.9
    return click


def estimate_latency(
    session: AudioSession,
    *,
    duration_s: float = 0.6,
) -> LatencyResult:
    dry = make_click(session.sample_rate, duration_s=duration_s)
    # In simulate mode, inject a known delay
    if session.simulate:
        known = int(0.012 * session.sample_rate)
        session_sim_gain = session.sim_gain_db
        session.sim_gain_db = 0.0
        capture = session.play_record(dry, latency_samples=known, pad_samples=int(0.05 * session.sample_rate))
        session.sim_gain_db = session_sim_gain
        wet = capture.wet
    else:
        pad = int(0.2 * session.sample_rate)
        capture = session.play_record(dry, latency_samples=0, pad_samples=pad)
        wet = capture.wet

    # Cross-correlate absolute envelopes for robustness
    a = np.abs(dry)
    b = np.abs(wet[: len(wet)])
    if len(b) < len(a):
        b = np.pad(b, (0, len(a) - len(b)))
    corr = np.correlate(b, a, mode="valid")
    if len(corr) == 0:
        return LatencyResult(samples=0, milliseconds=0.0, correlation=0.0)
    lag = int(np.argmax(corr))
    peak = float(corr[lag])
    denom = float(np.linalg.norm(a) * np.linalg.norm(b[lag : lag + len(a)]) + 1e-12)
    return LatencyResult(
        samples=lag,
        milliseconds=1000.0 * lag / session.sample_rate,
        correlation=peak / denom,
    )
