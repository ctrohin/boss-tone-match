"""Session state shared across UI screens."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from gx_tonematcher.params.schema import ParameterSchema, default_schema_path


@dataclass
class SessionState:
    midi_port: str | None = None
    audio_input: int | None = None
    audio_output: int | None = None
    sample_rate: int = 44100
    simulate: bool = False
    latency_samples: int = 0
    latency_ms: float = 0.0

    target_path: str | None = None
    target_audio: np.ndarray | None = None
    target_start_s: float = 0.0
    target_duration_s: float = 4.0

    di_path: str | None = None
    di_audio: np.ndarray | None = None
    custom_di: bool = False

    schema: ParameterSchema | None = None
    starting_values: dict[str, float] = field(default_factory=dict)
    best_values: dict[str, float] = field(default_factory=dict)
    best_loss: float | None = None
    loss_history: list[float] = field(default_factory=list)

    ballpark_capture: np.ndarray | None = None
    best_capture: np.ndarray | None = None

    def load_schema(self, path: Path | None = None) -> ParameterSchema:
        self.schema = ParameterSchema.load(path or default_schema_path())
        for p in self.schema.parameters:
            if p.id not in self.starting_values:
                self.starting_values[p.id] = float(
                    p.init if p.init is not None else (p.raw_min + p.raw_max) / 2
                )
        return self.schema

    def export_report(self, path: Path | str) -> None:
        path = Path(path)
        payload = {
            "best_loss": self.best_loss,
            "latency_samples": self.latency_samples,
            "latency_ms": self.latency_ms,
            "sample_rate": self.sample_rate,
            "target_path": self.target_path,
            "di_path": self.di_path,
            "slot_map": self.schema.slot_map if self.schema else {},
            "starting_values": self.starting_values,
            "best_values": self.best_values,
            "loss_history": self.loss_history,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
