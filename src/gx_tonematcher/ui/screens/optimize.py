"""Optimization run view with live loss curve."""

from __future__ import annotations

import math
import threading

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import pyqtgraph as pg

from gx_tonematcher.audio.clips import trim_optimization_clips
from gx_tonematcher.audio.io import AudioSession
from gx_tonematcher.midi.device import DeviceConfig, GxMidiDevice
from gx_tonematcher.optimize.orchestrator import (
    OptimizeConfig,
    OptimizationOrchestrator,
    OptimizeResult,
    TrialResult,
)
from gx_tonematcher.state.session import SessionState


class OptimizeWorker(QObject):
    progress = Signal(object)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, session: SessionState) -> None:
        super().__init__()
        self.session = session
        self._orch: OptimizationOrchestrator | None = None
        self._abort = threading.Event()

    def cancel(self) -> None:
        self._abort.set()
        if self._orch:
            self._orch.request_cancel()
        if not self.session.simulate:
            try:
                import sounddevice as sd

                sd.stop()
            except Exception:  # noqa: BLE001
                pass

    def pause(self, paused: bool) -> None:
        if self._orch:
            self._orch.set_paused(paused)

    def run(self) -> None:
        self._abort.clear()
        midi: GxMidiDevice | None = None
        try:
            assert self.session.schema is not None
            assert self.session.di_audio is not None
            assert self.session.target_audio is not None

            if not self.session.simulate:
                # Ensure GX audio devices are selected (detect-only path skips Setup apply)
                if self.session.audio_input is None or self.session.audio_output is None:
                    from gx_tonematcher.audio.devices import suggest_gx_io

                    inn, out = suggest_gx_io()
                    if self.session.audio_input is None:
                        self.session.audio_input = inn
                    if self.session.audio_output is None:
                        self.session.audio_output = out
                if self.session.audio_input is None or self.session.audio_output is None:
                    raise RuntimeError(
                        "Audio devices not configured. On Setup select "
                        "MAIN (GX) input + DRY (GX) output, then Calibrate."
                    )

            midi = GxMidiDevice(
                self.session.midi_port,
                config=DeviceConfig(simulate=self.session.simulate),
            )
            midi.open(self.session.midi_port)
            if self._abort.is_set():
                midi.close()
                self.finished.emit(self._cancelled_result())
                return
            if not self.session.simulate:
                midi.identify()
                midi.set_editor_mode(True)
            if self._abort.is_set():
                try:
                    midi.set_editor_mode(False)
                except Exception:  # noqa: BLE001
                    pass
                midi.close()
                self.finished.emit(self._cancelled_result())
                return

            audio = AudioSession(
                input_device=self.session.audio_input,
                output_device=self.session.audio_output,
                sample_rate=self.session.sample_rate,
                simulate=self.session.simulate,
            )
            if not self.session.simulate:
                audio.resolve_channel_counts()
            cfg = OptimizeConfig(
                stage1_evals=12 if self.session.simulate else 10,
                stage2_evals=6 if self.session.simulate else 8,
                patience=6 if self.session.simulate else 5,
                popsize=4,
                max_loop_seconds=4.0 if self.session.simulate else 5.0,
            )
            dry, target = trim_optimization_clips(
                self.session.di_audio,
                self.session.target_audio,
                self.session.sample_rate,
                cfg.max_loop_seconds,
            )
            self._orch = OptimizationOrchestrator(
                self.session.schema,
                midi,
                audio,
                dry=dry,
                target=target,
                latency_samples=self.session.latency_samples,
                starting_values=dict(self.session.starting_values),
                config=cfg,
                abort_event=self._abort,
            )

            def on_progress(trial: TrialResult) -> None:
                self.progress.emit(trial)

            result = self._orch.run(on_progress=on_progress)
            try:
                midi.set_editor_mode(False)
            except Exception:  # noqa: BLE001
                pass
            midi.close()
            self.finished.emit(result)
        except Exception as exc:  # noqa: BLE001
            if self._abort.is_set() and midi is not None:
                try:
                    midi.set_editor_mode(False)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    midi.close()
                except Exception:  # noqa: BLE001
                    pass
                self.finished.emit(self._cancelled_result())
                return
            self.failed.emit(str(exc))

    def _cancelled_result(self) -> OptimizeResult:
        best = (
            self.session.best_values
            if self.session.best_values
            else dict(self.session.starting_values)
        )
        loss = self.session.best_loss if self.session.best_loss is not None else float("inf")
        return OptimizeResult(
            best_values=best,
            best_loss=loss,
            starting_values=dict(self.session.starting_values),
            cancelled=True,
        )


