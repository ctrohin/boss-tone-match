"""Target tone, DI, and ballpark parameter group setup."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from gx_tonematcher.audio.clips import (
    default_di_path,
    ensure_bundled_di,
    load_audio,
    synthesize_di,
    trim_window,
)
from gx_tonematcher.midi.device import DeviceConfig, GxMidiDevice
from gx_tonematcher.params.detect import scan_temporary_patch
from gx_tonematcher.state.session import SessionState

# (slot_role, form label, unlock checkbox label, default_checked)
BLOCK_DEFS: list[tuple[str, str, str, bool]] = [
    ("drive", "Overdrive / Distortion slot", "Stage 1 — OD/Distortion (drive / tone / bottom / level)", True),
    ("amp", "AIRD Preamp slot", "Stage 1 — AIRD Preamp (gain / tone stack)", True),
    ("peq1", "Parametric EQ 1 slot", "Stage 2 — Parametric EQ 1", True),
    ("peq2", "Parametric EQ 2 slot", "Stage 2 — Parametric EQ 2", True),
    ("geq", "Graphic EQ slot", "Stage 2 — Graphic EQ (10-band)", True),
]


class ToneSetupScreen(QWidget):
    ready = Signal()

    def __init__(self, session: SessionState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        if self.session.schema is None:
            self.session.load_schema()
        self.slot_spins: dict[str, QSpinBox] = {}
        self.group_checks: dict[str, QCheckBox] = {}
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.addWidget(QLabel("Tone & Patch Setup", objectName="SectionTitle"))
        root.addWidget(
            QLabel(
                "Load a target phrase, confirm the dry DI, and map FX slots for "
                "OD/Distortion → AIRD Preamp → PEQ ×2 → GEQ. "
                "Put your ballpark patch on the GX temporary memory before optimizing."
            )
        )

        form = QFormLayout()
        self.target_label = QLabel("No target loaded")
        target_btn = QPushButton("Load Target Tone…")
        target_btn.clicked.connect(self.load_target)
        form.addRow(target_btn, self.target_label)

        self.start_spin = QDoubleSpinBox()
        self.start_spin.setRange(0, 600)
        self.start_spin.setSuffix(" s")
        self.dur_spin = QDoubleSpinBox()
        self.dur_spin.setRange(1.0, 12.0)
        self.dur_spin.setValue(4.0)
        self.dur_spin.setSuffix(" s")
        form.addRow("Eval start", self.start_spin)
        form.addRow("Eval duration", self.dur_spin)

        self.di_label = QLabel("Bundled synthetic DI (will generate on confirm)")
        di_btn = QPushButton("Load Custom DI…")
        di_btn.setObjectName("Secondary")
        di_btn.clicked.connect(self.load_di)
        form.addRow(di_btn, self.di_label)
        root.addLayout(form)

        root.addWidget(QLabel("FX slot map (auto-detect from live temp patch, or set manually)"))
        detect_row = QHBoxLayout()
        detect_btn = QPushButton("Detect from GX Patch")
        detect_btn.clicked.connect(self.detect_slots)
        detect_row.addWidget(detect_btn)
        detect_row.addStretch()
        root.addLayout(detect_row)
        self.detect_label = QLabel("Not scanned yet.")
        self.detect_label.setObjectName("Subtitle")
        self.detect_label.setWordWrap(True)
        root.addWidget(self.detect_label)

        slots = QFormLayout()
        assert self.session.schema is not None
        for role, slot_label, _, _ in BLOCK_DEFS:
            spin = QSpinBox()
            spin.setRange(0, 20)
            spin.setSpecialValueText("Off")
            default = self.session.schema.slot_map.get(role)
            spin.setValue(int(default) if default else 0)
            if role == "amp" and spin.value() == 0:
                spin.setValue(2)
            self.slot_spins[role] = spin
            slots.addRow(slot_label, spin)
        root.addLayout(slots)

        root.addWidget(QLabel("Unlocked parameter groups"))
        for role, _, unlock_label, checked in BLOCK_DEFS:
            cb = QCheckBox(unlock_label)
            cb.setChecked(checked)
            self.group_checks[role] = cb
            root.addWidget(cb)

        confirm = QPushButton("Confirm Tone Setup")
        confirm.clicked.connect(self.confirm)
        root.addWidget(confirm)
        root.addStretch()

    def _apply_slot_map(self, slot_map: dict[str, int | None]) -> None:
        for role, spin in self.slot_spins.items():
            val = slot_map.get(role)
            spin.setValue(int(val) if val else 0)
        if self.session.schema is not None:
            self.session.schema.slot_map = dict(slot_map)

    def detect_slots(self) -> None:
        try:
            port = self.session.midi_port or GxMidiDevice.auto_detect_port()
            if not self.session.simulate and not port:
                raise RuntimeError("No MIDI port available — pick one on Setup first.")
            self.session.midi_port = port
            midi = GxMidiDevice(
                port,
                config=DeviceConfig(simulate=self.session.simulate),
            )
            midi.open(port)
            if not self.session.simulate:
                identity = midi.identify()
                if identity is None:
                    raise RuntimeError("No identity reply — check MIDI port on Setup.")
                midi.set_editor_mode(True)
            result = scan_temporary_patch(midi)
            if not self.session.simulate:
                try:
                    midi.set_editor_mode(False)
                except Exception:  # noqa: BLE001
                    pass
            midi.close()
            self._apply_slot_map(result.slot_map)
            self.detect_label.setText(result.summary)
            # Roles found = success; chain-order notes are secondary
            if result.roles_complete:
                QMessageBox.information(self, "Patch scan", result.summary)
            elif result.slot_map.get("amp"):
                QMessageBox.warning(self, "Patch scan", result.summary)
            else:
                QMessageBox.critical(
                    self,
                    "Patch scan",
                    result.summary or "No matching FX blocks found in the temp patch.",
                )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Detect failed", str(exc))

    def load_target(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Load target tone",
            "",
            "Audio (*.wav *.aiff *.aif *.flac *.ogg *.mp3)",
        )
        if not path:
            return
        try:
            audio, sr = load_audio(path, target_sr=self.session.sample_rate)
            self.session.target_path = path
            self.session.target_audio = audio
            self.target_label.setText(
                f"{Path(path).name}  ({len(audio)/sr:.1f}s @ {sr} Hz)"
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Load failed", str(exc))

    def load_di(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Load dry DI",
            "",
            "Audio (*.wav *.aiff *.aif *.flac *.ogg *.mp3)",
        )
        if not path:
            return
        try:
            audio, sr = load_audio(path, target_sr=self.session.sample_rate)
            self.session.di_path = path
            self.session.di_audio = audio
            self.di_label.setText(f"{Path(path).name}  ({len(audio)/sr:.1f}s)")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Load failed", str(exc))

    def confirm(self) -> None:
        if self.session.target_audio is None:
            from gx_tonematcher.audio.io import AudioSession

            synth = synthesize_di(self.session.sample_rate, duration_s=4.0, seed=7)
            if self.session.simulate:
                sim = AudioSession(
                    sample_rate=self.session.sample_rate,
                    simulate=True,
                    sim_gain_db=0.6,
                    sim_bass_db=-0.6,
                    sim_treble_db=0.8,
                )
                cap = sim.play_record(synth, latency_samples=0)
                self.session.target_audio = cap.wet[: len(synth)]
            else:
                self.session.target_audio = synth
            self.session.target_path = "(synthetic target)"
            self.target_label.setText("Synthetic target (for lab / sim)")
            QMessageBox.information(
                self,
                "Synthetic target",
                "No target file was loaded — using a synthetic phrase for lab/sim runs. "
                "Load a real target tone for production matching.",
            )

        if self.session.di_audio is None:
            di_path = ensure_bundled_di(default_di_path(), self.session.sample_rate)
            audio, _ = load_audio(di_path, target_sr=self.session.sample_rate)
            self.session.di_path = str(di_path)
            self.session.di_audio = audio
            self.di_label.setText(f"Bundled DI: {di_path.name}")

        self.session.target_start_s = float(self.start_spin.value())
        self.session.target_duration_s = float(self.dur_spin.value())
        self.session.target_audio = trim_window(
            self.session.target_audio,
            self.session.sample_rate,
            self.session.target_start_s,
            self.session.target_duration_s,
        )
        di = self.session.di_audio
        n = len(self.session.target_audio)
        if len(di) < n:
            import numpy as np

            reps = int(np.ceil(n / len(di)))
            di = np.tile(di, reps)
        self.session.di_audio = di[:n]

        schema = self.session.schema
        assert schema is not None

        slot_map: dict[str, int | None] = {}
        used: dict[int, str] = {}
        for role, _, _, _ in BLOCK_DEFS:
            val = self.slot_spins[role].value()
            slot = val or None
            if slot is not None:
                if slot in used:
                    QMessageBox.warning(
                        self,
                        "Duplicate slot",
                        f"Slot {slot} is assigned to both '{used[slot]}' and '{role}'.",
                    )
                    return
                used[slot] = role
            slot_map[role] = slot

        if not slot_map.get("amp"):
            QMessageBox.warning(
                self,
                "Preamp required",
                "Map an AIRD Preamp slot (recommended chain requires one amp block).",
            )
            return

        schema.slot_map = slot_map
        for p in schema.parameters:
            group_on = self.group_checks.get(p.slot_role)
            mapped = bool(schema.slot_map.get(p.slot_role))
            p.enabled = bool(group_on.isChecked()) if group_on else False
            if not mapped:
                p.enabled = False

        enabled_count = sum(1 for p in schema.parameters if p.enabled)
        self.ready.emit()
        QMessageBox.information(
            self,
            "Ready",
            f"Tone setup confirmed ({enabled_count} tunable params). "
            "Ensure the ballpark patch is active on the GX, physical guitar input is muted, "
            "then start optimization.",
        )
