"""Setup & calibration screen."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gx_tonematcher.audio.devices import list_audio_devices, suggest_gx_io
from gx_tonematcher.audio.io import AudioSession
from gx_tonematcher.audio.latency import estimate_latency
from gx_tonematcher.midi.device import DeviceConfig, GxMidiDevice
from gx_tonematcher.state.session import SessionState


class SetupScreen(QWidget):
    calibrated = Signal()

    def __init__(self, session: SessionState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self._build()
        self.refresh_devices()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.addWidget(QLabel("Setup & Calibration", objectName="SectionTitle"))
        root.addWidget(
            QLabel(
                "Select the GX USB audio interface and MIDI port, then calibrate round-trip latency."
            )
        )

        form = QFormLayout()
        self.midi_combo = QComboBox()
        self.in_combo = QComboBox()
        self.out_combo = QComboBox()
        self.sr_combo = QComboBox()
        self.sr_combo.addItems(["44100", "48000"])
        self.sr_combo.setCurrentText("44100")
        hint = QLabel(
            "Typical GX routing: Audio output = DRY (re-amp in), Audio input = MAIN (wet out)."
        )
        hint.setObjectName("Subtitle")
        self.sim_check = QCheckBox("Simulate hardware (no GX required)")
        self.sim_check.stateChanged.connect(self._sync_session_flags)
        self.midi_combo.currentIndexChanged.connect(self._sync_session_devices)
        self.in_combo.currentIndexChanged.connect(self._sync_session_devices)
        self.out_combo.currentIndexChanged.connect(self._sync_session_devices)
        self.sr_combo.currentIndexChanged.connect(self._sync_session_devices)
        form.addRow("MIDI port", self.midi_combo)
        form.addRow("Audio input", self.in_combo)
        form.addRow("Audio output", self.out_combo)
        form.addRow("Sample rate", self.sr_combo)
        form.addRow("", self.sim_check)
        root.addLayout(form)
        root.addWidget(hint)

        self.latency_label = QLabel("Latency: not calibrated")
        root.addWidget(self.latency_label)

        row = QHBoxLayout()
        refresh_btn = QPushButton("Refresh devices")
        refresh_btn.setObjectName("Secondary")
        refresh_btn.clicked.connect(self.refresh_devices)
        cal_btn = QPushButton("Calibrate Latency")
        cal_btn.clicked.connect(self.calibrate)
        test_btn = QPushButton("Test Loopback")
        test_btn.setObjectName("Secondary")
        test_btn.clicked.connect(self.test_loopback)
        row.addWidget(refresh_btn)
        row.addWidget(cal_btn)
        row.addWidget(test_btn)
        row.addStretch()
        root.addLayout(row)
        root.addStretch()

    def refresh_devices(self) -> None:
        self.midi_combo.clear()
        _, outs = GxMidiDevice.list_ports()
        for p in outs:
            label = f"{p.name}" + ("  [GX]" if p.is_gx else "")
            self.midi_combo.addItem(label, p.name)

        self.in_combo.clear()
        self.out_combo.clear()
        devices = list_audio_devices()
        for d in devices:
            if d.max_input_channels > 0:
                self.in_combo.addItem(
                    f"[{d.index}] {d.name}" + ("  [GX]" if d.is_gx else ""), d.index
                )
            if d.max_output_channels > 0:
                self.out_combo.addItem(
                    f"[{d.index}] {d.name}" + ("  [GX]" if d.is_gx else ""), d.index
                )

        in_idx, out_idx = suggest_gx_io()
        if in_idx is not None:
            i = self.in_combo.findData(in_idx)
            if i >= 0:
                self.in_combo.setCurrentIndex(i)
        if out_idx is not None:
            i = self.out_combo.findData(out_idx)
            if i >= 0:
                self.out_combo.setCurrentIndex(i)
        auto = GxMidiDevice.auto_detect_port()
        if auto:
            i = self.midi_combo.findData(auto)
            if i >= 0:
                self.midi_combo.setCurrentIndex(i)
        self._sync_session_devices()

    def _sync_session_flags(self) -> None:
        self.session.simulate = self.sim_check.isChecked()

    def _sync_session_devices(self) -> None:
        self.session.simulate = self.sim_check.isChecked()
        if self.midi_combo.currentData() is not None:
            self.session.midi_port = self.midi_combo.currentData()
        if self.in_combo.currentData() is not None:
            self.session.audio_input = self.in_combo.currentData()
        if self.out_combo.currentData() is not None:
            self.session.audio_output = self.out_combo.currentData()
        self.session.sample_rate = int(self.sr_combo.currentText())

    def _apply_session_devices(self) -> AudioSession:
        self._sync_session_devices()
        return AudioSession(
            input_device=self.session.audio_input,
            output_device=self.session.audio_output,
            sample_rate=self.session.sample_rate,
            simulate=self.session.simulate,
        )

    def calibrate(self) -> None:
        try:
            audio = self._apply_session_devices()
            if not self.session.simulate:
                midi = GxMidiDevice(
                    self.session.midi_port,
                    config=DeviceConfig(simulate=False),
                )
                midi.open()
                identity = midi.identify()
                midi.set_editor_mode(True)
                midi.close()
                if identity is None:
                    QMessageBox.warning(
                        self,
                        "MIDI",
                        "No identity reply from device. Check the MIDI port.",
                    )
                    return
                if not identity.is_gx_family:
                    QMessageBox.warning(self, "MIDI", "Connected device is not GX family.")
                    return
            result = estimate_latency(audio)
            self.session.latency_samples = result.samples
            self.session.latency_ms = result.milliseconds
            self.latency_label.setText(
                f"Latency: {result.milliseconds:.1f} ms  ({result.samples} samples, "
                f"corr={result.correlation:.2f})"
            )
            self.calibrated.emit()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Calibration failed", str(exc))

    def test_loopback(self) -> None:
        try:
            from gx_tonematcher.audio.clips import synthesize_di

            audio = self._apply_session_devices()
            dry = synthesize_di(self.session.sample_rate, duration_s=1.5)
            capture = audio.play_record(
                dry,
                latency_samples=self.session.latency_samples,
                pad_samples=int(0.05 * self.session.sample_rate),
            )
            msg = (
                f"Peak={capture.peak:.3f}  RMS={capture.rms:.4f}\n"
                f"Clipped={capture.clipped}  Near-silent={capture.near_silent}"
            )
            if capture.clipped or capture.near_silent:
                QMessageBox.warning(self, "Loopback test", msg)
            else:
                QMessageBox.information(self, "Loopback test", msg)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Loopback failed", str(exc))
