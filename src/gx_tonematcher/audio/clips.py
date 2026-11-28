"""Load target/DI audio and generate a bundled dry DI placeholder."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf


SUPPORTED_SUFFIXES = {".wav", ".aiff", ".aif", ".flac", ".ogg", ".mp3"}


def load_audio(path: Path | str, target_sr: int | None = None) -> tuple[np.ndarray, int]:
    path = Path(path)
    if path.suffix.lower() not in SUPPORTED_SUFFIXES and path.suffix.lower() != ".mp3":
        # soundfile may still handle it; try anyway
        pass
    data, sr = sf.read(str(path), always_2d=False)
    audio = np.asarray(data, dtype=np.float32)
    if audio.ndim == 2:
        audio = audio.mean(axis=1)
    if target_sr is not None and int(sr) != int(target_sr):
        audio = _resample(audio, int(sr), int(target_sr))
        sr = target_sr
    return audio.astype(np.float32), int(sr)


def _resample(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    if sr_in == sr_out:
        return x
    # Lightweight linear resample (good enough for evaluation windows)
    duration = len(x) / sr_in
    n_out = int(round(duration * sr_out))
    t_in = np.linspace(0.0, 1.0, num=len(x), endpoint=False)
    t_out = np.linspace(0.0, 1.0, num=n_out, endpoint=False)
    return np.interp(t_out, t_in, x).astype(np.float32)


def trim_window(
    audio: np.ndarray,
    sample_rate: int,
    start_s: float,
    duration_s: float,
) -> np.ndarray:
    start = max(0, int(start_s * sample_rate))
    end = min(len(audio), start + int(duration_s * sample_rate))
    return audio[start:end].copy()


def synthesize_di(
    sample_rate: int = 48000,
    duration_s: float = 4.0,
    seed: int = 7,
) -> np.ndarray:
    """Generate a dry-ish plucked/strum DI stand-in for lab use without a real DI file."""
    rng = np.random.default_rng(seed)
    n = int(sample_rate * duration_s)
    t = np.arange(n) / sample_rate
    # Multi-note pluck pattern
    notes_hz = [82.41, 110.0, 146.83, 196.0, 246.94, 329.63]
    out = np.zeros(n, dtype=np.float32)
    step = duration_s / len(notes_hz)
    for i, f0 in enumerate(notes_hz):
        start = int(i * step * sample_rate)
        length = int(0.55 * sample_rate)
        env = np.exp(-np.linspace(0, 6, length))
        partials = (
            np.sin(2 * np.pi * f0 * t[:length])
            + 0.45 * np.sin(2 * np.pi * 2 * f0 * t[:length])
            + 0.2 * np.sin(2 * np.pi * 3 * f0 * t[:length])
        )
        noise = rng.normal(0, 0.02, size=length)
        burst = (partials + noise) * env
        end = min(n, start + length)
        out[start:end] += burst[: end - start].astype(np.float32)
    peak = np.max(np.abs(out)) + 1e-9
    return (0.5 * out / peak).astype(np.float32)


def ensure_bundled_di(path: Path, sample_rate: int = 48000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        di = synthesize_di(sample_rate=sample_rate)
        sf.write(str(path), di, sample_rate)
    return path


def default_di_path() -> Path:
    return Path(__file__).resolve().parents[3] / "assets" / "di" / "default_di.wav"
