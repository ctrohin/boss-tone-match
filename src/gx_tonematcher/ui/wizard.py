"""Linear wizard shell (replaces tab navigation)."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from gx_tonematcher.state.session import SessionState
from gx_tonematcher.ui.screens.ballpark_tone import BallparkToneScreen
from gx_tonematcher.ui.screens.optimize import OptimizeScreen
from gx_tonematcher.ui.screens.patch_detection import PatchDetectionScreen
from gx_tonematcher.ui.screens.review import ReviewScreen
from gx_tonematcher.ui.screens.setup import SetupScreen
from gx_tonematcher.ui.screens.target_tone import TargetToneScreen


class WizardWidget(QWidget):
    """Six-step workflow: Setup → Target → Ballpark → Patch → Optimize → Review."""

    finished = Signal()

    STEPS: tuple[tuple[str, str], ...] = (
        ("setup", "Setup & Calibration"),
        ("target", "Target Tone"),
        ("ballpark", "Ballpark Tone"),
        ("patch", "Patch Detection"),
        ("optimize", "Optimize"),
        ("review", "Review & Export"),
    )

    IDX_PATCH = 3
    IDX_OPTIMIZE = 4
    IDX_REVIEW = 5

    def __init__(self, session: SessionState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self._index = 0
        self._optimize_done = False
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self.step_title = QLabel()
        self.step_title.setObjectName("SectionTitle")
        root.addWidget(self.step_title)

        self.step_progress = QLabel()
        self.step_progress.setObjectName("Subtitle")
        root.addWidget(self.step_progress)

        self.stack = QStackedWidget()
        self.setup = SetupScreen(self.session)
        self.target_tone = TargetToneScreen(self.session)
        self.ballpark_tone = BallparkToneScreen(self.session)
        self.patch_detection = PatchDetectionScreen(self.session)
        self.optimize = OptimizeScreen(self.session)
        self.review = ReviewScreen(self.session)
        for w in (
            self.setup,
            self.target_tone,
            self.ballpark_tone,
            self.patch_detection,
            self.optimize,
            self.review,
        ):
            self.stack.addWidget(w)
        root.addWidget(self.stack, stretch=1)

        nav = QHBoxLayout()
        self.back_btn = QPushButton("Back")
        self.back_btn.setObjectName("Secondary")
        self.back_btn.clicked.connect(self.go_back)
        self.next_btn = QPushButton("Next")
        self.next_btn.clicked.connect(self.go_next)
        self.finish_btn = QPushButton("Finish")
        self.finish_btn.setObjectName("Secondary")
        self.finish_btn.clicked.connect(self._finish)
        self.finish_btn.hide()
        nav.addWidget(self.back_btn)
        nav.addStretch()
        nav.addWidget(self.next_btn)
        nav.addWidget(self.finish_btn)
        root.addLayout(nav)

        self.optimize.completed.connect(self._on_optimize_completed)
        self._update_chrome()

    def _on_optimize_completed(self) -> None:
        self._optimize_done = True
        self._update_chrome()

    def current_index(self) -> int:
        return self._index

    def go_to(self, index: int) -> None:
        index = max(0, min(len(self.STEPS) - 1, index))
        self._index = index
        self.stack.setCurrentIndex(index)
        if index == self.IDX_PATCH:
            self.patch_detection.on_enter()
        if index == self.IDX_REVIEW:
            self.review.refresh_summary()
        self._update_chrome()

    def go_back(self) -> None:
        if self._index == self.IDX_OPTIMIZE and self.optimize.optimization_running:
            QMessageBox.warning(
                self,
                "Optimization running",
                "Stop the optimization before going back.",
            )
            return
        if self._index > 0:
            self.go_to(self._index - 1)

    def go_next(self) -> None:
        if self._index == 0:
            if not self._validate_setup():
                return
            self.go_to(1)
            return
        if self._index == 1:
            ok, msg = self.target_tone.apply_step()
            if not ok:
                QMessageBox.warning(self, "Target tone", msg)
                return
            self.go_to(2)
            return
        if self._index == 2:
            ok, msg = self.ballpark_tone.apply_step()
            if not ok:
                QMessageBox.warning(self, "Ballpark tone", msg)
                return
            if msg:
                QMessageBox.information(self, "Ballpark tone", msg)
            self.go_to(3)
            return
        if self._index == 3:
            ok, msg = self.patch_detection.apply_step()
            if not ok:
                QMessageBox.warning(self, "Patch detection", msg)
                return
            if msg:
                QMessageBox.information(self, "Patch detection", msg)
            self._optimize_done = False
            self.go_to(4)
            return
        if self._index == self.IDX_OPTIMIZE:
            if not self._optimize_done:
                QMessageBox.information(
                    self,
                    "Optimization",
                    "Run optimization to completion (or Stop), then continue to Review.",
                )
                return
            self.go_to(self.IDX_REVIEW)
            return

    def _validate_setup(self) -> bool:
        self.setup._sync_session_devices()  # noqa: SLF001
        if self.session.midi_port is None and not self.session.simulate:
            QMessageBox.warning(
                self,
                "Setup",
                "Select a MIDI port, or enable Simulate hardware.",
            )
            return False
        if self.session.audio_input is None or self.session.audio_output is None:
            QMessageBox.warning(
                self,
                "Setup",
                "Select Audio input (MAIN) and output (DRY) for the GX.",
            )
            return False
        if not self.session.simulate and self.session.latency_samples == 0:
            answer = QMessageBox.question(
                self,
                "Latency not calibrated",
                "Round-trip latency is not calibrated yet. Continue anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        return True

    def _update_chrome(self) -> None:
        _key, title = self.STEPS[self._index]
        self.step_title.setText(title)
        self.step_progress.setText(f"Step {self._index + 1} of {len(self.STEPS)}")
        self.back_btn.setEnabled(self._index > 0)
        on_review = self._index == self.IDX_REVIEW
        self.next_btn.setVisible(not on_review)
        self.finish_btn.setVisible(on_review)
        if self._index == self.IDX_OPTIMIZE:
            self.next_btn.setText("Continue to Review")
            self.next_btn.setEnabled(self._optimize_done)
        else:
            self.next_btn.setText("Next")
            self.next_btn.setEnabled(True)

    def _finish(self) -> None:
        self.finished.emit()
        w = self.window()
        w.close()