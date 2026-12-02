"""Wizard step: scan GX temp patch and map tunable FX slots."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from gx_tonematcher.midi.device import DeviceConfig, GxMidiDevice
from gx_tonematcher.params.detect import PatchScanResult, scan_temporary_patch
from gx_tonematcher.state.session import SessionState
from gx_tonematcher.ui.screens.tone_common import BLOCK_DEFS


class PatchDetectionScreen(QWidget):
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
        root.addWidget(QLabel("Patch Detection", objectName="SectionTitle"))
        detect_intro = QLabel(
            "With your ballpark patch on GX temporary memory, we read the FX "
            "chain to map OD, amp, PEQ, and GEQ slots. At least one EQ block "
            "(PEQ or GEQ) is required before you can continue. Detection runs "
            "when you open this step; use Detect again after you change the patch."
        )
        detect_intro.setWordWrap(True)
        root.addWidget(detect_intro)

        detect_row = QHBoxLayout()
        detect_btn = QPushButton("Detect")
        detect_btn.clicked.connect(lambda: self.run_detect(interactive=True))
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

        root.addStretch()

    def on_enter(self) -> None:
        self.run_detect(interactive=False)

    def _apply_slot_map(self, slot_map: dict[str, int | None]) -> None:
        for role, spin in self.slot_spins.items():
            val = slot_map.get(role)
            spin.setValue(int(val) if val else 0)
        if self.session.schema is not None:
            self.session.schema.slot_map = dict(slot_map)

    def run_detect(self, *, interactive: bool) -> None:
        self.detect_label.setText("Scanning GX temporary patch…")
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
            if interactive:
                self._show_scan_dialog(result)
        except Exception as exc:  # noqa: BLE001
            self.detect_label.setText(f"Detect failed: {exc}")
            if interactive:
                QMessageBox.critical(self, "Detect failed", str(exc))

    def _show_scan_dialog(self, result: PatchScanResult) -> None:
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

    def apply_step(self) -> tuple[bool, str]:
        schema = self.session.schema
        assert schema is not None

        slot_map: dict[str, int | None] = {}
        used: dict[int, str] = {}
        for role, _, _, _ in BLOCK_DEFS:
            val = self.slot_spins[role].value()
            slot = val or None
            if slot is not None:
                if slot in used:
                    return (
                        False,
                        f"Slot {slot} is assigned to both '{used[slot]}' and '{role}'.",
                    )
                used[slot] = role
            slot_map[role] = slot

        if not slot_map.get("amp"):
            return (
                False,
                "Map an AIRD Preamp slot (required). Run Detect or set slots manually.",
            )

        eq_roles = ("peq1", "peq2", "geq")
        if not any(slot_map.get(role) for role in eq_roles):
            return (
                False,
                "Map at least one EQ block (Parametric EQ 1, Parametric EQ 2, "
                "or Graphic EQ). Optimization needs an EQ in the patch for stage 2.",
            )

        schema.slot_map = slot_map
        for p in schema.parameters:
            group_on = self.group_checks.get(p.slot_role)
            mapped = bool(schema.slot_map.get(p.slot_role))
            p.enabled = bool(group_on.isChecked()) if group_on else False
            if not mapped:
                p.enabled = False

        enabled_count = sum(1 for p in schema.parameters if p.enabled)
        self.ready.emit()
        return (
            True,
            f"Patch mapped ({enabled_count} tunable parameters). "
            "Ensure the ballpark patch is still on GX temporary memory and "
            "the guitar input is muted, then start optimization.",
        )