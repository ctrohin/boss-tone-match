"""Wizard step: load and window the target tone reference."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gx_tonematcher.audio.clips import SUPPORTED_SUFFIXES, load_audio, trim_window
from gx_tonematcher.state.session import SessionState


class TargetToneScreen(QWidget):
    def __init__(self, session: SessionState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.addWidget(QLabel("Target Tone", objectName="SectionTitle"))
        intro = QLabel(
            "Upload a recording of the tone you want to match.\n\n"
            "• Use a WAV or MP3 file.\n"
            "• The file must be an isolated guitar track only — no drums, bass, "
            "vocals, or other instruments in the mix.\n"
            "• By default the full file is used for matching. Uncheck "
            "\"Use entire sample\" to limit optimization to a portion of the file.\n\n"
            "You cannot continue until a valid audio file is loaded."
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        row = QHBoxLayout()
        load_btn = QPushButton("Upload target tone (WAV or MP3)…")
        load_btn.clicked.connect(self.load_target)
        row.addWidget(load_btn)
        row.addStretch()
        root.addLayout(row)

        self.file_label = QLabel("No file loaded yet.")
        self.file_label.setObjectName("Subtitle")
        self.file_label.setWordWrap(True)
        root.addWidget(self.file_label)

        self.use_entire_cb = QCheckBox("Use entire sample")
        self.use_entire_cb.setChecked(True)
        self.use_entire_cb.toggled.connect(self._on_use_entire_toggled)
        root.addWidget(self.use_entire_cb)

        self.window_widget = QWidget()
        form = QFormLayout(self.window_widget)
        self.start_spin = QDoubleSpinBox()
        self.start_spin.setRange(0, 600)
        self.start_spin.setSuffix(" s")
        self.start_spin.valueChanged.connect(self._sync_window_spin_limits)
        self.dur_spin = QDoubleSpinBox()
        self.dur_spin.setRange(1.0, 60.0)
        self.dur_spin.setValue(4.0)
        self.dur_spin.setSuffix(" s")
        self.dur_spin.valueChanged.connect(self._sync_window_spin_limits)
        form.addRow("Evaluation start", self.start_spin)
        form.addRow("Evaluation duration", self.dur_spin)
        root.addWidget(self.window_widget)
        self.window_widget.setVisible(False)
        root.addStretch()

    def _loaded_duration_s(self) -> float | None:
        if self.session.target_audio is None:
            return None
        return len(self.session.target_audio) / self.session.sample_rate

    def _on_use_entire_toggled(self, checked: bool) -> None:
        self.window_widget.setVisible(not checked)
        if not checked:
            self._sync_window_spin_limits()

    def _sync_window_spin_limits(self) -> None:
        duration_s = self._loaded_duration_s()
        if duration_s is None:
            return
        start = float(self.start_spin.value())
        remaining = max(0.0, duration_s - start)
        max_start = max(0.0, duration_s - 1.0)
        self.start_spin.setMaximum(max_start)
        max_dur = min(60.0, remaining if remaining >= 1.0 else 1.0)
        self.dur_spin.setMaximum(max(1.0, max_dur))
        if self.dur_spin.value() > self.dur_spin.maximum():
            self.dur_spin.setValue(self.dur_spin.maximum())

    def load_target(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Load target tone",
            "",
            "Audio (*.wav *.mp3 *.aiff *.aif *.flac *.ogg)",
        )
        if not path:
            return
        suffix = Path(path).suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            QMessageBox.warning(
                self,
                "Unsupported file",
                "Please choose a WAV, MP3, or other supported audio file.",
            )
            return
        try:
            audio, sr = load_audio(path, target_sr=self.session.sample_rate)
            if audio.size == 0:
                raise ValueError("The file contains no audio samples.")
            if len(audio) < int(0.5 * sr):
                raise ValueError("The clip is too short (need at least 0.5 s).")
            peak = float(abs(audio).max())
            if peak < 1e-5:
                raise ValueError("The clip appears silent or nearly silent.")
            self.session.target_path = path
            self.session.target_audio = audio
            self.file_label.setText(
                f"Loaded: {Path(path).name}  ({len(audio) / sr:.1f} s @ {sr} Hz)"
            )
            self._sync_window_spin_limits()
        except Exception as exc:  # noqa: BLE001
            self.session.target_path = None
            self.session.target_audio = None
            self.file_label.setText("No valid file loaded.")
            QMessageBox.critical(self, "Load failed", str(exc))

    def apply_step(self) -> tuple[bool, str]:
        path = self.session.target_path
        if not path or self.session.target_audio is None:
            return (
                False,
                "Upload a target tone file (isolated guitar, WAV or MP3) before continuing.",
            )
        if not Path(path).is_file():
            return False, "The target file could not be found. Please load it again."

        try:
            audio, _ = load_audio(path, target_sr=self.session.sample_rate)
        except Exception as exc:  # noqa: BLE001
            return False, f"Could not read the target file: {exc}"

        if self.use_entire_cb.isChecked():
            self.session.target_start_s = 0.0
            self.session.target_duration_s = len(audio) / self.session.sample_rate
            self.session.target_audio = audio
        else:
            start_s = float(self.start_spin.value())
            duration_s = min(float(self.dur_spin.value()), 60.0)
            self.session.target_start_s = start_s
            self.session.target_duration_s = duration_s
            trimmed = trim_window(
                audio,
                self.session.sample_rate,
                start_s,
                duration_s,
            )
            if len(trimmed) < int(0.5 * self.session.sample_rate):
                return (
                    False,
                    "The evaluation window is too short. Increase duration or adjust the start time.",
                )
            self.session.target_audio = trimmed
        return True, ""