_STAGE_STATUS = {
    0: "Measuring your starting patch on the GX",
    1: "Stage 1: tuning overdrive & preamp",
    2: "Stage 2: tuning EQ bands",
    3: "Verifying best settings",
}


def _format_eta(seconds: float) -> str:
    if seconds < 0 or not math.isfinite(seconds):
        return ""
    if seconds < 60:
        return f"~{int(seconds)} s left"
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    return f"~{minutes}m {secs}s left"


class OptimizeScreen(QWidget):
    completed = Signal()

    def __init__(self, session: SessionState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self._thread: QThread | None = None
        self._worker: OptimizeWorker | None = None
        self._paused = False
        self._eval_budget = 0
        self._build()

    @property
    def optimization_running(self) -> bool:
        return self._thread is not None and self._thread.isRunning()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.addWidget(QLabel("Optimization Run", objectName="SectionTitle"))

        self.metrics = QLabel(
            "Idle — press Start when setup is complete. "
            "Each run uses the first ~5 s of DI/target (full target is for your reference)."
        )
        self.metrics.setWordWrap(True)
        root.addWidget(self.metrics)

        self.progress_status = QLabel("")
        self.progress_status.setObjectName("Subtitle")
        self.progress_status.setWordWrap(True)
        root.addWidget(self.progress_status)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p% — matching in progress")
        self.progress_bar.hide()
        root.addWidget(self.progress_bar)

        self.plot = pg.PlotWidget(background="#f7f4ee")
        self.plot.setLabel("left", "Loss")
        self.plot.setLabel("bottom", "Iteration")
        self.plot.showGrid(x=True, y=True, alpha=0.2)
        self.curve = self.plot.plot(pen=pg.mkPen("#1f3d34", width=2))
        self.best_curve = self.plot.plot(pen=pg.mkPen("#c4a35a", width=2))
        root.addWidget(self.plot, stretch=1)

        self.params_label = QLabel("")
        self.params_label.setWordWrap(True)
        root.addWidget(self.params_label)

        row = QHBoxLayout()
        self.start_btn = QPushButton("Start")
        self.start_btn.clicked.connect(self.start)
        self.pause_btn = QPushButton("Pause")
        self.pause_btn.setObjectName("Secondary")
        self.pause_btn.setEnabled(False)
        self.pause_btn.clicked.connect(self.toggle_pause)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("Danger")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop)
        row.addWidget(self.start_btn)
        row.addWidget(self.pause_btn)
        row.addWidget(self.stop_btn)
        row.addStretch()
        root.addLayout(row)

        self._xs: list[int] = []
        self._ys: list[float] = []
        self._best: list[float] = []

    def start(self) -> None:
        if self.session.di_audio is None or self.session.target_audio is None:
            QMessageBox.warning(
                self,
                "Not ready",
                "Complete the target, ballpark, and patch detection steps first.",
            )
            return
        if self.session.schema is None:
            self.session.load_schema()

        self._xs.clear()
        self._ys.clear()
        self._best.clear()
        self.curve.setData([], [])
        self.best_curve.setData([], [])

        cfg = OptimizeConfig(
            stage1_evals=12 if self.session.simulate else 10,
            stage2_evals=6 if self.session.simulate else 8,
            patience=6 if self.session.simulate else 5,
            popsize=4,
            max_loop_seconds=4.0 if self.session.simulate else 5.0,
        )
        self._eval_budget = cfg.eval_budget()
        self.progress_bar.setMaximum(self._eval_budget)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("0% — preparing…")
        self.progress_bar.show()
        self.progress_status.setText(
            "Starting closed-loop matching: each trial plays your DI through the GX "
            f"and scores the tone (~{self._eval_budget} trials max)."
        )

        self._thread = QThread()
        self._worker = OptimizeWorker(self.session)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self.on_progress)
        self._worker.finished.connect(self.on_finished)
        self._worker.failed.connect(self.on_failed)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_thread)

        self.start_btn.setEnabled(False)
        self.pause_btn.setEnabled(True)
        self.stop_btn.setEnabled(True)
        self._paused = False
        self.pause_btn.setText("Pause")
        self._thread.start()

    def toggle_pause(self) -> None:
        if not self._worker:
            return
        self._paused = not self._paused
        self._worker.pause(self._paused)
        self.pause_btn.setText("Resume" if self._paused else "Pause")

    def stop(self) -> None:
        if self._worker:
            self.stop_btn.setEnabled(False)
            self.progress_status.setText(
                "Stopping… interrupting audio capture and finishing the current trial."
            )
            self._worker.cancel()

    def on_progress(self, trial: TrialResult) -> None:
        self._xs.append(trial.iteration)
        self._ys.append(trial.loss)
        self._best.append(trial.best_loss)
        self.curve.setData(self._xs, self._ys)
        self.best_curve.setData(self._xs, self._best)
        warn = ""
        if trial.clipped:
            warn = "  ⚠ clipping"
        elif trial.near_silent:
            warn = "  ⚠ near silence"
        self.metrics.setText(
            f"Iter {trial.iteration}  |  Stage {trial.stage}  |  "
            f"Loss {trial.loss:.5f}  |  Best {trial.best_loss:.5f}  |  "
            f"{trial.elapsed_s:.0f}s  |  Δlevel {trial.level_diff_db:+.1f} dB{warn}"
        )
        completed = min(trial.iteration + 1, self._eval_budget)
        pct = (
            int(round(100 * completed / self._eval_budget))
            if self._eval_budget > 0
            else 0
        )
        self.progress_bar.setValue(completed)
        stage_text = _STAGE_STATUS.get(
            trial.stage, "Playing DI through GX and scoring"
        )
        eta = ""
        if completed > 0 and completed < self._eval_budget:
            remaining = self._eval_budget - completed
            eta_s = (trial.elapsed_s / completed) * remaining
            eta = "  " + _format_eta(eta_s)
        self.progress_bar.setFormat(f"{pct}% — {stage_text}")
        self.progress_status.setText(
            f"{stage_text}. Trial {completed} of ~{self._eval_budget} "
            f"(play DI → capture → compare).{eta}"
        )
        # Show a few active params
        items = list(trial.values.items())[:6]
        self.params_label.setText(
            "  ·  ".join(f"{k}={v:.1f}" for k, v in items)
        )

    def on_finished(self, result: OptimizeResult) -> None:
        self.session.best_values = result.best_values
        self.session.best_loss = result.best_loss
        self.session.loss_history = [t.loss for t in result.history]
        self.session.starting_values = result.starting_values
        status = "cancelled" if result.cancelled else "complete"
        verified = (
            f"  verified={result.verified_loss:.5f}"
            if result.verified_loss is not None
            else ""
        )
        self.metrics.setText(
            f"Run {status}. Best loss={result.best_loss:.5f}{verified}"
        )
        self.progress_bar.setValue(self._eval_budget)
        self.progress_bar.setFormat("100% — matching finished")
        self.progress_status.setText(
            f"Run {status}. Best loss={result.best_loss:.5f}{verified}"
        )
        self.start_btn.setEnabled(True)
        self.pause_btn.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self.completed.emit()

    def on_failed(self, message: str) -> None:
        self.progress_bar.hide()
        self.progress_status.setText("")
        self.start_btn.setEnabled(True)
        self.pause_btn.setEnabled(False)
        self.stop_btn.setEnabled(False)
        QMessageBox.critical(self, "Optimization failed", message)

    def _cleanup_thread(self) -> None:
        self._worker = None
        if self._thread:
            self._thread.deleteLater()
            self._thread = None
