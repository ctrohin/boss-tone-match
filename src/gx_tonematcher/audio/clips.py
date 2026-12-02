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


def trim_optimization_clips(
    dry: np.ndarray,
    target: np.ndarray,
    sample_rate: int,
    max_seconds: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Limit closed-loop evaluation length so runs finish in reasonable time."""
    n_cap = max(1, int(max_seconds * sample_rate))
    dry_c = np.asarray(dry, dtype=np.float32).reshape(-1)[:n_cap]
    target_c = np.asarray(target, dtype=np.float32).reshape(-1)[:n_cap]
    n = min(len(dry_c), len(target_c))
    if n < int(0.25 * sample_rate):
        raise ValueError("Optimization audio shorter than 0.25 s after trim.")
    return dry_c[:n].copy(), target_c[:n].copy()


def _guitar_burst(
    sample_rate: int,
    f0: float,
    *,
    palm_mute: bool,
    open_length_s: float,
    palm_length_s: float,
    rng: np.random.Generator,
) -> np.ndarray:
    length = int(
        sample_rate * (palm_length_s if palm_mute else open_length_s)
    )
    if length < 8:
        length = 8
    t = np.arange(length) / sample_rate
    two_pi = 2 * np.pi
    if palm_mute:
        # Bridge palm-mute (metal chug): thumpy low string, not a fretted-hand mute.
        f0 = float(min(f0, 110.0))
        attack = int(min(length, max(8, 0.004 * sample_rate)))
        env = np.exp(-np.linspace(0, 32, length))
        env[:attack] *= np.linspace(0.2, 1.0, attack)
        partials = (
            np.sin(two_pi * f0 * t)
            + 0.05 * np.sin(two_pi * 2 * f0 * t)
        )
        lp = np.empty(length, dtype=np.float64)
        state = 0.0
        alpha = 0.14
        for i, sample in enumerate(partials):
            state += alpha * (sample - state)
            lp[i] = state
        pick_n = int(min(length, 0.006 * sample_rate))
        pick = np.zeros(length, dtype=np.float32)
        if pick_n > 0:
            pick[:pick_n] = rng.normal(0, 0.35, size=pick_n) * np.hanning(pick_n)
        fuzz = rng.normal(0, 0.04, size=length) * env
        signal = lp.astype(np.float32) * env + pick + fuzz
    else:
        decay = 5.5 if f0 < 120 else 7.0 if f0 < 260 else 5.0
        env = np.exp(-np.linspace(0, decay, length))
        bright = 0.55 if f0 >= 300 else 0.4
        partials = (
            np.sin(two_pi * f0 * t)
            + bright * np.sin(two_pi * 2 * f0 * t)
            + (0.28 if f0 >= 180 else 0.18) * np.sin(two_pi * 3 * f0 * t)
            + (0.12 if f0 >= 400 else 0.0) * np.sin(two_pi * 4 * f0 * t)
        )
        noise = rng.normal(0, 0.025, size=length)
        signal = (partials + noise) * env
    return signal.astype(np.float32)


def _synthesize_di_diverse(
    sample_rate: int,
    duration_s: float,
    seed: int,
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(sample_rate * duration_s)
    out = np.zeros(n, dtype=np.float32)

    low_open = [65.41, 73.42, 82.41, 98.0, 110.0]
    chug_roots = [41.20, 46.25, 49.00, 55.00, 61.74, 73.42, 82.41]
    mid_notes = [123.47, 146.83, 164.81, 196.0, 220.0]
    high_notes = [246.94, 329.63, 392.0, 493.88, 587.33, 698.46, 880.0]

    pos = 0
    min_gap = int(0.03 * sample_rate)
    while pos < n - min_gap:
        style = int(rng.integers(0, 6))
        if style == 0:
            freqs = [low_open[int(rng.integers(len(low_open)))] for _ in range(2)]
            palm = False
            gaps = (0.0, 0.09)
        elif style == 1:
            freqs = [mid_notes[int(rng.integers(len(mid_notes)))]]
            palm = False
            gaps = (0.0,)
        elif style == 2:
            freqs = [high_notes[int(rng.integers(len(high_notes)))]]
            palm = False
            gaps = (0.0,)
        elif style == 3:
            base = chug_roots[int(rng.integers(len(chug_roots)))]
            hits = int(rng.integers(6, 13))
            freqs = [base] * hits
            palm = True
            gaps = (0.0, 0.09, 0.09, 0.13, 0.09, 0.09, 0.11, 0.09, 0.09, 0.13, 0.09, 0.09)
        elif style == 4:
            freqs = [
                low_open[int(rng.integers(len(low_open)))],
                mid_notes[int(rng.integers(len(mid_notes)))],
                high_notes[int(rng.integers(len(high_notes)))],
            ]
            palm = False
            gaps = (0.0, 0.12, 0.1)
        else:
            root = chug_roots[int(rng.integers(len(chug_roots)))]
            fifth = root * 1.5
            pattern = [root, root, fifth, root, root, root, fifth, root]
            freqs = pattern
            palm = True
            gaps = (0.0, 0.08, 0.08, 0.12, 0.08, 0.08, 0.08, 0.10)

        if not isinstance(freqs, list):
            freqs = [freqs]

        for i, f0 in enumerate(freqs):
            gap = gaps[i % len(gaps)]
            pos += int(gap * sample_rate)
            if pos >= n:
                break
            burst = _guitar_burst(
                sample_rate,
                f0,
                palm_mute=palm,
                open_length_s=0.55 if f0 < 150 else 0.42,
                palm_length_s=0.075 + float(rng.uniform(0, 0.035)),
                rng=rng,
            )
            end = min(n, pos + len(burst))
            out[pos:end] += burst[: end - pos]
            pos = end + min_gap

    peak = np.max(np.abs(out)) + 1e-9
    return (0.55 * out / peak).astype(np.float32)


def synthesize_di(
    sample_rate: int = 48000,
    duration_s: float = 4.0,
    seed: int = 7,
    *,
    diverse: bool = False,
) -> np.ndarray:
    """Generate a dry guitar DI (simple or diverse with metal-style palm-muted chugs)."""
    if diverse and duration_s >= 0.5:
        return _synthesize_di_diverse(sample_rate, duration_s, seed)

    rng = np.random.default_rng(seed)
    n = int(sample_rate * duration_s)
    t = np.arange(n) / sample_rate
    notes_hz = [82.41, 110.0, 146.83, 196.0, 246.94, 329.63]
    out = np.zeros(n, dtype=np.float32)
    step = duration_s / max(len(notes_hz), 1)
    for i, f0 in enumerate(notes_hz):
        start = int(i * step * sample_rate)
        length = min(int(0.55 * sample_rate), n - start)
        if length <= 0:
            break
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
