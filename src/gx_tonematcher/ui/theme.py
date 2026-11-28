"""Application stylesheet — industrial gear-bench look."""

APP_STYLE = """
QWidget {
    background-color: #e8e4dc;
    color: #1c1a17;
    font-family: "Segoe UI", "IBM Plex Sans", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog {
    background-color: #e8e4dc;
}
QLabel#Brand {
    font-family: "Georgia", "Times New Roman", serif;
    font-size: 28px;
    font-weight: 600;
    color: #14261f;
    letter-spacing: 0.5px;
}
QLabel#Subtitle {
    color: #5a564c;
    font-size: 13px;
}
QLabel#SectionTitle {
    font-size: 16px;
    font-weight: 600;
    color: #14261f;
}
QPushButton {
    background-color: #1f3d34;
    color: #f4f1ea;
    border: none;
    border-radius: 4px;
    padding: 8px 16px;
    font-weight: 600;
}
QPushButton:hover { background-color: #2a5347; }
QPushButton:disabled { background-color: #9aa39a; color: #e8e4dc; }
QPushButton#Secondary {
    background-color: transparent;
    color: #1f3d34;
    border: 1px solid #1f3d34;
}
QPushButton#Secondary:hover { background-color: #d9d4c8; }
QPushButton#Danger {
    background-color: #7a2e1f;
}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {
    background-color: #f7f4ee;
    border: 1px solid #b7b1a4;
    border-radius: 4px;
    padding: 6px 8px;
    min-height: 20px;
}
QCheckBox { spacing: 8px; }
QProgressBar {
    border: 1px solid #b7b1a4;
    border-radius: 4px;
    background: #f7f4ee;
    text-align: center;
}
QProgressBar::chunk { background-color: #c4a35a; }
QListWidget, QTextEdit {
    background-color: #f7f4ee;
    border: 1px solid #b7b1a4;
    border-radius: 4px;
}
QTabWidget::pane {
    border: 1px solid #b7b1a4;
    background: #e8e4dc;
}
QTabBar::tab {
    background: #d9d4c8;
    padding: 8px 14px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background: #f7f4ee;
    border-bottom: 2px solid #c4a35a;
}
QFrame#Card {
    background-color: #f7f4ee;
    border: 1px solid #cfc8bb;
    border-radius: 6px;
}
QStatusBar {
    background: #d9d4c8;
    color: #1c1a17;
}
"""
