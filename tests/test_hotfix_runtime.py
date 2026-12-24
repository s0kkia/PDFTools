import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CHILD = r'''
import json
import os
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import pymupdf
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

ROOT = Path(os.environ["PDFTOOLS_ROOT"])
import sys
sys.path.insert(0, str(ROOT))

app = QApplication([])
app.setStyle("Fusion")
from pdftools.ui.theme import DARK_QSS
app.setStyleSheet(DARK_QSS)

# The packaged entry point imports pdftools.patch, which installs the
# asynchronous run_repair used by the real application.
import pdftools.patch  # noqa: F401
from pdftools.app import MainWindow


def edge_color(button):
    image = button.grab().toImage()
    return list(
        image.pixelColor(5, image.height() // 2).getRgb()[:3]
    )


def snapshot(tag, window):
    return {
        "tag": tag,
        "start_color": edge_color(window.start_hotfix_btn),
        "save_color": edge_color(window.save_fixed_btn),
        "start_enabled": window.start_hotfix_btn.isEnabled(),
        "save_enabled": window.save_fixed_btn.isEnabled(),
        "start_primary": window.start_hotfix_btn.objectName() == "Primary",
        "save_primary": window.save_fixed_btn.objectName() == "Primary",
        "focus_text": (
            app.focusWidget().text()
            if app.focusWidget() is not None and hasattr(app.focusWidget(), "text")
            else None
        ),
        "status": (
            window.repair_table.item(0, 1).text()
            if window.repair_table.rowCount()
            else None
        ),
    }


tmp = Path(tempfile.mkdtemp(prefix="pdftools-hotfix-runtime-"))
pdf = tmp / "runtime.pdf"
doc = pymupdf.open()
for index in range(2):
    page = doc.new_page(width=200, height=200)
    page.insert_text((20, 40), f"page {index}")
doc.save(pdf)
doc.close()

window = MainWindow()
window.resize(1200, 800)
window.show()
app.processEvents()
window.add_documents([str(pdf)])
window.open_hotfix_for_selected()
app.processEvents()

states = [snapshot("initial", window)]
modals = []


def close_modal():
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, QMessageBox) and widget.isVisible():
            modals.append(widget.text())
            widget.accept()


timer = QTimer()
timer.timeout.connect(close_modal)
timer.start(20)


def run_hotfix(expected_modals):
    QTest.mouseClick(window.start_hotfix_btn, Qt.LeftButton)
    deadline = time.time() + 30
    while time.time() < deadline:
        app.processEvents()
        if (
            getattr(window, "_repair_worker", None) is None
            and len(modals) >= expected_modals
            and window.repair_table.rowCount() == 1
        ):
            for _ in range(8):
                app.processEvents()
            if not any(
                isinstance(widget, QMessageBox) and widget.isVisible()
                for widget in QApplication.topLevelWidgets()
            ):
                return
        time.sleep(0.02)
    raise RuntimeError("HotFix worker or modal dialog did not finish")


run_hotfix(1)
states.append(snapshot("after_hotfix", window))

window.show_page("HotFix · Восстановление")
app.processEvents()
states.append(snapshot("reenter", window))

run_hotfix(2)
states.append(snapshot("after_second_hotfix", window))
timer.stop()
window.close()

print("RESULT=" + json.dumps({"states": states, "modals": len(modals)}, ensure_ascii=False))
'''


def test_packaged_hotfix_path_recolors_buttons_and_resets_on_reentry(tmp_path):
    env = os.environ.copy()
    env["PDFTOOLS_ROOT"] = str(ROOT)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    result = subprocess.run(
        [sys.executable, "-c", CHILD],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    line = next(
        line for line in result.stdout.splitlines() if line.startswith("RESULT=")
    )
    payload = json.loads(line[len("RESULT="):])
    assert payload["modals"] == 2
    states = {state["tag"]: state for state in payload["states"]}

    blue = [53, 111, 229]
    normal = [43, 51, 66]

    initial = states["initial"]
    assert initial["start_color"] == blue
    assert initial["save_color"] == normal
    assert initial["start_primary"] and not initial["save_primary"]
    assert initial["start_enabled"] and not initial["save_enabled"]
    assert initial["focus_text"] == "Начать HotFix"

    after = states["after_hotfix"]
    assert after["status"] == "OK"
    assert after["start_color"] == normal
    assert after["save_color"] == blue
    assert after["save_primary"] and not after["start_primary"]
    assert after["save_enabled"]
    assert after["focus_text"] == "Сохранить исправленный PDF"

    reenter = states["reenter"]
    assert reenter["status"] is None
    assert reenter["start_color"] == blue
    assert reenter["save_color"] == normal
    assert reenter["start_primary"] and not reenter["save_primary"]
    assert not reenter["save_enabled"]
    assert reenter["focus_text"] == "Начать HotFix"

    second = states["after_second_hotfix"]
    assert second["status"] == "OK"
    assert second["start_color"] == normal
    assert second["save_color"] == blue
    assert second["save_primary"] and not second["start_primary"]
    assert second["focus_text"] == "Сохранить исправленный PDF"
