import os
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from pdftools.ui.splash import StartupSplash


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def test_startup_splash_holds_messages_at_least_three_seconds(qapp):
    splash = StartupSplash()
    try:
        assert StartupSplash.MESSAGE_HOLD_MS >= 3000
        assert splash.message_timer.interval() >= 3000
        assert splash.message_timer.timerType() == Qt.PreciseTimer
    finally:
        splash.close()


def test_busy_plaque_holds_messages_at_least_three_seconds():
    code = (
        "import os; os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen');"
        "from PySide6.QtCore import Qt;"
        "from PySide6.QtWidgets import QApplication, QWidget;"
        "app = QApplication([]);"
        "from pdftools.patch import BusyPlaque;"
        "parent = QWidget(); plaque = BusyPlaque(parent);"
        "assert BusyPlaque.MESSAGE_HOLD_MS >= 3000;"
        "assert plaque._timer.interval() >= 3000;"
        "assert plaque._timer.timerType() == Qt.PreciseTimer;"
        "print('OK')"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout
