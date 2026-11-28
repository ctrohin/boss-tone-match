"""Main application window."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gx_tonematcher.state.session import SessionState
from gx_tonematcher.ui.screens.optimize import OptimizeScreen
from gx_tonematcher.ui.screens.review import ReviewScreen
from gx_tonematcher.ui.screens.setup import SetupScreen
from gx_tonematcher.ui.screens.tone_setup import ToneSetupScreen
from gx_tonematcher.ui.theme import APP_STYLE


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

        self.tabs = QTabWidget()
        self.setup = SetupScreen(self.session)
        self.tone = ToneSetupScreen(self.session)
        self.optimize = OptimizeScreen(self.session)
        self.review = ReviewScreen(self.session)
        self.tabs.addTab(self.setup, "1. Setup & Calibration")
        self.tabs.addTab(self.tone, "2. Tone & Patch")
        self.tabs.addTab(self.optimize, "3. Optimize")
        self.tabs.addTab(self.review, "4. Review & Export")
        layout.addWidget(self.tabs)

        self.setup.calibrated.connect(
            lambda: self.statusBar().showMessage(
                f"Latency calibrated: {self.session.latency_ms:.1f} ms", 5000
            )
        )
        self.tone.ready.connect(lambda: self.tabs.setCurrentWidget(self.optimize))
        self.optimize.completed.connect(lambda: self.tabs.setCurrentWidget(self.review))

        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage("Ready — enable Simulate on Setup if no hardware is connected.")
