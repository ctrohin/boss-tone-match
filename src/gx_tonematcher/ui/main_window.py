"""Main application window."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from gx_tonematcher.state.session import SessionState
from gx_tonematcher.ui.theme import APP_STYLE
from gx_tonematcher.ui.wizard import WizardWidget


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("GX ToneMatcher")
        self.resize(1100, 720)
        self.session = SessionState()
        self.session.load_schema()
        self.setStyleSheet(APP_STYLE)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        header = QHBoxLayout()
        brand = QLabel("GX ToneMatcher")
        brand.setObjectName("Brand")
        subtitle = QLabel("Closed-loop tone matching for Boss GX-10 / GX-100")
        subtitle.setObjectName("Subtitle")
        header.addWidget(brand)
        header.addSpacing(16)
        header.addWidget(subtitle)
        header.addStretch()
        layout.addLayout(header)

        self.wizard = WizardWidget(self.session)
        layout.addWidget(self.wizard, stretch=1)
        self.wizard.setup.calibrated.connect(self._on_latency_calibrated)

        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage(
            "Wizard: Setup → Target tone → Ballpark → Patch detect → Optimize → Review. "
            "Enable Simulate on step 1 if no hardware is connected."
        )

    def _on_latency_calibrated(self) -> None:
        self.statusBar().showMessage(
            f"Latency calibrated: {self.session.latency_ms:.1f} ms", 5000
        )