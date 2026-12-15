"""入口。必须先声明 DPI 感知，再创建 QApplication。"""

from __future__ import annotations

import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from yys import winapi  # noqa: E402

winapi.enable_dpi_awareness()

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from yys.app import MainWindow  # noqa: E402


def _excepthook(exc_type, exc, tb):
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    sys.stderr.write(text)
    app = QApplication.instance()
    if app is not None:
        QMessageBox.critical(None, "出错了", text[-1500:])
    else:
        raise SystemExit(text)


def main() -> int:
    sys.excepthook = _excepthook
    app = QApplication(sys.argv)
    app.setApplicationName("阴阳师点击助手")
    app.setOrganizationName("YYS Assistant")

    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
