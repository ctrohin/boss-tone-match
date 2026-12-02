"""Two-stage CMA-ES optimization orchestrator."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import cma
import numpy as np

from gx_tonematcher.audio.io import AudioSession, align_capture
from gx_tonematcher.dsp.loss import compute_loss
from gx_tonematcher.midi.device import GxMidiDevice
from gx_tonematcher.params.schema import ParameterDef, ParameterSchema

log = logging.getLogger(__name__)

ProgressCallback = Callable[["TrialResult"], None]


class OptimizationCancelled(Exception):
    """Raised when the user stops the run mid-trial."""


@dataclass
class TrialResult:
    iteration: int
    stage: int
    values: dict[str, float]
    loss: float
    best_loss: float
    elapsed_s: float
    clipped: bool = False
    near_silent: bool = False
    level_diff_db: float = 0.0


@dataclass
class OptimizeConfig:
    stage1_evals: int = 30
    stage2_evals: int = 20
    patience: int = 5
    epsilon: float = 1e-4
    sigma0: float = 0.28
    seed: int = 42
    popsize: int = 4
    max_loop_seconds: float = 5.0

    def eval_budget(self) -> int:
        """Closed-loop play/record cycles: baseline + both stages + final verify."""
        return 1 + self.stage1_evals + self.stage2_evals + 1


@dataclass
class OptimizeResult:
    best_values: dict[str, float]
    best_loss: float
    history: list[TrialResult] = field(default_factory=list)
    starting_values: dict[str, float] = field(default_factory=dict)
    verified_loss: float | None = None
    cancelled: bool = False


class OptimizationOrchestrator:
    def __init__(
        self,
        schema: ParameterSchema,
        midi: GxMidiDevice,
        audio: AudioSession,
        *,
        dry: np.ndarray,
        target: np.ndarray,
        latency_samples: int,
        starting_values: dict[str, float] | None = None,
        config: OptimizeConfig | None = None,
        abort_event: threading.Event | None = None,
    ) -> None:
        self.schema = schema
        self.midi = midi
        self.audio = audio
        self.dry = np.asarray(dry, dtype=np.float32)
        self.target = np.asarray(target, dtype=np.float32)
        self.latency_samples = int(latency_samples)
        self.config = config or OptimizeConfig()
        self.starting_values = starting_values or self._defaults()
        self._cancel = False
        self._pause = False
        self._abort_event = abort_event

    def request_cancel(self) -> None:
        self._cancel = True
        if self._abort_event is not None:
            self._abort_event.set()

    def _should_stop(self) -> bool:
        return self._cancel or (
            self._abort_event is not None and self._abort_event.is_set()
        )

    def set_paused(self, paused: bool) -> None:
        self._pause = paused

    def _defaults(self) -> dict[str, float]:
        values: dict[str, float] = {}
        for p in self.schema.parameters:
            if p.init is None:
                values[p.id] = float((p.raw_min + p.raw_max) / 2)
            else:
                values[p.id] = float(p.init)
        return values

    def _wait_if_paused(self) -> None:
        while self._pause and not self._should_stop():
            time.sleep(0.05)

    def apply_values(self, values: dict[str, float], *, settle: bool = True) -> None:
        if self._should_stop():
            raise OptimizationCancelled()
        updates = self.schema.build_dt1_updates(values)
        total = len(updates)
        for i, (addr, data) in enumerate(updates):
            if self._should_stop():
                raise OptimizationCancelled()
            last = i == total - 1
            self.midi.send_dt1(addr, data, settle=last and settle)

    def _unit_to_values(
        self, x: np.ndarray, params: list[ParameterDef], base: dict[str, float]
    ) -> dict[str, float]:
        candidate = dict(base)
        for i, p in enumerate(params):
            lo, hi = p.default_bounds
            candidate[p.id] = float(lo + float(np.clip(x[i], 0.0, 1.0)) * (hi - lo))
        return candidate

    def evaluate(self, values: dict[str, float]) -> tuple[float, TrialResult]:
        if self._should_stop():
            raise OptimizationCancelled()
        self.apply_values(values, settle=True)
        if self._should_stop():
            raise OptimizationCancelled()
        if self.audio.simulate:
            # Hidden "target" amp settings for offline demos (not used on hardware).
            self.audio.sim_gain_db = (values.get("amp.gain", 50.0) - 62.0) * 0.05
            self.audio.sim_bass_db = (values.get("amp.bass", 50.0) - 45.0) * 0.12
            self.audio.sim_treble_db = (
                (values.get("amp.treble", 50.0) - 58.0) * 0.10
                + (values.get("amp.presence", 50.0) - 40.0) * 0.06
            )
            peq_lm = (
                values.get("peq1.low-mid-gain", 0.0)
                + values.get("peq2.low-mid-gain", 0.0)
            )
            peq_hm = (
                values.get("peq1.high-mid-gain", 0.0)
                + values.get("peq2.high-mid-gain", 0.0)
            )
            self.audio.sim_bass_db += float(peq_lm) * 0.12
            self.audio.sim_treble_db += float(peq_hm) * 0.12
            # Fold a couple of GEQ bands into the sim shelves
            self.audio.sim_bass_db += float(values.get("geq.125hz", 0.0)) * 0.08
            self.audio.sim_treble_db += float(values.get("geq.4khz", 0.0)) * 0.08
            self.audio.sim_gain_db += (
                float(values.get("drive.drive", 50.0)) - 50.0
            ) * 0.03

        try:
            capture = self.audio.play_record(
                self.dry,
                latency_samples=self.latency_samples,
                pad_samples=int(0.05 * self.audio.sample_rate),
            )
        except Exception as exc:  # noqa: BLE001
            if self._should_stop():
                raise OptimizationCancelled() from exc
            raise
        if self._should_stop():
            raise OptimizationCancelled()
        aligned = align_capture(capture.wet, len(self.dry), self.latency_samples)
        breakdown = compute_loss(aligned, self.target, self.audio.sample_rate)
        trial = TrialResult(
            iteration=0,
            stage=0,
            values=dict(values),
            loss=breakdown.total,
            best_loss=breakdown.total,
            elapsed_s=0.0,
            clipped=capture.clipped,
            near_silent=capture.near_silent,
            level_diff_db=breakdown.level_diff_db,
        )
        return breakdown.total, trial

    def _run_stage(
        self,
        stage: int,
        max_evals: int,
        *,
        best_values: dict[str, float],
        best_loss: float,
        history: list[TrialResult],
        t0: float,
        global_iter: int,
        on_progress: ProgressCallback | None,
    ) -> tuple[dict[str, float], float, int]:
        params = self.schema.enabled_for_stage(stage)
        if not params or max_evals <= 0:
            return best_values, best_loss, global_iter

        x0 = []
        for p in params:
            lo, hi = p.default_bounds
            v = best_values.get(p.id, (lo + hi) / 2)
            x0.append((float(v) - lo) / max(hi - lo, 1e-9))

        es = cma.CMAEvolutionStrategy(
            x0,
            self.config.sigma0,
            {
                "bounds": [0.0, 1.0],
                "popsize": max(4, min(self.config.popsize, max_evals)),
                "seed": self.config.seed + stage,
                "verbose": -9,
            },
        )

        no_improve = 0
        evals = 0
        while evals < max_evals and not es.stop() and not self._should_stop():
            self._wait_if_paused()
            if self._should_stop():
                break
            solutions = es.ask()
            losses = []
            for x in solutions:
                if evals >= max_evals or self._should_stop():
                    break
                self._wait_if_paused()
                candidate = self._unit_to_values(np.asarray(x), params, best_values)
                try:
                    loss, trial = self.evaluate(candidate)
                except OptimizationCancelled:
                    break
                evals += 1
                global_iter += 1
                losses.append(loss)
                improved = loss + self.config.epsilon < best_loss
                if improved:
                    best_loss = loss
                    best_values = dict(candidate)
                    no_improve = 0
                else:
                    no_improve += 1
                trial.iteration = global_iter
                trial.stage = stage
                trial.best_loss = best_loss
                trial.elapsed_s = time.perf_counter() - t0
                history.append(trial)
                if on_progress:
                    on_progress(trial)
                if no_improve >= self.config.patience:
                    log.info("Stage %s early stop (patience)", stage)
                    return best_values, best_loss, global_iter
            if self._should_stop():
                break
            if losses:
                # Pad if we broke early mid-population
                while len(losses) < len(solutions):
                    losses.append(max(losses))
                es.tell(solutions, losses)
        return best_values, best_loss, global_iter

    def run(self, on_progress: ProgressCallback | None = None) -> OptimizeResult:
        self._cancel = False
        if self._abort_event is not None:
            # Caller clears before run; keep orchestrator flag in sync when set mid-flight
            if self._abort_event.is_set():
                self._cancel = True
        history: list[TrialResult] = []
        best_values = dict(self.starting_values)
        t0 = time.perf_counter()
        global_iter = 0
        best_loss = float("inf")

        try:
            loss0, trial0 = self.evaluate(self.starting_values)
        except OptimizationCancelled:
            return OptimizeResult(
                best_values=best_values,
                best_loss=best_loss,
                history=history,
                starting_values=dict(self.starting_values),
                verified_loss=None,
                cancelled=True,
            )
        best_loss = loss0
        trial0.iteration = 0
        trial0.stage = 0
        trial0.best_loss = best_loss
        trial0.elapsed_s = time.perf_counter() - t0
        history.append(trial0)
        if on_progress:
            on_progress(trial0)

        for stage, max_evals in (
            (1, self.config.stage1_evals),
            (2, self.config.stage2_evals),
        ):
            if self._should_stop():
                break
            best_values, best_loss, global_iter = self._run_stage(
                stage,
                max_evals,
                best_values=best_values,
                best_loss=best_loss,
                history=history,
                t0=t0,
                global_iter=global_iter,
                on_progress=on_progress,
            )

        verified = None
        if not self._should_stop():
            verified, trial_v = self.evaluate(best_values)
            trial_v.iteration = global_iter + 1
            trial_v.stage = 3
            trial_v.best_loss = best_loss
            trial_v.elapsed_s = time.perf_counter() - t0
            history.append(trial_v)
            if on_progress:
                on_progress(trial_v)
            self.apply_values(best_values, settle=True)

        return OptimizeResult(
            best_values=best_values,
            best_loss=best_loss,
            history=history,
            starting_values=dict(self.starting_values),
            verified_loss=verified,
            cancelled=self._should_stop(),
        )
