"""Review, A/B audition, and export."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from gx_tonematcher.audio.io import AudioSession, align_capture
from gx_tonematcher.midi.device import DeviceConfig, GxMidiDevice
from gx_tonematcher.state.session import SessionState


class _PlaybackWorker(QObject):
    finished = Signal()
    failed = Signal(str)

    def __init__(self, action) -> None:
        super().__init__()
        self._action = action

    def run(self) -> None:
        try:
            self._action()
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
        finally:
            self.finished.emit()


class ReviewScreen(QWidget):
    def __init__(self, session: SessionState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self._play_buttons: list[QPushButton] = []
        self._play_thread: QThread | None = None
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.addWidget(QLabel("Review & Export", objectName="SectionTitle"))
        root.addWidget(
            QLabel(
                "Audition Target (your speakers only), Ballpark, and Best Match "
                "(latter two run one GX capture then play on speakers). "
                "Apply best params to temporary RAM, or export a report."
            )
        )

        self.summary = QTextEdit()
        self.summary.setReadOnly(True)
        root.addWidget(self.summary, stretch=1)

        row = QHBoxLayout()
        for label, slot in (
            ("Play Target", self.play_target),
            ("Play Ballpark", self.play_ballpark),
            ("Play Best Match", self.play_best),
        ):
            btn = QPushButton(label)
            btn.setObjectName("Secondary")
            btn.clicked.connect(slot)
            self._play_buttons.append(btn)
            row.addWidget(btn)
        root.addLayout(row)

        row2 = QHBoxLayout()
        apply_btn = QPushButton("Apply Best to GX Temp")
        apply_btn.clicked.connect(self.apply_best)
        export_btn = QPushButton("Export JSON Report…")
        export_btn.setObjectName("Secondary")
        export_btn.clicked.connect(self.export_report)
        refresh_btn = QPushButton("Refresh Summary")
        refresh_btn.setObjectName("Secondary")
        refresh_btn.clicked.connect(self.refresh_summary)
        row2.addWidget(apply_btn)
        row2.addWidget(export_btn)
        row2.addWidget(refresh_btn)
        row2.addStretch()
        root.addLayout(row2)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh_summary()

    def refresh_summary(self) -> None:
        lines = [
            f"Best loss: {self.session.best_loss}",
            f"Latency: {self.session.latency_ms:.1f} ms ({self.session.latency_samples} samples)",
            f"Target: {self.session.target_path}",
            f"DI: {self.session.di_path}",
            "",
            "Best parameters:",
        ]
        for k, v in sorted(self.session.best_values.items()):
            start = self.session.starting_values.get(k)
            if start is None:
                lines.append(f"  {k}: {v:.2f}")
            else:
                lines.append(f"  {k}: {start:.2f} → {v:.2f}")
        self.summary.setPlainText("\n".join(lines))

    def _audio(self) -> AudioSession:
        return AudioSession(
            input_device=self.session.audio_input,
            output_device=self.session.audio_output,
            sample_rate=self.session.sample_rate,
            simulate=self.session.simulate,
        )

    def _playback_busy(self) -> bool:
        return self._play_thread is not None and self._play_thread.isRunning()

    def _set_playback_enabled(self, enabled: bool) -> None:
        for btn in self._play_buttons:
            btn.setEnabled(enabled)

    def _run_playback(self, title: str, action) -> None:
        if self._playback_busy():
            QMessageBox.information(
                self,
                title,
                "Playback is already running. Wait for it to finish.",
            )
            return
        self._set_playback_enabled(False)
        thread = QThread()
        worker = _PlaybackWorker(action)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(thread.quit)
        worker.failed.connect(
            lambda msg: QMessageBox.critical(self, f"{title} failed", msg)
        )
        worker.finished.connect(self._on_playback_finished)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self._clear_play_thread)
        self._play_thread = thread
        thread.start()

    def _on_playback_finished(self) -> None:
        self._set_playback_enabled(True)

    def _clear_play_thread(self) -> None:
        if self._play_thread is not None:
            self._play_thread.deleteLater()
            self._play_thread = None

    def play_target(self) -> None:
        if self.session.target_audio is None:
            QMessageBox.warning(self, "Missing", "No target audio loaded.")
            return

        def action() -> None:
            self._audio().play_audition(self.session.target_audio)

        self._run_playback("Play Target", action)

    def _capture_with_values(self, values: dict[str, float]):
        if self.session.schema is None or self.session.di_audio is None:
            raise RuntimeError("Session not ready")
        midi = GxMidiDevice(
            self.session.midi_port,
            config=DeviceConfig(simulate=self.session.simulate),
        )
        midi.open(self.session.midi_port)
        if not self.session.simulate:
            midi.set_editor_mode(True)
        updates = self.session.schema.build_dt1_updates(values)
        midi.write_many(updates, settle=True)
        audio = self._audio()
        capture = audio.play_record(
            self.session.di_audio,
            latency_samples=self.session.latency_samples,
            pad_samples=int(0.05 * self.session.sample_rate),
        )
        aligned = align_capture(
            capture.wet, len(self.session.di_audio), self.session.latency_samples
        )
        if not self.session.simulate:
            midi.set_editor_mode(False)
        midi.close()
        return aligned

    def play_ballpark(self) -> None:
        def action() -> None:
            if self.session.ballpark_capture is None:
                self.session.ballpark_capture = self._capture_with_values(
                    self.session.starting_values
                )
            self._audio().play_audition(self.session.ballpark_capture)

        self._run_playback("Play Ballpark", action)

    def play_best(self) -> None:
        def action() -> None:
            values = self.session.best_values or self.session.starting_values
            self.session.best_capture = self._capture_with_values(values)
            self._audio().play_audition(self.session.best_capture)

        self._run_playback("Play Best Match", action)

    def apply_best(self) -> None:
        if not self.session.best_values or self.session.schema is None:
            QMessageBox.warning(self, "Nothing to apply", "Run optimization first.")
            return
        try:
            midi = GxMidiDevice(
                self.session.midi_port,
                config=DeviceConfig(simulate=self.session.simulate),
            )
            midi.open(self.session.midi_port)
            if not self.session.simulate:
                midi.set_editor_mode(True)
            updates = self.session.schema.build_dt1_updates(self.session.best_values)
            midi.write_many(updates, settle=True)
            if not self.session.simulate:
                midi.set_editor_mode(False)
            midi.close()
            QMessageBox.information(
                self,
                "Applied",
                "Best parameters written to GX temporary patch memory.",
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Apply failed", str(exc))

    def export_report(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export report",
            str(Path.cwd() / "exports" / "tone_match_report.json"),
            "JSON (*.json)",
        )
        if not path:
            return
        try:
            self.session.export_report(path)
            QMessageBox.information(self, "Exported", f"Wrote {path}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Export failed", str(exc))
