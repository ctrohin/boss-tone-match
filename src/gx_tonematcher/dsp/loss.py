"""Multi-resolution spectral loss with loudness alignment."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import stft


@dataclass(frozen=True)
class LossBreakdown:
    total: float
    spectral: float
    envelope: float
    level_diff_db: float


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x)) + 1e-12))


def loudness_normalize(x: np.ndarray, target_rms: float = 0.1) -> np.ndarray:
    r = rms(x)
    if r < 1e-8:
        return x.astype(np.float32)
    return (x * (target_rms / r)).astype(np.float32)


def log_mag_stft(
    x: np.ndarray,
    sample_rate: int,
    n_fft: int,
    hop: int | None = None,
) -> np.ndarray:
    hop = hop or n_fft // 4
    _, _, z = stft(
        x,
        fs=sample_rate,
        nperseg=n_fft,
        noverlap=n_fft - hop,
        boundary=None,
        padded=False,
    )
    return np.log(np.abs(z) + 1e-5)


def spectral_loss(
    a: np.ndarray,
    b: np.ndarray,
    sample_rate: int,
    fft_sizes: tuple[int, ...] = (256, 1024, 4096),
) -> float:
    n = min(len(a), len(b))
    a = a[:n]
    b = b[:n]
    losses = []
    for n_fft in fft_sizes:
        if n < n_fft:
            continue
        la = log_mag_stft(a, sample_rate, n_fft)
        lb = log_mag_stft(b, sample_rate, n_fft)
        m = min(la.shape[1], lb.shape[1])
        if m == 0:
            continue
        losses.append(float(np.mean((la[:, :m] - lb[:, :m]) ** 2)))
    return float(np.mean(losses)) if losses else 0.0


def envelope_loss(a: np.ndarray, b: np.ndarray, win: int = 512) -> float:
    n = min(len(a), len(b))
    a = a[:n]
    b = b[:n]
    if n < win:
        return abs(rms(a) - rms(b))
    # Short-time RMS envelopes
    hops = max(1, win // 2)
    ea, eb = [], []
    for i in range(0, n - win + 1, hops):
        ea.append(rms(a[i : i + win]))
        eb.append(rms(b[i : i + win]))
    ea_arr = np.asarray(ea, dtype=np.float64)
    eb_arr = np.asarray(eb, dtype=np.float64)
    return float(np.mean((ea_arr - eb_arr) ** 2))


def compute_loss(
    candidate: np.ndarray,
    target: np.ndarray,
    sample_rate: int,
    *,
    envelope_weight: float = 0.15,
    fft_sizes: tuple[int, ...] = (256, 1024, 4096),
) -> LossBreakdown:
    cand = np.asarray(candidate, dtype=np.float32).reshape(-1)
    tgt = np.asarray(target, dtype=np.float32).reshape(-1)
    n = min(len(cand), len(tgt))
    cand = cand[:n]
    tgt = tgt[:n]

    level_diff_db = 20.0 * np.log10((rms(cand) + 1e-12) / (rms(tgt) + 1e-12))
    cand_n = loudness_normalize(cand)
    tgt_n = loudness_normalize(tgt)

    spec = spectral_loss(cand_n, tgt_n, sample_rate, fft_sizes=fft_sizes)
    env = envelope_loss(cand_n, tgt_n)
    total = float(spec + envelope_weight * env)
    return LossBreakdown(
        total=total,
        spectral=float(spec),
        envelope=float(env),
        level_diff_db=float(level_diff_db),
    )
