"""Play dry DI / record wet processed audio through the GX USB interface."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import sounddevice as sd


@dataclass
class CaptureResult:
    wet: np.ndarray
    sample_rate: int
    peak: float
    rms: float
    clipped: bool
    near_silent: bool


def _default_io_indices() -> tuple[int | None, int | None]:
    try:
        pair = sd.default.device
    except Exception:  # noqa: BLE001
        return None, None
    if isinstance(pair, (list, tuple)) and len(pair) >= 2:
        inn = None if pair[0] in (None, -1) else int(pair[0])
        out = None if pair[1] in (None, -1) else int(pair[1])
        return inn, out
    if isinstance(pair, int):
        return int(pair), int(pair)
    return None, None


@dataclass
class AudioSession:
    input_device: int | None = None
    output_device: int | None = None
    sample_rate: int = 44100
    channels_out: int = 2
    channels_in: int = 2
    clip_threshold: float = 0.99
    silence_rms: float = 1e-4
    simulate: bool = False
    # Optional transfer function for simulate mode (gain + tone shelves)
    sim_gain_db: float = 0.0
    sim_bass_db: float = 0.0
    sim_treble_db: float = 0.0

    def effective_devices(self) -> tuple[int, int]:
        """Resolve concrete input/output device indices."""
        inn, out = self.input_device, self.output_device
        def_in, def_out = _default_io_indices()
        if inn is None:
            inn = def_in
        if out is None:
            out = def_out
        if inn is None or out is None:
            raise RuntimeError(
                "Audio input/output devices are not set. "
                "On Setup, choose MAIN (GX) as input and DRY (GX) as output, "
                "then run Calibrate or Test Loopback."
            )
        return int(inn), int(out)

    def resolve_channel_counts(self) -> tuple[int, int]:
        """Set channel counts from the devices that will actually be opened."""
        if self.simulate:
            return self.channels_in, self.channels_out
        inn, out = self.effective_devices()
        devices = sd.query_devices()
        in_info = devices[inn]
        out_info = devices[out]
        max_in = int(in_info["max_input_channels"])
        max_out = int(out_info["max_output_channels"])
        if max_in <= 0:
            raise RuntimeError(
                f"Input [{inn}] '{in_info['name']}' has no input channels. "
                "Choose MAIN (GX-10) as Audio input."
            )
        if max_out <= 0:
            raise RuntimeError(
                f"Output [{out}] '{out_info['name']}' has no output channels. "
                "Choose DRY (GX-10) as Audio output."
            )
        # Prefer stereo when available; never exceed device capability
        self.channels_in = 2 if max_in >= 2 else 1
        self.channels_out = 2 if max_out >= 2 else 1
        self.input_device = inn
        self.output_device = out
        # Prefer device native rate when ours looks incompatible
        native = int(float(in_info.get("default_samplerate", self.sample_rate)))
        if self.sample_rate not in (44100, 48000):
            self.sample_rate = native or self.sample_rate
        return self.channels_in, self.channels_out

    def play_record(
        self,
        dry: np.ndarray,
        *,
        latency_samples: int = 0,
        pad_samples: int = 0,
    ) -> CaptureResult:
        dry = np.asarray(dry, dtype=np.float32).reshape(-1)
        if dry.ndim != 1:
            raise ValueError("dry must be mono 1-D")

        n = len(dry) + max(0, latency_samples) + max(0, pad_samples)
        if self.simulate:
            wet = self._simulate(dry, n, latency_samples)
        else:
            self.resolve_channel_counts()
            assert self.input_device is not None and self.output_device is not None
            out = np.repeat(dry.reshape(-1, 1), self.channels_out, axis=1)
            if n > len(dry):
                pad = np.zeros((n - len(dry), self.channels_out), dtype=np.float32)
                out = np.concatenate([out, pad], axis=0)
            try:
                # sounddevice.playrec: channels = INPUT count; output = data.shape[1]
                recorded = sd.playrec(
                    out,
                    samplerate=self.sample_rate,
                    channels=self.channels_in,
                    device=(self.input_device, self.output_device),
                    dtype="float32",
                    blocking=True,
                )
            except Exception as exc:  # noqa: BLE001
                in_info = sd.query_devices(self.input_device)
                out_info = sd.query_devices(self.output_device)
                raise RuntimeError(
                    f"Audio play/record failed ({exc}).\n"
                    f"Input [{self.input_device}] {in_info['name']} "
                    f"(max_in={in_info['max_input_channels']}, asking {self.channels_in})\n"
                    f"Output [{self.output_device}] {out_info['name']} "
                    f"(max_out={out_info['max_output_channels']}, asking {self.channels_out})\n"
                    f"Sample rate {self.sample_rate}. "
                    "On Setup pick MAIN (input) + DRY (output) on the same host API, "
                    "usually at 44100 Hz."
                ) from exc
            if recorded.ndim == 2 and recorded.shape[1] > 1:
                wet = recorded.mean(axis=1)
            else:
                wet = recorded.reshape(-1)

        peak = float(np.max(np.abs(wet))) if len(wet) else 0.0
        rms = float(np.sqrt(np.mean(wet**2))) if len(wet) else 0.0
        return CaptureResult(
            wet=wet.astype(np.float32),
            sample_rate=self.sample_rate,
            peak=peak,
            rms=rms,
            clipped=peak >= self.clip_threshold,
            near_silent=rms < self.silence_rms,
        )

    def _simulate(self, dry: np.ndarray, n: int, latency_samples: int) -> np.ndarray:
        wet = np.zeros(n, dtype=np.float32)
        start = max(0, latency_samples)
        end = min(n, start + len(dry))
        span = end - start
        if span <= 0:
            return wet
        x = dry[:span].astype(np.float64)
        bass_g = 10 ** (self.sim_bass_db / 20.0)
        treb_g = 10 ** (self.sim_treble_db / 20.0)
        gain = 10 ** (self.sim_gain_db / 20.0)
        lp = 0.0
        y = np.empty_like(x)
        alpha = 0.05
        for i, sample in enumerate(x):
            lp = lp + alpha * (sample - lp)
            hp = sample - lp
            y[i] = gain * (bass_g * lp + treb_g * hp)
        wet[start:end] = y.astype(np.float32)
        return wet

    def play(self, audio: np.ndarray) -> None:
        """Play out through the GX-linked output device (closed-loop / DI feed)."""
        audio = np.asarray(audio, dtype=np.float32)
        if audio.ndim == 1:
            audio = audio.reshape(-1, 1)
        if self.simulate:
            duration = len(audio) / self.sample_rate
            sd.sleep(int(duration * 1000))
            return
        self.resolve_channel_counts()
        if audio.shape[1] != self.channels_out:
            if audio.shape[1] == 1:
                audio = np.repeat(audio, self.channels_out, axis=1)
            else:
                audio = audio[:, : self.channels_out]
        sd.play(
            audio,
            samplerate=self.sample_rate,
            device=self.output_device,
            blocking=True,
        )

    def play_audition(self, audio: np.ndarray, *, blocking: bool = True) -> None:
        """Play to default PC speakers for A/B listening (not GX DRY/USB out)."""
        mono = np.asarray(audio, dtype=np.float32).reshape(-1)
        if self.simulate:
            duration = len(mono) / self.sample_rate
            sd.sleep(int(max(1, duration * 1000)))
            return
        _, def_out = _default_io_indices()
        if def_out is None or def_out < 0:
            raise RuntimeError(
                "No default audio output device. Choose speakers in Windows sound settings."
            )
        out_info = sd.query_devices(def_out)
        max_ch = int(out_info.get("max_output_channels", 1))
        channels = 2 if max_ch >= 2 else 1
        if channels > 1:
            buf = np.repeat(mono.reshape(-1, 1), channels, axis=1)
        else:
            buf = mono.reshape(-1, 1)
        sd.play(
            buf,
            samplerate=self.sample_rate,
            device=def_out,
            blocking=blocking,
        )
        if not blocking:
            return
        sd.wait()


def align_capture(
    wet: np.ndarray,
    dry_len: int,
    latency_samples: int,
) -> np.ndarray:
    """Trim wet capture using measured round-trip latency."""
    start = max(0, int(latency_samples))
    end = start + int(dry_len)
    if end > len(wet):
        pad = np.zeros(end - len(wet), dtype=np.float32)
        wet = np.concatenate([wet, pad])
    return wet[start:end].astype(np.float32)
