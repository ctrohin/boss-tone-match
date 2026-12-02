"""Wizard step: ballpark GX patch and dry DI for closed-loop capture."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtWidgets import (
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gx_tonematcher.audio.clips import load_audio
from gx_tonematcher.audio.di_palette import (
    EIGHT_STRING_LABELS,
    build_eight_string_di_palette,
    palette_duration_s,
)
from gx_tonematcher.state.session import SessionState


class BallparkToneScreen(QWidget):
    def __init__(self, session: SessionState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.addWidget(QLabel("Ballpark Tone on the GX", objectName="SectionTitle"))
        guide = QLabel(
            "Load your ballpark patch on the GX temporary memory and prepare the unit "
            "for matching.\n\n"
            "Supported blocks in the patch (at most one of each):\n"
            "• Overdrive or distortion\n"
            "• AIRD preamp (required for optimization)\n"
            "• Two parametric EQ blocks\n"
            "• One graphical EQ block\n\n"
            "Turn off all other effects on the GX so they do not change during "
            "optimization — except effects that are already part of your target "
            "recording. If the target track includes reverb, phaser, delay, or "
            "similar ambience, enable those on the GX as well and set them as close "
            "as you can to the target tone before matching.\n\n"
            "Mute the physical guitar input on the GX. The app will drive the unit "
            "with a dry DI while it tunes the ballpark blocks.\n\n"
            "Confirm or load the dry DI below, then continue to patch detection."
        )
        guide.setWordWrap(True)
        root.addWidget(guide)

        form = QFormLayout()
        self.di_label = QLabel(
            "If you skip a custom DI, the app uses a fixed 16-tone palette: "
            "open strings plus 12th-fret notes on an 8-string (F#–E)."
        )
        self.di_label.setWordWrap(True)
        di_btn = QPushButton("Load custom dry DI…")
        di_btn.setObjectName("Secondary")
        di_btn.clicked.connect(self.load_di)
        row = QHBoxLayout()
        row.addWidget(di_btn)
        form.addRow("Dry DI", row)
        form.addRow("", self.di_label)
        root.addLayout(form)
        root.addStretch()

    def load_di(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Load dry DI",
            "",
            "Audio (*.wav *.mp3 *.aiff *.aif *.flac *.ogg)",
        )
        if not path:
            return
        try:
            audio, sr = load_audio(path, target_sr=self.session.sample_rate)
            self.session.di_path = path
            self.session.di_audio = audio
            self.session.custom_di = True
            self.di_label.setText(f"Custom DI: {Path(path).name}  ({len(audio) / sr:.1f} s)")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Load failed", str(exc))

    def apply_step(self) -> tuple[bool, str]:
        if self.session.target_audio is None:
            return False, "Complete the target tone step first."

        if not self.session.custom_di:
            audio = build_eight_string_di_palette(self.session.sample_rate)
            pal_s = palette_duration_s(self.session.sample_rate)
            self.session.di_path = "(8-string 16-tone DI palette)"
            self.session.di_audio = audio
            self.di_label.setText(
                f"16-tone palette ({pal_s:.1f} s): "
                + ", ".join(EIGHT_STRING_LABELS[:4])
                + ", …"
            )
        else:
            di = self.session.di_audio
            assert di is not None
            n = len(self.session.target_audio)
            if len(di) < n:
                reps = int(np.ceil(n / len(di)))
                di = np.tile(di, reps)
            self.session.di_audio = di[:n].astype(np.float32)

        return (
            True,
            "Ballpark instructions noted. On the next step we will detect FX slots "
            "from your temporary patch.",
        )